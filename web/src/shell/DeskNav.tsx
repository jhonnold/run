import type { ReactElement } from "react";
import { NavLink } from "react-router";

import { NAV_ENTRIES } from "../nav";
import { Icon } from "./Icon";

export function DeskNav(): ReactElement {
  return (
    <nav className="desk-nav" aria-label="Main">
      <span className="wordmark desk-nav__wordmark">RUN</span>
      {NAV_ENTRIES.map((entry) => (
        <NavLink
          key={entry.path}
          to={entry.path}
          end={entry.path === "/"}
          className="desk-nav__link"
        >
          <Icon path={entry.icon} />
          {entry.label}
        </NavLink>
      ))}
    </nav>
  );
}
