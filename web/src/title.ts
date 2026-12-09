import { useEffect } from "react";

export const APP_NAME = "Homestretch";

/** Set the browser tab title to "<page> · Homestretch", or to the app name alone. */
export function useDocumentTitle(page: string | null): void {
  useEffect(() => {
    document.title = page === null ? APP_NAME : `${page} · ${APP_NAME}`;
  }, [page]);
}
