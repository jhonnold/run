import { useState } from "react";
import type { ReactElement } from "react";
import { Link } from "react-router";

import type {
  DistanceUnit,
  LiftingSession,
  MobilitySession,
  PaceZones,
  Plan,
  Plans,
  PlansClient,
  RunSession,
} from "../api";
import {
  formatDistance,
  formatDuration,
  formatPace,
  formatShortDate,
} from "../format";
import { useSettings } from "../settings";
import { useSync } from "../sync";
import { fromIsoDate, isoDate, planWeek } from "../weeks";
import { AskDialog } from "./AskDialog";
import { Frame, useEscape } from "./DecisionDialogs";
import {
  RUN_TYPES,
  inUnit,
  paceRange,
  runName,
  stateDetail,
} from "./DetailWindow";
import type { SessionKey } from "./DetailWindow";
import { HeartRateChip } from "./HeartRateZone";
import { LiftDetails } from "./LiftingCard";
import {
  MoveRefused,
  MoveSection,
  moveSession,
  refusedMove,
} from "./MoveDialog";
import type { OnMove, RefusedMove } from "./MoveDialog";
import { OriginalRun, carriedText } from "./OriginalRun";
import { RunSteps, stepsMinutes } from "./RunSteps";
import { ZONE_LABELS } from "./PaceZone";
import { SessionChip } from "./SessionChip";

type Found =
  | { kind: "run"; session: RunSession }
  | { kind: "lift"; session: LiftingSession }
  | { kind: "mobility"; session: MobilitySession };

/** The session of the key in the plan as it is now, or null when it is not in the plan. */
function find(plan: Plan, key: SessionKey): Found | null {
  const match = (s: { id: number | null; on: string }) =>
    key.id === null ? s.on === key.on : s.id === key.id;
  if (key.kind === "run") {
    const session = plan.sessions.find(match);
    return session === undefined ? null : { kind: "run", session };
  }
  if (key.kind === "lift") {
    const session = plan.lifts.find(match);
    return session === undefined ? null : { kind: "lift", session };
  }
  const session = plan.mobility.find(match);
  return session === undefined ? null : { kind: "mobility", session };
}

/**
 * The minutes of a run at the middle of its zone now, or of each step's zone for a run with
 * steps; null with no zones or for a race.
 */
export function aboutMinutes(
  session: RunSession,
  zones: PaceZones | null,
): number | null {
  if (session.steps.length > 0) return stepsMinutes(session, zones);
  const zone = zones?.zones.find((item) => item.name === session.paceZone);
  if (zone === undefined || session.runType === "race") return null;
  const perKm = (zone.slowSPerKm + zone.fastSPerKm) / 2;
  return Math.round((perKm * session.distanceM) / 1000 / 60);
}

/** "Linked · 7.42 mi · 58:41 · 7:55 /mi": what the linked run did. */
function linkedText(session: RunSession, unit: DistanceUnit): string {
  const activity = session.activity;
  if (activity === null) return "";
  const { distanceM, durationS } = activity;
  const done =
    distanceM === null
      ? ""
      : ` · ${formatDistance(distanceM, unit)} ${unit} · ${formatDuration(durationS)} · ${formatPace(durationS, distanceM, unit)} /${unit}`;
  return `Linked${done}`;
}

interface SessionDialogProps {
  plan: Plan;
  at: SessionKey;
  /** The pace zones now, or null before the first result. */
  zones: PaceZones | null;
  client: PlansClient;
  /** The plans after a change to a lifting session: its profile or its hand mark. */
  onChanged: (plans: Plans) => void;
  /** Move a session by hand to another day of its week; with none, no session moves. */
  onMove?: OnMove | undefined;
  /** Mark a mobility session done, or undo the mark; with none, it takes no mark. */
  onMarkMobility?:
    ((sessionId: number, done: boolean) => Promise<void>) | undefined;
  /** The ids of the sessions that a waiting proposal holds: they do not move. */
  held?: ReadonlySet<number>;
  onClose: () => void;
}

