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

| Variable | Default | Purpose |
| --- | --- | --- |
| `RUN_DATABASE_URL` | `sqlite:///data/run.db` | SQLAlchemy URL of the database |
| `RUN_WEB_DIR` | not set | Directory of the built app. If not set, the backend serves the API only. |
