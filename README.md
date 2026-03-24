# papercoin

Local paper crypto trading CLI and Python API for testing trading algorithms.

## Install

```bash
pip install -e .
```

This installs the `papercoin` CLI entrypoint.

## Example

```bash
papercoin account create --title "Test Fund" --initial-cash 10000
papercoin buy --account acc_123 --market "PEPE/SOL" --network solana --usd 250
papercoin account get --account acc_123
papercoin account value --account acc_123
```

## Package And Binary

For local development:

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
```

For a wheel:

```bash
.venv/bin/python -m pip install build
.venv/bin/python -m build
pipx install dist/papercoin-0.1.0-py3-none-any.whl
```

The CLI prints JSON, so it is easy to consume from scripts and other programs.
