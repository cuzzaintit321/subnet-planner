# Architecture

`subnet-planner` is a single-module, zero-dependency Python 3.11+ CLI and library (`planner.py`) built on Python's standard-library `ipaddress` module.

## Design Principles

1. **Offline & Deterministic:** Zero network calls, zero dynamic imports, and zero third-party runtime dependencies.
2. **$O(1)$ Range Math:** Address ranges (`network_address`, `last_address`, `broadcast_address`, `host_range`) are calculated directly from prefix arithmetic without enumerating individual host addresses.
3. **Fail-Closed Validation:** Strict CIDR parsing (`strict=True`), explicit type/character/length bounds, and bounded expansion caps prevent CPU or memory exhaustion.
4. **Atomic Non-Clobbering Persistence:** Report files are staged privately (`0o600`), synced to disk, and published via `os.link` so incomplete reports never appear and existing files or symlinks are never overwritten.

## Request & Data Flow

```mermaid
flowchart TD
    CLI["CLI Arguments / Python API"] --> Parser["parse_network (strict=True, <=128 chars, no zone IDs)"]
    Parser --> Dispatch{"Action"}
    Dispatch -->|"inspect"| Describe["_describe_network (O(1) range math)"]
    Dispatch -->|"split"| Split["split_network (delta <= 8, <=256 subnets)"]
    Dispatch -->|"overlap"| Overlap["overlaps (2-256 items, same-family pairs)"]
    Describe --> Serialize["_serialize_json (RFC 8259, allow_nan=False)"]
    Split --> Serialize
    Overlap --> Serialize
    Serialize -->|"--output / --out"| Writer["write_new (mkstemp 0o600 -> fsync -> os.link -> dir fsync)"]
    Serialize --> Stdout["stdout JSON"]
    Writer --> ExitCode{"has_overlaps?"}
    Stdout --> ExitCode
    ExitCode -->|"false / n/a"| Exit0["Exit 0"]
    ExitCode -->|"true"| Exit1["Exit 1"]
    Parser -->|"ValueError / OSError"| Err["Sanitized stderr -> Exit 2"]
    Writer -->|"ValueError / OSError"| Err
```

## Module Components (`planner.py`)

### 1. Input Boundary (`parse_network`)

- Enforces `isinstance(cidr, str)`, non-empty input, `len(cidr) <= 128`, absence of whitespace/control characters (`ord < 32` or `127`), and absence of `%` IPv6 zone identifiers (which Python's `ipaddress` drops inconsistently during subnet arithmetic).
- Delegates parsing to `ipaddress.ip_network(cidr, strict=True)`, rejecting host-bit-misaligned networks such as `192.0.2.5/24` while accepting bare host addresses (`192.0.2.5` -> `192.0.2.5/32`) and canonicalizing netmask syntax (`192.0.2.0/255.255.255.0` -> `192.0.2.0/24`).

### 2. Subnet Inspection (`describe` / `_describe_network`)

- **IPv4:** Excludes network and broadcast addresses (`usable = total - 2`) except `/31` (`2` addresses, RFC 3021) and `/32` (`1` address).
- **IPv6:** `broadcast_address` is `None`. Matches Python's `ipaddress.hosts()` convention by excluding the subnet-router anycast address (`usable = total - 1`) except `/127` (`2` addresses) and `/128` (`1` address).

### 3. Bounded Subdivision (`split_network`)

- Validates `prefix` is a non-boolean `int` within `[network.prefixlen, network.max_prefixlen]`.
- Checks `prefix - network.prefixlen <= 8` (`MAX_SPLIT_SUBNETS = 256`) before generating subnets, ensuring large prefix gaps such as `::/0` -> `/128` fail immediately in $O(1)$ time.

### 4. Overlap & Containment Analysis (`overlaps`)

- Rejects `str`, `bytes`, and `bytearray` inputs passed as iterables and bounds generator/iterable consumption via `itertools.islice(..., 257)`.
- Enforces `2 <= count <= 256`.
- Compares every `(left_index, right_index)` pair of the same IP family (`left.version == right.version`) using `left.overlaps(right)` and classifies each conflict:
  - `identical` (`left == right`)
  - `contains` (`left.supernet_of(right)`)
  - `contained_by` (`right.supernet_of(left)`)

### 5. Atomic Exclusive Output (`write_new`)

1. `_validate_output_path` validates non-empty string/`PathLike` syntax, rejects NUL bytes and trailing directory separators, verifies the parent directory exists, and fast-fails if the destination is an existing file, directory, or symlink (including dangling symlinks).
2. `_serialize_json` validates and encodes strict JSON (`allow_nan=False`, `ensure_ascii=True`) prior to creating temporary files.
3. `tempfile.mkstemp` creates a private (`0o600`) staging file in `destination.parent`.
4. Payload is written with UTF-8 encoding, flushed, and `os.fsync`ed before closing the descriptor.
5. `os.link(temporary, destination)` atomically creates the destination directory entry and fails with `FileExistsError` if any concurrent process created the target path or symlink in the meantime.
6. `_fsync_directory` persists the directory entry where supported (`EINVAL`/`EBADF`/`ENOTSUP`/`EOPNOTSUPP` tolerated for virtual filesystems), and `finally` removes the temporary link.

## JSON Output Schemas

### `inspect`

```json
{
  "cidr": "192.0.2.0/24",
  "version": 4,
  "prefixlen": 24,
  "network_address": "192.0.2.0",
  "last_address": "192.0.2.255",
  "broadcast_address": "192.0.2.255",
  "netmask": "255.255.255.0",
  "total_addresses": 256,
  "host_range": {
    "first": "192.0.2.1",
    "last": "192.0.2.254",
    "count": 254
  },
  "convention": "Python ipaddress.hosts; not a provider-specific allocation rule"
}
```

### `split`

```json
{
  "source": "192.0.2.0/24",
  "prefix": 26,
  "count": 4,
  "subnets": [ ... ]
}
```

### `overlap`

```json
{
  "networks": ["10.0.0.0/8", "10.1.0.0/16"],
  "has_overlaps": true,
  "conflicts": [
    {
      "left_index": 0,
      "right_index": 1,
      "left": "10.0.0.0/8",
      "right": "10.1.0.0/16",
      "relationship": "contains"
    }
  ]
}
```

## Exit Codes

| Code | Meaning |
| --- | --- |
| `0` | Success (`inspect`, `split`, or `overlap` with `has_overlaps == false`) |
| `1` | Overlap detected (`overlap` with `has_overlaps == true`; JSON and `--output` still produced) |
| `2` | Invalid arguments, malformed CIDR, prefix/count bound exceeded, or output write failure |
