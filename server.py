"""Local prototype: Arrow data service -> gRPC -> HTTP tile service -> MapLibre."""

import json
import os
import sys
from collections import Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path
from threading import Lock
from time import perf_counter
from typing import Literal
from uuid import uuid4

import grpc
import mapbox_vector_tile
import mercantile
import pyarrow as pa
import pyarrow.compute as pc
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "generated"))
import earthquakes_pb2 as pb
import earthquakes_pb2_grpc as rpc

from prepare import MAPLIBRE_VERSION

MAGNITUDE_GROUPS = [("Below 2", "#81c7bf"), ("2 to 3", "#e0d894"),
                    ("3 to 4", "#e8b463"), ("4 to 5", "#e77c51"), ("5 and above", "#f14d4e")]
DEPTH_GROUPS = [("Shallow: below 70 km", "#81c7bf"), ("Intermediate: 70 to 300 km", "#e8b463"),
                ("Deep: 300 km or more", "#f14d4e")]


class ArrowDataService(rpc.EarthquakeDataServicer):
    def __init__(self, data_dir):
        self.source = pa.memory_map(str(data_dir / "earthquakes.arrow"), "r")
        self.table = pa.ipc.open_file(self.source).read_all()
        self.metadata = json.loads((data_dir / "metadata.json").read_text())

    def Query(self, request, context):
        start = perf_counter()
        cutoff = self.metadata["generated_ms"] - request.days * 86_400_000
        mask = pc.and_(pc.greater_equal(self.table["magnitude"], request.min_magnitude),
                       pc.less_equal(self.table["depth_km"], request.max_depth_km))
        mask = pc.and_(mask, pc.greater_equal(self.table["time_ms"], cutoff))
        rows = self.table.filter(mask).to_pylist()
        arrow_query_ms = (perf_counter() - start) * 1000
        events = []
        for row in rows:
            if request.group_by == "depth":
                index = 0 if row["depth_km"] < 70 else 1 if row["depth_km"] < 300 else 2
                group, color = DEPTH_GROUPS[index]
            else:
                index = 0 if row["magnitude"] < 2 else min(int(row["magnitude"]) - 1, 4)
                group, color = MAGNITUDE_GROUPS[index]
            events.append(pb.Earthquake(**row, group=group, color=color))
        return pb.QueryResponse(events=events, scanned_rows=self.table.num_rows,
                                arrow_query_ms=arrow_query_ms)


@asynccontextmanager
async def lifespan(app):
    # Read at startup rather than import, so tests can point the service at a fixture snapshot.
    service = ArrowDataService(Path(os.environ.get("ARROW_MAP_DATA", ROOT / "data")))
    grpc_server = grpc.server(ThreadPoolExecutor(max_workers=2))
    rpc.add_EarthquakeDataServicer_to_server(service, grpc_server)
    grpc_port = grpc_server.add_insecure_port("127.0.0.1:0")
    if not grpc_port:
        raise RuntimeError("Could not start the local gRPC service")
    grpc_server.start()
    channel = grpc.insecure_channel(f"127.0.0.1:{grpc_port}")
    grpc.channel_ready_future(channel).result(timeout=5)
    app.state.stub = rpc.EarthquakeDataStub(channel)
    app.state.service = service
    app.state.grpc_port = grpc_port
    print(f"Arrow data service: 127.0.0.1:{grpc_port} (gRPC)")
    try:
        yield
    finally:
        channel.close()
        grpc_server.stop(0).wait()
        service.source.close()


app = FastAPI(title="Earthquake Arrow Map", lifespan=lifespan)
snapshots = OrderedDict()
snapshot_lock = Lock()


class Query(BaseModel):
    min_magnitude: float = Field(default=2.5, ge=-2, le=10)
    max_depth_km: float = Field(default=800, ge=0, le=1000)
    days: Literal[1, 7, 30] = 30
    group_by: Literal["magnitude", "depth"] = "magnitude"


@app.get("/api/info")
def info():
    service = app.state.service
    return {**service.metadata, "schema": [{"name": field.name, "type": str(field.type)}
                                           for field in service.table.schema],
            "grpc_port": app.state.grpc_port, "maplibre_version": MAPLIBRE_VERSION}


@app.post("/api/query")
def query(body: Query):
    start = perf_counter()
    response = app.state.stub.Query(pb.QueryRequest(**body.model_dump()), timeout=15)
    grpc_roundtrip_ms = (perf_counter() - start) * 1000
    events = [{"id": e.id, "place": e.place, "longitude": e.longitude, "latitude": e.latitude,
               "magnitude": e.magnitude, "depth_km": e.depth_km, "time_ms": e.time_ms,
               "group": e.group, "color": e.color} for e in response.events]
    txn = uuid4().hex
    with snapshot_lock:
        snapshots[txn] = events
        while len(snapshots) > 24:
            snapshots.popitem(last=False)
    counts = Counter(e["group"] for e in events)
    bands = DEPTH_GROUPS if body.group_by == "depth" else MAGNITUDE_GROUPS
    return {"txn_id": txn, "count": len(events), "scanned_rows": response.scanned_rows,
            "arrow_query_ms": round(response.arrow_query_ms, 2),
            "grpc_roundtrip_ms": round(grpc_roundtrip_ms, 2),
            "protobuf_bytes": response.ByteSize(), "filters": body.model_dump(),
            "legend": [{"label": name, "color": color, "count": counts[name]} for name, color in bands],
            "strongest": sorted(events, key=lambda e: (-e["magnitude"], -e["time_ms"]))[:8],
            "tiles": f"/tiles/{txn}/{{z}}/{{x}}/{{y}}.pbf"}


@lru_cache(maxsize=256)
def encode_tile(txn, z, x, y):
    with snapshot_lock:
        events = snapshots.get(txn)
    if events is None:
        raise HTTPException(404, "Query expired. Apply the filters again.")
    tile = mercantile.Tile(x, y, z)
    bounds = mercantile.bounds(tile)
    meters = mercantile.xy_bounds(tile)
    features = []
    for event in events:
        lon, lat = event["longitude"], event["latitude"]
        if not bounds.west <= lon <= bounds.east or not bounds.south <= lat <= bounds.north:
            continue
        mx, my = mercantile.xy(lon, lat)
        features.append({"geometry": {"type": "Point", "coordinates": [mx, my]},
                         "properties": event})
    return mapbox_vector_tile.encode({"name": "earthquakes", "features": features},
                                     default_options={"quantize_bounds": tuple(meters), "extents": 4096})


@app.get("/tiles/{txn}/{z}/{x}/{y}.pbf")
def tile(txn: str, z: int, x: int, y: int):
    if not 0 <= z <= 14 or not 0 <= x < 2**z or not 0 <= y < 2**z:
        raise HTTPException(400, "Invalid tile coordinates")
    with snapshot_lock:
        if txn not in snapshots:
            raise HTTPException(404, "Query expired. Apply the filters again.")
    return Response(encode_tile(txn, z, x, y), media_type="application/vnd.mapbox-vector-tile",
                    headers={"Cache-Control": "private, max-age=3600"})


@app.get("/")
def index():
    return FileResponse(ROOT / "static/index.html")


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8765"))
    print(f"Open http://127.0.0.1:{port}")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
