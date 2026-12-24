# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.2.0] - 2026-12-24

### Added

- `pyproject.toml` metadata, `subnet-planner` console script entrypoint, and `ruff`, `bandit`, and `pytest` configurations with zero third-party runtime dependencies.
- `--out` CLI alias for `--output` and `--version` CLI flag.
- `prefixlen` in `describe()` output, `prefix` in `split_network()` output, and `relationship` (`identical`, `contains`, `contained_by`) in `overlaps()` conflict records.
- Expanded `tests/test_planner.py` covering IPv4/IPv6 boundary prefixes, `/0` split exhaustion limits, overlap/containment relationships, malformed CIDR and non-string input validation, atomic `0o600` file creation, dangling symlink rejection, and CLI subprocess exit codes.
- Upgraded `.github/workflows/checks.yml` with `ruff`, `bandit`, `bash -n`, `shellcheck`, Python 3.11-3.13 matrix tests under `-W error::ResourceWarning`, and CLI smoke checks.
- Documentation suite: `SECURITY.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, and `docs/ARCHITECTURE.md`.

### Changed

- Hardened `parse_network()` to reject non-string inputs (`int`, `bool`, `None`), empty or oversized strings (`> 128` chars), whitespace/control characters, and IPv6 `%` zone identifiers.
- Hardened `split_network()` to reject `bool` prefixes and fail fast on excessive prefix deltas before bit-shifting or subnet iteration.
- Hardened `overlaps()` to reject string/bytes iterables and bound iterator consumption with `itertools.islice`.
- Hardened `write_new()` with upfront path syntax, parent directory, directory-target, and symlink validation, strict `allow_nan=False` UTF-8 JSON serialization, explicit descriptor cleanup on `os.fdopen` failure, filesystem-tolerant directory `fsync`, and safe temporary file removal.
- Sanitized control characters in CLI `stderr` error messages and handled `BrokenPipeError` cleanly.

## [0.1.0] - 2026-12-14

### Added

- Initial offline IPv4/IPv6 subnet planner CLI (`planner.py`) supporting `inspect`, `split`, and `overlap`.
- Atomic non-overwriting JSON report writer (`write_new`).
- Initial unit test suite (`tests/test_planner.py`), `README.md`, `LICENSE`, `publish.sh`, and `.github/workflows/checks.yml`.
