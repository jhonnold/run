# Specification: run

Date: 2026-11-28

Terms in this document follow the [glossary](../GLOSSARY.md).

## Problem

Runna costs about 20 dollars each month and shows ads. It also has features for many users that one runner does not need. A plan from a chat prompt costs nothing, but it keeps no state. It cannot link an activity to a session, and it cannot track a plan across weeks.

## Solution

A self-hosted web app for one user. You enter an event and a goal, and the app builds a plan of run sessions and lifting sessions. The app reads your activities from Garmin and links them to sessions. When your results or your calendar change, the app adjusts the plan. When you have no event, a maintenance plan keeps you in training.

## User stories

### Setup

1. As the runner, I enter my weekly template, so that the plan fits my normal week.
2. As the runner, I enter the gear in my home gym, so that each lifting session uses gear that I have.
3. As the runner, I approve an exercise list, so that lifting sessions contain exercises that I accept.
4. As the runner, I see a baseline that the app proposes from about 12 weeks of Garmin history, and I can correct it.
5. As the runner, I set miles and pounds as my units.

### Events and plans

6. As the runner, I enter a goal event with a distance, a date and a goal time, so that the app builds an event plan.
7. As the runner, I see a warning and a predicted time range when my goal looks unrealistic, and I can continue.
8. As the runner, I add a tune-up race, so that the plan holds it as a fixed session.
9. As the runner, I see the skeleton for every week of an event plan.
10. As the runner, I see full sessions for the detail window.
11. As the runner, I get a maintenance plan when I have no event, so that I continue to train.
12. As the runner, I set the weekly volume target of the maintenance plan.
13. As the runner, I get a recovery block after a goal event, and then the maintenance plan starts.
14. As the runner, I add an event during maintenance, and the event plan starts from my current fitness.

### Sessions

15. As the runner, I see each run session with its type, distance and pace zone, and each hard session with its steps: how far and in which pace zone I run from start to finish. With each pace zone I see the heart rate zone that it aims at, and its range in bpm on a hover or a tap.
16. As the runner, I see each lifting session with its exercises, sets and repetitions.
17. As the runner, I get lifting sessions that put legs and core first and include a small amount of upper body work.
18. As the runner, I select the gym profile for one lifting session when I go to a commercial gym.

### Activities and links

19. As the runner, I see each Garmin activity in the app in less than an hour after it reaches Garmin Connect.
20. As the runner, I see each activity linked to its session with no action from me.
21. As the runner, I can move a link to a different session or remove it.
22. As the runner, I can mark a lifting session as completed by hand.
23. As the runner, I see the state of every session.
24. As the runner, I see unplanned activities, and they count toward my load.
45. As the runner, I see my records: my fastest best efforts over standard distances from ¼ mi to the marathon, my longest runs, and the weeks, months and years with the most distance, so that I see how my running has gone over the years. The page of each run shows its best effort over every standard distance it covers.

### Adjustments

25. As the runner, I get minor adjustments with no approval step, and I move a session to another day of its week by hand.
26. As the runner, I approve or reject each major adjustment before it applies.
27. As the runner, I see a log of every adjustment with its reason, and I undo an adjustment from it.
28. As the runner, I ask for an adjustment in plain text, for example a request for less load.
29. As the runner, I change the event or the goal, and the plan rebuilds.
40. As the runner, I save a new weekly template, and the plan replans from today. The new plan waits for my approval.
41. As the runner, I set my own long run limits in the weekly template, a long run share and a longest long run, so that a plan can build to the long runs that I want, for example 20 miles.
42. As the runner, I pick a plan type for my event, a published plan, so that my plan follows its shape and its long runs and not one made from scratch.
43. As the runner, I change the plan type and the long run limits of my plan, so that it replans from today to the shape that I want, for example 20 mile long runs.
44. As the runner, I approve a next week proposal each Sunday before the week starts. Its paces and predicted times move up or down only when my runs show a trend over several weeks.

### Disruptions

30. As the runner, I add a disruption with a date range, so that the plan fits travel or a holiday.
31. As the runner, I get the reduced mode by default: no lifting, and short, easy runs.
32. As the runner, I can select the off mode, so that the plan has no sessions in that range.
33. As the runner, I log that I am sick with no end date, and I end it when I am well.
34. As the runner, I log a niggle, so that the plan limits the sessions near it.
35. As the runner, I return from a disruption on a ramp. The plan does not add the missed sessions by itself. I may carry one long run or hard session over to an easy day just after the disruption.

