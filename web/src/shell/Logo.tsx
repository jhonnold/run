import type { ReactElement } from "react";

interface LogoProps {
  /** A size variant, for example `logo--desk`. */
  className?: string;
}

/** The Homestretch mark and wordmark. */
export function Logo({ className }: LogoProps): ReactElement {
  return (
    <span className={className === undefined ? "logo" : `logo ${className}`}>
      <svg className="logo__mark" viewBox="0 0 64 64" aria-hidden="true">
        <rect width="64" height="64" rx="14" fill="#D4FF3A" />
        <path
          d="M13 50h8l8-36h-8z M33 50h8l8-36h-8z M17 35h47v-7H18.6z"
          fill="#0B0D10"
        />
      </svg>
      <span className="wordmark">HOMESTRETCH</span>
    </span>
  );
}
