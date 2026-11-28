import type { ReactElement } from "react";
import { Link } from "react-router";

import type { GarminState } from "../garmin";
import { expiryWarning } from "../garmin";

export function ExpiryBanner({
  state,
}: {
  state: GarminState;
}): ReactElement | null {
  if (state.kind !== "ready") return null;
  const { expiresSoon, daysLeft } = state.connection;
  if (!expiresSoon || daysLeft === null) return null;
  return (
    <p role="alert" className="banner banner--warn">
      {expiryWarning(daysLeft)} · <Link to="/settings">Replace key</Link>
    </p>
  );
}
