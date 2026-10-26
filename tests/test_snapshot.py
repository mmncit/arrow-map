import json

import pyarrow as pa
from conftest import FEATURES, GENERATED_MS, KEPT


def test_keeps_only_earthquakes_that_can_be_mapped(snapshot_dir):
    metadata = json.loads((snapshot_dir / "metadata.json").read_text())
    table = pa.ipc.open_file(pa.memory_map(str(snapshot_dir / "earthquakes.arrow"))).read_all()

    assert set(table["id"].to_pylist()) == KEPT
    assert metadata["row_count"] == len(KEPT)
    assert metadata["skipped_rows"] == len(FEATURES) - len(KEPT)
    assert metadata["generated_ms"] == GENERATED_MS


def test_writes_typed_columns(snapshot_dir):
    schema = pa.ipc.open_file(pa.memory_map(str(snapshot_dir / "earthquakes.arrow"))).schema
    assert {field.name: str(field.type) for field in schema} == {
        "id": "string", "place": "string", "longitude": "double", "latitude": "double",
        "magnitude": "double", "depth_km": "double", "time_ms": "int64",
    }
