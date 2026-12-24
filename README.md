# Subnet Planner

[![CI](https://github.com/cuzzaintit321/subnet-planner/actions/workflows/checks.yml/badge.svg?branch=main)](https://github.com/cuzzaintit321/subnet-planner/actions/workflows/checks.yml)

![subnet-planner project banner](docs/project-banner.webp)

A zero-dependency **Python 3.11+** CLI and library for offline IPv4/IPv6 subnet inspection, bounded subnet splitting, address-space overlap detection, and atomic private JSON report generation.

## Installation & Requirements

- **Runtime:** Python 3.11+ (standard library only; no `pip install`, network access, or root privileges required).

Run directly from a repository checkout:

```bash
python3 planner.py --version
python3 planner.py inspect 192.0.2.0/24
```

Or install the `subnet-planner` console script locally:

```bash
python3 -m pip install --no-build-isolation .
subnet-planner inspect 192.0.2.0/24
```

## CLI Usage

```bash
python3 planner.py inspect 192.0.2.0/24
python3 planner.py inspect 2001:db8::/64
python3 planner.py split 192.0.2.0/24 --prefix 26
python3 planner.py overlap 10.0.0.0/8 10.1.0.0/16
```

The final example detects containment (`10.0.0.0/8` contains `10.1.0.0/16`) and exits **1**. The tool does not scan hosts, probe networks, modify routes, or provision cloud resources; all math uses Python's standard-library `ipaddress` module.

### Subcommands & Flags

| Command | Arguments / Flags | Description |
| --- | --- | --- |
| `inspect` | `<cidr> [--output PATH \| --out PATH]` | Inspect a single IPv4/IPv6 CIDR or bare host IP |
| `split` | `<cidr> --prefix N [--output PATH \| --out PATH]` | Split a CIDR into up to 256 equal `/N` subnets |
| `overlap` | `<cidr1> <cidr2> ... [--output PATH \| --out PATH]` | Compare 2-256 CIDRs for identical, containment, or overlap pairs |
| `--version` | — | Print tool version and exit `0` |

## Addressing Rules & Output Semantics

`inspect` reports canonical CIDR, address family, prefix length, network/last/broadcast addresses, netmask, total addresses, and host range bounds in $O(1)$ arithmetic without enumerating individual host addresses (safe for large IPv6 prefixes such as `::/0` or `/64`).

| Input | Host range | Count |
| --- | --- | --- |
| `192.0.2.0/24` | `192.0.2.1` through `192.0.2.254` | 254 |
| `192.0.2.0/31` | `192.0.2.0` through `192.0.2.1` | 2 |
| `192.0.2.5/32` | `192.0.2.5` only | 1 |
| `2001:db8::/126` | `2001:db8::1` through `2001:db8::3` | 3 |
| `2001:db8::/127` | `2001:db8::` through `2001:db8::1` | 2 |
| `2001:db8::1/128` | `2001:db8::1` only | 1 |

- **IPv4 conventions:** Normally excludes network and broadcast addresses, except `/31` and `/32`, which include all addresses under `ipaddress.hosts()`.
- **IPv6 conventions:** IPv6 has **no broadcast address** (`broadcast_address` is JSON `null`). Host range excludes the subnet-router anycast address except for `/127` and `/128`. These are library/mathematical conventions, not provider-specific subnet reservation rules (cloud VPCs often reserve additional addresses).
- **Large integers:** JSON output emits exact integer counts (`total_addresses`, `host_range.count`); consumers in JavaScript should use `BigInt` or string-safe JSON parsers for large IPv6 networks.
- **Strict validation:** CIDRs must be host-bit-aligned (`192.0.2.5/24` is rejected rather than silently masked). Bare addresses (`192.0.2.5`, `2001:db8::1`) are accepted as `/32` or `/128` single-host networks. Strings exceeding 128 characters, whitespace, control characters, and IPv6 `%` zone identifiers are rejected.
- **Bounded splitting:** `split` requires `source.prefixlen <= prefix <= max_prefixlen` and refuses expansions exceeding **256** subnets (`prefix - source.prefixlen <= 8`).
- **Overlap checking:** `overlap` accepts **2-256** networks, evaluates same-family pairs independently (IPv4 and IPv6 are disjoint address spaces), and classifies conflicts as `identical`, `contains`, or `contained_by`. Adjacent disjoint subnets do not conflict.

## JSON Reports & Exit Codes

```bash
mkdir -p reports
python3 planner.py split 192.0.2.0/24 --prefix 26 --output reports/split.report.json
```

All commands write strict RFC 8259 JSON (`allow_nan=False`) to `stdout`. Passing `--output` (or `--out`) atomically writes a new private (`0o600`) report file via `mkstemp` + `fsync` + `os.link` and refuses to overwrite existing files, directories, or symlinks. The target parent directory must already exist. Keep sensitive internal subnet plans in the git-ignored `reports/` folder and review before sharing.

- **0:** Successful `inspect`/`split`, or `overlap` with no conflicts.
- **1:** Overlap detected; JSON output and `--output` report are still produced.
- **2:** Invalid arguments/CIDR, prefix or count bounds exceeded, or output write failure (`stderr` prints a single-line sanitized `Subnet Planner:` message without tracebacks).

### Handling overlap results in scripts

Exit code `1` is a valid finding, not a command failure: the JSON report is still written. Handle it separately from exit code `2` so automation can inspect conflict details without treating them as malformed input or an output error:

```bash
report_dir=$(mktemp -d)
trap 'rm -rf "$report_dir"' EXIT
report="$report_dir/overlap.json"

if python3 planner.py overlap 10.0.0.0/8 10.1.0.0/16 --output "$report" >/dev/null; then
  status=0
else
  status=$?
fi

case "$status" in
  0) echo "No overlaps" ;;
  1) echo "Overlap detected; inspect $report" ;;
  *) echo "Subnet Planner failed with exit code $status" >&2; exit "$status" ;;
esac
```

`--output` creates a private report file and refuses to overwrite an existing path. The temporary directory keeps this example's report isolated and is removed when the script exits.

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the data-flow diagram, module design, atomic write sequence, and JSON schemas.

## Testing, Linting & CI

Run the full verification suite locally:

```bash
ruff format --check .
ruff check .
bandit -r planner.py
python3 -m compileall -q .
python3 -W error::ResourceWarning -m unittest discover -s tests -v
pytest -v
bash -n publish.sh
```

[`.github/workflows/checks.yml`](.github/workflows/checks.yml) runs `ruff format --check .`, `ruff check .`, `bandit -r planner.py`, `bash -n publish.sh`, `shellcheck publish.sh`, bytecode compilation, unit tests (`-W error::ResourceWarning`), and CLI smoke checks across Python **3.11**, **3.12**, and **3.13**.

## Publish

With GitHub CLI signed in, `bash publish.sh` initializes and pushes a fresh `main` repository to `cuzzaintit321/subnet-planner` if neither `.git` nor the remote repository exists yet; it aborts without modifying anything if either already exists.

## Security, Contributing & Changelog

- Security design and vulnerability reporting: [SECURITY.md](SECURITY.md)
- Development and contribution guidelines: [CONTRIBUTING.md](CONTRIBUTING.md)
- Release history: [CHANGELOG.md](CHANGELOG.md)

## Commercial Licensing

Original proprietary material is reserved to Jason Paul Edwards. Commercial use, redistribution, resale and white-label licensing require prior written authorization and agreed licensing fees, except where existing licenses, applicable law or GitHub terms permit otherwise. Third-party materials remain subject to their respective licenses.

For pricing and licensing inquiries, visit [jasonpauledwards.com](https://jasonpauledwards.com/). See [LICENSE](LICENSE) for applicable terms.
