# run

A personal training app for one runner. It builds a running and lifting plan for an event and a goal time, reads activities from Garmin, and adjusts the plan to what you did.

The app is an early build: a FastAPI backend with SQLite and a React single-page app. It has the navigation for its seven pages (tabs and a menu on a phone, a side navigation on a desktop). Each page is a placeholder, and Today shows the health of the backend.

- [Specification](docs/spec.md)
- [Glossary](GLOSSARY.md)
- [Decision records](docs/adr/)

## Development

You need [uv](https://docs.astral.sh/uv/) and the Node version in `.node-version` (for example through nodenv: `nodenv install`).

```sh
uv sync
npm install
npm run dev     # backend on :8000 and the app on :5173
npm run check   # lint, type checks and all tests (CI runs the same)
npm run format  # apply the formatters and the safe lint fixes
npm run e2e     # build the app and run the browser tests against the backend
```

`npm run e2e` is not part of `npm run check` or CI. It needs a Chromium for Playwright: run `npx -w web playwright install chromium` once.

The backend applies the database migrations when it starts. To apply them by hand, run `uv run alembic upgrade head`.

## Production

```sh
npm run build
RUN_WEB_DIR=web/dist uv run uvicorn --factory run_app.app:build_app
```

The backend serves the built app at `/` and the API at `/api`. A path outside `/api` with no file extension gets the app's `index.html`, so a reload of any page of the app works.

| Variable                | Default                 | Purpose                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| ----------------------- | ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `RUN_DATABASE_URL`      | `sqlite:///data/run.db` | SQLAlchemy URL of the database                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `RUN_WEB_DIR`           | not set                 | Directory of the built app. If not set, the backend serves the API only.                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `RUN_HEVY_SEND`         | `on`                    | `off` stops sending the lifting sessions to Hevy.                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `RUN_HEVY_SEND_SECONDS` | `60`                    | Seconds between two sends to Hevy, at least 1. The end-to-end tests use 1.                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `RUN_HEVY`              | `real`                  | `fake` puts an in-memory Hevy in place of Hevy's API. Only the end-to-end tests use it: a key that starts with `e2e-` is a Hevy Pro key, and any other key is rejected. With `fake` nothing is sent to Hevy, but the lifting sessions still show as sent, so use it only for tests.                                                                                                                                                                                                                           |
| `RUN_HEVY_FAKE_FILE`    | not set                 | With `RUN_HEVY=fake`, the file where the fake Hevy writes its routines, for the end-to-end tests to read.                                                                                                                                                                                                                                                                                                                                                                                                     |
| `RUN_RECOVERY_JOB`      | `1`                     | `0` stops the job that checks every minute whether a goal event or a recovery block has passed. With it off, no recovery block or maintenance plan after it starts on its own.                                                                                                                                                                                                                                                                                                                                |
| `RUN_WEEKLY_REVIEW_JOB` | `1`                     | `0` stops the weekly review, which runs at startup and then checks every minute whether the review of the latest Sunday 20:00 is due. With it off, the detail window of an event plan stops moving and a maintenance plan stops rolling forward. It is on by default: at the first start it reviews the latest week of the database, so it may extend or roll the active plan and call Claude up to 3 times. Sunday 20:00 is the server's local time: set `TZ`, because a container with no `TZ` runs in UTC. |
| `RUN_PROPOSER`          | `claude`                | What proposes plans and adjustments. `fake`, `fake-retry` and `fake-slow` call no one and are for tests only. `fake-slow` answers each adjustment after 3 seconds, so the end-to-end tests can cancel a request while it drafts.                                                                                                                                                                                                                                                                              |

The Hevy key is entered in Settings and stored in the database, as the Garmin key is, so it needs no variable. With a key, the app sends each planned lifting session of the active plan, from today on, to Hevy as a routine in the folder RUN. A key for another Hevy account sends every routine again; the routines stay in the old account.
