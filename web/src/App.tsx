import { useCallback, useState } from "react";
import type { ReactElement } from "react";
import { Navigate, Outlet, Route, Routes, useLocation } from "react-router";

import {
  buildsClient,
  claudeClient,
  disruptionsClient,
  fetchActivities,
  fetchAdjustments,
  fetchMissedSessions,
  fetchRunReview,
  lapStepsClient,
  fetchWeeklyReview,
  garminClient,
  linkClient,
  paceZonesClient,
  plansClient,
  predictionsClient,
  settingsClient,
  sickClient,
  nigglesClient,
  syncClient,
  waitingClient,
} from "./api";
import type {
  ActivitiesClient,
  AdjustmentsClient,
  BuildsClient,
  ClaudeClient,
  DisruptionsClient,
  GarminClient,
  LinkClient,
  MissedSessionsClient,
  PaceZonesClient,
  PlansClient,
  PredictionsClient,
  LapStepsClient,
  RunReviewClient,
  SettingsClient,
  SickClient,
  NigglesClient,
  SyncClient,
  WaitingClient,
  WeeklyReviewClient,
} from "./api";
import { GarminProvider, useGarmin } from "./garmin";
import { healthSignalsClient } from "./healthSignalsApi";
import type { HealthSignalsClient } from "./healthSignalsApi";
import { HevyProvider } from "./hevy";
import { hevyClient } from "./hevyApi";
import { nextWeekClient } from "./nextWeekApi";
import type { NextWeekClient } from "./nextWeekApi";
import type { HevyClient } from "./hevyApi";
import { MapView } from "./map/MapView";
import type { MapViewComponent } from "./map/MapView";
import { NAV_ENTRIES } from "./nav";
import { Activities } from "./pages/Activities";
import { Adjustments } from "./pages/Adjustments";
import { Disruptions } from "./pages/Disruptions";
import { NEXT_WEEK_PATH, NextWeekBanner, NextWeekPage } from "./pages/NextWeek";
import { Health } from "./pages/Health";
import { SickDialog } from "./pages/EntryDialog";
import { LiftPage } from "./pages/LiftPage";
import { NotFound } from "./pages/NotFound";
import { Placeholder } from "./pages/Placeholder";
import { Plan } from "./pages/Plan";
import { RecordsPage } from "./pages/Records";
import { ChangeLapSteps } from "./pages/ChangeLapSteps";
import { RunReviewPage } from "./pages/RunReview";
import { Settings } from "./pages/Settings";
import { Setup } from "./pages/Setup";
import { recordsClient } from "./recordsApi";
import type { RecordsClient } from "./recordsApi";
import { SettingsProvider } from "./settings";
import { SickProvider } from "./sick";
import { Today } from "./pages/Today";
import { DeskNav } from "./shell/DeskNav";
import { ExpiryBanner } from "./shell/ExpiryBanner";
import { PhoneHeader } from "./shell/PhoneHeader";
import { PhoneMenu } from "./shell/PhoneMenu";
import { SyncProvider } from "./sync";
import { useDocumentTitle } from "./title";
import { WaitingProvider } from "./waiting";

interface AppProps {
  garmin?: GarminClient;
  sync?: SyncClient;
  activities?: ActivitiesClient;
  review?: RunReviewClient;
  lapSteps?: LapStepsClient;
  settings?: SettingsClient;
  paceZones?: PaceZonesClient;
  plans?: PlansClient;
  builds?: BuildsClient;
  predictions?: PredictionsClient;
  claude?: ClaudeClient;
  links?: LinkClient;
  missed?: MissedSessionsClient;
  hevy?: HevyClient;
  healthSignals?: HealthSignalsClient;
  /** The map of a route. Tests pass a fake, because jsdom has no WebGL. */
  mapView?: MapViewComponent;
  clock?: () => Date;
  adjustments?: AdjustmentsClient;
  waiting?: WaitingClient;
  weeklyReview?: WeeklyReviewClient;
  disruptions?: DisruptionsClient;
  sick?: SickClient;
  niggles?: NigglesClient;
  nextWeek?: NextWeekClient;
  records?: RecordsClient;
}

const systemClock = (): Date => new Date();

/** Pages that are built. Every other navigation entry shows a placeholder. */
const BUILT = new Set([
  "/",
  "/activities",
  "/plan",
  "/settings",
  "/adjustments",
  "/disruptions",
  "/health",
  "/records",
]);

