"use strict";

const $ = (id) => document.getElementById(id);
const formatNumber = new Intl.NumberFormat();
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
let map, latestQuery, metadata, pending, debounce, selectedId;
let requestVersion = 0;

function showError(message) {
  $("status").textContent = message;
  $("status").classList.add("error");
}

function selectEvent(event, fly = true) {
  selectedId = event.id;
  $("detail").hidden = false;
  $("detail-magnitude").textContent = `M ${Number(event.magnitude).toFixed(1)}`;
  $("detail-place").textContent = event.place;
  $("detail-depth").textContent = `${Number(event.depth_km).toFixed(1)} km`;
  $("detail-time").textContent = new Date(Number(event.time_ms)).toLocaleString();
  $("detail-location").textContent = `${Number(event.latitude).toFixed(3)}°, ${Number(event.longitude).toFixed(3)}°`;
  if (map.getLayer("selected")) map.setFilter("selected", ["==", ["get", "id"], selectedId]);
  if (fly) map.flyTo({center:[event.longitude, event.latitude], zoom:Math.max(map.getZoom(), 5), duration:reduceMotion ? 0 : 700});
}

function closeDetail() {
  selectedId = "";
  $("detail").hidden = true;
  if (map?.getLayer("selected")) map.setFilter("selected", ["==", ["get", "id"], ""]);
}

function worldView() {
  closeDetail();
  map.fitBounds([[-180, -60], [180, 80]], {padding:35, duration:reduceMotion ? 0 : 700});
}

function renderResults(result) {
  latestQuery = result;
  $("event-count").textContent = formatNumber.format(result.count);
  $("status").textContent = result.count ? `Snapshot queried in ${result.grpc_roundtrip_ms} ms` : "No events match. Try a lower magnitude.";
  $("status").classList.remove("error");
  $("map-window").textContent = `/ ${result.filters.days === 1 ? "24 HOURS" : `${result.filters.days} DAYS`}`;
  $("legend-title").textContent = result.filters.group_by.toUpperCase();
  const legends = document.createElement("div");
  legends.className = "legend-items-row";
  for (const group of result.legend) {
    const item = document.createElement("div");
    item.className = "legend-item";
    const dot = document.createElement("span");
    dot.className = "legend-dot";
    dot.style.backgroundColor = group.color;
    const label = document.createElement("span");
    label.textContent = group.label;
    const count = document.createElement("span");
    count.className = "legend-count";
    count.textContent = formatNumber.format(group.count);
    item.append(dot, label, count);
    legends.append(item);
  }
  $("legend-items").replaceChildren(legends);
  const rows = result.strongest.map((event) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "event-row";
    button.setAttribute("aria-label", `Select magnitude ${event.magnitude.toFixed(1)} earthquake: ${event.place}`);
    const mag = document.createElement("span");
    mag.className = "event-mag";
    mag.textContent = event.magnitude.toFixed(1);
    const text = document.createElement("span");
    const place = document.createElement("span");
    place.className = "event-place";
    place.textContent = event.place;
    place.title = event.place;
    const detail = document.createElement("span");
    detail.className = "event-meta";
    detail.textContent = `${event.depth_km.toFixed(0)} km deep · ${new Date(event.time_ms).toLocaleDateString(undefined,{month:"short",day:"numeric"})}`;
    text.append(place, detail);
    button.append(mag, text);
    button.addEventListener("click", () => selectEvent(event));
    return button;
  });
  $("event-list").replaceChildren(...rows);
  $("arrow-rows").textContent = formatNumber.format(result.scanned_rows);
  $("arrow-time").textContent = `${result.arrow_query_ms} ms`;
  $("grpc-time").textContent = `${result.grpc_roundtrip_ms} ms`;
  $("protobuf-size").textContent = `${(result.protobuf_bytes / 1024).toFixed(1)} KB`;
  $("query-state").textContent = JSON.stringify({filters:result.filters, transaction:result.txn_id, tiles:result.tiles}, null, 2);
}

