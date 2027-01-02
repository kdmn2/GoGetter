import { html, useEffect, useMemo, useState } from "../vendor/preact-htm.js";
import { fold } from "./search.js";
import { api, attempt, loadState, useStore } from "./store.js";
import { SteamOwned } from "./steamlib.js";
import { ago, plural } from "./ui.js";

export const region = () => { const r = (navigator.language || "").split("-")[1]; return /^[A-Z]{2}$/.test(r || "") ? r : "US"; };
const ORDER = {
  title: ["Title", (a, b) => a.title.localeCompare(b.title)], rating: ["GOG rating", (a, b) => (b.rating || 0) - (a.rating || 0) || b.votes - a.votes],
  votes: ["Most reviewed", (a, b) => b.votes - a.votes], year: ["Oldest first", (a, b) => (a.year || 9999) - (b.year || 9999)], new: ["Newest first", (a, b) => (b.year || 0) - (a.year || 0)],
};
const PLATFORM = { windows: "Win", mac: "Mac", linux: "Linux" };

const Views = ({ view }) => html`<nav class="steam-views" aria-label="Steam">${[["owned", "", "Your Steam games"], ["store", "/store", "GOG's catalogue"]].map(([k, path, label]) =>
  html`<a href=${`#/steam${path}`} aria-current=${view === k ? "page" : undefined}>${label}</a>`)}</nav>`;
export const Steam = ({ view }) => html`<main class="page"><${Views} view=${view} />${view === "store" ? html`<${Comparison} />` : html`<${SteamOwned} />`}</main>`;

function Comparison() {
  const { steamTick, state } = useStore();
  const [d, setD] = useState(null);
  const load = () => attempt(async () => setD(await api("steam")));
  useEffect(() => { load(); }, [steamTick, state.settings.steam_enabled]);
  if (!d) return html`<p class="boot">Loading…</p>`;
  if (!d.enabled) return html`<${Intro} load=${load} />`;
  const { owned, progress: p } = d, known = owned.yes + owned.unavailable + owned.no;
  const link = (q, text) => html`<a href=${`#/library?q=${encodeURIComponent(q)}`}>${text}</a>`;
  return html`<header class="page-head"><h1>${known ? `${owned.yes} of your ${plural(known, "game")} ${owned.yes === 1 ? "is" : "are"} sold on Steam too` : "Comparing your games with Steam"}</h1></header>
    ${p && html`<div class="job-line"><p role="status">${p.label}${p.total ? `, ${p.done.toLocaleString("en")} of ${p.total.toLocaleString("en")}` : ""}. The first comparison can take half an hour. You can leave this page.</p><div class="bar"><b style=${{ width: `${p.total ? (p.done / p.total) * 100 : 0}%` }}></b></div></div>`}
    ${d.error && html`<p class="problem" role="alert">${d.error}</p>`}
    <section><h2>Your GOG games</h2><ul class="plain">
      <li>${link("steam:yes", "Sold on Steam too")}<b>${owned.yes}</b></li>
      <li>${link("steam:unavailable", "Listed on Steam, but not for sale")}<b>${owned.unavailable}</b></li>
      <li>${link("steam:no", "Not found on Steam")}<b>${owned.no}</b></li>
      ${owned.unknown > 0 && html`<li>${link("steam:unknown", "Not compared yet")}<b>${owned.unknown}</b></li>`}</ul></section>
    <${Missing} d=${d} load=${load} />`;
}

function Intro({ load }) {
  const [country, setCountry] = useState(region());
  const begin = async (e) => {
    e.preventDefault();
    if (await attempt(() => api("steam/start", { country }), "Comparison started")) { await loadState(); load(); }
  };
  return html`<header class="page-head"><h1>Compare GOG with Steam</h1></header>
    <p>See which of your GOG games Steam sells too, and which GOG games you don't own that Steam doesn't sell. You don't need a Steam account.</p>
    <p class="dim">GoGetter looks up GOG's whole catalogue. Titles GOG can't match, including some of yours, are searched for on Steam. The first comparison can take half an hour and runs in the background.</p>
    <form class="row" onSubmit=${begin}><label class="field"><span>Your country</span><input required pattern="[A-Za-z]{2}" maxlength="2" size="4" value=${country} onInput=${(e) => setCountry(e.target.value.toUpperCase())} /><small>Two letters, like PL. Stores differ by country.</small></label>
      <button class="primary">Start comparing</button></form>`;
}

