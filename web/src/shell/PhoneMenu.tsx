import type { ReactElement } from "react";
import { NavLink, useNavigate } from "react-router";

import { NAV_ENTRIES } from "../nav";
import { useEscape } from "../pages/DecisionDialogs";
import { useSick } from "../sick";
import { WaitingBadge } from "../waiting";
import { Icon } from "./Icon";
import { Logo } from "./Logo";
import { PHONE_MENU_ID } from "./PhoneHeader";

interface PhoneMenuProps {
  onClose: () => void;
}

export function PhoneMenu({ onClose }: PhoneMenuProps): ReactElement {
  const navigate = useNavigate();
  const { sick, open } = useSick();
  useEscape(onClose);

  return (
    <div id={PHONE_MENU_ID} className="phone-menu">
      <div className="phone-bar">
        <Logo />
        <button
          type="button"
          className="icon-button"
          aria-label="Close menu"
          onClick={onClose}
          autoFocus
        >
          <Icon path="M6 6l12 12M18 6L6 18" size={22} />
        </button>
      </div>
      <nav className="phone-menu__nav" aria-label="Menu">
        {NAV_ENTRIES.map((entry) => (
          <NavLink
            key={entry.path}
            to={entry.path}
            end={entry.path === "/"}
            className="phone-menu__link"
            onClick={onClose}
          >
            {entry.label}
            {entry.path === "/adjustments" && <WaitingBadge />}
          </NavLink>
        ))}
      </nav>
      <div className="phone-menu__actions">
        <button
          type="button"
          className="button button--primary"
          onClick={() => {
            onClose();
            void navigate("/adjustments?ask=1");
          }}
        >
          Ask for an adjustment
        </button>
        <button
          type="button"
          className="button"
          onClick={() => {
            onClose();
            void navigate("/disruptions?add=1");
          }}
        >
          Add a disruption
        </button>
        <button
          type="button"
          className="button"
          onClick={() => {
            onClose();
            open({ niggle: null });
          }}
        >
          Log a niggle
        </button>
        {sick !== null && (
          <button
            type="button"
            className="button"
            onClick={() => {
              onClose();
              open(sick.open === null ? "sick" : "well");
            }}
          >
            {sick.open === null ? "Log sick" : "I'm well again"}
          </button>
        )}
      </div>
    </div>
  );
}
