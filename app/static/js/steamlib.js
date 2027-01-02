// "Your Steam games": which games of a Steam account GOG sells, and for how much.
import { html, useEffect, useMemo, useState } from "../vendor/preact-htm.js";
import { fold } from "./search.js";
import { region } from "./steam.js";
import { api, attempt, useStore } from "./store.js";
import { ago, confirmAction, plural } from "./ui.js";

const LIST = "https://store.steampowered.com/dynamicstore/userdata/";
const name = (a, b) => a.title.localeCompare(b.title);
const ORDER = {
  discount: ["Biggest discount", (a, b) => b.discount - a.discount || a.price - b.price || name(a, b)], price: ["Lowest price", (a, b) => a.price - b.price || name(a, b)],
  rating: ["GOG rating", (a, b) => (b.rating || 0) - (a.rating || 0) || b.votes - a.votes], title: ["Title", name],
};

// Picks the owned games out of the page Steam shows. The rest of it (wishlist, preferences) never leaves the browser.
export function ownedApps(text) {
  try {
    const apps = JSON.parse(text).rgOwnedApps;
    if (Array.isArray(apps)) return apps.filter(Number.isInteger);
  } catch { /* cut off, or copied with something around it */ }
  const found = /"?rgOwnedApps"?\s*:\s*\[([\d\s,]*)\]/.exec(text);
  return found ? (found[1].match(/\d+/g) || []).map(Number) : null;
}

function Paste({ d, load, cancel }) {
  const [text, setText] = useState(""), [country, setCountry] = useState(d.saved_at ? d.country : region());
  const apps = useMemo(() => (text.trim() ? ownedApps(text) : undefined), [text]);
  const problem = apps === null ? "This isn't the list from Steam. Copy everything on the page that opens, and paste it here."
    : apps?.length === 0 ? "This list is empty. Sign in to Steam in this browser, reload Steam's page, and copy it again." : "";
  const save = async (e) => {
    e.preventDefault();
    if (await attempt(() => api("steam/owned", { apps, country }), "Looking for your games on GOG")) { await load(); cancel?.(); }
  };
  return html`<form class="paste" onSubmit=${save}>
    <ol class="steps"><li><p>Open your list on Steam. You need to be signed in to Steam in this browser. The page is plain text, and only you can see yours.</p>
        <a class="button" href=${LIST} target="_blank" rel="noreferrer">Open my Steam list</a></li>
      <li><p>Select everything on that page (Ctrl+A, or ⌘A on a Mac) and copy it. In Firefox, use the Copy button at the top of the page.</p></li>
      <li><label class="field"><span>Paste it here</span><textarea rows="4" spellcheck="false" autocomplete="off" value=${text} onInput=${(e) => setText(e.target.value)} aria-describedby="paste-state"></textarea></label>
        <p id="paste-state" role="status" class=${problem ? "problem" : "dim"}>${problem || (apps ? `Found ${plural(apps.length, "item")}, including DLC. Only their numbers are sent to GoGetter.` : "Only the numbers of your games are sent to GoGetter, not your wishlist or anything else on the page.")}</p></li></ol>
    <div class="row"><label class="field"><span>Your country, for prices</span><input required pattern="[A-Za-z]{2}" maxlength="2" size="4" value=${country} onInput=${(e) => setCountry(e.target.value.toUpperCase())} /></label></div>
    <div class="row"><button class="primary" disabled=${!apps?.length}>Find them on GOG</button>${cancel && html`<button type="button" onClick=${cancel}>Cancel</button>`}</div></form>`;
}

export function SteamOwned() {
  const { steamTick, games } = useStore();
  const [d, setD] = useState(null), [pasting, setPasting] = useState(false);
  const load = () => attempt(async () => setD(await api("steam/owned")));
  useEffect(() => { load(); }, [steamTick, games.length]);
  if (!d) return html`<p class="boot">Loading…</p>`;
  if (!d.saved_at) return html`<header class="page-head"><h1>Find your Steam games on GOG</h1></header>
    <p>See which games you own on Steam are sold on GOG, and what they cost there now. GOG sells its games separately, so owning one on Steam doesn't give you the GOG copy.</p><${Paste} d=${d} load=${load} />`;
  const { progress: p } = d, count = d.games.length + d.owned;
  const forget = async () => { if (await confirmAction({ title: "Forget your Steam games?", text: "GoGetter deletes this list. Nothing changes on Steam or GOG, and you can paste the list again.", yes: "Forget them", no: "Keep them" })) attempt(() => api("steam/owned/clear", {}), "Steam list deleted").then(load); };
  return html`<header class="page-head"><h1>${count ? `${plural(count, "game")} you own on Steam ${count === 1 ? "is" : "are"} on GOG` : p || d.waiting ? "Finding your Steam games on GOG" : "None of your Steam games were found on GOG"}</h1></header>
    ${p && html`<div class="job-line"><p role="status">${p.label}${p.total ? `, ${p.done.toLocaleString("en")} of ${p.total.toLocaleString("en")}` : ""}. A big library takes a few minutes. You can leave this page.</p><div class="bar"><b style=${{ width: `${p.total ? (p.done / p.total) * 100 : 0}%` }}></b></div></div>`}
    ${d.error && html`<p class="problem" role="alert">${d.error}</p>`}
    <section><ul class="plain"><li><span>On GOG, and not in your GOG library</span><b>${d.games.length}</b></li><li><span>You already have them on GOG</span><b>${d.owned}</b></li>
        <li><span>Not found on GOG</span><b>${d.absent.length}</b></li></ul>
      <p class="dim">List from Steam added ${ago(d.saved_at)}.${d.offers_at ? ` GOG prices for ${d.country} read ${ago(d.offers_at)}.` : ""}${d.other ? ` ${plural(d.other, "other item")} on your account, such as DLC and tools, ${d.other === 1 ? "is" : "are"} left out.` : ""}${d.waiting && !p ? ` ${d.waiting.toLocaleString("en")} still to look up.` : ""}</p>
      <div class="row"><button onClick=${() => setPasting(!pasting)} aria-expanded=${pasting}>Update the list from Steam</button><button class="quiet" onClick=${forget}>Forget my Steam games</button></div>
      ${pasting && html`<${Paste} d=${d} load=${load} cancel=${() => setPasting(false)} />`}</section>
    <${Offers} d=${d} load=${load} />`;
}

