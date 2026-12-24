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
npm run preview # screenshots of a seeded app with fakes; options in web/e2e/preview.ts
```

`npm run e2e` is not part of `npm run check` or CI. It needs a Chromium for Playwright: run `npx -w web playwright install chromium` once.

The backend applies the database migrations when it starts. To apply them by hand, run `uv run alembic upgrade head`.

## Production

```sh
npm run build
RUN_WEB_DIR=web/dist uv run uvicorn --factory run_app.app:build_app
```

The backend serves the built app at `/` and the API at `/api`. A path outside `/api` with no file extension gets the app's `index.html`, so a reload of any page of the app works.

### Container

The image holds the backend, the built app and the Claude CLI that the Agent SDK bundles. `compose.yml` builds and starts it with one command:

```sh
docker compose up -d --build
curl -fsS localhost:8000/api/health   # {"status":"ok","schema_revision":"…"}
```

The app answers on `127.0.0.1:8000` (`RUN_PORT` changes the port). The container runs as the user `run` (UID 1000).

- **Data.** The volume `run-data` is mounted at `/data`. It holds the database (`run.db`), the Garmin token cache (`garmin-token.json`) and the working directory of Claude calls (`claude/`). The data stays when the container is removed and created again (`docker compose down`, then `up`). `docker compose down -v` deletes the volume and all of the data, and also the Claude login when it is in the default volume `claude-login`.
- **Migrations.** The app applies the database migrations when it starts. No separate step is necessary.
- **Upgrade.** `git pull`, then `docker compose up -d --build`.
- **Versions.** The compose file needs Docker Engine 25 or later and Docker Compose 2.24 or later.
- **Health and logs.** The container is healthy while `/api/health` answers 200, which needs a readable database. `docker compose ps` shows the health, and `docker compose logs -f app` shows the log. Docker keeps 3 log files of 10 MB.
- **Time zone.** The weekly review runs on Sunday at 20:00 in the server's local time. The container runs in UTC unless you set `TZ`, for example `TZ=America/Chicago`.
- **Keys.** The Garmin key and the Hevy key are entered in Settings and kept in the database, so neither is an environment variable.
- **First start.** The weekly review job is on by default. At the first start it acts on the real database: it may extend or roll the active plan and call Claude. Set `RUN_WEEKLY_REVIEW_JOB=0` to try the image on a copy of the data first.

Settings go in an optional `.env` file next to `compose.yml`, one `NAME=value` per line. Compose reads `RUN_PORT`, `RUN_CLAUDE_LOGIN`, `RUN_IMAGE_TAG` and `TZ` from it or from the shell. The app's `RUN_*` variables reach the container only through `.env`. Leave out a variable to keep its default: an empty value is not the default. `.env` is ignored by git. `.env.example` lists the settings, all commented out: `cp .env.example .env`, then uncomment what you change.

#### Claude login

The app calls Claude through the CLI in the image, with the login in `/claude` (`CLAUDE_CONFIG_DIR`). By default that is the named volume `claude-login`. To keep the login in a host directory instead, create the directory, set `RUN_CLAUDE_LOGIN` to its path and give it to the user `run` (the first command below). A directory that Docker creates belongs to root, and the CLI cannot write to it. Do not share the directory with another Claude CLI: a refresh by one of them can end the login of the other.

```sh
docker compose run --rm --user root app chown run:run /claude   # only for a host directory
docker compose run --rm app claude auth login     # open the link it prints and paste the code back
docker compose exec app claude auth status --json
```

`claude auth login` uses the Claude subscription by default; `--console` uses an Anthropic Console account. Settings in the app shows whether the CLI is logged in. To try the app with no login, set `RUN_PROPOSER=fake`.

### Variables

| Variable                  | Default                  | Purpose                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| ------------------------- | ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `RUN_DATABASE_URL`        | `sqlite:///data/run.db`  | SQLAlchemy URL of the database. The image sets `sqlite:////data/run.db`.                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `RUN_WEB_DIR`             | not set                  | Directory of the built app. If not set, the backend serves the API only. The image sets `/app/web`.                                                                                                                                                                                                                                                                                                                                                                                                           |
| `RUN_GARMIN_TOKEN_CACHE`  | `data/garmin-token.json` | The file where the app caches its Garmin session. The image sets `/data/garmin-token.json`.                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `RUN_GARMIN_SYNC_MINUTES` | `30`                     | Minutes between two syncs with Garmin. The same poll reads the health signals every 6 hours, after the activities. `0` turns the sync job off and stops both reads; Sync now still works.                                                                                                                                                                                                                                                                                                                     |
| `RUN_LINK_JOB`            | `1`                      | `0` stops the job that links activities to sessions at startup and every minute.                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `RUN_ADJUST_JOB`          | `1`                      | `0` stops the job that checks the triggers of an adjustment after each sync and each morning, and the health suggestions after each health read and each day.                                                                                                                                                                                                                                                                                                                                                 |
| `RUN_HEVY_SEND`           | `on`                     | `off` stops sending the lifting sessions to Hevy.                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `RUN_HEVY_SEND_SECONDS`   | `60`                     | Seconds between two sends to Hevy, at least 1. The end-to-end tests use 1.                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `RUN_HEVY_READ`           | `on`                     | `off` stops reading the completed Hevy workouts.                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `RUN_HEVY_READ_SECONDS`   | `1800`                   | Seconds between two reads of the Hevy workouts, at least 1. A rejected key or a rate limit also pauses the reads for 5 minutes.                                                                                                                                                                                                                                                                                                                                                                               |
| `RUN_HEVY`                | `real`                   | `fake` puts an in-memory Hevy in place of Hevy's API. Only the end-to-end tests use it: a key that starts with `e2e-` is a Hevy Pro key, and any other key is rejected. With `fake` nothing is sent to Hevy, but the lifting sessions still show as sent, so use it only for tests.                                                                                                                                                                                                                           |
| `RUN_HEVY_FAKE_FILE`      | not set                  | With `RUN_HEVY=fake`, the file where the fake Hevy writes its routines, for the end-to-end tests to read.                                                                                                                                                                                                                                                                                                                                                                                                     |
| `RUN_HEVY_FAKE_WORKOUTS`  | not set                  | Test only. With `RUN_HEVY=fake`, `today` makes the fake Hevy give today's first routine back as a finished Hevy workout, for the end-to-end tests.                                                                                                                                                                                                                                                                                                                                                            |
| `RUN_RECOVERY_JOB`        | `1`                      | `0` stops the job that checks every minute whether a goal event or a recovery block has passed. With it off, no recovery block or maintenance plan after it starts on its own.                                                                                                                                                                                                                                                                                                                                |
| `RUN_WEEKLY_REVIEW_JOB`   | `1`                      | `0` stops the weekly review, which runs at startup and then checks every minute whether the review of the latest Sunday 20:00 is due. With it off, the detail window of an event plan stops moving and a maintenance plan stops rolling forward. It is on by default: at the first start it reviews the latest week of the database, so it may extend or roll the active plan and call Claude up to 3 times. Sunday 20:00 is the server's local time: set `TZ`, because a container with no `TZ` runs in UTC. |
| `RUN_PROPOSER`            | `claude`                 | What proposes plans and adjustments. `fake`, `fake-retry` and `fake-slow` call no one and are for tests only. `fake-slow` answers each adjustment after 3 seconds, so the end-to-end tests can cancel a request while it drafts.                                                                                                                                                                                                                                                                              |
| `RUN_CLAUDE_CLI`          | `claude`                 | The Claude CLI that builds plans and checks the login. The image sets `/usr/local/bin/claude`, the CLI of the Agent SDK.                                                                                                                                                                                                                                                                                                                                                                                      |
| `RUN_CLAUDE_MODEL`        | not set                  | The model of Claude calls. If not set, the CLI chooses.                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `RUN_CLAUDE_DIR`          | `data/claude`            | The working directory of Claude calls, a folder with no project files for the CLI to read. The image sets `/data/claude`.                                                                                                                                                                                                                                                                                                                                                                                     |
| `CLAUDE_CONFIG_DIR`       | `/claude` in the image   | Where the Claude CLI keeps its login. Read by the CLI, not by the app.                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `TZ`                      | `UTC` in `compose.yml`   | The time zone of the container, which sets when Sunday 20:00 is.                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `RUN_PORT`                | `8000`                   | Compose only: the port on `127.0.0.1` where the app answers.                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `RUN_CLAUDE_LOGIN`        | `claude-login`           | Compose only: what is mounted at `/claude`. The default is the named volume `claude-login`; a path (absolute or starting with `./`) is a host directory.                                                                                                                                                                                                                                                                                                                                                      |
| `RUN_IMAGE_TAG`           | `local`                  | Compose only: the tag of the image, `run:<tag>`.                                                                                                                                                                                                                                                                                                                                                                                                                                                              |

The Hevy key is entered in Settings and stored in the database, as the Garmin key is, so it needs no variable. With a key, the app sends each planned lifting session of the active plan, from today on, to Hevy as a routine in the folder RUN. A key for another Hevy account sends every routine again; the routines stay in the old account. With a key, the app also reads completed Hevy workouts about every 30 minutes and links them. A key for another Hevy account forgets the workouts of the old one.
