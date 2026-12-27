# Glossary

Each entry says what a thing is. Use these terms in code, documents and the interface.

## Event

A race with a distance and a date. A goal event is the one event that the plan trains for. A tune-up race is an extra event that the plan holds as a fixed session.

_Avoid:_ race (as the general term), target.

## Goal

The finish time that you want at the goal event.

## Predicted range

The finish time range that code predicts for an event from the current VDOT and the longest run of the baseline. A goal faster than the predicted range gets a warning, and you can keep it.

## Plan

The full set of scheduled sessions for one purpose. There is one active plan at a time. A plan is an event plan, a maintenance plan or a recovery block. A new plan waits for your approval before it becomes active. Code starts a recovery block, the maintenance plan after it, each week of a maintenance plan that the weekly review adds, and the new maintenance plan that the weekly review builds when the last one ran out, with no approval.

_Avoid:_ program, schedule.

## Event plan

A plan that ends at a goal event. It has a skeleton for every week and a detail window.

## Maintenance plan

A plan with no event. It holds a weekly volume target and always shows 4 weeks: each weekly review adds one week and drops the oldest.

## Recovery block

A plan of 1 or 2 easy weeks that code builds after a goal event: easy runs only, mobility in place of lifting in week 1, and every session of week 1 optional. Settings sets its length: by distance (1 week up to 10K, else 2), 1 week or 2 weeks. The maintenance plan starts on the day after it ends.

## Skeleton

The week-level outline of an event plan. For each week it gives the phase, the weekly volume, the long run distance and the lifting load.

## Phase

The training focus of one skeleton week: base, build, peak or taper.

## Detail window

The weeks of a plan that have full sessions. In an event plan, they are weeks 1 and 2 at the start, and then the 2 weeks after the latest weekly review: each review adds full sessions for the weeks that enter it. Weeks that have passed keep their sessions. In a maintenance plan, they are all 4 weeks.

## Weekly volume target

The weekly volume that a maintenance plan holds. Each week aims at the target, or at 10% over the highest earlier week or aim when that is lower, so that a target far above the baseline ramps up over the 4 weeks. A week that the weekly review adds aims at 10% over the highest earlier week only, not its aim, so that a plan at the most its weekly template holds keeps rolling. Each week is at least 90% of its aim and at most 110% of the target.

## Light quality session

The one hard session of each week of a maintenance plan: a threshold run of at most 20% of the week's volume. Strides, fartlek and tempo go in its description.

## Session

One planned unit of training on one date. A session is a run session, a lifting session or a mobility session.

_Avoid:_ workout (Garmin and Hevy use that word for their own records).

## Mobility session

A session of mobility work with a duration and no distance. It links to no activity: a hand mark completes it. It is not sent to Hevy and does not count toward load.

## Fixed session

A session that code places on its date. No plan change that Claude proposes moves or removes it. A tune-up race is a fixed session.

## Rest day

A day of a plan with no session.

## Hard session

A threshold, interval or repetition run. A long run is not a hard session. The light quality session of a maintenance plan is a hard session.

_Avoid:_ quality session.

## Rep

One run of a work step of a hard session. It is one lap of a workout on the watch, or the laps that code or you match to the step. The review scores each rep against its pace zone: in zone, fast or slow.

_Avoid:_ repetition (that is a run type).

## Step

One part of a hard session, in order: a warm-up, a work step or a cool-down, each with a distance and a pace zone. A work step runs in the zone of the session and may repeat, with an easy recovery between the reps. The warm-up, the cool-down and the recoveries run easy. Claude proposes the steps and code sets their pace zones. Easy runs, long runs and races have no steps.

_Avoid:_ segment, interval (that is a run type).

## Lap

A part of an activity from its activity file, ended by a lap press or by the watch's auto-lap at each mile. The review matches the laps of a hard session to its steps: a step may take several laps, and a lap belongs to one step.

## Heavy legs

A lifting session with 6 or more sets of legs exercises under load. Code decides it from the exercises.

## Lifting load

The sets of the lifting sessions of one week. The skeleton gives it for every week.

## Session state

The state of a session: planned, completed, partial, missed or skipped. Skipped means that a disruption, the first week of a recovery block or your own choice excused the session. A hand mark or a link completes a session. A run session is partial when its activity covers less than 80% of the planned distance. A session is missed when its day ends with no activity and no hand mark.

## Activity

A record of training that you did. Garmin supplies run and strength activities. Hevy supplies lifting activities from version 1.1.

## Route

