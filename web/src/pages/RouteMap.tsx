import { useState } from "react";
import type { ReactElement } from "react";

import type { DistanceUnit, PaceBand, Route } from "../api";
import { formatPace } from "../format";
import type { MapHandle, MapViewComponent } from "../map/MapView";
import { PACE_BAND_COLORS } from "../map/route";

interface RouteMapProps {
  route: Route;
  MapView: MapViewComponent;
  unit: DistanceUnit;
}

/** The route on the map with zoom buttons, the pace legend and the map credit. */
export function RouteMap({
  route,
  MapView,
  unit,
}: RouteMapProps): ReactElement {
  const [map, setMap] = useState<MapHandle | null>(null);
  return (
    <section aria-label="Route map" className="route-map">
      <MapView route={route} onReady={setMap} />
      <div className="route-map__zoom">
        <button
          type="button"
          aria-label="Zoom in"
          disabled={map === null}
          onClick={() => map?.zoomIn()}
        >
          +
        </button>
        <button
          type="button"
          aria-label="Zoom out"
          disabled={map === null}
          onClick={() => map?.zoomOut()}
        >
          −
        </button>
      </div>
      <ul aria-label="Pace" className="route-map__legend">
        {legend(route.paceBounds, unit).map(({ band, label }) => (
          <li key={band}>
            <span
              aria-hidden="true"
              className="route-map__swatch"
              style={{ background: PACE_BAND_COLORS[band] }}
            />
            {label}
          </li>
        ))}
      </ul>
      <p className="route-map__credit">
        <a href="https://openfreemap.org">© OpenFreeMap</a>{" "}
        <a href="https://www.openmaptiles.org">© OpenMapTiles</a>{" "}
        <a href="https://www.openstreetmap.org/copyright">© OpenStreetMap</a>
      </p>
    </section>
  );
}

/** The pace range of each band, slow to fast. */
function legend(
  bounds: [number, number] | null,
  unit: DistanceUnit,
): { band: PaceBand; label: string }[] {
  if (bounds === null) return [{ band: 1, label: "Even pace" }];
  const faster = formatPace(bounds[0], 1, unit);
  const slower = formatPace(bounds[1], 1, unit);
  return [
    { band: 0, label: `> ${slower}` },
    { band: 1, label: `${faster}–${slower}` },
    { band: 2, label: `< ${faster} /${unit}` },
  ];
}
