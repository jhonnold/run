# run

A personal training app for one runner. It builds a running and lifting plan for an event and a goal time, reads activities from Garmin, and adjusts the plan to what you did.

The app is a walking skeleton: a FastAPI backend with SQLite and a React single-page app. The page shows the health of the backend.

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
```

The backend applies the database migrations when it starts. To apply them by hand, run `uv run alembic upgrade head`.

## Production

```sh
npm run build
RUN_WEB_DIR=web/dist uv run uvicorn --factory run_app.app:build_app
```

The backend serves the built app at `/` and the API at `/api`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `RUN_DATABASE_URL` | `sqlite:///data/run.db` | SQLAlchemy URL of the database |
| `RUN_WEB_DIR` | not set | Directory of the built app. If not set, the backend serves the API only. |
