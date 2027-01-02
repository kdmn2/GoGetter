# GoGetter

A self-hosted web app that downloads your GOG games with
[lgogdownloader](https://github.com/Sude-/lgogdownloader) and keeps them up to date.

- Search and filter your whole library, tag games, add notes and save searches.
- Pick games to watch, and get them checked every few hours.
- Download updates for one game or all of them, with a queue you can pause and reorder.
- Choose from several color themes and icons.
- Record how each game runs on Linux, and find the ones you haven't tried.
- Find the games you own on Steam on GOG, with prices, without a Steam key.
- Compare with Steam: which of your games it sells too, and which GOG games you're missing that it doesn't sell.
- Verify files against GOG's checksums, by hand or a few games every night, and repair or clean up old versions.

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

## Finding damaged files

Turn on **Check a few games every night** under Settings, Checking your files. GoGetter then works through your
downloaded games, longest unchecked first, and compares each with GOG's checksums. You're notified about damage;
nothing is changed until you choose Repair.

- It reads every file, so it wakes the disks they're on. Choose the hour and the number of games to suit.
- Only complete, up-to-date games are checked, because GOG has checksums for current files only.
- A round starts within four hours of the set time. If the container is off then, that night is skipped.

## Linux status

Each game can be marked as Works, Needs work, Ported or Doesn't work, on its own screen or for a whole selection.
These are your own verdicts; a link searches ProtonDB for other people's. The saved search **To try on Linux** lists
downloaded games that GOG offers only for Windows and that you haven't marked.

## Your Steam games on GOG

Open **Steam** to see which games you own on Steam are sold on GOG, with GOG's price and discount, leaving out the ones
you already have there. No Steam key is needed and your profile can stay private: the page links to a list Steam shows
only to you, and you copy and paste it. Your browser picks out the numbers of your games and sends only those to GoGetter.

Games are matched through GOG's cross-store database, then by title. Games GOG sells only inside a pack are shown with
that pack. Remove a wrong match with one click. Prices are read once a day. To add games you bought on Steam later,
paste the list again.

## Comparing with Steam

Open **Steam**, then **GOG's catalogue**, set your country and choose **Start comparing**. No Steam account is needed. You get:

- **Your GOG games** split into sold on Steam too, listed but not for sale (withdrawn, unreleased, or not sold in your
  country), and not found. Each group opens in the library, where `steam:` filters combine with the others.
- **On GOG, not on Steam, and not in your library**: games Steam doesn't sell that you may want to buy on GOG.

Games are matched through GOG's own cross-store database, then by exact title on Steam. Games Steam sells
only inside a collection, or in another edition, count as sold. One sold under a different name can still be listed as
not found; correct it with one click. The first comparison covers about 6,000 games and
can take half an hour. After that, new games are added weekly and results are refreshed monthly.

## Search

Words match titles, studios, series and tags. Filters can be combined, negated with `-`, and given several
values with commas. Any search can be saved.

```
genre:strategy year:1998..2004 -status:none
platform:linux size:<2gb rating:>=4.5 sort:rating
platform:windows-only status:downloaded
tag:"co-op nights",finished has:old
is:watched updated:<7d
platform:windows-only linux:untried,needs-work
file:soundtrack
```

`platform:windows-only` finds games GOG offers for neither Linux nor Mac, whatever your download settings are.

Filters: `status platform linux steam lang genre theme feature tag dev pub series title file note size disk year rating dlc
added updated verified is has sort`. Press `/` to jump to the search box.

## Good to know

- One lgogdownloader process runs at a time, since they share a GOG session. Checks due during a long
  download run right after the current game.
- Verify compares files with GOG's checksums. GOG has none for extras, so those are compared with a checksum
  made when they were downloaded.
- Genres, artwork and ratings come from GOG's public catalogue; only product numbers are sent. The Steam
  comparison is off until you start it. It also sends Steam the titles GOG couldn't match, including yours.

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
