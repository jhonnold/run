import type { ReactElement } from "react";

import type { Thumbnail } from "../api";
import { thumbnailPoints } from "./route";

const SIZE = 48;
const PADDING = 6;

/** A small drawing of a route with no map under it. */
export function RouteThumbnail({
  thumbnail,
}: {
  thumbnail: Thumbnail;
}): ReactElement {
  const points = thumbnailPoints(thumbnail, SIZE, PADDING)
    .map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`)
    .join(" ");
  return (
    <svg
      className="route-thumbnail"
      width={SIZE}
      height={SIZE}
      viewBox={`0 0 ${String(SIZE)} ${String(SIZE)}`}
      aria-hidden="true"
    >
      <polyline points={points} />
    </svg>
  );
}
