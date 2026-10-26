import mapbox_vector_tile
import mercantile
import pyarrow as pa
import pyarrow.compute as pc
import pytest
from conftest import DAY, GENERATED_MS, KEPT


def query(client, **filters):
    body = {"min_magnitude": -2, "max_depth_km": 1000, "days": 30, "group_by": "magnitude", **filters}
    response = client.post("/api/query", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def tile_ids(client, result, z, x, y):
    url = result["tiles"].format(z=z, x=x, y=y)
    response = client.get(url)
    assert response.status_code == 200, response.text
    layer = mapbox_vector_tile.decode(response.content).get("earthquakes", {"features": []})
    return {feature["properties"]["id"] for feature in layer["features"]}


@pytest.mark.parametrize("filters, expected", [
    ({}, KEPT),
    ({"min_magnitude": 2.5}, {"strong", "deep", "intermediate", "dateline"}),
    ({"min_magnitude": 2.5, "days": 7}, {"strong", "deep", "dateline"}),
    ({"min_magnitude": 2.5, "days": 1}, {"strong"}),
    ({"min_magnitude": 2.5, "max_depth_km": 300}, {"strong", "intermediate"}),
])
def test_filters_by_magnitude_depth_and_window(client, filters, expected):
    result = query(client, **filters)
    assert result["count"] == len(expected)
    assert {event["id"] for event in result["strongest"]} == expected
    assert tile_ids(client, result, 0, 0, 0) == expected


def test_time_windows_end_at_the_snapshot_not_the_clock(client):
    # Every fixture event is older than "now", so a wall-clock window would return nothing.
    assert query(client, days=1)["count"] == 1


@pytest.mark.parametrize("group_by, expected", [
    ("magnitude", {"strong": "5 and above", "dateline": "4 to 5", "deep": "3 to 4",
                   "intermediate": "2 to 3", "small": "Below 2", "negative": "Below 2"}),
    ("depth", {"strong": "Shallow: below 70 km", "intermediate": "Intermediate: 70 to 300 km",
               "deep": "Deep: 300 km or more", "dateline": "Deep: 300 km or more"}),
])
def test_groups_events_and_counts_the_legend(client, group_by, expected):
    result = query(client, group_by=group_by)
    groups = {event["id"]: event["group"] for event in result["strongest"]}
    assert {event_id: groups[event_id] for event_id in expected} == expected
    assert sum(item["count"] for item in result["legend"]) == result["count"]


def test_world_tile_matches_an_independent_arrow_filter(client, snapshot_dir):
    table = pa.ipc.open_file(pa.memory_map(str(snapshot_dir / "earthquakes.arrow"))).read_all()
    mask = pc.and_(pc.greater_equal(table["magnitude"], 2.5),
                   pc.greater_equal(table["time_ms"], GENERATED_MS - 7 * DAY))
    independent = set(table.filter(mask)["id"].to_pylist())

    assert tile_ids(client, query(client, min_magnitude=2.5, days=7), 0, 0, 0) == independent


def test_each_event_lands_in_the_tile_that_contains_it(client):
    result = query(client)
    events = {event["id"]: event for event in result["strongest"]}
    seen = set()
    for x in range(4):
        for y in range(4):
            ids = tile_ids(client, result, 2, x, y)
            bounds = mercantile.bounds(x, y, 2)
            for event_id in ids & events.keys():
                event = events[event_id]
                assert bounds.west <= event["longitude"] <= bounds.east
                assert bounds.south <= event["latitude"] <= bounds.north
            seen |= ids
    assert seen == KEPT


def test_rejects_tiles_outside_the_grid(client):
    tiles = query(client)["tiles"]
    for z, x, y in [(15, 0, 0), (2, 4, 0), (2, 0, -1)]:
        assert client.get(tiles.format(z=z, x=x, y=y)).status_code == 400


def test_an_unknown_transaction_asks_for_a_new_query(client):
    response = client.get("/tiles/not-a-transaction/0/0/0.pbf")
    assert response.status_code == 404
    assert "Apply the filters again" in response.json()["detail"]


def test_rejects_unsupported_filters(client):
    assert client.post("/api/query", json={"days": 3}).status_code == 422
    assert client.post("/api/query", json={"group_by": "country"}).status_code == 422


def test_info_describes_the_snapshot(client):
    info = client.get("/api/info").json()
    assert info["row_count"] == len(KEPT)
    assert info["generated_ms"] == GENERATED_MS
    assert [field["name"] for field in info["schema"]][:2] == ["id", "place"]
