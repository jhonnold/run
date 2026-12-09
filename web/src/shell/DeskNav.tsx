import type { ReactElement } from "react";
import { NavLink } from "react-router";

import { formatDate } from "../format";
import { useGarmin } from "../garmin";
import { NAV_ENTRIES } from "../nav";
import { syncSummary, useSync } from "../sync";
import { WaitingBadge } from "../waiting";
import { Icon } from "./Icon";
import { Logo } from "./Logo";

export function DeskNav(): ReactElement {
  const { state, now } = useSync();
  const garmin = useGarmin().state;
  const synced = syncSummary(state, now);
  const expiresOn =
    garmin.kind === "ready" ? garmin.connection.expiresOn : null;
  return (
    <nav className="desk-nav" aria-label="Main">
      <Logo className="logo--desk" />
      {NAV_ENTRIES.map((entry) => (
        <NavLink
          key={entry.path}
          to={entry.path}
          end={entry.path === "/"}
          className="desk-nav__link"
        >
          <Icon path={entry.icon} />
          {entry.deskLabel ?? entry.label}
          {entry.path === "/adjustments" && <WaitingBadge />}
        </NavLink>
      ))}
      {(synced !== null || expiresOn !== null) && (
        <p className="desk-nav__status">
          {synced}
          {synced !== null && expiresOn !== null && <br />}
          {expiresOn !== null && `API key valid to ${formatDate(expiresOn)}`}
        </p>
      )}
    </nav>
  );
}