/**
 * The details of one session, in a dialog on a desktop and a sheet from the bottom on a phone:
 * the run's distance, pace zone and time, or the lifting session's exercises; its link; a move to
 * another day of its week; and a request for an adjustment about it.
 */
export function SessionDialog(props: SessionDialogProps): ReactElement | null {
  const found = find(props.plan, props.at);
  return found === null ? null : <Details {...props} found={found} />;
}

const NO_IDS: ReadonlySet<number> = new Set();

function Details({
  plan,
  found,
  zones,
  client,
  onChanged,
  onMove,
  onMarkMobility,
  held = NO_IDS,
  onClose,
}: SessionDialogProps & { found: Found }): ReactElement {
  const { units } = useSettings();
  const unit = units.distance;
  const { now } = useSync();
  const today = isoDate(now);
  const [asking, setAsking] = useState(false);
  const [moved, setMoved] = useState<string | null>(null);
  const [refused, setRefused] = useState<RefusedMove | null>(null);
  const [forcing, setForcing] = useState(false);
  // Escape closes the request in place of this dialog while it is open.
  useEscape(asking ? () => undefined : onClose);
  const { session } = found;
  const name =
    found.kind === "run"
      ? runName(found.session)
      : found.kind === "lift"
        ? found.session.description || "Lifting"
        : `Mobility · ${String(found.session.minutes)} min`;
  const tag =
    found.kind === "run"
      ? RUN_TYPES[found.session.runType][1]
      : found.kind === "lift"
        ? "Lifting"
        : "Mobility";
  const week = planWeek(plan, fromIsoDate(session.on));
  const label = [
    tag,
    formatShortDate(session.on),
    ...(session.on === today ? ["today"] : []),
    ...(week === null ? [] : [`week ${String(week.number)}`]),
  ].join(" · ");
  const runDays = new Set(plan.sessions.map((s) => s.on));
  const movable =
    onMove === undefined || found.kind === "mobility"
      ? null
      : moveSession(found.session, name, today, held, runDays);
  const canAsk = plan.state === "active" && plan.kind !== "recovery";

  // A refusal reads the plan again: the dialog follows the session, and keeps the sentence when
  // the session cannot move any more.
  const send =
    movable === null || onMove === undefined
      ? null
      : (on: string, force: boolean): Promise<void> => {
          setMoved(null);
          return onMove(movable.id, movable.on, on, force).then(
            () => {
              setRefused(null);
              setMoved(`Moved ${movable.name} to ${formatShortDate(on)}.`);
            },
            (failure: unknown) => {
              setRefused(refusedMove(on, failure));
              throw failure;
            },
          );
        };

  if (asking) {
    return (
      <AskDialog
        running={null}
        initial={`${name} on ${formatShortDate(session.on)}: `}
        onClose={() => {
          setAsking(false);
        }}
      />
    );
  }

  return (
    <Frame title={name} label={label} close={onClose}>
      <div className="session-dialog__state">
        {session.state === "planned" ? (
          <span className="chip chip--planned">Planned</span>
        ) : (
          <SessionChip
            state={session.state}
            labels="plan"
            on={session.on}
            id={found.kind === "run" ? session.id : null}
          />
        )}
        {found.kind === "run" && found.session.state !== "completed" && (
          <span className="muted">{stateDetail(found.session, unit)}</span>
        )}
      </div>
      {found.kind === "run" && (
        <RunBody session={found.session} zones={zones} unit={unit} />
      )}
      {found.kind === "lift" && (
        <LiftDetails
          lift={found.session}
          plan={plan}
          unit={units.weight}
          client={client}
          onChanged={onChanged}
        />
      )}
      {found.kind === "mobility" && (
        <MobilityBody mobility={found.session} onMark={onMarkMobility} />
      )}
      {moved !== null && (
        <p role="status" className="muted">
          {moved}
        </p>
      )}
      {refused !== null && (
        <MoveRefused
          refused={refused}
          busy={forcing}
          onForce={
            send !== null &&
            refused.canForce &&
            movable?.days.includes(refused.on)
              ? () => {
                  setForcing(true);
                  const done = () => {
                    setForcing(false);
                  };
                  send(refused.on, true).then(done, done);
                }
              : null
          }
        />
      )}
      {movable !== null && send !== null && (
        <MoveSection
          plan={plan}
          session={movable}
          busy={forcing}
          move={(on) => {
            setRefused(null);
            return send(on, false);
          }}
        />
      )}
      <div className="dialog__actions session-dialog__actions">
        {canAsk && (
          <button
            type="button"
            className="link-button"
            onClick={() => {
              setAsking(true);
            }}
          >
            Ask for an adjustment
          </button>
        )}
        <button type="button" className="button" onClick={onClose}>
          Close
        </button>
      </div>
    </Frame>
  );
}

