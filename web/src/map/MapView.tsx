import { useEffect, useRef } from "react";
import type { ReactElement } from "react";
import type { Map as MapLibreMap } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
// maplibre finds its worker next to its own module, which Vite moves when it bundles it.
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";

import type { Route } from "../api";
import { PACE_BAND_COLORS, bandLines, routeBounds } from "./route";

const STYLE_URL = "https://tiles.openfreemap.org/styles/dark";

/** What the page around the map can do to it. */
export interface MapHandle {
  zoomIn: () => void;
  zoomOut: () => void;
}

export interface MapViewProps {
  route: Route;
  /** Called once the map exists, with the handle to zoom it. */
  onReady?: (handle: MapHandle) => void;
}

export type MapViewComponent = (props: MapViewProps) => ReactElement;

/**
 * The route on OpenFreeMap tiles, colored by pace band. Drag to pan, scroll or pinch to zoom.
 *
 * The page shows the credit, so the map has no attribution control of its own.
 * maplibre loads only when a map is shown.
 */
export function MapView({ route, onReady }: MapViewProps): ReactElement {
  const container = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let map: MapLibreMap | undefined;
    let removed = false;
    void import("maplibre-gl").then(({ Map, setWorkerUrl }) => {
      if (removed || container.current === null) return;
      setWorkerUrl(workerUrl);
      const created = new Map({
        container: container.current,
        style: STYLE_URL,
        bounds: routeBounds(route),
        fitBoundsOptions: { padding: 40 },
        attributionControl: false,
      });
      created.on("load", () => {
        created.addSource("route", { type: "geojson", data: bandLines(route) });
        created.addLayer({
          id: "route",
          type: "line",
          source: "route",
          layout: { "line-join": "round", "line-cap": "round" },
          paint: {
            "line-width": 4,
            "line-color": [
              "match",
              ["get", "band"],
              0,
              PACE_BAND_COLORS[0],
              1,
              PACE_BAND_COLORS[1],
              PACE_BAND_COLORS[2],
            ],
          },
        });
      });
      map = created;
      onReady?.({
        zoomIn: () => created.zoomIn(),
        zoomOut: () => created.zoomOut(),
      });
    });
    return () => {
      removed = true;
      map?.remove();
    };
  }, [route, onReady]);

  return <div ref={container} className="map-view" />;
}
