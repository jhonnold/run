# run

This is a self-hosted training app for one runner: a FastAPI backend with SQLite serves a React single-page app.

Use uv for Python and npm for the web app. The Node version is in `.node-version`.

## Checking your work

`npm run check` is the single gate: lint, format checks, strict type checks and all tests for both sides. CI runs the same command, so it should pass before you commit. `npm run format` applies the formatters, and `npm run dev` starts the backend and the app together.

In a shell that is not interactive, `node` can be the system's old version, and the checks then fail to start. Put nodenv first: `export PATH="$HOME/.nodenv/shims:$PATH"`.

To look at a UI change, run `npm run preview -- [path...]`. It builds the app, starts it on a free port with a temporary seeded database, and saves screenshots of each path at 1440 and 390 px. Nothing real is called: the proposer and Hevy are fakes, and the background jobs are off.

- `--seed seed_hand.py` adds a seed from `web/e2e` (a plan, a sick entry, health signals). `--out DIR` says where the screenshots go.
- `--serve` keeps the app running until Ctrl-C.
- `web/e2e/preview.ts` lists the other options.

## Words

Use the terms of `GLOSSARY.md` in code, documents and the interface.

## Code rules

- Avoid circular imports at all costs. No Python linter checks for them, so review for them.
- Update an existing unit test before you create a new one.
- Avoid `Any`, including `dict[str, Any]`, which linters often miss.
- Use three layers: interface (endpoints) → managers (interaction across modules, apart from shared utilities) → adapters (external services, disk I/O, databases).
- Only internal models flow within managers. Request and response schemas and external client models stay in the interface and the adapters, which translate at the boundary.
- Use typed models at layer boundaries, never raw dicts.
- Inject dependencies through constructors or FastAPI `Depends`, never at import time.
- Managers take adapters as `Protocol` types.
- Adapters raise domain exceptions, never library or HTTP client ones. Managers translate them, and only the interface maps them to HTTP status codes.
- In tests, fake adapters at the `Protocol` boundary. Do not patch internals.
- A schema change is a new Alembic revision. Do not edit a revision that has run.
- A table of records from an outside source has a surrogate `id` primary key and a unique key from the source, for example the Garmin id. The adapter upserts by loading the rows for those keys, then updating or adding ORM rows. Do not build dicts of column values.

## Commits

Use conventional commits, for example `feat:`, `fix:`, `test:`, `docs:`, `build:`, `ci:`, `refactor:`, `chore:`.

## Further reading

- Before you start a ticket, read `docs/spec.md` and the decision records in `docs/adr/`.
- For colors, type and page layouts in UI work, see the [design](https://claude.ai/artifact/7ra1mD1QZzHb6ubv7KvPki).
