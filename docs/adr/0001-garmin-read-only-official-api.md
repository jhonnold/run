# 1. Read Garmin through the official Personal API only

Date: 2026-11-28

Garmin's official Personal API is read-only. To send a workout to the watch, the app would need Garmin's private endpoints and a stored account password, and those endpoints can break without notice. We use the official API for all Garmin data and do not send workouts to the watch. A plan session shows in the app, and you start the run on the watch yourself.
