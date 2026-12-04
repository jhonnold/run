import { useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent, PointerEvent, ReactElement } from "react";

import type { ChartPoint, DistanceUnit } from "../api";
import {
  elevationUnit,
  formatDistance,
  formatDuration,
  metersPer,
} from "../format";
import {
  areaPath,
  chartLayout,
  distanceAt,
  distanceTicks,
  linePath,
  nearestIndex,
  valueOf,
  xOf,
  yOf,
} from "./series";
import type { ChartLayout, Panel, PanelKey } from "./series";

const DEFAULT_WIDTH = 1000;
const MIN_WIDTH = 300;
const COLORS: Record<PanelKey, string> = {
  pace: "#d4ff3a",
  hr: "#ff7a93",
  elevation: "#8fb4ff",
};

function tickLabel(key: PanelKey, value: number): string {
  return key === "pace" ? formatDuration(value) : String(Math.round(value));
}

function readout(
  point: ChartPoint,
  keys: PanelKey[],
  unit: DistanceUnit,
): string[] {
  const name = unit === "mi" ? "mile" : "km";
  const parts = [`${name} ${formatDistance(point.distanceM, unit)}`];
  const height = elevationUnit(unit);
  for (const key of keys) {
    const value = valueOf(point, key, unit);
    if (key === "pace") {
      parts.push(
        value === null ? `— /${unit}` : `${formatDuration(value)} /${unit}`,
      );
    } else if (key === "hr") {
      parts.push(value === null ? "— bpm" : `${String(value)} bpm`);
    } else {
      parts.push(
        value === null
          ? `— ${height}`
          : `${String(Math.round(value))} ${height}`,
      );
    }
  }
  return parts;
}

/** Pace, heart rate and elevation stacked on one distance axis, with one cursor. */
export function RunCharts({
  points,
  unit,
}: {
  points: ChartPoint[];
  unit: DistanceUnit;
}): ReactElement {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(DEFAULT_WIDTH);
  const [cursor, setCursor] = useState<number | null>(null);
  const layout = useMemo(
    () => chartLayout(points, width, unit),
    [points, width, unit],
  );

  useEffect(() => {
    const element = box.current;
    if (element === null || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry !== undefined && entry.contentRect.width > 0) {
        setWidth(Math.max(MIN_WIDTH, Math.round(entry.contentRect.width)));
      }
    });
    observer.observe(element);
    return () => {
      observer.disconnect();
    };
  }, []);

  function onPointerMove(event: PointerEvent<SVGSVGElement>): void {
    const rect = event.currentTarget.getBoundingClientRect();
    const scale = rect.width > 0 ? width / rect.width : 1;
    const x = (event.clientX - rect.left) * scale;
    setCursor(nearestIndex(points, distanceAt(layout, x)));
  }

  function onKeyDown(event: KeyboardEvent<SVGSVGElement>): void {
    const last = points.length - 1;
    const step = Math.max(1, Math.round(points.length / 100));
    const at = cursor ?? 0;
    const moves: Record<string, number> = {
      ArrowLeft: Math.max(0, at - step),
      ArrowRight: cursor === null ? 0 : Math.min(last, at + step),
      Home: 0,
      End: last,
    };
    const next = moves[event.key];
    if (next === undefined) return;
    event.preventDefault();
    setCursor(next);
  }

  const keys = layout.panels.map((panel) => panel.key);
  const point = cursor === null ? undefined : points[cursor];
  const parts = point === undefined ? [] : readout(point, keys, unit);
  const first = layout.panels[0];
  const lastPanel = layout.panels.at(-1);
  return (
    <section
      aria-label="Pace, heart rate and elevation"
      className="card run-charts"
    >
      <div className="section-head section-head--inset">
        <h2 className="label">
          {keys
            .map((key) =>
              key === "pace"
                ? "Pace"
                : key === "hr"
                  ? "Heart rate"
                  : "Elevation",
            )
            .join(" · ")}
        </h2>
        <p className="run-charts__readout" aria-live="polite">
          {parts.length === 0
            ? "Move along the chart to read the values."
            : `Cursor · ${parts.join(" · ")}`}
        </p>
      </div>
      <div ref={box}>
        <svg
          role="slider"
          tabIndex={0}
          aria-label="Cursor along the run"
          aria-valuemin={0}
          aria-valuemax={Number(formatDistance(layout.totalM, unit))}
          aria-valuenow={
            point === undefined
              ? 0
              : Number(formatDistance(point.distanceM, unit))
          }
          aria-valuetext={parts.join(", ")}
          width={width}
          height={layout.height}
          viewBox={`0 0 ${String(width)} ${String(layout.height)}`}
          onPointerMove={onPointerMove}
          onPointerDown={onPointerMove}
          onKeyDown={onKeyDown}
        >
          {layout.panels.map((panel) => (
            <PanelLines key={panel.key} layout={layout} panel={panel} />
          ))}
          {layout.panels.map((panel) => (
            <PanelData
              key={panel.key}
              points={points}
              layout={layout}
              panel={panel}
            />
          ))}
          {distanceTicks(layout.totalM, unit).map((n) => (
            <text
              key={n}
              x={xOf(layout, n * metersPer(unit))}
              y={layout.height - 4}
              className="run-charts__tick"
            >
              {n === 0 ? `0 ${unit}` : String(n)}
            </text>
          ))}
          {point !== undefined &&
            first !== undefined &&
            lastPanel !== undefined && (
              <line
                x1={xOf(layout, point.distanceM)}
                x2={xOf(layout, point.distanceM)}
                y1={first.top}
                y2={lastPanel.top + lastPanel.height}
                className="run-charts__cursor"
              />
            )}
        </svg>
      </div>
    </section>
  );
}

function PanelLines({
  layout,
  panel,
}: {
  layout: ChartLayout;
  panel: Panel;
}): ReactElement {
  return (
    <g>
      {panel.ticks.map((tick) => (
        <g key={tick}>
          <line
            x1={layout.left}
            x2={layout.right}
            y1={yOf(panel, tick)}
            y2={yOf(panel, tick)}
            className="run-charts__grid"
          />
          <text x={0} y={yOf(panel, tick) + 4} className="run-charts__tick">
            {tickLabel(panel.key, tick)}
          </text>
        </g>
      ))}
    </g>
  );
}

function PanelData({
  points,
  layout,
  panel,
}: {
  points: ChartPoint[];
  layout: ChartLayout;
  panel: Panel;
}): ReactElement {
  const line = linePath(points, layout, panel);
  return (
    <g>
      {panel.key === "elevation" && (
        <path d={areaPath(points, layout, panel)} fill="#1f2a36" />
      )}
      <path
        d={line}
        fill="none"
        stroke={COLORS[panel.key]}
        strokeWidth={panel.key === "elevation" ? 1.5 : 2}
        strokeLinejoin="round"
      />
    </g>
  );
}
