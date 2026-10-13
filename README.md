# Earthquake map prototype

A standalone local experiment using public USGS earthquakes. Arrow supplies
queryable data, gRPC carries backend requests, and a map service encodes protobuf
vector tiles for the browser.

## Run

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) if needed,
then run this from the prototype directory:

```sh
./run.sh
```

Open <http://127.0.0.1:8765>. The first run installs the Python dependencies,
downloads the USGS feed and map assets, writes the Arrow file, and generates
Python clients from the `.proto`. Later runs reuse the downloaded assets.
Everything binds to localhost. No API key, database or credentials are needed.

Change the magnitude, depth, time window or colour grouping. Click a map point or
an event in the list for its details. Expand the data-path inspector to see the
actual request, transaction ID and timings.

The data is a snapshot of the past 30 days. Time windows end at the USGS snapshot
timestamp, shown below the event list. To download a new snapshot, stop the server
with Ctrl+C and run:

```sh
./run.sh --refresh
```

## Mesh Jungle story

The same snapshot is shown on [Mesh Jungle](https://meshjungle.mmncit.com/story/earthquakes),
which is a static site with no Python server. There the browser reads the Arrow file itself
and filters on the GPU, so the gRPC and vector-tile steps below do not happen.

```sh
make minimals                        # copies into ../3d-minimals/public/data/earthquakes
make minimals MINIMALS=/path/to/3d-minimals
make refresh minimals                # takes a new USGS snapshot first
```

`make help` lists the other targets.

## Data path

```mermaid
flowchart TB
    subgraph setup["Setup, run once"]
        direction LR
        feed["USGS GeoJSON feed<br/>past 30 days"] --> prepare["prepare.py<br/>clean and type rows"] --> arrow[("data/earthquakes.arrow<br/>Arrow IPC file")]
    end
    subgraph query["Each filter change"]
        direction LR
        filters["Browser filters<br/>magnitude, depth, days"] --> api["POST /api/query"] --> grpc["ArrowDataService.Query<br/>over local gRPC"] --> cache[("Transaction cache<br/>keyed by txn id")]
    end
    subgraph tiles["Each map tile"]
        direction LR
        tile["GET /tiles/{txn}/{z}/{x}/{y}.pbf"] --> mvt["MVT encoder<br/>events in tile bounds"] --> maplibre["MapLibre vector source"] --> circles["WebGL circles"]
    end
    setup -- "Arrow file, memory mapped" --> query
    query -- "tile URL with txn id" --> tiles
```

The Arrow service memory maps one typed IPC file. The HTTP service calls it
through a generated gRPC client, assigns a transaction ID, and keeps the result
in memory. Tile requests select points within the tile bounds and encode them in
Web Mercator coordinates. MapLibre decodes the MVT and paints each event using
its group colour and magnitude.

| File | Purpose |
| --- | --- |
| `proto/earthquakes.proto` | Query RPC and earthquake message contract |
| `prepare.py` | Public downloads, Arrow conversion and protobuf generation |
| `server.py` | Arrow gRPC service, HTTP API and MVT encoder |
| `static/app.js` | MapLibre layers, filters and event selection |
| `data/earthquakes.arrow` | Generated scratch data, safe to regenerate |
| `uv.lock` | Resolved Python dependency versions |

This is a small prototype. Both services run in one Python process but
communicate over a real local gRPC socket. Coordinates and attributes share one
Arrow table. It draws vector points at every zoom, has no spatial index, and
scans the filtered event list per tile, which is sufficient for this dataset.

USGS locations and text render as text, and the browser uses locally downloaded
assets. After setup, the map requires only the local server. Query snapshots are
capped at 24 and the tile cache at 256 entries. Refresh the filters if an older
transaction has expired.

## Evidence and sources

The first verified snapshot contained 9,911 valid earthquakes. The default
M 2.5+ filter matched 1,831, and M 4+ matched 985. HTTP checks compared all decoded
world-tile event IDs with an independent Arrow filter and covered empty results,
depth grouping and invalid tile requests. Browser checks covered rendering,
filtering, event selection and the inspector. These counts change on refresh.

The question this prototype answers is whether an Arrow-backed query can feed
an interactive map through protobuf and vector tiles. That path works with this
public dataset. It does not establish performance at a larger scale.

Sources: [USGS GeoJSON feed documentation](https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php),
[Arrow IPC](https://arrow.apache.org/docs/python/ipc.html),
[gRPC Python](https://grpc.io/docs/languages/python/basics/),
[MapLibre vector sources](https://maplibre.org/maplibre-gl-js/docs/examples/add-a-vector-tile-source/),
[MVT encoder](https://github.com/tilezen/mapbox-vector-tile),
and [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/).
