# Security Policy

## Supported Versions

Security fixes apply to the active `main` branch (`0.2.x`).

| Version | Supported |
| --- | --- |
| `0.2.x` (`main`) | Yes |
| `< 0.2.0` | No |

## Security Design & Trust Boundaries

`subnet-planner` is an **offline, read-only calculation CLI** using Python's standard library only:

- **No network or privileged operations:** It does not open sockets, scan hosts, modify routing tables, or require elevated privileges.
- **Strict input validation (`parse_network`):** Rejects non-string types, empty values, strings exceeding 128 characters, whitespace/control characters, host-bit-misaligned CIDRs (`strict=True`), and IPv6 `%` zone identifiers.
- **Resource exhaustion protection:**
  - `inspect` calculates address bounds in $O(1)$ arithmetic without enumerating hosts.
  - `split` bounds subnet expansion to at most **256** subnets (`MAX_SPLIT_PREFIX_DELTA = 8`), rejecting massive splits such as `::/0` to `/128` immediately before allocation.
  - `overlap` bounds iterable ingestion with `itertools.islice` to **2-256** networks so oversized inputs or generators cannot exhaust memory or CPU.
- **Strict JSON output & terminal safety:** Uses `json.dumps(..., allow_nan=False, ensure_ascii=True)` to emit RFC 8259 JSON and escapes control characters in CLI `stderr` error messages.
- **Atomic non-clobbering report writes (`write_new`):** Validates parent directory existence, rejects existing files, directories, and symlinks (including dangling symlinks), writes to a private (`0o600`) temporary file via `tempfile.mkstemp`, flushes and `os.fsync`s the payload, atomically publishes via `os.link` (refusing overwrites even under race conditions), and `fsync`s the parent directory.

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for suspected security vulnerabilities.

Instead, report vulnerabilities privately via:

1. **GitHub Security Advisories:** <https://github.com/cuzzaintit321/subnet-planner/security/advisories/new>
2. **Direct contact:** <https://jasonpauledwards.com/>

When reporting, please include:

- Affected commit or version (`python3 planner.py --version`)
- Python version and operating system
- Minimal reproduction input or CLI command
- Expected vs. actual behavior and potential impact
