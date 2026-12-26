# GoGetter

A self-hosted web app that downloads your GOG games with
[lgogdownloader](https://github.com/Sude-/lgogdownloader) and keeps them up to date.

- Search and filter your whole library, tag games, add notes and save searches.
- Pick games to watch, and get them checked every few hours.
- Download updates for one game or all of them, with a queue you can pause and reorder.
- Choose from several color themes and icons.
- Verify files against GOG's checksums, and repair or clean up old versions.

GoGetter is not affiliated with GOG.

## Install on Unraid

1. Open the Unraid terminal and fetch the template:

   ```bash
   wget -O /boot/config/plugins/dockerMan/templates-user/my-GoGetter.xml https://raw.githubusercontent.com/kdmn2/GoGetter/main/unraid/gogetter.xml
   ```

2. In the web UI, go to **Docker**, **Add Container**, and choose **GoGetter** under *Template*.
3. Check the **Games** folder and the port, set a **Password** if you want one, and press **Apply**.
4. Click the GoGetter icon, choose **WebUI**, and sign in to GOG.

To update later, use **Check for Updates** on the Docker page.

## Install with Docker

```bash
docker run -d --name gogetter --restart unless-stopped -p 8095:8080 -e PUID=$(id -u) -e PGID=$(id -g) -e TZ=Europe/Warsaw -v "$PWD/config:/config" -v /path/to/games:/downloads ghcr.io/kdmn2/gogetter
```

Open `http://<this machine's LAN address>:8095` and sign in to GOG. There is also a
[docker-compose.yml](docker-compose.yml). The image is for 64-bit Intel and AMD machines.

**Look around first, without a GOG account:** demo mode uses sample data and a simulated downloader.

```bash
docker run --rm -p 8096:8080 -e DEMO=1 ghcr.io/kdmn2/gogetter
```

## Options

| Variable | Default | |
|---|---|---|
| `PUID`, `PGID` | `1000` | Owner of the downloaded files |
| `UMASK` | `022` | Permissions of new files |
| `TZ` | UTC | Time zone for download hours |
| `APP_PASSWORD` | none | Asks for this password. **Set it if anyone else can reach the port.** |
| `PORT` | `8080` | Port inside the container |
| `DEMO` | off | Sample library, never contacts your account |

`/config` holds the database, your GOG session and artwork, so keep it private. `/downloads` holds the games.

### Already use lgogdownloader?

Mount your existing games folder as `/downloads`. Files are recognised if the folder layout matches
(Settings, Folders). To reuse your sign-in, copy `cookies.txt` and `galaxy_tokens.json` from
`~/.config/lgogdownloader/` to `config/lgogdownloader/` before starting.

## Keeping games up to date

- **The whole library** is checked every day by default (Settings, Staying up to date).
- **Watched games** are checked on their own, every 6 hours by default. Open a game and choose Watch, or
  select several in the library. Only those games are asked about, so it's quick.
- Checks only *tell* you about updates unless you turn on automatic downloads, for everything or per game.
- The previous installer is kept until you delete it, because GOG doesn't offer old versions.

## Search

Words match titles, studios, series and tags. Filters can be combined, negated with `-`, and given several
values with commas. Any search can be saved.

```
genre:strategy year:1998..2004 -status:none
platform:linux size:<2gb rating:>=4.5 sort:rating
platform:windows-only status:downloaded
tag:"co-op nights",finished has:old
is:watched updated:<7d
file:soundtrack
```

`platform:windows-only` finds games GOG offers for neither Linux nor Mac, whatever your download settings are.

Filters: `status platform lang genre theme feature tag dev pub series title file note size disk year rating dlc
added updated is has sort`. Press `/` to jump to the search box.

## Good to know

- One lgogdownloader process runs at a time, since they share a GOG session. Checks due during a long
  download run right after the current game.
- Verify compares files with GOG's checksums. GOG has none for extras, so those are compared with a checksum
  made when they were downloaded.
- Genres, artwork and ratings come from GOG's public catalogue; only product numbers are sent.

## Development

Notes on how it works are in [CLAUDE.md](CLAUDE.md).

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest httpx && .venv/bin/python -m pytest -q
```

```bash
node --test tests/search.test.mjs
```

Every push to `main` runs both on GitHub and publishes `ghcr.io/kdmn2/gogetter:latest`.

`run-demo.sh` starts the app without Docker. The UI in `app/static` has no build step.
Font: Archivo (SIL Open Font License).
