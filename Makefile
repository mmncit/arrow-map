MINIMALS ?= ../3d-minimals
ASSETS := $(MINIMALS)/public/data/earthquakes

export UV_CACHE_DIR ?= $(or $(TMPDIR),/tmp)/arrow-map-uv-cache
export UV_PYTHON_INSTALL_DIR ?= $(or $(TMPDIR),/tmp)/arrow-map-python

.PHONY: help data refresh minimals run test lint

help: ## List the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

data: ## Write data/earthquakes.arrow, downloading the USGS feed if there is none yet
	uv sync --python 3.12
	uv run prepare.py

refresh: ## Download a new USGS snapshot and rewrite the Arrow file
	uv sync --python 3.12
	uv run prepare.py --refresh

# The Mesh Jungle story is a static page, so it reads these files directly instead of going
# through the gRPC and tile server.
minimals: data ## Copy the Arrow file, its metadata and the country outlines into 3d-minimals
	@test -d $(MINIMALS) || { echo "No 3d-minimals checkout at $(MINIMALS); pass MINIMALS=<path>"; exit 1; }
	mkdir -p $(ASSETS)
	cp data/earthquakes.arrow data/metadata.json static/world.geojson $(ASSETS)/
	@ls -l $(ASSETS)

run: ## Start the local Arrow, gRPC and tile server on http://127.0.0.1:8765 (PORT=... to change)
	./run.sh

test: ## Run the tests against a small fixture snapshot; no network needed
	uv sync --python 3.12
	uv run pytest

lint: ## Check the Python with ruff
	uv sync --python 3.12
	uv run ruff check .
