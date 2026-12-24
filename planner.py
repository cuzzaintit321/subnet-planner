"""Offline IPv4/IPv6 subnet calculations and overlap detection."""

from __future__ import annotations

import argparse
import errno
import ipaddress
import itertools
import json
import os
import sys
import tempfile
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, TypeAlias

__version__ = '0.2.0'

IPNetwork: TypeAlias = ipaddress.IPv4Network | ipaddress.IPv6Network

MAX_CIDR_LENGTH = 128
MAX_SPLIT_SUBNETS = 256
MAX_SPLIT_PREFIX_DELTA = 8
MIN_OVERLAP_NETWORKS = 2
MAX_OVERLAP_NETWORKS = 256

IPV4_VERSION = 4
IPV4_P2P_PREFIX = 31
IPV6_P2P_PREFIX = 127
_ASCII_SPACE = 32
_ASCII_DEL = 127
_MAX_ERROR_VALUE_LEN = 160

EXIT_OK = 0
EXIT_OVERLAP = 1
EXIT_ERROR = 2

HOST_CONVENTION = 'Python ipaddress.hosts; not a provider-specific allocation rule'


def _sanitize_error_text(text: str) -> str:
    """Escape control characters so CLI stderr stays single-line and terminal-safe."""
    cleaned = []
    for char in text:
        code = ord(char)
        if code < _ASCII_SPACE or code == _ASCII_DEL:
            cleaned.append(f'\\x{code:02x}')
        else:
            cleaned.append(char)
    joined = ''.join(cleaned)
    if len(joined) > _MAX_ERROR_VALUE_LEN * 2:
        return joined[: _MAX_ERROR_VALUE_LEN * 2] + '...'
    return joined


def parse_network(cidr: str) -> IPNetwork:
    """Parse and strictly validate an IPv4 or IPv6 CIDR string."""
    if not isinstance(cidr, str):
        raise ValueError('CIDR input must be a string')
    if not cidr:
        raise ValueError('CIDR input must not be empty')
    if len(cidr) > MAX_CIDR_LENGTH:
        raise ValueError(f'CIDR input exceeds maximum length of {MAX_CIDR_LENGTH} characters')
    if any(ch.isspace() or ord(ch) < _ASCII_SPACE or ord(ch) == _ASCII_DEL for ch in cidr):
        raise ValueError('CIDR input must not contain whitespace or control characters')
    if '%' in cidr:
        raise ValueError('IPv6 zone identifiers are not supported in CIDR prefixes')
    return ipaddress.ip_network(cidr, strict=True)


def _describe_network(network: IPNetwork) -> dict[str, Any]:
    """Compute canonical metadata and host-range bounds in O(1) without enumeration."""
    addresses = network.num_addresses
    if network.version == IPV4_VERSION:
        usable = addresses if network.prefixlen >= IPV4_P2P_PREFIX else addresses - 2
        first = (
            network.network_address
            if network.prefixlen >= IPV4_P2P_PREFIX
            else network.network_address + 1
        )
        last = (
            network.broadcast_address
            if network.prefixlen >= IPV4_P2P_PREFIX
            else network.broadcast_address - 1
        )
        broadcast: str | None = str(network.broadcast_address)
    else:
        # Match Python ipaddress.hosts: exclude subnet-router anycast except /127 and /128.
        usable = addresses if network.prefixlen >= IPV6_P2P_PREFIX else addresses - 1
        first = (
            network.network_address
            if network.prefixlen >= IPV6_P2P_PREFIX
            else network.network_address + 1
        )
        last = network.broadcast_address
        broadcast = None

    return {
        'cidr': str(network),
        'version': network.version,
        'prefixlen': network.prefixlen,
        'network_address': str(network.network_address),
        'last_address': str(network.broadcast_address),
        'broadcast_address': broadcast,
        'netmask': str(network.netmask),
        'total_addresses': addresses,
        'host_range': {
            'first': str(first),
            'last': str(last),
            'count': usable,
        },
        'convention': HOST_CONVENTION,
    }


def describe(cidr: str) -> dict[str, Any]:
    """Inspect a single IPv4 or IPv6 CIDR and return address-range metadata."""
    return _describe_network(parse_network(cidr))


def split_network(cidr: str, prefix: int) -> dict[str, Any]:
    """Split a CIDR into bounded equal-size subnets of the target prefix length."""
    network = parse_network(cidr)
    if isinstance(prefix, bool) or not isinstance(prefix, int):
        raise ValueError('New prefix must be an integer')
    if not network.prefixlen <= prefix <= network.max_prefixlen:
        raise ValueError(
            f'New prefix must be between {network.prefixlen} and {network.max_prefixlen}'
        )
    prefix_delta = prefix - network.prefixlen
    if prefix_delta > MAX_SPLIT_PREFIX_DELTA:
        projected = 1 << prefix_delta
        raise ValueError(f'Split would produce {projected} subnets; maximum is {MAX_SPLIT_SUBNETS}')
    count = 1 << prefix_delta
    subnets = [_describe_network(item) for item in network.subnets(new_prefix=prefix)]
    return {
        'source': str(network),
        'prefix': prefix,
        'count': count,
        'subnets': subnets,
    }


