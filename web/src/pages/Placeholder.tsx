import type { ReactElement } from "react";

interface PlaceholderProps {
  title: string;
}

export function Placeholder({ title }: PlaceholderProps): ReactElement {
  return (
    <>
      <h1 className="page-title">{title}</h1>
      <p className="muted">This page comes in a later ticket.</p>
    </>
  );
}
