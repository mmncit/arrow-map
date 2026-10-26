import json

import pytest

from prepare import build_snapshot, generate_protos

# server.py imports the generated gRPC modules, so they must exist before any test imports it.
generate_protos()

GENERATED_MS = 1_700_000_000_000
HOUR = 3_600_000
DAY = 24 * HOUR


def feature(event_id, mag, lon, lat, depth, age_ms, kind="earthquake"):
    return {"type": "Feature", "id": event_id,
            "properties": {"mag": mag, "place": f"Place {event_id}", "time": GENERATED_MS - age_ms,
                           "type": kind},
            "geometry": {"type": "Point", "coordinates": [lon, lat, depth]}}


# Six rows survive cleaning. The last five each break one rule prepare.py enforces.
FEATURES = [
    feature("strong", 5.2, 142.0, 38.0, 10, HOUR),
    feature("deep", 3.1, -70.0, -20.0, 350, 3 * DAY),
    feature("small", 1.5, -118.0, 34.0, 5, 10 * DAY),
    feature("intermediate", 2.6, 20.0, -10.0, 80, 20 * DAY),
    feature("dateline", 4.4, 179.9, -15.0, 600, 2 * DAY),
    feature("negative", -0.5, 10.0, 45.0, 2, 5 * DAY),
    feature("blast", 2.0, 0.0, 0.0, 0, HOUR, kind="quarry blast"),
    feature("no-magnitude", None, 1.0, 1.0, 1, HOUR),
    {**feature("no-geometry", 3.0, 0.0, 0.0, 0, HOUR), "geometry": None},
    {**feature("flat", 3.0, 0.0, 0.0, 0, HOUR), "geometry": {"type": "Point", "coordinates": [5.0, 5.0]}},
    feature("polar", 3.0, 0.0, 89.0, 10, HOUR),
]
KEPT = {"strong", "deep", "small", "intermediate", "dateline", "negative"}


@pytest.fixture(scope="session")
def snapshot_dir(tmp_path_factory):
    data_dir = tmp_path_factory.mktemp("data")
    feed = data_dir / "usgs.geojson"
    feed.write_text(json.dumps({"metadata": {"generated": GENERATED_MS}, "features": FEATURES}))
    build_snapshot(feed, data_dir)
    return data_dir


@pytest.fixture(scope="session")
def client(snapshot_dir):
    from fastapi.testclient import TestClient

    mp = pytest.MonkeyPatch()
    mp.setenv("ARROW_MAP_DATA", str(snapshot_dir))
    from server import app

    with TestClient(app) as test_client:
        yield test_client
    mp.undo()
