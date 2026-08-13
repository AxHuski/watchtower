# Contributing

1. Create a branch from `main`.
2. Keep changes focused and preserve standalone operation.
3. Never commit credentials, private snapshots, `.env` files, or machine-specific paths.
4. Run `python -m pip install -r requirements-dev.txt`.
5. Run `python -m unittest discover -p "test_*.py" -v`.
6. Run `ruff check .` and `python scripts/doctor.py --json`.
7. Open a pull request describing behavior changes, validation, and safety impact.

Changes to bridge validation must remain fail-closed. Changes involving exchange authentication,
order submission, WRAITH mutation, or non-advisory LLM control are outside WATCHTOWER's current
scope and require a separate security and architecture review.