The path of a run activity on the map, from the GPS positions in its activity file. The review colors the route by pace band. A route thumbnail is a small drawing of the route with no map under it.

## Pace band

One of three pace ranges within one run: the slowest third, the middle third and the fastest third of its distance. A run at an even pace has one pace band. A pace band is not a pace zone.

## Best effort

The shortest elapsed time over a standard distance within one run: ¼ mi, ½ mi, 1 mi, 2 mi, 5K, 8K, 10K, 15K, half marathon or marathon. Elapsed time is clock time, so pauses count. Each run has at most one best effort per distance. Only a run with a GPS track has best efforts. You can exclude a best effort, for example a GPS glitch, and restore it. The page of a run shows its best efforts.

## Record

One of the top 10 entries of a record list: the best efforts of one distance, the longest runs by distance or by duration, or the most run distance in a calendar week, month or year. The Records page shows them. Its weeks start on the day that you pick in Settings, Monday by default.

## Link

The relation between one activity and the session that it completes. An activity with no link is an unplanned activity. An unplanned activity still counts toward load. A manual link is a link that you set by hand. Code does not change it. When you remove a link, the activity stays unplanned until you link it again. A lifting session can link to one Garmin strength activity and one Hevy workout.

## Weekly template

Your normal week: the days that you run, the long run day, the lifting days, the maximum session length, the maximum long run length and your long run limits. The long run may last up to the maximum long run length. Every other session may last up to the maximum session length. A new weekly template replans the active plan.

## Plan type

A published training plan that a plan follows, for example Hal Higdon Intermediate 1 or Hansons Beginner. It sets the long run share, the longest long run and the taper of the plan, and guides its phases, hard sessions and volume. See `docs/plan-types.md`.

## Long run limits

Your own limits on the long run, in the weekly template, for every plan: the long run share, the most share of its week that the long run may be (one third unless you set 25% to 50%), and the longest long run, which plans build to and never pass. With none set, no longest long run applies. The event week is exempt from both. Your long run limits win over those of the plan type.

## Disruption

A date range in which normal training is not possible. A disruption has one mode. It has a reason. Code applies its mode to the sessions in its range at once; Claude may propose changes to the weeks near it.

- Reduced: no lifting, and each run is short and easy. This is the default.
- Off: no sessions.
- Sick: no sessions from its start to the day you are well again, with no fixed end date. Code skips each day's sessions when the day comes. The plan returns with a ramp.

_Avoid:_ skip, break, time off.

## Lost run

A long run or hard session that a disruption made short and easy, or skipped. The Disruptions page lists the lost runs of each disruption.

## Carried run

A lost run that you put in place of an easy run, 1 to 3 days after the disruption. It says the day that it comes from. A disruption has one carried run at most. Only you carry a run: Claude never proposes it.

_Avoid:_ made-up run, postponed run.

## Ramp

The 7 days after a sick entry: easy runs only, at most 70% of the volume of the week before it.

## Adjustment

A change to the active plan after it starts. A minor adjustment moves sessions inside their week and applies with no approval. A major adjustment shortens a session or makes a hard session easy. It waits for your approval, and you approve or reject it. The rule changes of a disruption are an adjustment that applies with no approval. So is a carried run, because you made the change.

## Proposal

A set of plan changes that Claude returns in a structured form. The guardrails accept or reject each proposal. A proposal that waits for your approval is a waiting proposal.

## Guardrail

A rule in code that every plan and every proposal must pass. Only a move by hand may break one, after you confirm it.

## Plan build

Claude returns a proposal and the guardrails check it, 3 tries at most. The new plan then waits for your approval. Each plan build keeps why it started: a new event, a change to the event, its tune-up races or the weekly volume target, a new weekly template, and others.

## Replan

A plan build of the active plan from today, or from tomorrow when a session of today is done or linked. The days before it keep their sessions. A rebuild, by contrast, keeps every week that has started.

_Avoid:_ regenerate.

## Pace zone

A pace range for one type of run. Code calculates the pace zones from a recent race or time trial. The pace zones are easy, threshold, interval and repetition. Code calculates them from the most recent result with the Daniels VDOT method, moved by the fitness trend steps that you approved since.

## Result

The distance, time and date of a race or time trial that you log, from a Garmin activity or by hand. The pace zones come from the most recent result. An event result is a result.

_Avoid:_ time trial result, race (as the general term).

## Event result

The finish of the goal event: the run on its date of about its distance. It counts as a result at the event distance, so the pace zones come from it.

## Heart rate zone