function Offers({ d, load }) {
  const [text, setText] = useState(""), [sale, setSale] = useState(false), [sort, setSort] = useState("discount"), [limit, setLimit] = useState(100);
  useEffect(() => setLimit(100), [text, sale, sort]);
  const words = fold(text).split(/\s+/).filter(Boolean);
  const match = (g) => words.every((w) => fold(`${g.title} ${g.offer || ""}`).includes(w));
  const shown = useMemo(() => d.games.filter((g) => (!sale || g.discount > 0) && match(g)).sort(ORDER[sort][1]), [d, text, sale, sort]);
  const hide = (g, hidden) => attempt(() => api("steam/owned/hide", { appid: g.appid, hidden }), hidden ? `${g.title} removed from the list` : `${g.title} is back in the list`).then(load);
  const key = (t) => fold(t).replace(/[^\p{L}\p{N}]/gu, "");
  const note = (g) => (key(g.offer) === key(g.title) ? "" : g.how === "pack" ? `Sold as part of ${g.offer}` : g.how === "title" ? `Matched by title: ${g.offer}` : `On GOG as ${g.offer}`);
  const steam = (g) => html`<a href=${`https://store.steampowered.com/app/${g.appid}`} target="_blank" rel="noreferrer">${g.title}</a>`;
  return html`${d.games.length > 0 && html`<section><h2>On GOG, and not in your library</h2>
      <div class="row"><input type="search" aria-label="Search this list" placeholder="Search by title" value=${text} onInput=${(e) => setText(e.target.value)} />
        <select aria-label="Sort by" value=${sort} onChange=${(e) => setSort(e.target.value)}>${Object.entries(ORDER).map(([k, [l]]) => html`<option value=${k}>${l}</option>`)}</select>
        <label class="check"><input type="checkbox" checked=${sale} onChange=${(e) => setSale(e.target.checked)} /><span>Only on sale</span></label></div>
      <p role="status">${plural(shown.length, "game")}</p>
      ${shown.length ? html`<div class="table-wrap"><table class="games offers"><thead><tr><th>Title</th><th class="num">GOG price</th><th class="num">Discount</th><th class="num">Year</th><th class="num">Rating</th><th><span class="sr">Correct</span></th></tr></thead>
        <tbody>${shown.slice(0, limit).map((g) => html`<tr key=${g.appid}><td class="title"><a href=${g.store} target="_blank" rel="noreferrer">${g.title}</a>${note(g) && html`<small class="verdict">${note(g)}</small>`}</td>
          <td class="num">${g.discount > 0 && html`<s><span class="sr">Was </span>${g.base}</s> `}<b>${g.price ? g.final : "Free"}</b></td><td class="num">${g.discount > 0 ? html`<span class="off">−${g.discount}%</span>` : ""}</td>
          <td class="num">${g.year || ""}</td><td class="num">${g.rating ? g.rating.toFixed(1) : ""}</td>
          <td><button class="link" aria-label=${`Remove ${g.title} from the list`} onClick=${() => hide(g, true)}>Remove</button></td></tr>`)}</tbody></table></div>
        ${shown.length > limit && html`<button onClick=${() => setLimit(limit + 200)}>Show more</button>`}` : html`<div class="empty"><p>No games match. Change the search or the filter.</p></div>`}</section>`}
    ${d.absent.length > 0 && html`<details class="rest"><summary>${plural(d.absent.length, "game")} not found on GOG</summary><p class="dim">GOG may sell one of these under another name.</p>
      <ul class="plain">${d.absent.map((g) => html`<li key=${g.appid}><span>${steam(g)}</span><a href=${`https://www.gog.com/en/games?query=${encodeURIComponent(g.title.replace(/[™®©]/g, ""))}`} target="_blank" rel="noreferrer">Search GOG</a></li>`)}</ul></details>`}
    ${d.hidden.length > 0 && html`<details class="rest"><summary>${plural(d.hidden.length, "game")} you removed</summary><ul class="plain">${d.hidden.map((g) => html`<li key=${g.appid}><span>${steam(g)}</span><button class="link" onClick=${() => hide(g, false)}>Undo</button></li>`)}</ul></details>`}`;
}
