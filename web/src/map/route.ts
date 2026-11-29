import type { PaceBand, Route, Thumbnail } from "../api";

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

/**
 * Fit a thumbnail into a square of `size` pixels with `padding` on each side, north up.
 *
 * Longitudes shrink by the cosine of the latitude, so the shape is not stretched.
 */
export function thumbnailPoints(
  thumbnail: Thumbnail,
  size: number,
  padding: number,
): [number, number][] {
  const meanLat =
    thumbnail.reduce((sum, [lat]) => sum + lat, 0) / thumbnail.length;
  const cos = Math.cos((meanLat * Math.PI) / 180);
  const xs = thumbnail.map(([, lon]) => lon * cos);
  const ys = thumbnail.map(([lat]) => -lat);
  const minX = Math.min(...xs);
  const minY = Math.min(...ys);
  const spanX = Math.max(...xs) - minX;
  const spanY = Math.max(...ys) - minY;
  const scale = (size - 2 * padding) / Math.max(spanX, spanY, Number.EPSILON);
  const offsetX = (size - spanX * scale) / 2;
  const offsetY = (size - spanY * scale) / 2;
  return xs.map((x, i) => [
    offsetX + (x - minX) * scale,
    offsetY + ((ys[i] ?? minY) - minY) * scale,
  ]);
}
