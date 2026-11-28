import type { ReactElement } from "react";
import { NavLink } from "react-router";

import { NAV_ENTRIES } from "../nav";
import { Icon } from "./Icon";

export const PHONE_MENU_ID = "phone-menu";

interface PhoneHeaderProps {
  menuOpen: boolean;
  onOpenMenu: () => void;
}

export function PhoneHeader({
  menuOpen,
  onOpenMenu,
}: PhoneHeaderProps): ReactElement {
  return (
    <header className="phone-header">
      <div className="phone-bar">
        <span className="wordmark">RUN</span>
        <button
          type="button"
          className="icon-button"
          aria-label="Open menu"
          aria-expanded={menuOpen}
          aria-controls={PHONE_MENU_ID}
          onClick={onOpenMenu}
        >
          <Icon path="M4 6h16M4 12h16M4 18h16" size={22} />
        </button>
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