async function applyFilters() {
  const version = ++requestVersion;
  pending?.abort();
  pending = new AbortController();
  $("status").textContent = "Querying Arrow through gRPC…";
  $("status").classList.remove("error");
  try {
    const response = await fetch("/api/query", {method:"POST", signal:pending.signal,
      headers:{"Content-Type":"application/json"}, body:JSON.stringify({
        min_magnitude:Number($("magnitude").value), max_depth_km:Number($("depth").value),
        days:Number($("days").value), group_by:$("group").value})});
    if (!response.ok) throw new Error(`Query failed (${response.status}). Refresh the page to retry.`);
    const result = await response.json();
    if (version !== requestVersion) return;
    closeDetail();
    if (map.getSource("earthquakes")) {
      map.getSource("earthquakes").setTiles([window.location.origin + result.tiles]);
    } else {
      map.addSource("earthquakes", {type:"vector", tiles:[window.location.origin + result.tiles], minzoom:0, maxzoom:14});
      map.addLayer({id:"earthquakes", type:"circle", source:"earthquakes", "source-layer":"earthquakes",
        paint:{"circle-color":["get","color"], "circle-opacity":0.83,
          "circle-radius":["interpolate",["linear"],["get","magnitude"],-2,2,2,3,4,5,6,8,8,13],
          "circle-stroke-width":0.8,"circle-stroke-color":"#142e37"}});
      map.addLayer({id:"selected",type:"circle",source:"earthquakes","source-layer":"earthquakes",
        filter:["==",["get","id"],""],paint:{"circle-color":"transparent","circle-radius":15,
          "circle-stroke-color":"#f5f3ec","circle-stroke-width":2}});
      map.on("click","earthquakes",(e) => selectEvent(e.features[0].properties, false));
      map.on("mouseenter","earthquakes",() => {map.getCanvas().style.cursor="pointer";});
      map.on("mouseleave","earthquakes",() => {map.getCanvas().style.cursor="";});
    }
    renderResults(result);
  } catch (error) {
    if (error.name !== "AbortError") showError(error.message);
  }
}

async function initialize() {
  try {
    const response = await fetch("/api/info");
    if (!response.ok) throw new Error("Could not load snapshot metadata.");
    metadata = await response.json();
    $("snapshot-note").textContent = `USGS snapshot: ${new Date(metadata.generated_ms).toLocaleString()}. ${formatNumber.format(metadata.row_count)} valid earthquakes. Cached locally; time windows end at the snapshot timestamp.`;
    $("arrow-size").textContent = `${(metadata.arrow_bytes / 1024).toFixed(1)} KB`;
    map = new maplibregl.Map({container:"map",center:[-10,20],zoom:1.45,minZoom:0.4,maxZoom:14,
      attributionControl:false,style:{version:8,sources:{world:{type:"geojson",data:"/static/world.geojson"}},
        layers:[{id:"ocean",type:"background",paint:{"background-color":"#152c36"}},
          {id:"land",type:"fill",source:"world",paint:{"fill-color":"#2c4851"}},
          {id:"borders",type:"line",source:"world",paint:{"line-color":"#58727a","line-width":0.55}}]}});
    map.addControl(new maplibregl.NavigationControl({showCompass:false}),"top-right");
    map.addControl(new maplibregl.AttributionControl({compact:true,customAttribution:[
      '<a href="https://www.usgs.gov/" target="_blank" rel="noopener">USGS</a>',
      '<a href="https://www.naturalearthdata.com/" target="_blank" rel="noopener">Natural Earth</a>']}));
    map.on("error",(event) => {
      $("map-error").hidden = false;
      $("map-error").textContent = `Map error: ${event.error?.message || "Unable to load map tiles."}`;
    });
    map.on("load",() => {worldView();applyFilters();});
    $("filters").addEventListener("submit",(e) => {e.preventDefault();applyFilters();});
    $("filters").addEventListener("change",() => {clearTimeout(debounce);debounce=setTimeout(applyFilters,150);});
    $("magnitude").addEventListener("input",() => {
      $("magnitude-value").textContent=`M ${Number($("magnitude").value).toFixed(1)}`;
      clearTimeout(debounce);
      debounce=setTimeout(applyFilters,200);
    });
    $("strong-only").addEventListener("click",() => {$("magnitude").value="4";$("magnitude-value").textContent="M 4.0";applyFilters();});
    $("reset-filters").addEventListener("click",() => {
      clearTimeout(debounce);
      $("filters").reset();
      $("magnitude-value").textContent="M 2.5";
      applyFilters();
    });
    $("world-view").addEventListener("click",worldView);
    $("close-detail").addEventListener("click",closeDetail);
  } catch (error) {
    showError(error.message);
    $("map-error").hidden = false;
    $("map-error").textContent = "The map could not start. Check that the local server is running and your browser supports WebGL.";
  }
}

initialize();