### Health

36. As the runner, I see my Garmin health signals, which include weight and BMI.
37. As the runner, I get a suggestion to ease a hard session when my health signals are poor. The plan does not change until I accept.

### Lifting app (version 1.1)

38. As the runner, I find each planned lifting session in Hevy as a routine.
39. As the runner, I see each completed Hevy workout in the app, linked to its lifting session.

## Implementation decisions

### Hosting

- The app runs in a Debian 13 LXC on pve-alpha, on VLAN 10. It follows the service pattern of the homelab repository.
- Caddy serves the app at `run.lan.honnold.me`. Authelia protects it with the `two_factor` policy.
- Access from other networks goes through the existing WireGuard VPN. The app has no public address.
- The first build does not include notifications. Approvals that wait show in the app only.

### Stack

- Python, FastAPI and SQLite.
- SQLAlchemy and Alembic for the database and its migrations.
- The official Garmin client, `garmin-connect-personal-api-python`.
- The Claude Agent SDK for Python. See [ADR 2](adr/0002-claude-through-agent-sdk-subscription.md).
- The interface is a React single-page app in TypeScript. The backend serves the built app. The [design](https://claude.ai/artifact/7ra1mD1QZzHb6ubv7KvPki) shows each page.

### Garmin sync

- The app polls Garmin about every 30 minutes. Garmin offers no webhooks.
- The app reads every endpoint that the Personal API gives and stores each raw response.
- The app models these records: activities, sleep, HRV, resting heart rate, heart rate zones, VO2 max, body battery, stress, steps, weight and BMI.
- The Personal API has no lap endpoint. To score an interval session, the app downloads the activity file and reads the laps from it.
- The API key expires after 1 year at most. The app shows the expiry date and warns in the 2 weeks before it.
- The app does not send workouts to the watch. See [ADR 1](adr/0001-garmin-read-only-official-api.md).
- The app reads the health signals every 6 hours, apart from the activity sync. The first read covers 365 days. Each later read starts 3 days before the last good read, for late sleep and weight entries. A failed read keeps the stored values and shows its error.

### Plan generation

- Claude returns a plan as a structured proposal. Code validates it. See [ADR 3](adr/0003-claude-proposes-code-validates.md).
- If a proposal fails a guardrail, the app sends the failure to Claude and asks again. After repeated failures, the app keeps the current plan and shows an error.
- Code calculates the pace zones from the most recent result (Daniels VDOT), moved by the fitness trend steps that you approved since that result. Claude does not set paces. See [ADR 7](adr/0007-fitness-trend.md).
- Each pace zone aims at heart rate zones from the zones Garmin holds: easy at zones 1 to 3, under the floor of zone 4, threshold at zone 4 and interval at zone 5. Repetition has no heart rate target, since its reps are too short for the heart rate to settle. With no heart rate zones from Garmin, no session shows one.
- Claude gives each hard session its steps, in order: a warm-up, work steps and a cool-down. Code sets the pace zone of each step: a work step runs in the zone of the session, and the warm-up, the cool-down and the recoveries between reps run easy. A guardrail checks that the steps are in that order and add up to the session's distance, and that no other run has steps. A run with steps lasts the time of each step at the slow end of its zone.
- A shorter hard session keeps its work steps: its warm-up and cool-down take the change. When they cannot, every step scales. A hard session that becomes easy loses its steps. A copied week scales the steps of each run with its distance.
- At startup, the app asks Claude once for the steps of each planned hard session of the active plan from today on that has none, at most 2 tries. Code checks them; a session whose steps fail keeps none.
- The predicted range of the event is the Daniels VDOT equivalent time at the current VDOT (the most recent result's, with the approved fitness trend steps), ±2%. A longest run in the baseline that is short for the distance makes it up to 8% slower. A goal faster than the predicted range gets a warning, and the runner can keep it.
- The guardrails are:
  - a limit on the increase in weekly volume from one week to the next
  - a first week of an event plan of at least 75% of the baseline weekly volume
  - a limit on the long run as a share of weekly volume: one third, the plan type's, or the runner's long run share from 25% to 50%
  - no long run longer than the runner's longest long run, or the plan type's, when one is set
  - no hard run sessions on consecutive days
  - no hard run session on the day before a tune-up race, and no other session on its day
  - no heavy leg lifting on the day before a hard run session or a long run
  - only approved exercises that the gear of the equipment profile allows
  - lower lifting load in the peak and taper weeks than in the build weeks
  - a taper before the goal event: its weeks by the event distance, or the plan type's, and each taper week a smaller share of the week before
  - each skeleton week in the phase of the plan type, when the plan has one: the published peak and taper weeks, with base and build sharing the other weeks
  - no session that breaks a disruption, a sick entry or a niggle entry
- The guardrail values live in one module in code. The Plan page shows them.
- Claude returns weeks and weekdays. Code sets the dates and the pace zone of each session.
- Structure rules sit next to the guardrails: the sessions follow the weekly template, lifting sessions are only on the lifting days, and only the detail window has sessions, apart from fixed sessions. A move by hand is exempt from the run days, lifting days and long run day for the session that it moves.
- A plan build runs in the background. The app polls it for its state.
- An event plan has a skeleton for every week and full sessions for the detail window only. Each weekly review adds full sessions for the weeks that enter the detail window, so that it covers the 2 weeks after the review. Claude proposes them in one call with 3 tries at most, and the guardrails check them. They are part of the next week proposal and apply only when you approve it. The review never changes the skeleton.
- The event week has sessions only before the event day. The event counts as its long run, and its runs and the event together are at most the week's volume plus 10%.
- Code places each tune-up race as a fixed session on its date. Adding or removing one rebuilds the weeks of the event plan that have not started, and the event plan stays active until the runner approves the new one.
- A replan builds the active event or maintenance plan again from its first day: today, or tomorrow when a session of today is done, partial, skipped, missed, linked or marked. The days before the first day keep their sessions, and so do the weeks before its week. Claude proposes the row of the first day's week again, with the kept sessions counted in its volume and long run, and every session from the first day. The guardrails do not count a failure of a kept session alone: a run on a day that is no longer a run day, for example. In the first day's week, a kept long run counts as its long run on any day, and the week may have none when the long run day has passed. The replan waits for approval. Approval takes its first day again, as the later of the build's and today's, so the days that passed and a session of today that stays come from the active plan as it is then. A replan is out of date, and changes nothing, when another plan is active, when its kept tune-up races differ from the active plan's, or when it fails the guardrails once days passed since its build. The weekly template is live: a change applies to every session that the plan adds from then on.
- Saving a new weekly template starts a replan. It starts none for the template that is saved already, while a new plan waits for approval or a plan build runs, with no active plan, or during a recovery block, whose maintenance plan follows the new template. A template with fewer run days than a maintenance plan needs saves nothing while one is active.
- Change plan, on the Plan page, sets the plan type of the active event plan and the runner's long run limits, which the weekly template keeps for every plan. It starts a replan, which waits for approval. A plan type must be for the event's distance and fit the plan's weeks, with its whole taper in weeks from the replan's first week. Start again after a failed or rejected change keeps its plan type.
- The runner can change the name, distance, date or goal time of the event. A change rebuilds the weeks of the event plan that have not started and keeps its tune-up races, and the event plan stays active until the runner approves the new one. The taper of a new date or distance must fall in weeks that have not started.
- The runner can remove the event. The app then builds a maintenance plan from current fitness that starts next Monday, and the event plan stays active until the runner approves it.
- An event plan that the runner adds during maintenance starts from current fitness: the weekly volume and longest run of the last 4 full weeks of runs, or the baseline with too little history. The maintenance plan stays active until the runner approves the event plan.
- A maintenance plan covers 4 weeks. Each week has easy runs, one long run, one light quality session and two lifting sessions.
- A maintenance plan always shows 4 weeks. Each weekly review drops the oldest week and adds one. Code copies the last week at the aim of the new week. It copies an earlier week when the last one has a day in a disruption or received a carried run from another week. A copy never holds a carried run: it has the easy run from before the carry. When that week fails the guardrails, Claude proposes it, with 3 tries at most. The new week is part of the next week proposal and applies only when you approve it.
- A maintenance plan has no taper and no lifting load rule. It has three rules of its own:
  - weekly target: each week is near the weekly volume target, on a ramp from the baseline of at most 10% a week
  - light quality: each week has one hard session, a threshold run of at most 20% of the week
  - lifting sessions: each week has two lifting sessions, or one on each lifting day outside a disruption when it has fewer, and none with no approved exercises
- After the date of the goal event, code replaces the event plan with a recovery block of 1 or 2 weeks, from the Monday after the event week. Its length comes from Settings: by distance (1 week up to 10K, else 2), 1 week or 2 weeks. Code builds it from the weekly template with no Claude call: easy runs only, no hard session, no long run and no lifting session, and mobility on the lifting days of week 1. The guardrails check it.
- Code finds the run on the event date of about the event distance, and logs it as a result at the event distance. The Plan page shows its time against the goal.
- On the day after the recovery block, code builds a maintenance plan from current fitness, with the saved weekly volume target, or with current fitness's weekly volume when none is saved. Code approves it. If the build fails, the recovery block stays, and the runner can try again.

### Links

- The app links an activity to the session with the same date and type and the nearest distance or duration. The date is the local date where the activity started. A run links to a run session and a strength activity to a lifting session. Each activity links to one session at most. A run session links to one activity at most. A lifting session links to one Garmin strength activity and one Hevy workout at most, and they complete it one time.
- A session becomes partial when its activity covers less than 80% of the planned distance. It becomes missed when its day ends with no activity and no hand mark. An activity that syncs later completes it.
- Every session of week 1 of a recovery block is optional: with no activity or hand mark, it becomes skipped, not missed, after its day.
- After each sync, and every minute, code links the activities of the active plan again from the start, so links and states survive a restart and a late upload. Completed sessions and their links stay when the plan is rebuilt.
- Code scores each rep of a hard session against the pace zone of the session: in zone, fast or slow.
- Code matches the laps of an activity linked to a hard session with steps to those steps, in order. A step may take several laps, and a lap is never split. Code picks the matching whose laps best fit the distance and the pace zone of each step. The laps of a workout on the watch keep the steps that the watch gives them.
- When the laps clearly do not fit the steps, code does not match them, and the review says so. They do not fit when, in the best matching, a step has no lap, misses its distance by more than 50%, or runs more than 20 s/km outside its pace zone.
- You can change the laps of the steps by hand, or reset them to the automatic matching. A lap can move to the step before or after it, so the steps stay in order. Your matching takes priority over the automatic one. It is dropped when the activity links to another session or the steps of the session change.
- You can link an activity by hand to another session of its type in the same week of the active plan, or remove its link. A manual link takes priority over an automatic link: later syncs and plan rebuilds keep it. An activity whose link you removed stays unplanned until you link it by hand. The session that it leaves can link to another activity of its day. Before you confirm, the app shows what the change does to each session and activity.
- The Activities page can show only unplanned activities, or only partial and missed sessions. A missed session shows as a row with no activity, and it does not count toward load.

### Records

- A best effort is the shortest elapsed time over a distance within one run, from the clock times of its activity file, so pauses count. Code slides a window over the samples and interpolates its end.
- Only runs with a GPS track get best efforts. A window faster than the men's world record for its distance is a glitch, and code skips it. There is no other pace filter, so older, faster times stay. You can exclude a best effort and restore it.
- Every minute, the poll finds the best efforts of up to 25 runs that have none yet, newest first. It marks a run as scanned even when the run has no best efforts. So a new run gets its best efforts a minute after it syncs, and the first deploy fills in all past runs with no extra step. The page shows how many runs are scanned until all are.
- Each record list keeps the top 10. The longest runs use Garmin's distance and duration. The most distance sums runs by the local start date in calendar weeks, months and years. The weeks start on the day that you pick in Settings, Monday by default; plan weeks still start on Monday.
- The page of a run shows its best efforts after the laps and splits. A best effort in the top 10 shows its rank, and an excluded one is marked. You exclude and restore on the Records page only. A run with no best efforts has no such section.

### Adjustments

- Code checks the triggers. Claude runs only after a trigger. The triggers are:
  - a new or changed disruption (its dates or mode). A sick entry and a niggle entry change the plan by rule, with no Claude call.
  - the weekly review, each Sunday once the last run session of the day is completed, and at 20:00 at the latest
  - a request from you
  - a change to the event or the goal
- A run does not start an adjustment by itself: a missed or partial session, or a pace or heart rate far from the target, changes no plan. One run is too sudden a cause; the weekly review reads the fitness trend over several weeks instead.
- A minor adjustment moves sessions to other days of their own week. It keeps each session's type and distance, and it applies at once. Pace targets follow the pace zones, which code updates from the most recent result with no adjustment, and from an approved next week proposal. When you approve a pending rebuild, the weeks that have started come from the active plan as it is then, so a move in the current week stays, and the rebuild replaces a move in a later week.
- You can move a session by hand to another day of its own week, from today on: drag it on the desktop Plan page, or use its Move action on the phone. Only a planned session can move. A tune-up race, a session before today, a session that a waiting proposal holds, a session on a day in a disruption and the sessions of a recovery block cannot. A move into a disruption breaks its rules when it puts a lift or a hard session into a reduced range, or any session into an off range. Your move may put the session on a day that the weekly template does not use. Every guardrail still checks the result, and a move that breaks one that the plan kept before applies only after you confirm it. A valid move applies at once, with no approval and no Claude call. The log shows it as a minor adjustment with the trigger "Your change", a trigger in the log only, and you can undo it. A move that breaks a guardrail does not apply at first: the page names each guardrail that it breaks, and you can apply the move anyway. That includes a move into a disruption, a sick day or a niggle. The reason in the log then names the guardrails. A session that you put on a sick day this way stays planned while you are sick. No other refusal can be forced. When the weekly review copies a week of a maintenance plan, the copies of the sessions that you moved go back to the days of the weekly template. A move by hand never leaves its week; after a disruption, you can carry one run into the next week (see Disruptions and health).
- Claude may also shorten a run session after today, or make a hard session an easy run. It never makes a session longer or harder, and it does not remove or add sessions. Code sets the pace zone. The volume and long run of that week's skeleton follow the sessions. When Claude makes no change, the log points to Change plan, which changes the shape of the plan, for example longer long runs.
- Code classifies each proposal. A proposal that only moves sessions inside their week is minor. Any other proposal is major. It changes weekly volume (the run distance of a week), the long run progression (the distance of a long run), or the chance of the goal (a hard session gets shorter or easy, or a change falls in a taper week or the event week). The Adjustments page and the card say which.
- A major adjustment waits for your approval and does not change the plan. Today and the Adjustments page show it with the changed sessions day by day, and the skeleton chart shows the proposed weeks. The Adjustments entry shows the number of waiting proposals.
- Approve applies exactly the changes shown. If the plan changed since, or a guardrail now fails, nothing changes and the log shows the failure. A waiting proposal ends as failed when its first changed day comes, or when another plan becomes active.
- Reject leaves the plan as it was. With a note, Claude makes one new proposal that reads the note.
- You can undo an applied or approved adjustment from the log. The undo puts each changed session, and each skeleton week that the adjustment changed, back as it was before. A session that is completed, partial or skipped since, that has a link or a hand mark, or whose day has passed, stays as it is. The guardrails check the result, as for any adjustment, but the weekly template does not block a day that a session goes back to. The undo calls no Claude.
- The log shows the undo as its own row, and the adjustment as undone. An undo cannot be undone, and neither can a weekly review.
- The app refuses an undo, says why, and changes nothing when a later adjustment or a waiting proposal changed the same sessions, the plan changed since, another plan is active, a session would go back to a day that has passed, a run would go back to a day that has another run now, or the result breaks a guardrail.
- You can ask for an adjustment in plain text, for example less load this week. Claude reads the request as a wish: it proposes moves and edits as for a trigger, the guardrails check them, and a minor result applies at once while a major one waits for your approval. When no allowed change answers the request, the plan stays as it was and the log says why. A request may hold 300 characters. One request runs at a time, with 3 tries at most. While one runs, a note on the rejected proposal of another request starts no new proposal, and the log says why.
- The app refuses a request, with no Claude call, when there is no active plan, during a recovery block, while a new plan waits for approval or a plan build runs, or with no pace zones.
- While Claude drafts, you can cancel the request. Nothing changes, and a call that has started still counts. The log shows the request text as the reason.
- The app logs every adjustment with its trigger, its reason and the sessions that changed.
- An adjustment changes the detail window first. It changes the skeleton only when that is necessary.
- The weekly review runs one time for each week, also after a restart. It runs on Sunday as soon as each run session of that day that is not skipped is completed, and at 20:00 at the latest, also on a Sunday with no run session. When the app was down on Sunday evening, it runs at the next start, one time, for the latest week. It scores the week: the sessions completed, and the run distance done against the distance planned. A review that fails leaves the plan as it was, and the log shows it. It is not tried again: the next review adds every week that has not entered. A recovery block has no weekly review.
- The weekly review makes a next week proposal: the weeks it adds to the plan and the fitness trend step, with the pace zones and predicted ranges before and after. Nothing in it applies until you approve it on the Plan page; Today and Plan show a banner while it waits. Keep current plan declines it, and the plan stays as it was. It expires, and the plan stays as it was, when the first session of the next week is completed or its day ends, or at the end of that week with no session. A review with no week to add and no trend step makes no proposal. Approve applies the weeks as the review gave them; if the plan changed since, nothing changes and the log shows the failure.
- The fitness trend reads runs from the 6 weeks up to the reviewed Sunday, and needs heart rate zones from Garmin:
  - an easy run: a run of at least 20 minutes, with an average heart rate under the floor of zone 4, that no hard session or race links. It counts its speed per heartbeat.
  - a threshold session: a hard session in the threshold zone whose matched reps hold an average heart rate in zone 4. It counts the speed of those reps, from the stored activity file.
  - A run with no average heart rate does not count.
- Code compares each run to the level of its kind when the result was run: the median of the 6 weeks up to the result's date, with at least 3 runs, else of the first 3 runs after it. A run gives the VDOT at which the middle of its zone is as much faster or slower than at the result's VDOT. The trend is the median of these VDOTs. It needs at least 6 runs over at least 3 weeks.
- The step is half of the gap from the current VDOT to the trend, at most 1 VDOT point up or down, rounded to 0.1. A step under 0.1 is no step. A new result restarts the trend from that result. These values live in the module of the trigger values.
- The Adjustments page shows the time of the next weekly review, at 20:00 at the latest.
- Every proposal passes the guardrails. An adjustment may not break a rule in a week where the plan kept that rule before. With no valid proposal after 3 tries, the plan stays as it was and the log shows the failure.
- The trigger values live in one module in code, and the Adjustments page shows them.

### Disruptions and health

- You add a disruption with a start date, an end date, a reason and a mode: reduced, the default, or off. The end date is on or after the start date, the start is today or later and within a year, a disruption lasts 28 days at most, and two disruptions do not overlap. A disruption may not hold a tune-up race or the goal event day. The reason holds 60 characters at most, and it is never sent to Claude. These limits live in one module in code, with the guardrail values.
- Code applies the mode at once, with no approval, to each planned session in the range: in reduced mode, each lifting session is skipped and each run becomes an easy run of at most 30 minutes and at most its own distance; in off mode, each run and lifting session is skipped. A completed, partial, missed, linked or marked session stays as it is, and so does a mobility session. The skeleton does not change. The form shows each change before you save, and the log shows the changes as one adjustment.
- You log sick with a start date, today or up to 7 days back, and no end date. One sick entry can be open. While it is open, code skips each session of the current day, by rule with no approval, and each missed session since its start. Later sessions stay planned until their day comes. A race stays planned. A skipped session counts neither as planned nor as missed.
- A sick entry may overlap a disruption. On its days, the sick entry wins.
- When you are well again, the sick entry ends that day. Code eases the next 7 days with no approval: each hard session becomes an easy run, and the runs add up to at most 70% of the volume of the plan week before the week that the sick entry started in. The form shows each change before you confirm. Until the 7 days end, the guardrails refuse a change that puts a hard session on them or makes their runs add up to more than that 70%. A race on them stays as it is and counts against that 70% when well again eases the runs; the guardrails do not count it. The plan then continues as it was. These values live in the module of the guardrail values.
- A plan week with a day in a disruption may hold less than its skeleton: its sessions may add up to less than its volume, and it may have no light quality session and no long run. It never holds more: the upper bound of the volume match, one hard session at most, one long run at most and every other guardrail apply to it. This holds from a sick entry's start to 7 days after its end. In a week of a sick entry or its 7 days after, a long run may be shorter than its skeleton long run.
- You log a niggle with a body part, a side (left, right or both), a severity from 1 to 10 and a start date, today or up to 28 days back. One niggle can be open for each body part and side. While it is open, code limits each planned session from today on, by rule with no approval and with no Claude call: no hills and no strides (code reads them in the run's description, and gives the run a flat description in their place), a long run of at most 75 minutes at the slow end of the easy zone, and no lifting exercise that loads the body part (a lifting session with no exercise left is skipped). From a severity of 6, it also makes each hard session an easy run and keeps each run to 45 minutes. A race, a done, linked or marked session and a mobility session stay as they are. Code applies the same limits to every later plan build, recovery block, weekly review and lift switch, and the guardrails refuse a change that breaks them. The form shows the limits and each change before you save. These values live in the module of the guardrail values.
- You can raise or lower the severity of an open niggle, or mark it resolved. A higher severity applies its limits at once. A lower severity or a resolved niggle changes no session back: later plan changes have only the limits that are left.
- While a niggle is open, a plan week may hold less than its skeleton only where the niggle's limits take it away: a long run capped at its limit may be shorter than its skeleton long run, and the week's runs, and the volume that a threshold run's share counts from, may add up to less by what the caps took: each capped run from its distance before the cap, which the plan keeps with the run and which counts only while an open niggle caps the run (a dropped run takes nothing away); the sets of its lifting sessions may add up to less by the sets of the exercises that the niggle removed, which the plan keeps with each session and which count only while an open niggle rules them out; a lifting session that the niggle skipped may be missing, but not one on a day of a disruption or a sick entry; and from a severity of 6 the week may have no light quality session. Every upper bound and every other guardrail apply to it, and it still has its long run. A lifting session that lost exercises to a niggle says how many sets it lost.
- After a disruption of 4 days or more, Claude proposes changes to the week before it, the weeks of the range and the week after it, as for a trigger, 3 tries at most. It never changes a session in the range. The proposal always waits for your approval. A rejected proposal leaves the rule changes in the range as they are.
- After a disruption ends, the plan continues from the level before it. The weekly increase limit counts from the highest week before the disruption, and the plan does not add the missed sessions by itself. If you reject Claude's proposal, the weeks after the disruption stay as planned.
- You can edit a disruption, or delete one that has not started. A delete puts back each session that the rules changed and that is still as they left it. When you approve a next week that a weekly review made short for a reduced or off disruption, the log also gets those rule changes, so its runs have an original and can be lost runs too. The runs of a plan build have none. An edit puts back the sessions from today on, then applies the new range and mode. A started disruption keeps its start date: to end it early, move its end date. An edit of the dates or the mode, and a delete, end its waiting proposal. They also end its carried run: the easy run comes back first. When a later change touched the carried run, or it is done, the app refuses them and says why.
- You can carry one run of a reduced or off disruption over: a long run or a hard session that its rules shortened or skipped. It takes the place of a planned easy run with no link, 1 to 3 days after the end of the disruption, from today on, also in the next week. The easy run takes its distance, pace zone, description and steps, and nothing else in the plan changes. The Disruptions page offers only the days that can take the run, and says why a run has none. A run cannot be carried when an activity on its day covers 80% of it, and no run goes to a day in another disruption, a sick entry or the ramp after it, to a taper week or the event week, or to a run that a waiting proposal holds. As for a move by hand, the carry may not break a guardrail that the plan kept before.
- The preview of a carry shows the run that comes in, the easy run that goes and the distance of that calendar week before and after. It warns, and does not block, when a hard session is on the day before or after a carried long run, when the week then has two long runs, or when it is more than 10% over its planned volume. The carry applies at once, with no approval and no Claude call. The log shows it as a major adjustment with the trigger "Your change", and you can undo it; then the disruption can carry a run again. As for any adjustment, you cannot undo it once another plan is active, for example after the weekly review of a maintenance plan. An edit or a delete of the disruption still ends it then.
- A carried run counts in its original week for the guardrails about a week, and on its own day for the guardrails about days. See [ADR 8](adr/0008-carried-runs.md). The weekly review scores it in the week in which it is run. Claude's adjustments do not change it. You can still move it by hand inside its week.
- Health signals are soft inputs. They cause suggestions only: a suggestion never changes the plan before you accept it.
- Code suggests an easier session when HRV is under its normal range, or resting heart rate over it, on each of the last 3 days, today included, and tomorrow holds a hard session. A day with no value, or a signal with no normal range, never causes a suggestion. Sleep, body battery, stress and steps do not cause one.
- The suggestion makes the hard session an easy run of the same distance or, when that breaks a guardrail, 30% shorter. With neither valid, there is none. It calls no Claude, and no health value is sent to Claude.
- No suggestion comes during a recovery block, on a day that a disruption rules or that a sick entry or its ramp eases, in the week of the goal event, while an open niggle rules out the hard session or has already eased it, while a new plan waits for approval or a plan build runs, or when a waiting proposal holds the session. A session gets one suggestion at most.
- Today and the Health page show the suggestion with the signals and values that caused it. Accept applies it as a major adjustment, with the same checks as an approve. The log shows it with the trigger "Health signals", a trigger in the log only, and its reason, and you can undo it. Dismiss removes it, and it does not come again for that session. It ends when its day comes. The adjustment job checks for a suggestion after each health read and each day.
- The suggestion values live with the trigger values, and the Adjustments page shows them.
- The Health page charts each health signal with its 7-day average and its normal range. A day with no value is a gap, not a zero. Weight shows in the runner's weight unit.

### Lifting

- You enter the gear of the home gym profile once and can edit it. The gym profile needs no gear list.
- Claude builds each lifting session from the exercise list and the active equipment profile.
- The gym profile allows the exercises that full gear allows, minus those that you turned down.
- A switch of one lifting session to another profile rebuilds its exercises with one small Claude call, at most 2 tries. The guardrails check it before it replaces them, and it needs no approval.
- Lifting load decreases in the peak and taper weeks of an event plan.
- Code decides heavy legs and the length of a lifting session from its exercises.
- Each exercise of a lifting session has a rest timer between its sets. You set a rest timer for each exercise group in Settings, 60 seconds by default. Claude starts from it and can change it for an exercise. A saved change applies to the lifting sessions that Claude builds after it; the planned ones keep theirs until a replan.
- In the first build, a Garmin strength activity or a manual mark completes a lifting session. A strength activity on the day of a marked lifting session links to it, so the session counts one time.
- In version 1.1, the app sends each planned lifting session to Hevy as a routine:
  - The runner enters a Hevy Pro API key in Settings. The app checks it with Hevy and stores it only when Hevy accepts it.
  - About every minute, the app sends each planned lifting session of the active plan, from today on, to Hevy as one routine. It finds a session's routine by its date, so a rebuild or a profile switch updates the same routine. It never makes a second one.
  - The app matches each exercise to a Hevy exercise template by name. When Hevy has none, it makes a custom template.
  - Each exercise of a routine carries its rest timer, so Hevy times the rest between its sets.
  - Hevy cannot delete a routine. A removed session's routine is renamed "not in the plan" and reused for a later session.
  - The app sends at most 30 new routines and 15 updates in 5 minutes, below Hevy's limits of 40 and 20. A failed send shows its reason and retries after 5 minutes.
  - About every 30 minutes, the app reads the completed Hevy workouts since its last read, with their edits and deletions. Hevy webhooks need a public address, so the app does not use them. A failed read changes nothing and shows its reason in Settings.
  - A Hevy workout links to the lifting session of its routine when it falls in the same plan week. Otherwise it links as a strength activity does: same date, nearest duration. Its date is the server's local date of its start. A deleted workout loses its link.
  - When a Hevy workout and a Garmin strength activity of the same time both record a lifting session, both link to it, and the session counts one time.
  - The lifting session page shows the planned and the done sets of each exercise.
  - When every planned set of an exercise was done at its planned load, the later planned lifting sessions with the same exercise and equipment profile never hold a lower load for it. Code raises the load of an exercise, with no adjustment and no Claude call, as it updates the pace zones. It never lowers one. The link job applies the rule every minute, so a rebuild that writes a lower load is raised again.
  - Send again now sends the routine of a lifting session at once.

## Testing decisions

Tests use three seams. Each test uses recorded or fixed data and makes no network call.

1. The guardrail validator. Input: a plan or a proposal. Output: accept, or a list of failures.
2. The link function. Input: sessions and activities. Output: links and session states.
3. The Garmin, Hevy and Claude adapters. Each has a fake that replays recorded responses. The Hevy adapter tests use bodies made from Hevy's OpenAPI document until real responses are recorded.

Tests for the plan flow use the fake Claude adapter with fixed proposals, valid and invalid.

## Out of scope

- Workouts sent to the watch. This is a later option.
- Notifications outside the app.
- More than one user.
- Strava.
- Noom and other nutrition data. We did not check if Noom has an API.

## Phases

1. Setup, Garmin sync and the activity list.
2. Event plan and maintenance plan generation with guardrails.
3. Links and session states.
4. Triggers, adjustments and the approval step.
5. Disruptions, sick entries and niggle entries.
6. Health signals and suggestions.
7. Version 1.1: Hevy routines and Hevy workouts.

## Open questions

- The Hevy Pro price. Hevy's own pages did not confirm it.
- If Garmin returns BMI with weight for this account.
- The rate limits of the Garmin Personal API. Garmin does not publish them.