export function App({
  garmin = garminClient,
  sync = syncClient,
  activities = fetchActivities,
  review = fetchRunReview,
  lapSteps = lapStepsClient,
  settings = settingsClient,
  paceZones = paceZonesClient,
  plans = plansClient,
  builds = buildsClient,
  predictions = predictionsClient,
  claude = claudeClient,
  links = linkClient,
  missed = fetchMissedSessions,
  hevy = hevyClient,
  healthSignals = healthSignalsClient,
  mapView = MapView,
  clock = systemClock,
  adjustments = fetchAdjustments,
  waiting = waitingClient,
  weeklyReview = fetchWeeklyReview,
  disruptions = disruptionsClient,
  sick = sickClient,
  niggles = nigglesClient,
  nextWeek = nextWeekClient,
  records = recordsClient,
}: AppProps): ReactElement {
  return (
    <GarminProvider client={garmin}>
      <SettingsProvider client={settings}>
        <SyncProvider client={sync} clock={clock}>
          <Routes>
            <Route
              path="/setup"
              element={
                <Setup
                  clients={{
                    paceZones,
                    activities,
                    plans,
                    builds,
                    predictions,
                  }}
                />
              }
            />
            <Route
              element={
                <WaitingProvider client={waiting}>
                  <SickProvider client={sick} niggles={niggles}>
                    <Shell hevy={hevy} nextWeek={nextWeek} />
                  </SickProvider>
                </WaitingProvider>
              }
            >
              <Route
                index
                element={
                  <Today
                    plans={plans}
                    builds={builds}
                    predictions={predictions}
                    paceZones={paceZones}
                    activities={activities}
                    healthSignals={healthSignals}
                  />
                }
              />
              <Route
                path="/activities"
                element={
                  <Activities getActivities={activities} getMissed={missed} />
                }
              />
              <Route
                path="/activities/:garminId"
                element={
                  <RunReviewPage
                    getReview={review}
                    links={links}
                    MapView={mapView}
                  />
                }
              />
              <Route
                path="/activities/:garminId/lap-steps"
                element={
                  <ChangeLapSteps
                    getReview={review}
                    lapStepsClient={lapSteps}
                  />
                }
              />
              <Route
                path="/lifts/:sessionId"
                element={<LiftPage plans={plans} hevy={hevy} />}
              />
              <Route
                path="/plan"
                element={
                  <Plan
                    paceZones={paceZones}
                    activities={activities}
                    plans={plans}
                    builds={builds}
                    predictions={predictions}
                  />
                }
              />
              <Route
                path={NEXT_WEEK_PATH}
                element={<NextWeekPage client={nextWeek} />}
              />
              <Route
                path="/settings"
                element={<Settings claude={claude} plans={plans} />}
              />
              <Route
                path="/adjustments"
                element={
                  <Adjustments
                    client={adjustments}
                    weeklyReview={weeklyReview}
                    plans={plans}
                    builds={builds}
                  />
                }
              />
              <Route
                path="/disruptions"
                element={<Disruptions client={disruptions} />}
              />
              <Route
                path="/health"
                element={<Health client={healthSignals} />}
              />
              <Route
                path="/records"
                element={<RecordsPage client={records} />}
              />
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
            </Route>
          </Routes>
        </SyncProvider>
      </SettingsProvider>
    </GarminProvider>
  );
}

/** The navigation around every page but setup. With no Garmin key, it sends the runner to setup. */
function Shell({
  hevy,
  nextWeek,
}: {
  hevy: HevyClient;
  nextWeek: NextWeekClient;
}): ReactElement {
  const { state } = useGarmin();
  const { pathname } = useLocation();
  useDocumentTitle(
    NAV_ENTRIES.find((entry) => entry.path === pathname)?.label ?? null,
  );
  const [menuOpen, setMenuOpen] = useState(false);
  const closeMenu = useCallback(() => {
    setMenuOpen(false);
  }, []);

  if (state.kind === "ready" && !state.connection.connected) {
    return <Navigate to="/setup" replace />;
  }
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
        <ExpiryBanner />
        {(pathname === "/" || pathname === "/plan") && (
          <NextWeekBanner client={nextWeek} />
        )}
        <HevyProvider client={hevy}>
          <Outlet />
        </HevyProvider>
      </main>
      <SickDialog />
    </div>
  );
}
