import type { ReactElement } from "react";
import { NavLink } from "react-router";

import { formatAge } from "../format";
import { NAV_ENTRIES } from "../nav";
import { syncSummary, useSync } from "../sync";
import { useWaiting } from "../waiting";
import { Icon } from "./Icon";
import { Logo } from "./Logo";

export const PHONE_MENU_ID = "phone-menu";

interface PhoneHeaderProps {
  menuOpen: boolean;
  onOpenMenu: () => void;
}

export function PhoneHeader({
  menuOpen,
  onOpenMenu,
}: PhoneHeaderProps): ReactElement {
  const count = useWaiting().waiting.length;
  return (
    <header className="phone-header">
      <div className="phone-bar">
        <Logo />
        <div className="phone-bar__end">
          <SyncStamp />
          <button
            type="button"
            className="icon-button"
            aria-label={
              count > 0
                ? `Open menu, ${String(count)} waiting for approval`
                : "Open menu"
            }
            aria-expanded={menuOpen}
            aria-controls={PHONE_MENU_ID}
            onClick={onOpenMenu}
          >
            <Icon path="M4 6h16M4 12h16M4 18h16" size={22} />
            {count > 0 && <span className="menu-dot" aria-hidden="true" />}
          </button>
        </div>
      </div>
      <nav className="phone-tabs" aria-label="Tabs">
        {NAV_ENTRIES.filter((entry) => entry.tab).map((entry) => (
          <NavLink
            key={entry.path}
            to={entry.path}
            end={entry.path === "/"}
            className="phone-tabs__link"
          >
            {entry.label}
          </NavLink>
        ))}
      </nav>
    </header>
  );
}

/** The short sync time next to the menu button, for example "12 min". */
function SyncStamp(): ReactElement | null {
  const { state, now } = useSync();
  const summary = syncSummary(state, now);
  if (summary === null || state.kind !== "ready") return null;
  const { failed, lastSyncedAt } = state.status;
  let short = "–";
  if (failed) short = "failed";
  else if (lastSyncedAt !== null) short = formatAge(lastSyncedAt, now);
  return (
    <span
      className={failed ? "sync-stamp sync-stamp--failed" : "sync-stamp"}
      aria-label={summary}
    >
      <Icon path="M21 12a9 9 0 1 1-3-6.7L21 8M21 3v5h-5" size={13} />
      {short}
    </span>
  );
}