def overlaps(cidrs: Iterable[str]) -> dict[str, Any]:
    """Check 2-256 IPv4/IPv6 networks for identical, containment, or overlap pairs."""
    range_msg = (
        f'Provide {MIN_OVERLAP_NETWORKS}-{MAX_OVERLAP_NETWORKS} networks for overlap checking'
    )
    if isinstance(cidrs, (str, bytes, bytearray)):
        raise ValueError(range_msg)
    try:
        iterator = iter(cidrs)
    except TypeError as error:
        raise ValueError(range_msg) from error

    bounded_inputs = list(itertools.islice(iterator, MAX_OVERLAP_NETWORKS + 1))
    if not MIN_OVERLAP_NETWORKS <= len(bounded_inputs) <= MAX_OVERLAP_NETWORKS:
        raise ValueError(range_msg)

    networks = [parse_network(cidr) for cidr in bounded_inputs]
    conflicts: list[dict[str, Any]] = []
    for index, left in enumerate(networks):
        for right_index in range(index + 1, len(networks)):
            right = networks[right_index]
            if left.version == right.version and left.overlaps(right):
                if left == right:
                    relationship = 'identical'
                elif left.supernet_of(right):
                    relationship = 'contains'
                else:
                    relationship = 'contained_by'
                conflicts.append(
                    {
                        'left_index': index,
                        'right_index': right_index,
                        'left': str(left),
                        'right': str(right),
                        'relationship': relationship,
                    }
                )
    return {
        'networks': [str(item) for item in networks],
        'has_overlaps': bool(conflicts),
        'conflicts': conflicts,
    }


def _serialize_json(data: Any) -> str:
    """Serialize report data into strict RFC 8259 JSON."""
    return json.dumps(data, indent=2, allow_nan=False, ensure_ascii=True) + '\n'


def _coerce_output_path(path: str | os.PathLike[str]) -> Path:
    """Coerce and validate raw output path syntax before inspecting the filesystem."""
    if isinstance(path, os.PathLike):
        raw_path = os.fspath(path)
    elif isinstance(path, str):
        raw_path = path
    else:
        raise ValueError('Output path must be a string or path-like object')

    if not isinstance(raw_path, str):
        raise ValueError('Output path must resolve to a string')
    if not raw_path or not raw_path.strip():
        raise ValueError('Output path must not be empty')
    if '\x00' in raw_path:
        raise ValueError('Output path must not contain NUL bytes')
    if raw_path.endswith(('/', os.sep)):
        raise ValueError('Output path must refer to a file, not a directory')

    destination = Path(raw_path)
    if destination.name in ('', '.', '..'):
        raise ValueError('Output path must specify a valid file name')
    return destination


def _validate_output_path(path: str | os.PathLike[str]) -> Path:
    """Validate destination report path before creating temporary files."""
    destination = _coerce_output_path(path)
    parent = destination.parent
    if not parent.exists():
        raise FileNotFoundError(f'Output directory does not exist: {parent}')
    if not parent.is_dir():
        raise NotADirectoryError(f'Output parent is not a directory: {parent}')
    if destination.is_symlink():
        raise FileExistsError(f'Refusing to overwrite existing symlink: {destination}')
    if destination.is_dir():
        raise IsADirectoryError(f'Output path is a directory: {destination}')
    if destination.exists():
        raise FileExistsError(f'Refusing to overwrite existing file: {destination}')
    return destination


def _fsync_directory(directory: Path) -> None:
    """Persist directory entry updates where supported by the host filesystem."""
    flags = os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0)
    directory_fd = os.open(directory, flags)
    try:
        os.fsync(directory_fd)
    except OSError as error:
        if error.errno not in (errno.EINVAL, errno.EBADF, errno.ENOTSUP, errno.EOPNOTSUPP):
            raise
    finally:
        os.close(directory_fd)


def write_new(path: str | os.PathLike[str], data: Any) -> None:
    """Publish a complete JSON report atomically without overwriting existing files."""
    destination = _validate_output_path(path)
    payload = _serialize_json(data)

    descriptor, temporary = tempfile.mkstemp(
        prefix='.subnet-planner-',
        suffix='.tmp',
        dir=destination.parent,
    )
    try:
        try:
            stream = os.fdopen(descriptor, 'w', encoding='utf-8')
        except Exception:
            os.close(descriptor)
            raise
        with stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, destination)
        _fsync_directory(destination.parent)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', action='version', version=f'%(prog)s {__version__}')
    sub = parser.add_subparsers(dest='action', required=True)

    inspect_cmd = sub.add_parser('inspect', help='Inspect an IPv4 or IPv6 CIDR')
    inspect_cmd.add_argument('cidr', help='IPv4 or IPv6 CIDR or host address')

    split_cmd = sub.add_parser('split', help='Subdivide a CIDR into smaller subnets')
    split_cmd.add_argument('cidr', help='Source IPv4 or IPv6 CIDR')
    split_cmd.add_argument('--prefix', type=int, required=True, help='Target prefix length')

    overlap_cmd = sub.add_parser('overlap', help='Check 2-256 CIDRs for overlaps')
    overlap_cmd.add_argument('cidrs', nargs='+', help='Two or more IPv4/IPv6 CIDRs')

    # Put --output/--out after the subcommand, consistently across commands.
    for item in sub.choices.values():
        item.add_argument(
            '--output',
            '--out',
            dest='output',
            help='Create a new private JSON report file; never overwrite existing files',
        )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning 0 on success, 1 on overlap, or 2 on error."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.action == 'inspect':
            result = describe(args.cidr)
        elif args.action == 'split':
            result = split_network(args.cidr, args.prefix)
        else:
            result = overlaps(args.cidrs)

        payload = _serialize_json(result)
        if args.output:
            write_new(args.output, result)
        sys.stdout.write(payload)
        sys.stdout.flush()
        return EXIT_OVERLAP if result.get('has_overlaps') else EXIT_OK
    except BrokenPipeError:
        return EXIT_OK
    except (ValueError, OSError) as error:
        print(f'Subnet Planner: {_sanitize_error_text(str(error))}', file=sys.stderr)
        return EXIT_ERROR


if __name__ == '__main__':
    raise SystemExit(main())
