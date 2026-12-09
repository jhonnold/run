import { useEffect, useId, useRef, useState } from "react";
import type { ReactElement } from "react";

import type { HeartRateTarget } from "../api";

/** "Z4", or "Z1–3" for a target of several zones. */
export function heartRateLabel(target: HeartRateTarget): string {
  const { lowZone, highZone } = target;
  return lowZone === highZone
    ? `Z${String(lowZone)}`
    : `Z${String(lowZone)}–${String(highZone)}`;
}

/** "Heart rate zone 4", or "Heart rate zones 1–3". */
export function heartRateName(target: HeartRateTarget): string {
  const { lowZone, highZone } = target;
  return lowZone === highZone
    ? `Heart rate zone ${String(lowZone)}`
    : `Heart rate zones ${String(lowZone)}–${String(highZone)}`;
}

/** "156–169 bpm", "under 156 bpm" from zone 1, or "170 bpm and up" to zone 5. */
export function heartRateRange(target: HeartRateTarget): string {
  const { lowBpm, highBpm } = target;
  if (lowBpm === null && highBpm === null) return "any heart rate";
  if (lowBpm === null) return `under ${String((highBpm ?? 0) + 1)} bpm`;
  if (highBpm === null) return `${String(lowBpm)} bpm and up`;
  return `${String(lowBpm)}–${String(highBpm)} bpm`;
}

/**
 * The heart rate zone label of a target, such as "Z4". A hover, a focus or a tap shows its range
 * in bpm.
 */
export function HeartRateChip({
  target,
  heart = false,
}: {
  target: HeartRateTarget;
  /** Draw a heart before the label, where nothing else says that it is a heart rate. */
  heart?: boolean;
}): ReactElement {
  const [open, setOpen] = useState(false);
  // Escape hides a tooltip that a hover or a focus shows, until the next tap or focus.
  const [hidden, setHidden] = useState(false);
  const tipId = useId();
  const chip = useRef<HTMLSpanElement>(null);
  // Safari does not focus a tapped button, so no blur closes a tapped tooltip: a tap anywhere
  // else does.
  useEffect(() => {
    if (!open) return undefined;
    const outside = (event: PointerEvent) => {
      if (!(
        event.target instanceof Node && chip.current?.contains(event.target)
      )) {
        setOpen(false);
      }
    };
    document.addEventListener("pointerdown", outside);
    return () => {
      document.removeEventListener("pointerdown", outside);
    };
  }, [open]);
  const name = heartRateName(target);
  const range = heartRateRange(target);
  return (
    <span
      ref={chip}
      className="hr-chip"
      data-open={open ? "" : undefined}
      data-hidden={hidden ? "" : undefined}
    >
      <button
        type="button"
        className="hr-chip__button"
        aria-label={`${name}, ${range}`}
        aria-describedby={tipId}
        aria-expanded={open}
        onClick={() => {
          setOpen(!open);
          setHidden(false);
        }}
        onFocus={() => {
          setHidden(false);
        }}
        onBlur={() => {
          setOpen(false);
        }}
        onKeyDown={(event) => {
          // Escape hides a shown tooltip before it closes the dialog.
          if (event.key !== "Escape" || hidden) return;
          event.stopPropagation();
          setOpen(false);
          setHidden(true);
        }}
      >
        {heart && (
          <svg
            width="12"
            height="12"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.2"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z" />
          </svg>
        )}
        {heartRateLabel(target)}
      </button>
      <span role="tooltip" id={tipId} className="hr-chip__tip">
        <strong>{name}</strong> · {range}
      </span>
    </span>
  );
}
