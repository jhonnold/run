import type { ReactElement } from "react";
import { Link } from "react-router";

export function NotFound(): ReactElement {
  return (
    <>
      <h1 className="page-title">Page not found</h1>
      <p className="muted">
        No page has this address. <Link to="/">Go to Today</Link>
      </p>
    </>
  );
}
