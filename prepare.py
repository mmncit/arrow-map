"""Fetch public assets and create the scratch Arrow snapshot."""

import argparse
import json
import math
from pathlib import Path
import urllib.request

import pyarrow as pa
from grpc_tools import protoc

ROOT = Path(__file__).resolve().parent
FEED = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/all_month.geojson"
MAPLIBRE_VERSION = "5.10.0"
WORLD = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_110m_admin_0_countries.geojson"


def download(url, path, refresh=False):
    if path.exists() and not refresh:
        return
    request = urllib.request.Request(url, headers={"User-Agent": "Arrow-Map-Prototype/0.1"})
    with urllib.request.urlopen(request, timeout=60) as response:
        content = response.read()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(content)
    temporary.replace(path)
    print(f"Downloaded {path.name}: {len(content):,} bytes")


def prepare(refresh=False):
    data = ROOT / "data"
    data.mkdir(exist_ok=True)
    download(FEED, data / "usgs.geojson", refresh)
    for name in ("maplibre-gl.js", "maplibre-gl.css"):
        download(f"https://unpkg.com/maplibre-gl@{MAPLIBRE_VERSION}/dist/{name}", ROOT / "static/vendor" / name)
    download(WORLD, ROOT / "static/world.geojson")

    feed = json.loads((data / "usgs.geojson").read_text())
    records = []
    for feature in feed["features"]:
        props = feature["properties"]
        coords = (feature.get("geometry") or {}).get("coordinates", [])
        if props.get("type") != "earthquake" or props.get("mag") is None or len(coords) < 3:
            continue
        lon, lat, depth = coords[:3]
        if not all(math.isfinite(float(v)) for v in (lon, lat, depth, props["mag"])):
            continue
        if not -180 <= lon <= 180 or not -85.05112878 <= lat <= 85.05112878:
            continue
        records.append({"id": feature["id"], "place": props.get("place") or "Unnamed location",
                        "longitude": lon, "latitude": lat, "magnitude": props["mag"],
                        "depth_km": depth, "time_ms": props["time"]})
    schema = pa.schema([("id", pa.string()), ("place", pa.string()),
                        ("longitude", pa.float64()), ("latitude", pa.float64()),
                        ("magnitude", pa.float64()), ("depth_km", pa.float64()), ("time_ms", pa.int64())])
    table = pa.Table.from_pylist(records, schema=schema)
    with pa.OSFile(str(data / "earthquakes.arrow.tmp"), "wb") as sink:
        with pa.ipc.new_file(sink, schema) as writer:
            writer.write_table(table)
    (data / "earthquakes.arrow.tmp").replace(data / "earthquakes.arrow")
    metadata = {"feed_url": FEED, "generated_ms": feed["metadata"]["generated"],
                "feed_count": len(feed["features"]), "row_count": len(records),
                "skipped_rows": len(feed["features"]) - len(records),
                "arrow_bytes": (data / "earthquakes.arrow").stat().st_size}
    (data / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")

    generated = ROOT / "generated"
    generated.mkdir(exist_ok=True)
    result = protoc.main(["grpc_tools.protoc", f"-I{ROOT / 'proto'}",
                          f"--python_out={generated}", f"--grpc_python_out={generated}",
                          str(ROOT / "proto/earthquakes.proto")])
    if result:
        raise RuntimeError("Protobuf generation failed")
    print(f"Arrow snapshot ready: {table.num_rows:,} earthquakes, {metadata['arrow_bytes']:,} bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true", help="Download a new USGS snapshot")
    prepare(parser.parse_args().refresh)
