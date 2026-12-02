import { useCallback, useState } from "react";
import type { ReactElement } from "react";
import { Route, Routes } from "react-router";

import {
  fetchActivities,
  fetchHealth,
  fetchRunReview,
  garminClient,
  settingsClient,
  syncClient,
} from "./api";
import type {
  ActivitiesClient,
  GarminClient,
  HealthClient,
  RunReviewClient,
  SettingsClient,
  SyncClient,
} from "./api";
import { GarminProvider } from "./garmin";
import { MapView } from "./map/MapView";
import type { MapViewComponent } from "./map/MapView";
import { NAV_ENTRIES } from "./nav";
import { Activities } from "./pages/Activities";
import { NotFound } from "./pages/NotFound";
import { Placeholder } from "./pages/Placeholder";
import { RunReviewPage } from "./pages/RunReview";
import { Settings } from "./pages/Settings";
import { Setup } from "./pages/Setup";
import { SettingsProvider } from "./settings";
import { Today } from "./pages/Today";
import { DeskNav } from "./shell/DeskNav";
import { ExpiryBanner } from "./shell/ExpiryBanner";
import { PhoneHeader } from "./shell/PhoneHeader";
import { PhoneMenu } from "./shell/PhoneMenu";
import { SyncProvider } from "./sync";

interface AppProps {
  getHealth?: HealthClient;
  garmin?: GarminClient;
  sync?: SyncClient;
  activities?: ActivitiesClient;
  review?: RunReviewClient;
  settings?: SettingsClient;
  /** The map of a route. Tests pass a fake, because jsdom has no WebGL. */
  mapView?: MapViewComponent;
  clock?: () => Date;
}

const systemClock = (): Date => new Date();

/** Pages that are built. Every other navigation entry shows a placeholder. */
const BUILT = new Set(["/", "/activities", "/settings"]);

export function App({
  getHealth = fetchHealth,
  garmin = garminClient,
  sync = syncClient,
  activities = fetchActivities,
  review = fetchRunReview,
  settings = settingsClient,
  mapView = MapView,
  clock = systemClock,
}: AppProps): ReactElement {
  const [menuOpen, setMenuOpen] = useState(false);
  const closeMenu = useCallback(() => {
    setMenuOpen(false);
  }, []);

  return (
    <GarminProvider client={garmin}>
      <SettingsProvider client={settings}>
        <SyncProvider client={sync} clock={clock}>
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
              <ExpiryBanner />
              <Routes>
                <Route index element={<Today getHealth={getHealth} />} />
                <Route
                  path="/activities"
                  element={<Activities getActivities={activities} />}
                />
                <Route
                  path="/activities/:garminId"
                  element={
                    <RunReviewPage getReview={review} MapView={mapView} />
                  }
                />
                <Route path="/settings" element={<Settings />} />
                <Route path="/setup" element={<Setup />} />
                {NAV_ENTRIES.filter((entry) => !BUILT.has(entry.path)).map(
                  (entry) => (
                    <Route
                      key={entry.path}
                      path={entry.path}
                      element={<Placeholder title={entry.label} />}
                    />
                  ),
                )}
                <Route path="*" element={<NotFound />} />
              </Routes>
            </main>
          </div>
        </SyncProvider>
      </SettingsProvider>
    </GarminProvider>
  );
}
