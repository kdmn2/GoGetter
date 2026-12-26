// Shared state, the API client and live updates.
import { useEffect, useState } from "../vendor/preact-htm.js";
import { prepare, setLanguages } from "./search.js";

export const store = { ready: false, locked: false, state: null, games: [], jobs: { active: [], recent: [] }, toasts: [], offline: false, tick: {} };
const subs = new Set();
let scheduled = false;
export function set(patch) {
  Object.assign(store, patch);
  if (scheduled) return;
  scheduled = true;
  queueMicrotask(() => { scheduled = false; for (const fn of [...subs]) fn(); });
}
export function useStore() {
  const [, bump] = useState(0);
  useEffect(() => { const fn = () => bump((n) => n + 1); subs.add(fn); return () => subs.delete(fn); }, []);
  return store;
}

export async function api(path, body, method) {
  let resp;
  try {
    resp = await fetch(`api/${path}`, {
      method: method || (body === undefined ? "GET" : "POST"), headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error("GoGetter isn't responding. Check that the container is running.");
  }
  if (resp.status === 401) { set({ locked: true }); throw new Error("Enter the password to continue."); }
  const type = resp.headers.get("content-type") || "";
  const data = type.includes("json") ? await resp.json() : await resp.text();
  if (!resp.ok) throw new Error(typeof data?.detail === "string" ? data.detail : `The request failed (${resp.status}).`);
  return data;
}

let toastId = 0;
export function toast(text, bad = false) {
  const id = ++toastId;
  set({ toasts: [...store.toasts.slice(-2), { id, text, bad }] });
  setTimeout(() => set({ toasts: store.toasts.filter((t) => t.id !== id) }), bad ? 9000 : 4000);
}
// Runs an API call and reports failure; returns undefined when it failed.
export async function attempt(fn, done) {
  try {
    const out = await fn();
    if (done) toast(typeof done === "function" ? done(out) : done);
    return out ?? true;
  } catch (e) { toast(e.message, true); }
}

export async function loadState() {
  const state = await api("state");
  setLanguages(state.options.languages);
  set({ state });
}
export async function loadGames() { set({ games: (await api("library")).map(prepare) }); }
export async function loadJobs() { set({ jobs: await api("jobs") }); }
export async function saveSettings(patch) {
  const settings = await attempt(() => api("settings", patch), "Saved");
  if (settings) set({ state: { ...store.state, settings } });
  return !!settings;
}

const dirty = new Set();
let rowTimer;
async function flushRows() {
  rowTimer = null;
  const slugs = [...dirty];
  dirty.clear();
  if (slugs.length > 12) return loadGames().catch(() => {});
  const rows = await Promise.all(slugs.map((s) => api(`library/${encodeURIComponent(s)}`).then(prepare).catch(() => null)));
  const by = new Map(rows.filter(Boolean).map((r) => [r.slug, r]));
  const known = new Set(store.games.map((g) => g.slug));
  set({ games: [...store.games.map((g) => by.get(g.slug) || g), ...[...by.values()].filter((r) => !known.has(r.slug))],
    tick: { ...store.tick, ...Object.fromEntries(slugs.map((s) => [s, Date.now()])) } });
}

let source, jobsTimer, stateTimer;
export function connect() {
  source?.close();
  let first = true;
  source = new EventSource("api/events");
  source.onopen = () => {
    if (store.offline || !first) reload();
    first = false;
    if (store.offline) set({ offline: false });
  };
  source.onerror = () => {
    set({ offline: true });
    if (source.readyState === EventSource.CLOSED) setTimeout(connect, 5000);
  };
  source.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.kind === "progress") {
      set({ jobs: { ...store.jobs, active: store.jobs.active.map((j) => (j.id === m.id ? { ...j, progress: m.progress } : j)) } });
    } else if (m.kind === "jobs") {
      stateTimer ||= setTimeout(() => { stateTimer = null; loadState().catch(() => {}); }, 1200);
      jobsTimer ||= setTimeout(() => { jobsTimer = null; loadJobs().catch(() => {}); }, 150);
    } else if (m.kind === "game") {
      dirty.add(m.slug);
      rowTimer ||= setTimeout(flushRows, 400);
    } else if (m.kind === "library") {
      loadGames().catch(() => {});
      loadState().catch(() => {});
    } else if (m.kind === "login") {
      set({ state: { ...store.state, login: { state: m.state, error: m.error, url: m.url }, signed_in: m.state === "done" || store.state.signed_in } });
    } else if (m.kind === "login_needed") {
      loadState().catch(() => {});
      toast("GOG needs you to sign in again.", true);
    }
  };
}
export const reload = () => Promise.all([loadState(), loadGames(), loadJobs()]).catch(() => {});
