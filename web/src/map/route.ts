import type { PaceBand, Route } from "../api";

/** The line color of each pace band: slow, middle, fast. */
export const PACE_BAND_COLORS: Record<PaceBand, string> = {
  0: "#4c82ff",
  1: "#34d0e8",
  2: "#d4ff3a",
};

interface BandLine {
  type: "Feature";
  properties: { band: PaceBand };
  geometry: { type: "LineString"; coordinates: [number, number][] };
}

export interface BandLines {
  type: "FeatureCollection";
  features: BandLine[];
}

/** Split the route into one line for each run of points in the same band. */
export function bandLines(route: Route): BandLines {
  const features: BandLine[] = [];
  let previous: [number, number] | undefined;
  for (const point of route.points) {
    const coordinate: [number, number] = [point.lon, point.lat];
    const last = features.at(-1);
    if (last?.properties.band === point.band) {
      last.geometry.coordinates.push(coordinate);
    } else {
      // A new line starts at the end of the last one, so the route has no gaps.
      features.push({
        type: "Feature",
        properties: { band: point.band },
        geometry: {
          type: "LineString",
          coordinates: previous ? [previous, coordinate] : [coordinate],
        },
      });
    }
    previous = coordinate;
  }
  return { type: "FeatureCollection", features };
}

/** The south-west and north-east corners around the route, as [lon, lat]. */
export function routeBounds(
  route: Route,
): [[number, number], [number, number]] {
  const lons = route.points.map((point) => point.lon);
  const lats = route.points.map((point) => point.lat);
  return [
    [Math.min(...lons), Math.min(...lats)],
    [Math.max(...lons), Math.max(...lats)],
  ];
}
