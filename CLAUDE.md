# GoGetter

Self-hosted web app that searches, downloads and updates a GOG library by driving
[lgogdownloader](https://github.com/Sude-/lgogdownloader). Ships as one Docker container.
User documentation is in `README.md`.

## Testing and deployment

- **The owner tests on their Unraid NAS, not on the development machine.** Don't start containers, the demo
  server or test runs on the development machine unless asked.
- Pushing to `main` runs `.github/workflows/build.yml`: pytest and the search tests, then a build that
  publishes `ghcr.io/kdmn2/gogetter:latest` (and `sha-…`; a `v1.2.3` tag also publishes `1.2.3`). A failed
  test blocks the image. Check the run with `gh run list` and `gh run view --log-failed`.
- Pushing any other branch runs `.github/workflows/preview.yml`: the same tests, then `tests/preview.cjs` clicks
  through the demo and saves screenshots (`gh run download <id> -n screenshots`). Use it to see UI changes
  before merging; nothing is published.
- The NAS picks up a new image through Docker, Check for Updates. A pushed change isn't live there until then.
- The commands CI runs:

  ```bash
  python -m pytest -q                       # one test: -k name
  node --test tests/search.test.mjs
  ```

## Never publish

This repository is public. `config/` holds the GOG session (`cookies.txt`, `galaxy_tokens.json`) and the
library database; `downloads/` and `data/` are also ignored. Never commit them, and keep LAN addresses,
personal paths and email addresses out of code, docs and commits.

## Layout

| Path | Purpose |
|---|---|
| `app/main.py` | FastAPI routes, request guard (JSON only, same origin, password), startup |
| `app/jobs.py` | Queue, worker thread, scheduler, all job types, webhooks |
| `app/lgog.py` | Runs lgogdownloader, parses its output, protects the session files |
| `app/login.py` | Drives its interactive sign-in through a pseudo-terminal |
| `app/library.py` | What GOG offers versus what is on disk: paths, selection, status, deletion |
| `app/settings.py` | Defaults and validation; writes lgogdownloader's `config.cfg` and `blacklist.txt` |
| `app/metadata.py` | Artwork, genres and ratings from GOG's public API |
| `app/steam.py` | Compares GOG's catalogue and the library with Steam (own thread, no lgogdownloader) |
| `app/steamlib.py` | The user's Steam games on GOG: pasted list, matching, daily GOG prices |
| `app/db.py`, `bus.py`, `auth.py`, `config.py` | SQLite, live updates (SSE), password, paths and environment |
| `app/static/` | UI: Preact + htm as plain ES modules, no build step; `js/search.js` is the query language |
| `demo/` | Simulated lgogdownloader and sample catalogue, for demo mode **and** the tests |
| `unraid/` | Unraid template and icon |
| `Dockerfile`, `entrypoint.sh` | Builds lgogdownloader from its tag; runs the app as `PUID:PGID` |

## lgogdownloader traps

The code is shaped by these. Check them before simplifying anything.

- A failed login check deletes its cookies, even on a network blip. Every run is preceded by
  `--check-login-status`, and the session files are backed up and restored.
- Only one process may run at a time, because they share the session (`lgog.run_lock`).
- Downloads exit 0 even when they fail. Success is judged by looking at the disk.
- GOG's API rounds sizes to whole MiB. Compare with the XML `total_size`, or allow a tolerance.
- GOG clears its "updated" flags once details are read, so `--list games --exclude d` runs before
  `--update-cache`.
- `--limit-rate` applies per thread; the setting is divided by the thread count.
- The cache doesn't contain local paths, so `library.py` repeats the path templates in Python. If
  `LGOG_VERSION` in the `Dockerfile` changes, recheck templates, output parsing (`lgog.py`), login prompts
  (`login.py`) and the simulator.

## Behaviour to keep

- Nothing downloads by itself unless automatic downloads are on. The first library load never counts
  games as newly bought, or turning on that setting would fetch everything.
- The scheduler ticks every 30 seconds, and a first load of about 400 games takes several minutes. Don't queue
  a check while one is queued or running.
- Old installers are kept until the user deletes them; GOG doesn't offer old versions.
- Deletion only accepts files that `library.inspect()` attributes to that game, inside `/downloads`.
- Nightly file checks are off by default (they wake the disks) and take only `current` games: GOG has checksums for
  current files only, so an outdated game would look damaged.
- Steam comparison: GOG's gamesdb has no Steam number for about 11% of games that mostly are on Steam, so never treat a
  missing match as "not on Steam" before the title search. A match may be withdrawn; Steam's GetItems decides that.
  Old games sold only inside a collection have item type 4 and no purchase option. Raise `MATCHING` when matching changes.
  It's opt-in because titles are sent to Steam. A user's correction (`steam.manual`) always wins.
- Your Steam games (`steamlib.py`): Steam lists owned games only to a signed-in browser, hence the pasted page. Only the numbers
  in `rgOwnedApps` may leave the browser. GOG often lists the single game as unavailable and sells a pack (BioShock), so
  packs are looked up too. Old collection-only games have Steam's DLC type; gamesdb's own type decides those.
- "No matching files" (`unavailable`) means the platform, language or content settings exclude every file. It
  isn't an error.
- `config.ensure_dirs()` renames `keepsake.db`, from the app's first name, to `gogetter.db`. Keep it.
- New database columns need a migration in `db.py`; users have existing databases.

## Conventions

- Python: standard library first; dependencies are only FastAPI, Uvicorn and Pillow. Raise `ValueError` with a
  sentence the user can act on, and it becomes a 400 shown in the UI.
- Themes are the `[data-theme]` blocks at the top of `style.css`; each sets every name. Never hardcode a colour.
  `--go` is reserved for "there is something to download" (and the main button). The only typeface is Archivo.
- A new theme also goes in `THEMES` in `js/look.js`. A new icon is `app/static/icons/<id>.svg` plus `ICONS`. The
  look is kept per browser in localStorage. The first `ICONS` entry is the default; keep
  `index.html` and `unraid/icon.png` (a 512 px render of it) in step.
- Settings are a draft in `store.js` (`editSettings`, `saveSettings`, `discardSettings`); nothing reaches the
  server until Save. Number, time and text fields there use `Field`, which Save validates.
- UI text: sentence case, plain verbs, and say what to do next when something fails.
- The page's Content-Security-Policy allows only its own origin: no CDNs, remote fonts or remote images.
- Every behaviour change gets a test in `tests/`. If real lgogdownloader output differs from the simulator, fix
  `demo/fake_lgogdownloader.py` too.
- A new container setting goes in the `README.md` table, `docker-compose.yml` if common, and
  `unraid/gogetter.xml`.
