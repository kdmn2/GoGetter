import { html, render, useEffect, useState } from "../vendor/preact-htm.js";
import { Game } from "./game.js";
import { Library } from "./library.js";
import { Downloads, fraction, progressText, Settings, Storage } from "./pages.js";
import { Steam } from "./steam.js";
import { api, connect, loadGames, loadJobs, loadState, set, settingsNow, useStore } from "./store.js";
import { bytes, ConfirmHost, go, Icon, plural } from "./ui.js";

const parse = () => {
  const [path, qs] = location.hash.replace(/^#\/?/, "").split("?");
  const [page, slug] = path.split("/");
  return { page: page || "library", slug: slug && decodeURIComponent(slug), q: new URLSearchParams(qs).get("q") };
};

function Unlock() {
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const submit = async (e) => {
    e.preventDefault();
    try { await api("session", { password }); set({ locked: false }); await start(); } catch (err) { setError(err.message); setPassword(""); }
  };
  return html`<main class="welcome"><h1>GoGetter is locked</h1><form class="signin" onSubmit=${submit}><label class="field"><span>Password</span><input type="password" autocomplete="current-password" autofocus value=${password} onInput=${(e) => setPassword(e.target.value)} /></label>
    ${error && html`<p class="problem" role="alert">${error}</p>`}<button class="primary" disabled=${!password}>Unlock</button></form></main>`;
}

function Strip() {
  const { jobs } = useStore();
  const running = jobs.active.find((j) => j.state === "running"), waiting = jobs.active.filter((j) => j.state === "queued").length;
  if (!running && !waiting) return null;
  const [done, total] = running ? fraction(running) : [0, 1];
  return html`<aside class="strip" aria-label="Current download"><b style=${{ width: `${(done / total) * 100}%` }}></b>
    <a href="#/downloads"><strong>${running ? (running.type === "refresh" ? "Checking GOG for updates" : running.title) : jobs.paused ? "Downloads are paused" : "Waiting to start"}</strong><span>${running ? progressText(running) : ""}</span></a>
    ${waiting > 0 && html`<span class="strip-more">${waiting} more</span>`}
    <button class="quiet icon-only" aria-label=${jobs.paused ? "Resume downloads" : "Pause downloads"} onClick=${() => api("jobs/pause", { paused: !jobs.paused }).catch(() => {})}><${Icon} name=${jobs.paused ? "play" : "pause"} /></button></aside>`;
}

function App() {
  const s = useStore();
  const [route, setRoute] = useState(parse());
  const [query, setQueryState] = useState(route.q || "");
  useEffect(() => {
    const on = () => { const r = parse(); setRoute(r); if (r.page === "library" && r.q !== null) setQueryState(r.q); };
    addEventListener("hashchange", on);
    return () => removeEventListener("hashchange", on);
  }, []);
  // Keep the search in the address so it survives a reload and can be bookmarked.
  const setQuery = (q) => { setQueryState(q); history.replaceState(null, "", q ? `#/library?q=${encodeURIComponent(q)}` : "#/"); setRoute(parse()); };
  const home = () => go(query ? `/library?q=${encodeURIComponent(query)}` : "/");
  const inLibrary = route.page === "library" || route.page === "game";
  const title = { downloads: "Downloads", storage: "Storage", steam: "Steam", settings: "Settings" }[route.page];
  useEffect(() => { document.title = title ? `${title} | GoGetter` : "GoGetter"; if (route.page !== "game") scrollTo(0, 0); }, [route.page]);

  if (s.locked) return html`<${Unlock} />`;
  if (!s.ready) return html`<p class="boot">${s.failed || "Loading your library…"}</p>`;
  const tab = (page, label, n) => html`<a href=${`#/${page === "library" ? "" : page}`} aria-current=${(page === "library" ? inLibrary : route.page === page) ? "page" : undefined}
    onClick=${page === "library" ? (e) => { e.preventDefault(); home(); } : undefined}>${label}${n ? html`<em>${n}</em>` : null}</a>`;
  return html`<header class="top"><a class="brand" href="#/" onClick=${(e) => { e.preventDefault(); setQuery(""); go("/"); }}><img src=${`icons/${settingsNow().icon}.svg`} alt="" width="26" height="26" />GoGetter</a>
      <nav aria-label="Main">${tab("library", "Library")}${tab("downloads", "Downloads", s.jobs.active.length)}${tab("storage", "Storage")}${tab("steam", "Steam")}${tab("settings", "Settings")}</nav>
      ${s.state.demo && html`<span class="demo" title="Sample library. Nothing is downloaded from GOG.">Demo data</span>`}</header>
    ${s.offline && html`<p class="notice banner" role="alert">Lost contact with GoGetter. Trying again…</p>`}
    ${!s.state.signed_in && s.games.length > 0 && route.page !== "settings" && html`<p class="notice banner">You're signed out of GOG, so updates can't be checked or downloaded. <a href="#/settings">Sign in</a></p>`}
    ${Object.keys(s.draft).length > 0 && route.page !== "settings" && html`<p class="notice banner">Some settings aren't saved yet. <a href="#/settings">Go back to them</a></p>`}
    ${inLibrary && html`<${Library} query=${query} setQuery=${setQuery} />`}
    ${route.page === "downloads" && html`<${Downloads} />`}${route.page === "storage" && html`<${Storage} />`}${route.page === "steam" && html`<${Steam} view=${route.slug === "store" ? "store" : "owned"} />`}${route.page === "settings" && html`<${Settings} />`}
    ${route.page === "game" && html`<${Game} slug=${route.slug} close=${home} search=${(q) => { setQueryState(q); go(`/library?q=${encodeURIComponent(q)}`); }} />`}
    <${Strip} /><${ConfirmHost} />
    <div class="toasts" role="status" aria-live="polite">${s.toasts.map((t) => html`<p key=${t.id} data-bad=${t.bad}>${t.text}</p>`)}</div>`;
}

async function start() {
  const session = await api("session");
  if (session.locked) return set({ locked: true });
  await Promise.all([loadState(), loadGames(), loadJobs()]);
  set({ ready: true });
  connect();
}
document.getElementById("app").textContent = "";
render(html`<${App} />`, document.getElementById("app"));
start().catch((e) => set({ failed: e.message }));