/** A run: its distance, pace zone and time, the day that it was carried from, its steps, the run
 * from before a disruption, and the activity that it links to. */
function RunBody({
  session,
  zones,
  unit,
}: {
  session: RunSession;
  zones: PaceZones | null;
  unit: DistanceUnit;
}): ReactElement {
  const [code, zoneName, color] = ZONE_LABELS[session.paceZone];
  const range = paceRange(session, zones, unit);
  const minutes = aboutMinutes(session, zones);
  const race = session.runType === "race";
  const heartRate =
    zones?.zones.find((item) => item.name === session.paceZone)?.heartRate ??
    null;
  return (
    <>
      <div className="session-stats">
        <div>
          <span className="label">Distance</span>
          <b>{inUnit(session.distanceM, unit)}</b>
        </div>
        <div>
          <span className="label">Pace zone</span>
          {race ? (
            <b>Fixed session</b>
          ) : (
            <b>
              <span style={{ color }} title={zoneName}>
                {code}
              </span>
              {range !== null && <small> {range}</small>}
            </b>
          )}
          {!race && heartRate !== null && (
            <span className="session-stats__hr">
              <HeartRateChip target={heartRate} heart />
            </span>
          )}
        </div>
        <div>
          <span className="label">About</span>
          <b>{minutes === null ? "—" : `${String(minutes)} min`}</b>
        </div>
      </div>
      {session.carriedFrom !== null && (
        <p>{carriedText(session.carriedFrom)}</p>
      )}
      <RunSteps session={session} zones={zones} unit={unit} />
      {session.original !== null && (
        <OriginalRun original={session.original} zones={zones} unit={unit} />
      )}
      {session.activity !== null && (
        <Link
          to={`/activities/${String(session.activity.garminId)}`}
          className="session-link"
        >
          <span className="session-link__text">
            <b>{session.activity.name}</b>
            <span className="muted">{linkedText(session, unit)}</span>
          </span>
          <span className="session-link__go">Review run</span>
        </Link>
      )}
    </>
  );
}

/** A mobility session: its description and its hand mark. */
function MobilityBody({
  mobility,
  onMark,
}: {
  mobility: MobilitySession;
  onMark: SessionDialogProps["onMarkMobility"];
}): ReactElement {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const id = mobility.id;
  const marked = mobility.markedAt !== null;
  return (
    <>
      <p className="muted">{mobility.description}</p>
      {onMark !== undefined && id !== null && (
        <button
          type="button"
          className="button"
          disabled={busy}
          onClick={() => {
            setBusy(true);
            setError(null);
            onMark(id, !marked).then(
              () => {
                setBusy(false);
              },
              (failure: unknown) => {
                setBusy(false);
                setError(
                  failure instanceof Error ? failure.message : "Unknown error.",
                );
              },
            );
          }}
        >
          {marked ? "Undo" : "Done"}
        </button>
      )}
      {error !== null && (
        <p role="alert" className="form-error plan-error">
          {error}
        </p>
      )}
    </>
  );
}