One of five heart rate ranges that Garmin holds for you. The review shows the time of a run in each zone. Zone 1 holds every heart rate below zone 2, and zone 5 has no top. A heart rate zone is not a pace zone.

## Baseline

Your weekly volume and fitness at the start of a plan: the weekly volume, the runs per week, the longest run and the easy pace. The app proposes the baseline from about 12 weeks of Garmin history. You can correct each value, and a correction replaces the proposed value. An event plan that you add during maintenance, and a maintenance plan that replaces an event plan, start from current fitness instead.

## Current fitness

Your weekly volume and longest run over the last 4 full weeks of runs, and the threshold pace of your pace zones. An event plan that you add during maintenance, and a maintenance plan that replaces an event plan, take it as their baseline. With fewer than 4 weeks of runs, it is the baseline.

## Health signal

A daily measurement from Garmin: sleep, HRV, resting heart rate, body battery, stress, steps, VO2 max, weight or BMI. A day with no measurement has no value, never 0. A health signal is a soft input: it can cause a suggestion but not a plan change.

## Normal range

The middle half of the daily values of one health signal over the last 60 days. The Health page shades it. It is not the baseline.

## Suggestion

An easier session in place of a hard session, which code offers when your health signals are poor. It waits for you: accept applies it as a major adjustment, and dismiss removes it. Claude does not make it, so it is not a proposal.

_Avoid:_ recommendation, proposal (for a suggestion).

## Hard input

A statement from you that the plan must obey. A disruption, a sick entry and a niggle entry are hard inputs.

## Niggle

A minor pain or injury that you log, with a body part, a side, a severity from 1 to 10 and a start date. While it is open, it limits the sessions from today on: no hills or strides, a shorter long run and no lifting exercise that loads the body part. From a severity of 6, it also removes every hard session and keeps each run short. You can change its severity or mark it resolved.

## Equipment profile

The list of gear that a lifting session can use. The home gym profile holds the gear that you entered and is the default. The gym profile assumes a full commercial gym. It assumes every gear in the catalog. Each lifting session has one profile.

## Hand mark

Your statement that you did a lifting session or a mobility session, with its duration. It completes the session until you undo it. An activity that links later does not count it twice.

_Avoid:_ manual completion.

## Exercise list

The exercises that you approved for lifting sessions. The app suggests exercises that the gear of the home gym profile allows. Each exercise has a group: legs, core or upper.

## Rest timer

The rest between the sets of one exercise of a lifting session, in seconds. In Settings, you set a rest timer for each exercise group: legs, core and upper, 60 seconds until you change it. Claude starts from it for each exercise and can make it shorter or longer. Hevy runs it after each set.

_Avoid:_ rest (a rest day is a day with no session).

## Routine

A lifting session as Hevy holds it, in the folder RUN: the exercises, sets, repetitions, loads and rest timers, each exercise matched to a Hevy exercise template. The app sends each planned lifting session from today on as one routine and updates it when the session changes. Hevy cannot delete a routine, so the app renames the routine of a removed session to "not in the plan" and reuses it later.

_Avoid:_ workout (a workout is what you did in Hevy).

## Hevy workout

A lifting activity from Hevy: the exercises and sets that you did, from a routine or not. It links to a lifting session and completes it.

_Avoid:_ workout alone, for a session.

## Trigger

A condition in code that starts an adjustment: a disruption, the weekly review, a change to the event or the goal, or a request from you. Code checks the triggers before it calls Claude. A trigger fires once for its cause: each request starts one adjustment. A run never fires a trigger by itself.

## Weekly review

The run each Sunday, once the day's last run session is completed and at 8 PM at the latest, that scores the week and makes the next week proposal. It runs one time each week, also after a restart, and at the next start when the app was down. A recovery block has none.

## Next week proposal

What the weekly review proposes for the weeks ahead: the weeks it adds to the plan (the weeks entering the detail window of an event plan, or the new week of a maintenance plan) and the fitness trend step. Nothing applies until you approve it. Keep current plan declines it. It expires when the next week's first session is completed or its day ends.

## Fitness trend

The VDOT that your recent training runs point to: speed per heartbeat on easy runs and rep speed at zone 4 on threshold sessions, over 6 weeks, against the level at your most recent result. The weekly review proposes a step toward it of at most 1 VDOT point a week, up or down.

## VDOT

The Daniels measure of running fitness. The current VDOT is the most recent result's, moved by the fitness trend steps that you approved since. The pace zones and predicted ranges come from it.
