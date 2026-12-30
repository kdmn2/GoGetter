import { html, useEffect, useMemo, useRef, useState } from "../vendor/preact-htm.js";
import { compile, LINUX, platformsOf, prepare, run, selected, setValues, sorted, SORTS, STATUS, STEAM, suggest, toggleValue } from "./search.js";
import { api, attempt, loadState, set, store, useStore } from "./store.js";
import { bytes, confirmAction, Cover, Dialog, go, Icon, Menu, plural, Status } from "./ui.js";
import { SignIn } from "./signin.js";

const remember = (k, v) => { try { localStorage.setItem(k, v); } catch { /* not essential */ } };
const recall = (k, d) => { try { return localStorage.getItem(k) || d; } catch { return d; } };

export async function bulk(slugs, action, value, done) {
  return attempt(() => api("games/action", { slugs, action, value }), done);
}

function SearchBox({ query, setQuery, games, problems }) {
  const input = useRef();
  const [sug, setSug] = useState(null);
  const [pick, setPick] = useState(-1);
  useEffect(() => {
    const key = (e) => {
      if (e.key === "/" && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName) && !document.querySelector("dialog[open]")) { e.preventDefault(); input.current.focus(); }
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, []);
  const update = (value, caret) => { setQuery(value); setPick(-1); setSug(suggest(value, caret, games)); };
  const apply = (item) => {
    const next = query.slice(0, sug.start) + item.insert + query.slice(sug.end).trimStart();
    const caret = sug.start + item.insert.length;
    setQuery(next);
    setPick(-1);
    setSug(item.open ? suggest(next, caret, games) : null);
    requestAnimationFrame(() => { input.current.focus(); input.current.setSelectionRange(caret, caret); });
  };
  const items = sug?.items || [];
  const onKey = (e) => {
    if (items.length && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
      e.preventDefault();
      setPick((p) => (p + (e.key === "ArrowDown" ? 1 : -1) + items.length + (p < 0 && e.key === "ArrowUp" ? 1 : 0)) % items.length);
    } else if (items.length && (e.key === "Enter" || e.key === "Tab") && pick >= 0) { e.preventDefault(); apply(items[pick]); }
    else if (e.key === "Enter") setSug(null);
    else if (e.key === "Escape") { if (items.length) setSug(null); else if (query) setQuery(""); }
  };
  return html`<div class="search">
    <${Icon} name="search" />
    <input ref=${input} type="text" role="combobox" aria-label="Search your games" aria-expanded=${items.length > 0} aria-controls="suggestions" autocomplete="off" spellcheck="false"
      aria-activedescendant=${pick >= 0 ? `sug-${pick}` : undefined}
      placeholder="Search titles, studios and tags, or filter with genre:rpg year:<2005" value=${query}
      onInput=${(e) => update(e.target.value, e.target.selectionStart)} onKeyDown=${onKey} onBlur=${() => setTimeout(() => setSug(null), 150)} />
    ${query && html`<button class="quiet icon-only" aria-label="Clear search" onClick=${() => { setQuery(""); input.current.focus(); }}><${Icon} name="close" /></button>`}
    <ul id="suggestions" role="listbox" hidden=${!items.length}>${items.map((it, i) => html`<li id=${`sug-${i}`} role="option" aria-selected=${i === pick}
      onPointerDown=${(e) => { e.preventDefault(); apply(it); }}><b>${it.label}</b><span>${it.hint}</span></li>`)}</ul>
    ${problems.length > 0 && !items.length && html`<p class="search-problem" role="status">${problems[0]}</p>`}
  </div>`;
}

const FACETS = [
  ["status", "On your disk", (g) => [g.status], (v) => STATUS[v]],
  ["platform", "Platform", platformsOf, (v) => ({ windows: "Windows", mac: "Mac", linux: "Linux", "windows-only": "Windows only" })[v]],
  ["linux", "Linux status", (g) => [g.linux || "untried"], (v) => LINUX[v]],
  ["steam", "Steam", (g) => (g.steam ? [g.steam] : []), (v) => STEAM[v]],
  ["tag", "Your tags", (g) => g.tags], ["genre", "Genre", (g) => g.genres], ["feature", "Feature", (g) => g.features],
  ["theme", "Theme", (g) => g.themes], ["dev", "Developer", (g) => g.developers], ["series", "Series", (g) => (g.series ? [g.series] : [])],
];
function Facet({ id, title, get, label = (v) => v, games, compiled, ctx, query, setQuery }) {
  const [all, setAll] = useState(false);
  const on = selected(query, id).map((v) => v.toLowerCase());
  const counts = new Map();
  for (const g of run(games, compiled, ctx, id)) for (const v of new Set(get(g) || [])) counts.set(v, (counts.get(v) || 0) + 1);
  let values = [...counts];
  if (id === "status") values = Object.keys(STATUS).filter((s) => counts.has(s)).map((s) => [s, counts.get(s)]);
  else if (id === "platform") values = ["windows", "windows-only", "linux", "mac"].filter((p) => counts.has(p)).map((p) => [p, counts.get(p)]);
  else if (id === "linux") values = Object.keys(LINUX).filter((v) => counts.has(v)).map((v) => [v, counts.get(v)]);
  else if (id === "steam") values = Object.keys(STEAM).filter((v) => counts.has(v)).map((v) => [v, counts.get(v)]);
  else values.sort((a, b) => on.includes(b[0].toLowerCase()) - on.includes(a[0].toLowerCase()) || b[1] - a[1]);
  if (!values.length) return null;
  const open = ["status", "platform", "linux", "tag", "genre"].includes(id) || on.length > 0;
  return html`<details class="facet" open=${open}><summary>${title}</summary><ul>
    ${(all ? values : values.slice(0, 7)).map(([v, n]) => html`<li key=${v}><label class="check"><input type="checkbox" checked=${on.includes(v.toLowerCase())}
      onChange=${() => setQuery(toggleValue(query, id, v))} /><span>${id === "status" ? html`<${Status} value=${v} />` : label(v)}</span><em>${n}</em></label></li>`)}
    ${values.length > 7 && html`<li><button class="link" onClick=${() => setAll(!all)}>${all ? "Show fewer" : `Show all ${values.length}`}</button></li>`}</ul></details>`;
}

function luminance(hex) {
  const [r, g, b] = [1, 3, 5].map((i) => { const c = parseInt(hex.slice(i, i + 2), 16) / 255; return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
// Spine thickness follows size, so a shelf reads as a chart of where the gigabytes are.
export function Spine({ game, by = "size", onOpen, marked }) {
  const size = game[by] || 0;
  const width = Math.round(Math.min(118, 26 + Math.sqrt(size / 1024 ** 3) * 13));
  const color = game.color || "#5b7a6d";
  const owned = game.status !== "none" && game.status !== "unavailable";
  return html`<a class="spine" href=${`#/game/${game.slug}`} data-status=${game.status} data-solid=${owned} data-marked=${marked}
    title=${`${game.title}, ${bytes(size)}, ${STATUS[game.status]?.toLowerCase()}`} onClick=${onOpen}
    style=${{ width: `${width}px`, "--spine": color, "--spine-ink": luminance(color) > 0.2 ? "#0e1c17" : "#f4f8f5" }}>
    <span class="spine-title">${game.title.replace(/[™®©]/g, "")}</span>${width > 40 && html`<span class="spine-size">${bytes(size)}</span>`}</a>`;
}

function Pick({ game, picked, onPick }) {
  return html`<label class="pick"><input type="checkbox" checked=${picked} aria-label=${`Select ${game.title}`} onClick=${(e) => onPick(game.slug, e.shiftKey)} /></label>`;
}

const StoreLink = ({ game }) => game.store && html`<a class="mini" href=${game.store} target="_blank" rel="noreferrer" title="Open the GOG store page in a new tab" aria-label=${`${game.title} on the GOG store, opens in a new tab`}>Store</a>`;

function Covers({ games, picks, onPick, active }) {
  return html`<ul class="covers">${games.map((g, i) => {
    const job = active.get(g.slug), p = job?.progress;
    return html`<li key=${g.slug} data-status=${g.status} data-picked=${picks.has(g.slug)}>
      <a href=${`#/game/${g.slug}`} onClick=${(e) => { if (picks.size && !e.ctrlKey && !e.metaKey) { e.preventDefault(); onPick(g.slug, e.shiftKey); } }}>
        <span class="art"><${Cover} game=${g} eager=${i < 12} />${g.favorite || g.watched ? html`<span class="fav">${g.watched ? html`<${Icon} name="eye" />` : null}${g.favorite ? html`<${Icon} name="star" fill />` : null}</span>` : null}
          ${job && html`<span class="art-progress">${job.state === "queued" ? "In queue" : p?.bytes_total ? `${Math.floor((p.bytes_done / p.bytes_total) * 100)}%` : "Starting"}<b style=${{ width: `${p?.bytes_total ? (p.bytes_done / p.bytes_total) * 100 : 0}%` }}></b></span>`}</span>
        <strong>${g.title}</strong><span class="under"><${Status} value=${g.status} short=${g.status === "update" ? `Update, ${bytes(g.missing)}` : undefined} />
        ${g.status === "none" && html`<span>${bytes(g.size)}</span>`}</span></a>
      <p class="card-links"><a class="mini" href=${`#/game/${g.slug}`} aria-label=${`Details of ${g.title}`}>Details</a><${StoreLink} game=${g} /></p>
      <${Pick} game=${g} picked=${picks.has(g.slug)} onPick=${onPick} /></li>`;
  })}</ul>`;
}

function Table({ games, picks, onPick, query, setQuery, sort }) {
  const head = (key, label, cls) => {
    const on = sort.by === key, natural = SORTS[key].desc;
    const dir = on ? ((natural ? !sort.flip : sort.flip) ? "descending" : "ascending") : undefined;
    return html`<th class=${cls} aria-sort=${dir}><button class="link" onClick=${() => setQuery(setValues(query, "sort", [on && !sort.flip ? `-${key}` : key]))}>${label}${on && html`<${Icon} name=${dir === "ascending" ? "up" : "dn"} />`}</button></th>`;
  };
  return html`<div class="table-wrap"><table class="games"><thead><tr><th><span class="sr">Select</span></th>${head("title", "Title")}<th>Status</th><th>Version</th><th>Platforms</th><th>Genre</th>
    ${head("year", "Year", "num")}${head("rating", "Rating", "num")}${head("size", "Download", "num")}${head("disk", "On disk", "num")}</tr></thead>
    <tbody>${games.map((g) => html`<tr key=${g.slug} data-picked=${picks.has(g.slug)}><td><${Pick} game=${g} picked=${picks.has(g.slug)} onPick=${onPick} /></td>
      <td class="title"><a href=${`#/game/${g.slug}`}>${g.title}</a><${StoreLink} game=${g} />${g.tags.map((t) => html`<span class="tag">${t}</span>`)}</td>
      <td><${Status} value=${g.status} /></td><td>${g.version}</td><td>${(g.platforms || []).map((p) => ({ windows: "Win", mac: "Mac", linux: "Linux" })[p]).join(", ")}${g.linux && html`<small class="verdict">On Linux: ${LINUX[g.linux].toLowerCase()}</small>`}</td>
      <td>${g.genres[0] || ""}</td><td class="num">${g.year || ""}</td><td class="num">${g.rating ? g.rating.toFixed(1) : ""}</td><td class="num">${bytes(g.size)}</td><td class="num">${g.local ? bytes(g.local) : ""}</td></tr>`)}</tbody></table></div>`;
}

function SelectionBar({ picks, games, clear, tags }) {
  const slugs = [...picks];
  const chosen = games.filter((g) => picks.has(g.slug));
  const act = async (action, value, done) => { if (await bulk(slugs, action, value, done)) clear(); };
  const [tagging, setTagging] = useState(false), [judging, setJudging] = useState(false);
  const missing = chosen.reduce((n, g) => n + (g.missing || 0), 0), local = chosen.reduce((n, g) => n + (g.local || 0), 0);
  const n = plural(slugs.length, "game");
  const remove = async () => {
    if (await confirmAction({ title: `Delete ${n} from disk?`, text: `This frees ${bytes(local)}. The games stay in your GOG library, so you can download them again.`, yes: `Delete ${bytes(local)}` }))
      act("delete_all", null, (r) => `${bytes(r.freed)} deleted`);
  };
  return html`<div class="selection" role="region" aria-label="Selected games"><strong>${n} selected</strong>
    <button class="primary" onClick=${() => act("download", null, `${n} added to downloads`)}>Download${missing ? ` ${bytes(missing)}` : ""}</button>
    <button onClick=${() => act("verify", null, `${n} will be verified`)}>Verify</button>
    <button onClick=${() => act("watched", true, `Watching ${n}`)}>Watch</button>
    <button onClick=${() => setTagging(true)}>Tag</button>
    <${Menu} label="More actions for the selection">
      <button onClick=${() => setJudging(true)}>Set Linux status</button>
      <button onClick=${() => act("watched", false, `Stopped watching ${n}`)}>Stop watching</button>
      <button onClick=${() => act("favorite", true, "Added to favorites")}>Add to favorites</button><button onClick=${() => act("favorite", false, "Removed from favorites")}>Remove from favorites</button>
      <button onClick=${() => act("auto_update", true, "Updates will download by themselves")}>Always download updates</button><button onClick=${() => act("auto_update", false, "Updates will wait for you")}>Never download updates by themselves</button><button onClick=${() => act("auto_update", null, "Following the general setting")}>Follow the general update setting</button>
      <button onClick=${() => act("hidden", true, "Hidden. Find them with is:hidden")}>Hide</button><button onClick=${() => act("hidden", false, "Shown again")}>Show again</button>
      ${local > 0 && html`<button class="danger" onClick=${remove}>Delete from disk</button>`}</${Menu}>
    <button class="quiet" onClick=${clear}>Cancel</button>
    ${judging && html`<${Dialog} title=${`Linux status of ${n}`} onClose=${() => setJudging(false)}><div class="choices">${Object.entries(LINUX).map(([k, l]) => html`<button onClick=${() => { setJudging(false); act("linux", k === "untried" ? null : k, `${n} set to “${l}”`); }}>${l}</button>`)}</div></${Dialog}>`}
    ${tagging && html`<${TagDialog} count=${n} tags=${tags} onClose=${() => setTagging(false)} onTag=${(t) => act("tag", t, `Tagged “${t}”`)} onUntag=${(t) => act("untag", t, `“${t}” removed`)} />`}
  </div>`;
}
function TagDialog({ count, tags, onClose, onTag, onUntag }) {
  const [name, setName] = useState("");
  return html`<${Dialog} title=${`Tag ${count}`} onClose=${onClose}><form onSubmit=${(e) => { e.preventDefault(); if (name.trim()) { onClose(); onTag(name.trim()); } }}>
    <label class="field"><span>Tag name</span><input list="known-tags" value=${name} maxlength="40" autofocus onInput=${(e) => setName(e.target.value)} /></label>
    <datalist id="known-tags">${tags.map((t) => html`<option value=${t} />`)}</datalist>
    <div class="row end"><button type="button" disabled=${!tags.includes(name.trim())} onClick=${() => { onClose(); onUntag(name.trim()); }}>Remove tag</button><button class="primary" disabled=${!name.trim()}>Add tag</button></div></form></${Dialog}>`;
}

function Headline({ games, checking, showWatched }) {
  const { state } = useStore();
  const watched = games.filter((g) => g.watched).length;
  const updates = games.filter((g) => g.status === "update" && !g.hidden);
  const size = updates.reduce((n, g) => n + g.missing, 0);
  const have = games.filter((g) => g.local > 0).length;
  const check = () => attempt(() => api("refresh", {}));
  return html`<section class="headline"><h1>${updates.length ? `${plural(updates.length, "game has", "games have")} an update, ${bytes(size)} to download` : have ? `All ${have} downloaded games are up to date` : `${plural(games.length, "game")} in your library, none downloaded yet`}</h1>
    <div class="row">${updates.length > 0 && html`<button class="primary" onClick=${() => bulk(updates.map((g) => g.slug), "download", null, `${plural(updates.length, "update")} added to downloads`)}>Download ${plural(updates.length, "update")}</button>`}
      <button disabled=${checking} onClick=${check}>${checking ? "Checking GOG…" : "Check GOG now"}</button><span class="dim">Last checked ${ago2(state.last_check)}</span></div>
    ${watched > 0 && html`<p class="watching"><${Icon} name="eye" /><button class="link" onClick=${showWatched}>Watching ${plural(watched, "game")}</button><span class="dim">${state.settings.watch_enabled ? `checked every ${plural(state.settings.watch_hours, "hour")}, last checked ${ago2(state.last_watch)}` : "regular checks are off"}</span></p>`}</section>`;
}
const ago2 = (ts) => { if (!ts) return "never"; const m = (Date.now() / 1000 - ts) / 60; return m < 1 ? "just now" : m < 60 ? `${Math.floor(m)} min ago` : m < 1440 ? `${Math.floor(m / 60)} h ago` : plural(Math.floor(m / 1440), "day") + " ago"; };

export function Library({ query, setQuery }) {
  const { state, games, jobs } = useStore();
  const [view, setView] = useState(() => recall("view", "covers"));
  const [picks, setPicks] = useState(new Set());
  const [limit, setLimit] = useState(120);
  const [facets, setFacets] = useState(false);
  const [saving, setSaving] = useState(false);
  const last = useRef(null), more = useRef();
  const ctx = { autoUpdate: state.settings.auto_update };
  const compiled = useMemo(() => compile(query), [query]);
  const sort = compiled.sort || { by: "title", flip: false };
  const shown = useMemo(() => sorted(run(games, compiled, ctx), sort), [games, compiled, ctx.autoUpdate]);
  const active = useMemo(() => new Map(jobs.active.filter((j) => j.slug).reverse().map((j) => [j.slug, j])), [jobs]);
  const tags = useMemo(() => [...new Set(games.flatMap((g) => g.tags))].sort(), [games]);
  const checking = jobs.active.find((j) => j.type === "refresh");

  useEffect(() => setLimit(120), [query, view]);
  useEffect(() => {
    if (!more.current) return;
    const io = new IntersectionObserver((es) => es[0].isIntersecting && setLimit((n) => n + 120), { rootMargin: "900px" });
    io.observe(more.current);
    return () => io.disconnect();
  }, [shown.length > limit, limit]);

  const onPick = (slug, range) => {
    const next = new Set(picks), on = !next.has(slug);
    if (range && last.current) {
      const order = shown.map((g) => g.slug), [a, b] = [order.indexOf(last.current), order.indexOf(slug)].sort((x, y) => x - y);
      if (a >= 0) order.slice(a, b + 1).forEach((s) => (on ? next.add(s) : next.delete(s)));
    }
    on ? next.add(slug) : next.delete(slug);
    last.current = slug;
    setPicks(next);
  };

  if (!games.length) {
    if (checking) return html`<${FirstLoad} job=${checking} />`;
    return html`<main class="welcome"><h1>Your GOG games, kept on your own disk</h1>
      ${state.signed_in ? html`<p>You're signed in. Load your library to choose what to download.</p><button class="primary" onClick=${() => attempt(() => api("refresh", {}))}>Load my library</button>`
        : html`<p>Sign in to GOG to see everything you own, download it, and be told when a newer version comes out.</p><${SignIn} />`}</main>`;
  }
  const page = shown.slice(0, limit);
  const saveView = async (e) => {
    e.preventDefault();
    const views = await attempt(() => api("views", { name: new FormData(e.target).get("name"), query }), "Search saved");
    if (views) { set({ state: { ...store.state, views } }); setSaving(false); }
  };
  const known = state.views.some((v) => v.query === query.trim());
  const total = shown.reduce((n, g) => n + (g.size || 0), 0);
  return html`<main class="library">
    <${Headline} games=${games} checking=${checking} showWatched=${() => setQuery("is:watched")} />
    <${SearchBox} query=${query} setQuery=${setQuery} games=${games} problems=${compiled.problems} />
    <nav class="views" aria-label="Saved searches">${state.views.map((v) => html`<span class="view" key=${v.id} data-on=${v.query === query.trim()}><button onClick=${() => setQuery(v.query === query.trim() ? "" : v.query)} aria-pressed=${v.query === query.trim()}>${v.name}</button>
      ${v.query === query.trim() && html`<button class="icon-only" aria-label=${`Delete saved search ${v.name}`} onClick=${async () => { const views = await attempt(() => api(`views/${v.id}`, {}, "DELETE"), "Saved search deleted"); if (views) set({ state: { ...store.state, views } }); }}><${Icon} name="close" /></button>`}</span>`)}
      ${query.trim() && !known && html`<button class="link" onClick=${() => setSaving(true)}>Save this search</button>`}</nav>
    <div class="browse" data-facets=${facets}>
      <aside aria-label="Filters">${FACETS.map(([id, title, get, label]) => html`<${Facet} key=${id} ...${{ id, title, get, label, games, compiled, ctx, query, setQuery }} />`)}</aside>
      <section aria-label="Games"><div class="toolbar"><button class="only-narrow" aria-expanded=${facets} onClick=${() => setFacets(!facets)}><${Icon} name="filter" /> Filters</button>
        <p role="status">${shown.length === games.length ? plural(games.length, "game") : `${shown.length} of ${plural(games.length, "game")}`}, ${bytes(total)}</p>
        <button class="link" disabled=${!shown.length} onClick=${() => setPicks(picks.size ? new Set() : new Set(shown.map((g) => g.slug)))}>${picks.size ? "Select none" : "Select all"}</button>
        <label class="sort"><span>Sort by</span><select value=${sort.by} onChange=${(e) => setQuery(setValues(query, "sort", e.target.value === "title" ? [] : [e.target.value]))}>${Object.entries(SORTS).map(([k, s]) => html`<option value=${k}>${s.label}</option>`)}</select></label>
        <div class="segmented" role="group" aria-label="View">${[["covers", "Covers"], ["shelf", "Shelf"], ["table", "Table"]].map(([k, l]) => html`<button aria-pressed=${view === k} title=${l} aria-label=${l} onClick=${() => { setView(k); remember("view", k); }}><${Icon} name=${k} /></button>`)}</div></div>
        ${!shown.length ? html`<div class="empty"><h2>No games match this search</h2><p>Remove a filter, or clear the search to see all ${games.length} games.</p><button onClick=${() => setQuery("")}>Clear search</button></div>`
          : view === "covers" ? html`<${Covers} games=${page} picks=${picks} onPick=${onPick} active=${active} />`
          : view === "shelf" ? html`<div class="shelf">${page.map((g) => html`<${Spine} key=${g.slug} game=${g} marked=${picks.has(g.slug)} onOpen=${(e) => { if (picks.size) { e.preventDefault(); onPick(g.slug, e.shiftKey); } }} />`)}</div>`
          : html`<${Table} games=${page} ...${{ picks, onPick, query, setQuery, sort }} />`}
        ${shown.length > limit && html`<div ref=${more} class="more">Loading more games…</div>`}</section></div>
    ${picks.size > 0 && html`<${SelectionBar} picks=${picks} games=${games} clear=${() => setPicks(new Set())} tags=${tags} />`}
    ${saving && html`<${Dialog} title="Save this search" onClose=${() => setSaving(false)}><form onSubmit=${saveView}><label class="field"><span>Name</span><input name="name" maxlength="60" required autofocus /></label><p class="dim">Finds: ${query}</p><div class="row end"><button class="primary">Save search</button></div></form></${Dialog}>`}
  </main>`;
}

function FirstLoad({ job }) {
  const s = job.progress?.step;
  return html`<main class="welcome"><h1>Loading your library from GOG</h1><p>${job.state === "queued" ? "Waiting to start." : "Large libraries take a few minutes, because GOG is asked about every file."}</p>
    ${s?.total ? html`<p role="status">${s.label}: ${s.done} of ${s.total}</p><div class="bar"><b style=${{ width: `${(s.done / s.total) * 100}%` }}></b></div>` : null}</main>`;
}
