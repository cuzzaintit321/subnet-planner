# Contributing

Thank you for your interest in `subnet-planner`.

## Licensing Notice

This repository is governed by a proprietary copyright notice (see [LICENSE](LICENSE)). Public visibility does not grant open-source distribution or commercial rights. Before submitting substantial changes or requesting commercial terms, review [LICENSE](LICENSE) or reach out via <https://jasonpauledwards.com/>.

## Development Setup

`subnet-planner` has **zero third-party runtime dependencies** and requires **Python 3.11+**.

For local linting, security scanning, and testing, install development tools into a virtual environment:

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

## Engineering Standards

- **Zero runtime dependencies:** Keep `planner.py` standard-library only (`pyproject.toml` `dependencies = []`).
- **Strict input and path validation:** Reject malformed inputs, excessive expansions, and unsafe output destinations early with clear `ValueError` or `OSError` errors.
- **Resource safety:** Ensure file descriptors and temporary files are deterministically closed/cleaned up under both success and exception paths. Tests must pass cleanly with `-W error::ResourceWarning`.
- **No blanket suppressions:** Do not disable tests or add `#nosec` / broad lint ignores without documented justification.
- **Formatting and lint:** Follow `pyproject.toml` settings (`ruff format` with single quotes, 100-character line limit, and `E,F,W,I,B,UP,S,PL,RUF` rules).

## Verification Checklist

Run all checks locally before opening a pull request:

```bash
ruff format --check .
ruff check .
bandit -r planner.py
python3 -m compileall -q .
python3 -W error::ResourceWarning -m unittest discover -s tests -v
pytest -v
bash -n publish.sh
```

## Pull Request Guidelines

1. Branch from `main` using a descriptive branch name.
2. Add or update unit tests in `tests/test_planner.py` covering new behavior and edge cases.
3. Update `README.md`, `CHANGELOG.md`, or `docs/ARCHITECTURE.md` if CLI flags, JSON schemas, or validation boundaries change.
4. Keep commits focused and ensure all GitHub Actions checks in `.github/workflows/checks.yml` pass.
