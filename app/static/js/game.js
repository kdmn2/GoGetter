import { html, useEffect, useRef, useState } from "../vendor/preact-htm.js";
import { bulk } from "./library.js";
import { LINUX } from "./search.js";
import { api, attempt, useStore } from "./store.js";
import { ago, Bar, bytes, confirmAction, FilterEditor, go, Icon, Menu, names, plural, Status, when } from "./ui.js";

const STATE = { ok: "On disk", partial: "Incomplete", changed: "Newer on GOG", missing: "Not on disk" };
const PLATFORM = { windows: "Windows", mac: "Mac", linux: "Linux" };
const VERIFY = { OK: "matches GOG", MD5: "damaged", FS: "wrong size" };

export function Game({ slug, close, search }) {
  const { games, jobs, tick, state } = useStore();
  const [g, setG] = useState(null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState("files");
  const panel = useRef();
  const job = jobs.active.find((j) => j.slug === slug);
  const load = () => api(`games/${encodeURIComponent(slug)}`).then(setG, (e) => setError(e.message));
  useEffect(() => { setG(null); setError(""); setTab("files"); load(); }, [slug]);
  useEffect(() => { if (tick[slug]) load(); }, [tick[slug]]);
  useEffect(() => { panel.current?.focus(); }, [slug]);
  useEffect(() => {
    const esc = (e) => { if (e.key === "Escape" && !document.querySelector("dialog[open]")) close(); };
    addEventListener("keydown", esc);
    return () => removeEventListener("keydown", esc);
  }, []);
  const act = (action, value, done) => bulk([slug], action, value, done).then((r) => { if (r) load(); return r; });

  const body = () => {
    if (error) return html`<div class="empty"><h2>Can't show this game</h2><p>${error}</p><button onClick=${close}>Back to library</button></div>`;
    if (!g) return html`<p class="boot">Loading…</p>`;
    const remove = async () => {
      if (await confirmAction({ title: `Delete ${g.title} from disk?`, text: `This frees ${bytes(g.local)}. The game stays in your GOG library, so you can download it again.`, yes: `Delete ${bytes(g.local)}` }))
        act("delete_all", null, (r) => `${bytes(r.freed)} deleted`);
    };
    const main = { none: `Download ${bytes(g.missing)}`, partial: `Finish download, ${bytes(g.missing)}`, update: `Download update, ${bytes(g.missing)}` }[g.status];
    const p = job?.progress;
    const have = g.files.find((f) => f.code === "bi" && f.wanted && f.had_version)?.had_version;
    const chips = (key, values) => values.map((v, i) => html`${i > 0 && ", "}<button class="link" onClick=${() => search(`${key}:${/[\s,]/.test(v) ? `"${v}"` : v}`)}>${v}</button>`);
    return html`<header class="hero" style=${{ "--hero": g.cover ? `url(api/img/${g.product_id}/hero)` : "none", "--spine": g.color }}>
        <div><h1>${g.title}</h1><p>${names(g.developers)}${g.year ? `${g.developers.length ? ", " : ""}${g.year}` : ""}</p></div></header>
      <div class="game-actions"><div class="row">
          ${job ? html`<button onClick=${() => attempt(() => api(`jobs/${job.id}/cancel`, {}), "Cancelled")}>Cancel ${job.type === "verify" ? "verification" : "download"}</button>`
            : main ? html`<button class="primary" onClick=${() => act("download", null, "Added to downloads")}>${main}</button>`
            : g.status === "current" ? html`<button onClick=${() => act("verify", null, "Verification added to the queue")}>Verify files</button>` : null}
          <button aria-pressed=${!!g.watched} title=${`Check this game every ${state.settings.watch_hours} hours`} onClick=${() => act("watched", !g.watched, g.watched ? "Stopped watching" : `Watching. Checked every ${plural(state.settings.watch_hours, "hour")}`)}><${Icon} name="eye" /> ${g.watched ? "Watching" : "Watch"}</button>
          <button class="icon-only" aria-pressed=${!!g.favorite} aria-label="Favorite" title="Favorite" onClick=${() => act("favorite", !g.favorite)}><${Icon} name="star" fill=${g.favorite} /></button>
          <${Menu} label="More actions">
            ${g.local > 0 && g.status !== "current" && html`<button onClick=${() => act("verify", null, "Verification added to the queue")}>Verify files</button>`}
            ${g.local > 0 && html`<button onClick=${() => act("repair", null, "Repair added to the queue")}>Repair files</button>`}
            ${g.status === "current" && html`<button onClick=${() => act("download", null, "Added to downloads")}>Compare with GOG again</button>`}
            <button onClick=${() => act("refresh_game", null, "Details will be refreshed")}>Refresh details from GOG</button>
            ${g.steam && html`<button onClick=${() => attempt(() => api("steam/mark", { product_id: g.product_id, value: g.steam === "yes" ? "no" : "yes" }), "Steam status corrected").then(load)}>${g.steam === "yes" ? "This isn't on Steam" : "This is on Steam"}</button>`}
            <button onClick=${() => act("hidden", !g.hidden, g.hidden ? "Shown again" : "Hidden. Find it with is:hidden")}>${g.hidden ? "Show in library" : "Hide from library"}</button>
            ${g.local > 0 && html`<button class="danger" onClick=${remove}>Delete from disk</button>`}</${Menu}></div>
        <p class="line"><${Status} value=${g.status} />${g.version && html`<span>${have && have !== g.version ? `You have ${have}, GOG has ${g.version}` : `Version ${g.version}`}</span>`}${g.local > 0 && html`<span>${bytes(g.local)} on disk</span>`}${g.store && html`<a href=${g.store} target="_blank" rel="noreferrer">GOG store page</a>`}${g.steam === "yes" && (g.appid ? html`<a href=${`https://store.steampowered.com/app/${g.appid}`} target="_blank" rel="noreferrer">Steam store page</a>` : html`<span>Sold on Steam too</span>`)}${g.steam === "no" && html`<span>Not found on Steam</span>`}${g.steam === "unavailable" && html`<span>Not for sale on Steam</span>`}${g.checked_at && g.local > 0 && html`<span title=${when(g.checked_at)}>Files checked ${ago(g.checked_at)}</span>`}${g.damaged > 0 && html`<span class="problem">${plural(g.damaged, "damaged file")}. Repair files to fix.</span>`}</p>
        <div class="row"><label for="linux-status">Linux status</label><select id="linux-status" value=${g.linux || "untried"} onChange=${(e) => act("linux", e.target.value === "untried" ? null : e.target.value, "Linux status saved")}>${Object.entries(LINUX).map(([k, l]) => html`<option value=${k}>${l}</option>`)}</select>
          <a href=${`https://www.protondb.com/search?q=${encodeURIComponent(g.title.replace(/[™®©]/g, ""))}`} target="_blank" rel="noreferrer">Search ProtonDB</a></div>
        ${job && html`<div class="job-line"><${Bar} value=${p?.bytes_done || 0} total=${p?.bytes_total} label="Download progress" /><p>${job.state === "queued" ? "Waiting in the queue" : p?.bytes_total ? `${bytes(p.bytes_done)} of ${bytes(p.bytes_total)}, ${bytes(p.rate)}/s` : p?.step?.label || "Starting"}</p></div>`}
      </div>
      <div class="tabs" role="tablist" onKeyDown=${(e) => { const t = ["files", "about", "options", "history"], d = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (d) { const n = t[(t.indexOf(tab) + d + 4) % 4]; setTab(n); document.getElementById(`tab-${n}`).focus(); } }}>
        ${[["files", "Files"], ["about", "About"], ["options", "Options"], ["history", "History"]].map(([k, l]) => html`<button role="tab" id=${`tab-${k}`} aria-selected=${tab === k} aria-controls="tab-panel" tabindex=${tab === k ? 0 : -1} onClick=${() => setTab(k)}>${l}</button>`)}</div>
      <div role="tabpanel" id="tab-panel" aria-labelledby=${`tab-${tab}`}>
        ${tab === "files" ? html`<${Files} g=${g} act=${act} reload=${load} busy=${job?.state === "running"} />`
          : tab === "about" ? html`<${About} g=${g} chips=${chips} />`
          : tab === "options" ? html`<${Options} g=${g} act=${act} state=${state} allTags=${[...new Set(games.flatMap((x) => x.tags))].sort()} />`
          : html`<${History} g=${g} />`}</div>`;
  };
  return html`<div class="panel-back" onClick=${close}></div><article class="panel" tabindex="-1" ref=${panel} aria-label=${g?.title || "Game"}><button class="panel-close icon-only" aria-label="Close" onClick=${close}><${Icon} name="close" /></button>${body()}</article>`;
}

function Files({ g, act, reload, busy }) {
  const [picked, setPicked] = useState(new Set());
  const [copying, setCopying] = useState(false);
  const toggle = (k) => { const n = new Set(picked); n.has(k) ? n.delete(k) : n.add(k); setPicked(n); };
  const chosen = g.files.filter((f) => picked.has(f.key));
  const onDisk = chosen.filter((f) => f.state !== "missing");
  const run = async (fn, done) => { if (await attempt(fn, done)) { setPicked(new Set()); reload(); } };
  const removeChosen = async () => {
    const size = onDisk.reduce((n, f) => n + f.local_size, 0);
    if (await confirmAction({ title: `Delete ${plural(onDisk.length, "file")}?`, text: `This frees ${bytes(size)}. You can download them again from GOG.`, yes: `Delete ${bytes(size)}` }))
      run(() => api(`games/${g.slug}/delete-files`, { paths: onDisk.map((f) => f.path) }), (r) => `${bytes(r.freed)} deleted`);
  };
  const row = (f) => html`<li key=${f.key} data-state=${f.state}><label class="check"><input type="checkbox" checked=${picked.has(f.key)} onChange=${() => toggle(f.key)} aria-label=${`Select ${f.name_on_disk}`} /></label>
    <div class="file-name"><strong>${f.label}</strong><small>${f.name_on_disk}</small>
      <small>${[f.version && `Version ${f.version}`, f.platform.map((p) => PLATFORM[p]).join(", "), f.language.join(", ")].filter(Boolean).join(", ")}</small></div>
    <span class="file-size">${bytes(f.local_size && f.state !== "missing" ? f.local_size : f.size)}</span>
    <span class="file-state">${f.skipped ? "Skipped" : STATE[f.state]}${f.verify && f.state === "ok" ? html`<small class=${f.verify === "OK" ? "" : "problem"} title=${when(f.verified_at)}>${VERIFY[f.verify]}</small>` : null}</span>
    <${Menu} label=${`Actions for ${f.name_on_disk}`}>
      <button onClick=${() => run(() => api(`games/${g.slug}/files`, { keys: [f.key] }), "Added to downloads")}>Download this file</button>
      ${f.state === "ok" && html`<a class="button" href=${`api/games/${g.slug}/file?path=${encodeURIComponent(f.path)}`} download>Save to this computer</a>`}
      <button onClick=${() => run(() => api(`games/${g.slug}/skip`, { key: f.key, skip: !f.skipped }), f.skipped ? "The file will be downloaded" : "The file will be skipped from now on")}>${f.skipped ? "Stop skipping" : "Always skip this file"}</button></${Menu}></li>`;
  const main = g.files.filter((f) => f.wanted || f.skipped || f.state !== "missing"), rest = g.files.filter((f) => !main.includes(f));
  const owners = [...new Set(main.map((f) => f.owner))];
  const old = g.others.filter((o) => o.kind === "old");
  const oldSize = old.reduce((n, o) => n + o.size, 0);
  return html`<div class="files">
    ${!g.files.length && html`<div class="empty"><p>GOG lists no downloadable files for this game.</p></div>`}
    ${owners.map((o) => { const fs = main.filter((f) => f.owner === o); return html`<section><h2>${fs[0].dlc ? fs[0].owner_title : "Base game"}</h2><ul class="file-list">${fs.map(row)}</ul></section>`; })}
    ${g.files.length > 0 && !main.length && html`<div class="empty"><p>No files match your platforms, languages and file types. Pick files below, or change what this game downloads under Options.</p></div>`}
    ${rest.length > 0 && html`<details class="rest"><summary>${plural(rest.length, "other file")} on GOG, not included by your settings</summary><ul class="file-list">${rest.map(row)}</ul></details>`}
    ${old.length > 0 && html`<section><h2>Older versions</h2><p class="dim">${plural(old.length, "file")} GOG no longer offers. Worth keeping if you may want to go back, because GOG can't supply old versions again.</p>
      <ul class="plain">${old.map((o) => html`<li><span>${o.path.split("/").pop()}</span><span>${bytes(o.size)}</span></li>`)}</ul>
      <button class="danger" disabled=${busy} onClick=${async () => { if (await confirmAction({ title: "Delete older versions?", text: `This frees ${bytes(oldSize)}. GOG no longer offers these files, so you can't get them back.`, yes: `Delete ${bytes(oldSize)}` })) act("delete_old", null, (r) => `${bytes(r.freed)} deleted`); }}>Delete older versions, ${bytes(oldSize)}</button></section>`}
    ${chosen.length > 0 && html`<div class="file-actions"><strong>${plural(chosen.length, "file")} selected</strong>
      <button class="primary" onClick=${() => run(() => api(`games/${g.slug}/files`, { keys: chosen.map((f) => f.key) }), "Added to downloads")}>Download ${bytes(chosen.reduce((n, f) => n + f.size, 0))}</button>
      ${onDisk.length > 0 && html`<button class="danger" disabled=${busy} onClick=${removeChosen}>Delete from disk</button>`}</div>`}</div>`;
}

function About({ g, chips }) {
  const [log, setLog] = useState(false);
  const facts = [["Genre", "genre", g.genres], ["Theme", "theme", g.themes], ["Features", "feature", g.features], ["Developer", "dev", g.developers], ["Publisher", "pub", g.publishers], ["Series", "series", g.series ? [g.series] : []]].filter((f) => f[2]?.length);
  return html`<div class="about">
    ${g.shots > 0 && html`<div class="shots" tabindex="0" role="region" aria-label="Screenshots">${Array.from({ length: g.shots }, (_, i) => html`<img src=${`api/img/${g.product_id}/shot?n=${i}`} alt=${`Screenshot ${i + 1}`} loading="lazy" />`)}</div>`}
    ${g.serials.map((s) => html`<section class="serial"><h2>Serial number${g.serials.length > 1 ? `: ${s.title}` : ""}</h2><code>${s.text}</code></section>`)}
    ${g.description && html`<div class="prose">${g.description.split("\n\n").map((p) => html`<p>${p}</p>`)}</div>`}
    <dl>${facts.map(([l, k, v]) => html`<dt>${l}</dt><dd>${chips(k, v)}</dd>`)}${g.released && html`<dt>Released</dt><dd>${g.released}</dd>`}${g.rating && html`<dt>GOG rating</dt><dd>${g.rating} of 5, ${plural(g.votes, "owner")}</dd>`}
      <dt>In your library since</dt><dd>${new Date(g.first_seen * 1000).toLocaleDateString([], { dateStyle: "medium" })}</dd></dl>
    <p class="row">${[["Store page", g.store], ["Forum", g.forum], ["Support", g.support]].filter((l) => l[1]?.startsWith("https://")).map(([l, u]) => html`<a href=${u} target="_blank" rel="noreferrer">${l}</a>`)}</p>
    ${g.changelog && html`<section><h2>Changelog</h2><div class="prose changelog" data-open=${log}>${g.changelog}</div>${g.changelog.length > 700 && html`<button class="link" onClick=${() => setLog(!log)}>${log ? "Show less" : "Show the whole changelog"}</button>`}</section>`}</div>`;
}

function Options({ g, act, state, allTags }) {
  const [tag, setTag] = useState("");
  const [note, setNote] = useState(g.note);
  const defaults = Object.fromEntries(["platforms", "platform_mode", "languages", "language_mode", "include"].map((k) => [k, state.settings[k]]));
  const value = { ...defaults, ...(g.overrides || {}) };
  return html`<div class="options">
    <section><h2>Updates</h2><label class="field"><span>When GOG has a newer version</span><select value=${g.auto_update === null ? "" : String(g.auto_update)} onChange=${(e) => act("auto_update", e.target.value === "" ? null : e.target.value === "1", "Saved")}>
      <option value="">Follow the general setting (${state.settings.auto_update ? "download it" : "wait for me"})</option><option value="1">Download it</option><option value="0">Wait for me</option></select></label></section>
    <section><h2>Tags</h2><p class="tags">${g.tags.map((t) => html`<span class="tag">${t}<button class="icon-only" aria-label=${`Remove tag ${t}`} onClick=${() => act("untag", t)}><${Icon} name="close" /></button></span>`)}</p>
      <form class="row" onSubmit=${(e) => { e.preventDefault(); if (tag.trim()) act("tag", tag.trim()).then(() => setTag("")); }}><input aria-label="New tag" list="all-tags" maxlength="40" value=${tag} onInput=${(e) => setTag(e.target.value)} /><datalist id="all-tags">${allTags.map((t) => html`<option value=${t} />`)}</datalist><button disabled=${!tag.trim()}>Add tag</button></form></section>
    <section><h2>Note</h2><textarea aria-label="Note" rows="3" value=${note} onInput=${(e) => setNote(e.target.value)} onBlur=${() => note !== g.note && attempt(() => api(`games/${g.slug}/note`, { note }), "Note saved")}></textarea></section>
    <section><h2>What to download</h2><p class="dim">${g.overrides ? "This game has its own choices." : "This game follows your general settings. Change anything here to give it its own choices."}</p>
      <${FilterEditor} value=${value} options=${state.options} onChange=${(patch) => act("overrides", { ...value, ...patch }, "Saved for this game")} />
      ${g.overrides && html`<button onClick=${() => act("overrides", null, "Following your general settings")}>Use my general settings</button>`}</section></div>`;
}
const History = ({ g }) => (g.events.length ? html`<ul class="activity">${g.events.map((e) => html`<li data-kind=${e.kind}><span>${e.text}</span><time title=${when(e.ts)}>${ago(e.ts)}</time></li>`)}</ul>` : html`<div class="empty"><p>Downloads, updates and problems with this game will be listed here.</p></div>`);
