import { useRef } from "react";
import type { KeyboardEvent, ReactElement, ReactNode } from "react";
import { useSearchParams } from "react-router";

export interface ReviewTab {
  id: string;
  label: string;
  panel: ReactNode;
}

/** The sections of the run review. The selected tab is kept in `?tab=`. */
export function ReviewTabs({ tabs }: { tabs: ReviewTab[] }): ReactElement {
  const [params, setParams] = useSearchParams();
  const buttons = useRef(new Map<string, HTMLButtonElement>());
  const selected = tabs.find((tab) => tab.id === params.get("tab")) ?? tabs[0];

  function select(tab: ReviewTab | undefined): void {
    if (tab === undefined) return;
    setParams({ tab: tab.id }, { replace: true });
    buttons.current.get(tab.id)?.focus();
  }

  function onKeyDown(event: KeyboardEvent): void {
    const index = tabs.findIndex((tab) => tab.id === selected?.id);
    const next: Record<string, number> = {
      ArrowLeft: (index - 1 + tabs.length) % tabs.length,
      ArrowRight: (index + 1) % tabs.length,
      Home: 0,
      End: tabs.length - 1,
    };
    const target = next[event.key];
    if (target === undefined) return;
    event.preventDefault();
    select(tabs[target]);
  }

  return (
    <>
      <div
        role="tablist"
        aria-label="Run review sections"
        className="review-tabs"
        onKeyDown={onKeyDown}
      >
        {tabs.map((tab) => {
          const current = tab.id === selected?.id;
          return (
            <button
              key={tab.id}
              ref={(button) => {
                if (button === null) buttons.current.delete(tab.id);
                else buttons.current.set(tab.id, button);
              }}
              type="button"
              role="tab"
              id={`review-tab-${tab.id}`}
              aria-selected={current}
              aria-controls={`review-panel-${tab.id}`}
              tabIndex={current ? 0 : -1}
              className="review-tabs__tab"
              onClick={() => {
                select(tab);
              }}
            >
              {tab.label}
            </button>
          );
        })}
      </div>
      {selected !== undefined && (
        <div
          role="tabpanel"
          id={`review-panel-${selected.id}`}
          aria-labelledby={`review-tab-${selected.id}`}
          className="review-panel"
        >
          {selected.panel}
        </div>
      )}
    </>
  );
}
