import { useCallback, useState } from "react";
import type { ReactElement } from "react";
import { Route, Routes } from "react-router";

import { fetchHealth } from "./api";
import type { HealthClient } from "./api";
import { NAV_ENTRIES } from "./nav";
import { NotFound } from "./pages/NotFound";
import { Placeholder } from "./pages/Placeholder";
import { Today } from "./pages/Today";
import { DeskNav } from "./shell/DeskNav";
import { PhoneHeader } from "./shell/PhoneHeader";
import { PhoneMenu } from "./shell/PhoneMenu";

interface AppProps {
  getHealth?: HealthClient;
}

export function App({ getHealth = fetchHealth }: AppProps): ReactElement {
  const [menuOpen, setMenuOpen] = useState(false);
  const closeMenu = useCallback(() => {
    setMenuOpen(false);
  }, []);

  return (
    <div className="shell">
      <PhoneHeader
        menuOpen={menuOpen}
        onOpenMenu={() => {
          setMenuOpen(true);
        }}
      />
      {menuOpen && <PhoneMenu onClose={closeMenu} />}
      <DeskNav />
      <main className="content">
        <Routes>
          <Route index element={<Today getHealth={getHealth} />} />
          {NAV_ENTRIES.filter((entry) => entry.path !== "/").map((entry) => (
            <Route
              key={entry.path}
              path={entry.path}
              element={<Placeholder title={entry.label} />}
            />
          ))}
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
    </div>
  );
}
