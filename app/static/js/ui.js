import { html, useEffect, useRef, useState } from "../vendor/preact-htm.js";
import { STATUS } from "./search.js";

export const plural = (n, one, many = `${one}s`) => `${n.toLocaleString("en")} ${n === 1 ? one : many}`;
export function bytes(n) {
  if (!n) return "0 MB";
  if (n >= 1024 ** 4) return `${(n / 1024 ** 4).toFixed(2)} TB`;
  if (n >= 1024 ** 3) return `${(n / 1024 ** 3).toFixed(n >= 1024 ** 4 / 100 ? 0 : 1)} GB`;
  if (n >= 1024 ** 2) return `${Math.round(n / 1024 ** 2)} MB`;
  return `${Math.max(1, Math.round(n / 1024))} KB`;
}
export function ago(ts) {
  if (!ts) return "never";
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "just now";
  for (const [size, unit] of [[31536000, "year"], [2592000, "month"], [86400, "day"], [3600, "hour"], [60, "minute"]])
    if (s >= size) return `${plural(Math.floor(s / size), unit)} ago`;
}
export const when = (ts) => new Date(ts * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
export const names = (a) => (a.length < 2 ? a.join("") : `${a.slice(0, -1).join(", ")} and ${a.at(-1)}`);
export const go = (path) => { location.hash = path; };

const PATHS = {
  search: "M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13ZM15.5 15.5 20 20", close: "M6 6l12 12M18 6 6 18",
  down: "M12 4v11M7 11l5 5 5-5M5 20h14", star: "M12 4l2.4 5.2 5.6.7-4.1 3.9 1 5.7L12 16.7 7.1 19.5l1-5.7L4 9.9l5.6-.7Z",
  covers: "M5 4h6v7H5zM13 4h6v7h-6zM5 13h6v7H5zM13 13h6v7h-6z", shelf: "M5 5h3v14H5zM10 5h5v14h-5zM17 5h2v14h-2zM3 21h18",
  table: "M4 6h16M4 12h16M4 18h16", pause: "M8 5v14M16 5v14", play: "M8 5l11 7-11 7Z", up: "M12 19V5M6 11l6-6 6 6",
  dn: "M12 5v14M6 13l6 6 6-6", eye: "M3 12s3.5-6 9-6 9 6 9 6-3.5 6-9 6-9-6-9-6ZM12 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5Z", check: "M5 12.5l4.5 4.5L19 7.5", left: "M15 5l-7 7 7 7", right: "M9 5l7 7-7 7", expand: "M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5", filter: "M4 6h16M7 12h10M10 18h4", more: "M5 12h.01M12 12h.01M19 12h.01",
};
export const Icon = ({ name, fill }) => html`<svg class="icon" viewBox="0 0 24 24" aria-hidden="true" fill=${fill ? "currentColor" : "none"}
  stroke="currentColor" stroke-width=${name === "more" ? 3 : 1.8} stroke-linecap="round" stroke-linejoin="round"><path d=${PATHS[name]} /></svg>`;

export const Status = ({ value, short }) => html`<span class="status" data-status=${value}><i aria-hidden="true"></i>${short || STATUS[value] || value}</span>`;

export const Bar = ({ value, total, label }) => {
  const pct = total ? Math.min(100, (value / total) * 100) : 0;
  return html`<div class="bar" role="progressbar" aria-label=${label} aria-valuemin="0" aria-valuemax="100" aria-valuenow=${Math.round(pct)}><b style=${{ width: `${pct}%` }}></b></div>`;
};

export function Cover({ game, eager }) {
  const [broken, setBroken] = useState(false);
  if (!game.cover || broken) return html`<span class="cover blank" style=${{ background: game.color || undefined }}><span>${game.title}</span></span>`;
  return html`<img class="cover" src=${`api/img/${game.product_id}/cover`} alt="" loading=${eager ? "eager" : "lazy"} decoding="async"
    style=${{ background: game.color || undefined }} onError=${() => setBroken(true)} />`;
}

export function Dialog({ title, onClose, children, wide }) {
  const ref = useRef();
  useEffect(() => { ref.current.showModal(); }, []);
  return html`<dialog ref=${ref} class=${wide ? "wide" : ""} aria-label=${title} onClose=${onClose}
    onClick=${(e) => e.target === ref.current && ref.current.close()}>
    <div class="dialog-body"><header><h2>${title}</h2><button class="quiet icon-only" aria-label="Close" onClick=${() => ref.current.close()}><${Icon} name="close" /></button></header>${children}</div></dialog>`;
}

let asker;
export const confirmAction = (q) => new Promise((resolve) => asker?.({ ...q, resolve }));
export function ConfirmHost() {
  const [q, setQ] = useState(null);
  const answer = useRef(false);
  asker = (x) => { answer.current = false; setQ(x); };
  if (!q) return null;
  return html`<${Dialog} title=${q.title} onClose=${() => { setQ(null); q.resolve(answer.current); }}>
    <p>${q.text}</p><div class="row end">
      <button onClick=${(e) => e.target.closest("dialog").close()}>${q.no || "Keep them"}</button>
      <button class="danger" onClick=${(e) => { answer.current = true; e.target.closest("dialog").close(); }}>${q.yes}</button></div></${Dialog}>`;
}

export function Menu({ label, children, icon = "more" }) {
  const ref = useRef();
  useEffect(() => {
    const away = (e) => { if (ref.current?.open && !ref.current.contains(e.target)) ref.current.open = false; };
    addEventListener("pointerdown", away);
    return () => removeEventListener("pointerdown", away);
  }, []);
  return html`<details class="menu" ref=${ref} onKeyDown=${(e) => { if (e.key === "Escape" && ref.current.open) { e.stopPropagation(); ref.current.open = false; ref.current.firstChild.focus(); } }}
    onClick=${(e) => { if (e.target.closest(".menu-items button")) ref.current.open = false; }}>
    <summary aria-label=${label} title=${label}><${Icon} name=${icon} /></summary><div class="menu-items">${children}</div></details>`;
}

export const Switch = ({ checked, onChange, label, hint }) => html`<label class="switch"><input type="checkbox" role="switch" checked=${checked}
  onChange=${(e) => onChange(e.target.checked)} /><i aria-hidden="true"></i><span>${label}${hint && html`<small>${hint}</small>`}</span></label>`;

// Platforms, languages and file types: used for global defaults and for single games.
export function FilterEditor({ value, options, onChange }) {
  const pick = (key, code, on) => {
    const next = on ? [...value[key], code] : value[key].filter((c) => c !== code);
    onChange({ [key]: next });
  };
  const group = (key, modeKey, title, opts, collapse) => {
    const chosen = value[key];
    const nameOf = Object.fromEntries(opts.map((o) => [o.code, o.name]));
    const shown = collapse ? opts.filter((o) => chosen.includes(o.code)) : opts;
    return html`<fieldset><legend>${title}</legend>
      <div class="checks">${shown.map((o) => html`<label class="check" key=${o.code}><input type="checkbox" checked=${chosen.includes(o.code)}
        disabled=${chosen.length === 1 && chosen[0] === o.code} onChange=${(e) => pick(key, o.code, e.target.checked)} /><span>${o.name}</span></label>`)}
        ${collapse && html`<select aria-label="Add a language" value="" onChange=${(e) => { if (e.target.value) pick(key, e.target.value, true); e.target.value = ""; }}>
          <option value="">Add a language</option>${opts.filter((o) => !chosen.includes(o.code)).map((o) => html`<option value=${o.code}>${o.name}</option>`)}</select>`}
      </div>
      ${modeKey && chosen.length > 1 && html`<div class="mode"><select aria-label=${`${title} preference`} value=${value[modeKey]} onChange=${(e) => onChange({ [modeKey]: e.target.value })}>
        <option value="all">Download all of them</option><option value="first">Download only the first one a game has</option></select>
        ${value[modeKey] === "first" && html`<ol class="order">${chosen.map((c, i) => html`<li key=${c}>${nameOf[c]}${i > 0 && html`<button class="quiet icon-only"
          aria-label=${`Prefer ${nameOf[c]} over ${nameOf[chosen[i - 1]]}`} onClick=${() => { const n = [...chosen]; [n[i - 1], n[i]] = [n[i], n[i - 1]]; onChange({ [key]: n }); }}><${Icon} name="up" /></button>`}</li>`)}</ol>`}</div>`}
    </fieldset>`;
  };
  return html`<div class="filters-editor">
    ${group("platforms", "platform_mode", "Platforms", options.platforms)}
    ${group("languages", "language_mode", "Languages", options.languages, true)}
    ${group("include", null, "File types", options.include)}</div>`;
}
