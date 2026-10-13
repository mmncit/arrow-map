#!/bin/sh
set -eu
cd "$(dirname "$0")"
export UV_CACHE_DIR="${TMPDIR:-/tmp}/arrow-map-uv-cache"
export UV_PYTHON_INSTALL_DIR="${TMPDIR:-/tmp}/arrow-map-python"
uv sync --python 3.12
uv run prepare.py "$@"
exec uv run server.py
