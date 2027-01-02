import { html, useEffect, useState } from "../vendor/preact-htm.js";
import { bulk } from "./library.js";
import { ICONS, THEMES } from "./look.js";
import { api, attempt, discardSettings, editSettings, loadState, saveSettings, set, settingsNow, store, toast, useStore } from "./store.js";
import { SignIn } from "./signin.js";
import { ago, Bar, bytes, confirmAction, Dialog, FilterEditor, Icon, plural, Switch, when } from "./ui.js";
import { Wall } from "./wall.js";

const JOB = { refresh: "Check library", watch: "Check watched games", refresh_game: "Refresh details", download: "Download", files: "Download chosen files", verify: "Verify", repair: "Repair" };
const jobTitle = (j) => (j.type === "refresh" ? "Checking GOG for updates" : j.title);
export function progressText(j) {
  const p = j.progress;
  if (!p) return "Starting";
  if (p.bytes_total) return `${bytes(p.bytes_done)} of ${bytes(p.bytes_total)}${p.rate ? `, ${bytes(p.rate)}/s` : ""}${eta(p)}`;
  if (p.step) return `${p.step.label}${p.step.total ? ` ${p.step.done} of ${p.step.total}` : ""}`;
  return "Working";
}
function eta(p) {
  if (!p.rate || p.bytes_done >= p.bytes_total) return "";
  const s = (p.bytes_total - p.bytes_done) / p.rate;
  return s > 86400 ? ", more than a day left" : s > 3600 ? `, ${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min left` : s > 60 ? `, ${Math.round(s / 60)} min left` : ", under a minute left";
}
export const fraction = (j) => { const p = j.progress; return p?.bytes_total ? [p.bytes_done, p.bytes_total] : p?.step?.total ? [p.step.done, p.step.total] : [0, 1]; };