function Missing({ d, load }) {
  const [text, setText] = useState(""), [show, setShow] = useState("all"), [os, setOs] = useState(""), [sort, setSort] = useState("title"), [limit, setLimit] = useState(100);
  useEffect(() => setLimit(100), [text, show, os, sort]);
  const words = fold(text).split(/\s+/).filter(Boolean);
  const shown = useMemo(() => d.games.filter((g) => (show === "all" || g.state === show) && (!os || g.platforms.includes(os))
    && words.every((w) => fold(`${g.title} ${g.developer} ${g.genres.join(" ")}`).includes(w))).sort(ORDER[sort][1]), [d, text, show, os, sort]);
  const mark = (g, value, done) => attempt(() => api("steam/mark", { product_id: g.product_id, value }), done).then(load);
  return html`<section><h2>On GOG, not on Steam, and not in your library</h2>
    <p class="dim">${d.catalogue_at ? `From ${plural(d.catalogue, "GOG game")} you don't own. Catalogue read ${ago(d.catalogue_at)}.` : "GOG's catalogue hasn't been read yet."}${d.waiting ? ` ${d.waiting.toLocaleString("en")} still to compare.` : ""} Packs, demos and unreleased games are left out. A game Steam sells under another name can end up here; choose “It's on Steam” to remove it.</p>
    ${d.games.length > 0 && html`<div class="row"><input type="search" aria-label="Search this list" placeholder="Search title, studio or genre" value=${text} onInput=${(e) => setText(e.target.value)} />
      <select aria-label="Show" value=${show} onChange=${(e) => setShow(e.target.value)}><option value="all">Not sold on Steam</option><option value="no">Not found on Steam</option><option value="unavailable">Listed, but not for sale</option></select>
      <select aria-label="Platform" value=${os} onChange=${(e) => setOs(e.target.value)}><option value="">Any platform</option><option value="linux">Linux</option><option value="windows">Windows</option><option value="mac">Mac</option></select>
      <select aria-label="Sort by" value=${sort} onChange=${(e) => setSort(e.target.value)}>${Object.entries(ORDER).map(([k, [l]]) => html`<option value=${k}>${l}</option>`)}</select></div>
    <p role="status">${plural(shown.length, "game")}</p>
    ${shown.length ? html`<div class="table-wrap"><table class="games"><thead><tr><th>Title</th><th>Steam</th><th>Platforms</th><th>Genre</th><th class="num">Year</th><th class="num">Rating</th><th><span class="sr">Correct</span></th></tr></thead>
      <tbody>${shown.slice(0, limit).map((g) => html`<tr key=${g.product_id}><td class="title">${g.store ? html`<a href=${g.store} target="_blank" rel="noreferrer">${g.title}</a>` : g.title}<small class="verdict">${g.developer}</small></td>
        <td>${g.appid && g.state === "unavailable" ? html`<a class="mini" href=${`https://store.steampowered.com/app/${g.appid}`} target="_blank" rel="noreferrer">Not for sale</a>` : html`<a class="mini" href=${`https://store.steampowered.com/search/?term=${encodeURIComponent(g.title.replace(/[™®©]/g, ""))}`} target="_blank" rel="noreferrer">Not found</a>`}</td>
        <td>${g.platforms.map((x) => PLATFORM[x] || x).join(", ")}</td><td>${g.genres[0] || ""}</td><td class="num">${g.year || ""}</td><td class="num">${g.rating ? g.rating.toFixed(1) : ""}</td>
        <td><button class="link" onClick=${() => mark(g, "yes", `${g.title} removed from the list`)}>It's on Steam</button></td></tr>`)}</tbody></table></div>
      ${shown.length > limit && html`<button onClick=${() => setLimit(limit + 200)}>Show more</button>`}` : html`<div class="empty"><p>No games match. Change the search or the filters.</p></div>`}`}
    ${d.marked.length > 0 && html`<details class="rest"><summary>${plural(d.marked.length, "game")} you marked as on Steam</summary><ul class="plain">${d.marked.map((g) => html`<li><span>${g.title}</span><button class="link" onClick=${() => mark(g, null, `${g.title} is back in the list`)}>Undo</button></li>`)}</ul></details>`}</section>`;
}