export function Downloads() {
  const { jobs, state } = useStore();
  const [log, setLog] = useState(null);
  const [drag, setDrag] = useState(null);
  const running = jobs.active.find((j) => j.state === "running"), queued = jobs.active.filter((j) => j.state === "queued");
  const post = (path, body = {}) => attempt(() => api(`jobs/${path}`, body));
  const move = (i, d) => { const rest = queued.filter((_, k) => k !== i); post(`${queued[i].id}/move`, { before: rest[i + d]?.id ?? null }); };
  const showLog = (j) => attempt(async () => setLog({ job: j, text: await api(`jobs/${j.id}/log`) }));
  return html`<main class="page"><header class="page-head"><h1>Downloads</h1><div class="row">
      <button class=${jobs.paused ? "primary" : ""} onClick=${() => post("pause", { paused: !jobs.paused })}><${Icon} name=${jobs.paused ? "play" : "pause"} /> ${jobs.paused ? "Resume downloads" : "Pause downloads"}</button></div></header>
    ${jobs.paused && html`<p class="notice">Downloads are paused. Unfinished files are kept and continue where they stopped.</p>`}
    ${jobs.waiting_for_window && html`<p class="notice">Automatic downloads wait until ${state.settings.window_start}. Downloads you start yourself run right away.</p>`}
    ${running && html`<section class="running"><header><div><h2>${running.slug ? html`<a href=${`#/game/${running.slug}`}>${jobTitle(running)}</a>` : jobTitle(running)}</h2><p role="status">${progressText(running)}</p></div>
        <div class="row"><button onClick=${() => showLog(running)}>Show log</button><button onClick=${() => post(`${running.id}/cancel`)}>Cancel</button></div></header>
      <${Bar} value=${fraction(running)[0]} total=${fraction(running)[1]} label="Overall progress" />
      <ul class="threads">${(running.progress?.files || []).map((f) => html`<li key=${f.id}><span>${f.file}</span><span>${f.total ? `${Math.floor((f.done / f.total) * 100)}%` : ""}</span><${Bar} value=${f.done} total=${f.total} label=${f.file} /></li>`)}</ul></section>`}
    ${!running && !queued.length && html`<div class="empty"><h2>Nothing is downloading</h2><p>Pick games in your library and choose Download. They'll line up here.</p><a class="button" href="#/">Go to library</a></div>`}
    ${queued.length > 0 && html`<section><header class="section-head"><h2>Up next, ${queued.length}</h2><button class="link" onClick=${() => post("clear", { what: "queued" })}>Remove all</button></header>
      <ol class="queue">${queued.map((j, i) => html`<li key=${j.id} draggable="true" data-over=${drag?.over === j.id} onDragStart=${() => setDrag({ id: j.id })} onDragOver=${(e) => { e.preventDefault(); if (drag && drag.over !== j.id) setDrag({ ...drag, over: j.id }); }}
          onDragEnd=${() => setDrag(null)} onDrop=${(e) => { e.preventDefault(); if (drag) post(`${drag.id}/move`, { before: j.id }); setDrag(null); }}>
        <span><strong>${jobTitle(j)}</strong><small>${JOB[j.type]}${j.trigger === "auto" ? ", automatic" : ""}</small></span>
        <button class="quiet icon-only" disabled=${i === 0} aria-label=${`Move ${j.title} up`} onClick=${() => move(i, -1)}><${Icon} name="up" /></button><button class="quiet icon-only" disabled=${i === queued.length - 1} aria-label=${`Move ${j.title} down`} onClick=${() => move(i, 1)}><${Icon} name="dn" /></button>
        <button class="quiet icon-only" aria-label=${`Remove ${j.title} from the queue`} onClick=${() => post(`${j.id}/cancel`)}><${Icon} name="close" /></button></li>`)}</ol></section>`}
    ${jobs.recent.length > 0 && html`<section><header class="section-head"><h2>Finished</h2><button class="link" onClick=${() => post("clear", { what: "history" })}>Clear list</button></header>
      <ul class="finished">${jobs.recent.map((j) => html`<li key=${j.id} data-state=${j.state}><span class="job-name"><strong>${j.slug ? html`<a href=${`#/game/${j.slug}`}>${j.title}</a>` : JOB[j.type]}</strong><small>${j.state === "cancelled" ? "Cancelled" : j.message}</small></span>
        <span class="num">${j.bytes ? bytes(j.bytes) : ""}</span><time title=${when(j.finished)}>${ago(j.finished)}</time>
        <span class="row">${j.state !== "done" && html`<button class="link" onClick=${() => post(`${j.id}/retry`)}>Try again</button>`}<button class="link" onClick=${() => showLog(j)}>Log</button></span></li>`)}</ul></section>`}
    ${log && html`<${Dialog} wide title=${`Log: ${log.job.title || JOB[log.job.type]}`} onClose=${() => setLog(null)}><pre class="log" tabindex="0">${log.text}</pre></${Dialog}>`}</main>`;
}

export function Storage() {
  const { games } = useStore();
  const [d, setD] = useState(null);
  useEffect(() => { attempt(async () => setD(await api("storage"))); }, [games]);
  if (!d) return html`<main class="page"><p class="boot">Measuring your disk…</p></main>`;
  const local = games.filter((g) => g.local > 0).sort((a, b) => b.local - a.local);
  const old = games.filter((g) => g.old_count > 0).sort((a, b) => b.old - a.old);
  const total = local.reduce((n, g) => n + g.local, 0), oldTotal = old.reduce((n, g) => n + g.old, 0);
  const whole = Math.max(d.disk.total, total + d.disk.free), other = Math.max(0, whole - d.disk.free - total);
  const parts = [["games", "Games", total - oldTotal], ["old", "Older versions", oldTotal], ["other", "Other files", other], ["free", "Free", d.disk.free]].filter((p) => p[2] > 0);
  const top = local.slice(0, 5).reduce((n, g) => n + g.local, 0), average = total / local.length, room = Math.floor(d.disk.free / average);
  const facts = local.length > 1 ? [[bytes(local[0].local), `Biggest: ${local[0].title}`], local.length > 10 && [`${Math.round((top / total) * 100)}%`, "taken by your five biggest games"],
    [bytes(average), "average game"], room > 0 && [`About ${room.toLocaleString("en")}`, "more games that size would fit"]].filter(Boolean) : [];
  const remove = async (list, size) => {
    if (await confirmAction({ title: "Delete older versions?", text: `This frees ${bytes(size)}. GOG no longer offers these files, so you can't get them back.`, yes: `Delete ${bytes(size)}` }))
      bulk(list.map((g) => g.slug), "delete_old", null, (r) => `${bytes(r.freed)} deleted`);
  };
  return html`<main class="page storage"><header class="page-head"><h1><b>${bytes(total)}</b> <span>${plural(local.length, "game")} on disk</span></h1>
      ${facts.length > 0 && html`<dl class="facts">${facts.map(([v, l]) => html`<div><dt>${l}</dt><dd>${v}</dd></div>`)}</dl>`}<button onClick=${() => attempt(() => api("rescan", {}), "Files checked")}>Look at the disk again</button></header>
    <div class="disk" role="img" aria-label=${parts.map((p) => `${p[1]} ${bytes(p[2])}`).join(", ")}>${parts.map(([k, , n]) => html`<i data-part=${k} style=${{ flexGrow: n / whole }}></i>`)}</div>
    <ul class="legend">${parts.map(([k, l, n]) => html`<li><i data-part=${k}></i>${l} <b>${bytes(n)}</b></li>`)}</ul>
    ${local.length > 0 && html`<${Wall} games=${local} />`}
    <section><header class="section-head"><h2>Older versions</h2>${old.length > 0 && html`<button class="danger" onClick=${() => remove(old, oldTotal)}>Delete all, ${bytes(oldTotal)}</button>`}</header>
      ${old.length ? html`<ul class="plain">${old.map((g) => html`<li><a href=${`#/game/${g.slug}`}>${g.title}</a><span>${plural(g.old_count, "file")}</span><span>${bytes(g.old)}</span><button class="link" onClick=${() => remove([g], g.old)}>Delete</button></li>`)}</ul>` : html`<p class="dim">No leftovers. When a game updates, its previous installer shows up here.</p>`}</section>
    ${d.unclaimed.length > 0 && html`<section><h2>Not part of your library</h2><p class="dim">These items in ${d.path} don't match any game you own. GoGetter leaves them alone.</p><ul class="plain">${d.unclaimed.map((u) => html`<li><span>${u.name}</span><span>${bytes(u.size)}</span></li>`)}</ul></section>`}</main>`;
}

function Field({ name, label, hint, type = "text", ...rest }) {
  useStore();
  const onInput = (e) => editSettings({ [name]: type === "number" && e.target.value !== "" ? Number(e.target.value) : e.target.value });
  return html`<label class="field"><span>${label}</span><input type=${type} data-setting required=${type === "number" || type === "time"} value=${settingsNow()[name]} onInput=${onInput} ...${rest} />${hint && html`<small>${hint}</small>`}</label>`;
}

function SaveBar() {
  const { draft } = useStore();
  const [busy, setBusy] = useState(false);
  const n = Object.keys(draft).length;
  const save = async () => {
    const wrong = [...document.querySelectorAll("[data-setting]")].find((i) => !i.checkValidity());
    if (wrong) return wrong.reportValidity();
    setBusy(true);
    await saveSettings();
    setBusy(false);
  };
  return html`<div class="save-bar" data-dirty=${n > 0}><p role="status">${n ? plural(n, "unsaved change") : "All changes saved"}</p>
    <button disabled=${!n || busy} onClick=${discardSettings}>Discard</button><button class="primary" disabled=${!n || busy} onClick=${save}>${busy ? "Saving…" : "Save"}</button></div>`;
}

const Swatch = ({ themes }) => html`<span class="swatch">${themes.map((t) => html`<span data-theme=${t}><i></i><i></i><i></i></span>`)}</span>`;

export function Settings() {
  const { state, games } = useStore();
  const s = settingsNow(), watched = games.filter((g) => g.watched);
  const [events, setEvents] = useState([]);
  useEffect(() => { api("activity").then(setEvents, () => {}); }, []);
  const flip = (name, label, hint) => html`<${Switch} label=${label} hint=${hint} checked=${s[name]} onChange=${(v) => editSettings({ [name]: v })} />`;
  const complete = games.filter((g) => g.status === "current"), checked = complete.filter((g) => g.checked_at > Date.now() / 1000 - state.settings.verify_days * 86400);
  const nights = Math.ceil(complete.length / Math.max(1, s.verify_games));
  const signOut = async () => {
    if (await confirmAction({ title: "Sign out of GOG?", text: "Your library and downloaded games stay. GoGetter can't check for updates until you sign in again.", yes: "Sign out", no: "Stay signed in" }) && await attempt(() => api("gog/sign-out", {}), "Signed out")) loadState();
  };
  return html`<main class="page settings"><h1>Settings</h1>
    <section><h2>GOG account</h2><div>${state.signed_in ? html`<p>Signed in. Last checked ${ago(state.last_check)}.</p><button onClick=${signOut}>Sign out</button>` : html`<${SignIn} />`}</div></section>
    <section><h2>What to download</h2><div><p class="dim">For all games. You can give a single game its own choices in its Options.</p><${FilterEditor} value=${s} options=${state.options} onChange=${editSettings} />
      ${flip("save_serials", "Save serial numbers", "As a text file next to the game")}${flip("save_changelogs", "Save changelogs")}${flip("include_hidden", "Include games hidden on GOG", "Applies from the next check")}</div></section>
    <section><h2>Staying up to date</h2><div>
      ${flip("check_enabled", "Check GOG for updates regularly")}
      ${s.check_enabled && html`<label class="field"><span>How often</span><select value=${s.check_hours} onChange=${(e) => editSettings({ check_hours: Number(e.target.value) })}>${[...new Set([6, 12, 24, 72, 168, s.check_hours])].sort((a, b) => a - b).map((h) => html`<option value=${h}>${h < 24 ? `Every ${h} hours` : h === 24 ? "Every day" : h === 168 ? "Every week" : h % 24 ? `Every ${h} hours` : `Every ${h / 24} days`}</option>`)}</select></label>`}
      <div class="subsection"><h3>Watched games</h3><p class="dim">Pick the games you care about most and have only those checked more often. Open a game and choose Watch, or select several in your library.</p>
        ${flip("watch_enabled", "Check watched games regularly")}
        ${s.watch_enabled && html`<${Field} name="watch_hours" label="Hours between checks" type="number" min="1" max="720" />`}
        ${watched.length ? html`<p>${watched.map((g, i) => html`${i > 0 && ", "}<a href=${`#/game/${g.slug}`}>${g.title}</a>`)}</p><button onClick=${() => attempt(() => api("refresh-watched", {}), "Checking your watched games")}>Check them now</button>` : html`<p>No games watched yet.</p>`}</div>
      ${flip("auto_update", "Download updates automatically", "Watched or not, but only games you already downloaded")}
      ${flip("auto_new", "Download newly bought games automatically")}
      ${flip("delete_old", "Delete the previous version after an update", "GOG doesn't offer old versions, so this can't be undone")}
      ${flip("window_enabled", "Limit automatic downloads to certain hours", "Downloads you start yourself always run")}
      ${s.window_enabled && html`<div class="row"><${Field} name="window_start" label="From" type="time" /><${Field} name="window_end" label="Until" type="time" /></div>`}</div></section>
    <section><h2>Checking your files</h2><div><p class="dim">Compares downloaded games with GOG's checksums to find damaged files, starting with the ones checked longest ago. It reads every file, so it wakes the disks they're on. If something is damaged, you're notified and nothing is changed.</p>
      ${flip("verify_enabled", "Check a few games every night")}
      ${s.verify_enabled && html`<div class="fields"><${Field} name="verify_at" label="Start at" type="time" /><${Field} name="verify_games" label="Games each night" type="number" min="1" max="500" hint=${complete.length ? `All ${complete.length} take ${plural(nights, "night")}` : ""} /><${Field} name="verify_days" label="Days between checks" hint="For the same game" type="number" min="1" max="3650" /></div>`}
      ${complete.length ? html`<p>${checked.length} of ${plural(complete.length, "complete game")} checked in the last ${plural(state.settings.verify_days, "day")}.</p>
        <button onClick=${() => attempt(() => api("verify-next", {}), (r) => `${plural(r.count, "game")} will be checked`)}>Check the next ${plural(state.settings.verify_games, "game")} now</button>` : html`<p>No complete games to check yet.</p>`}</div></section>
    <section><h2>Speed and space</h2><div><div class="fields"><${Field} name="threads" label="Files at the same time" type="number" min="1" max="16" />
      <${Field} name="limit_rate" label="Speed limit in KB/s" type="number" min="0" hint="0 means no limit" /><${Field} name="retries" label="Retries for a failed file" type="number" min="0" max="50" /><${Field} name="reserve_gb" label="Keep free, in GB" type="number" min="0" hint="Downloads stop before using this" /></div>
      ${flip("extras_checksums", "Make checksums for extras", "GOG has none, so this lets Verify find damaged soundtracks and manuals")}</div></section>
    <section><h2>Folders</h2><div><p class="dim">Inside your downloads folder. If you change these, move existing files yourself or they'll be downloaded again. Placeholders: %gamename%, %gamename_firstletter%, %title_stripped%, %platform%, %dlcname%, %version%.</p>
      <div class="fields"><${Field} name="subdir_game" label="Game" required=${true} /><${Field} name="subdir_installers" label="Installers" hint="Empty means the game folder" /><${Field} name="subdir_extras" label="Extras" /><${Field} name="subdir_patches" label="Patches" /><${Field} name="subdir_language_packs" label="Language packs" /><${Field} name="subdir_dlc" label="DLC" /></div></div></section>
    <section><h2>Comparing with Steam</h2><div>${flip("steam_enabled", "Compare GOG's games with Steam", "Titles GOG can't match are searched for on Steam. See the results on the Steam page")}
      ${s.steam_enabled && html`<${Field} name="store_country" label="Your country" required=${true} pattern="[A-Za-z]{2}" maxlength="2" hint="Two letters, like PL. Changing it compares everything again" />`}</div></section>
    <section><h2>Notifications</h2><div><${Field} name="webhook_url" label="Webhook address" type="url" placeholder="https://ntfy.sh/your-topic" hint="Works with ntfy, Discord, Slack, Mattermost and anything that accepts JSON" />
      ${s.webhook_url && html`<button onClick=${() => attempt(() => api("settings/test-notification", { url: s.webhook_url }), "Test sent")}>Send a test</button>`}</div></section>
    <section><h2>Appearance</h2><div><p class="dim">For this browser only. You see your pick right away; Save keeps it.</p>
      <fieldset class="looks"><legend>Colors</legend>${THEMES.map(([id, name]) => html`<label class="look" key=${id}><input type="radio" name="theme" checked=${s.theme === id} onChange=${() => editSettings({ theme: id })} /><${Swatch} themes=${id ? [id] : ["dark", "light"]} /><span>${name}</span></label>`)}</fieldset>
      <fieldset class="looks icons"><legend>Icon</legend>${ICONS.map(([id, name]) => html`<label class="look" key=${id}><input type="radio" name="icon" checked=${s.icon === id} onChange=${() => editSettings({ icon: id })} /><img src=${`icons/${id}.svg`} alt="" /><span>${name}</span></label>`)}</fieldset></div></section>
    <section><h2>Activity</h2><div>${events.length ? html`<ul class="activity">${events.slice(0, 30).map((e) => html`<li data-kind=${e.kind}><span>${e.slug ? html`<a href=${`#/game/${e.slug}`}>${e.text}</a>` : e.text}</span><time title=${when(e.ts)}>${ago(e.ts)}</time></li>`)}</ul>` : html`<p class="dim">Downloads, updates and problems will be listed here.</p>`}</div></section>
    <section><h2>About</h2><div><p>GoGetter uses ${state.lgog_version ? html`<a href="https://github.com/Sude-/lgogdownloader" target="_blank" rel="noreferrer">${state.lgog_version}</a>` : "lgogdownloader, which isn't answering. Check the container's log"}. It isn't affiliated with GOG.</p>${state.protected && html`<button onClick=${async () => { await attempt(() => api("session", {}, "DELETE")); set({ locked: true }); }}>Lock GoGetter</button>`}</div></section>
    <${SaveBar} /></main>`;
}
