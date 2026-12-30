// The search language. The query text is the single source of truth: facets, saved searches and the
// search box all edit the same string.

const GB = 1024 ** 3;
const UNITS = { b: 1, kb: 1024, mb: 1024 ** 2, gb: GB, tb: GB * 1024 };
export const fold = (s) => String(s ?? "").normalize("NFD").replace(/[\u0300-\u036f™®©]/g, "").toLowerCase();
const list = (...values) => values.flat().filter(Boolean);

export const STATUS = {
  update: "Update available", current: "Up to date", partial: "Incomplete", none: "Not downloaded", unavailable: "No matching files",
};
// Your own verdict on running a game under Linux; "untried" is a game without one.
export const LINUX = { untried: "Not tried", works: "Works", "needs-work": "Needs work", ported: "Ported", broken: "Doesn't work" };
export const STEAM = { yes: "Sold on Steam too", unavailable: "Listed, not for sale", no: "Not found on Steam", unknown: "Not compared yet" };
const LANGUAGE_NAMES = {};
export function setLanguages(options) { for (const o of options) LANGUAGE_NAMES[o.code] = o.name; }

const text = (get) => ({ kind: "text", get });
const num = (get, parse = Number) => ({ kind: "number", get, parse });
const date = (get) => ({ kind: "date", get });

// Offered for Windows and nothing else, so on Linux it needs Wine, a source port or similar.
export const windowsOnly = (g) => g.platforms?.length === 1 && g.platforms[0] === "windows";
export const platformsOf = (g) => [...(g.platforms || []), ...(windowsOnly(g) ? ["windows-only"] : [])];

export const FIELDS = {
  status: { kind: "exact", get: (g) => [g.status, g.local > 0 && "downloaded", g.damaged > 0 && "damaged"], values: () => [...Object.keys(STATUS), "downloaded", "damaged"], hint: "update, none, partial, downloaded" },
  platform: { kind: "exact", get: platformsOf, values: () => ["windows", "mac", "linux", "windows-only"], hint: "windows, mac, linux or windows-only" },
  linux: { kind: "exact", get: (g) => [g.linux || "untried"], values: () => Object.keys(LINUX), hint: "your verdict: untried, works, needs-work" },
  steam: { kind: "exact", get: (g) => [g.steam || "unknown"], values: () => Object.keys(STEAM), hint: "whether Steam sells it: yes, unavailable, no" },
  lang: { kind: "exact", get: (g) => (g.languages || []).flatMap((c) => [c, LANGUAGE_NAMES[c]]), hint: "installer language, like pl" },
  genre: { ...text((g) => g.genres), hint: "like strategy" },
  theme: { ...text((g) => g.themes), hint: "like atmospheric" },
  feature: { ...text((g) => g.features), hint: "like co-op" },
  tag: { ...text((g) => g.tags), hint: "your own tags" },
  dev: { ...text((g) => g.developers), hint: "developer" },
  pub: { ...text((g) => g.publishers), hint: "publisher" },
  series: { ...text((g) => [g.series]), hint: "game series" },
  title: { ...text((g) => [g.title, g.slug]), hint: "only the title" },
  file: { ...text((g) => [g.names]), hint: "installer or extra file name" },
  note: { ...text((g) => [g.note]), hint: "your notes" },
  size: { ...num((g) => g.size, parseSize), hint: "download size, like >10gb" },
  disk: { ...num((g) => g.local, parseSize), hint: "space used, like >1gb" },
  year: { ...num((g) => g.year), hint: "like 1998..2004" },
  rating: { ...num((g) => g.rating), hint: "GOG rating, like >=4.5" },
  dlc: { ...num((g) => g.dlc), hint: "number of DLCs, like >0" },
  added: { ...date((g) => g.first_seen), hint: "like <30d or >2024-01-01" },
  updated: { ...date((g) => g.changed_at), hint: "changed on GOG, like <7d" },
  verified: { ...date((g) => g.checked_at), hint: "files compared with GOG, like >90d" },
  is: { kind: "flag", values: () => ["watched", "favorite", "hidden", "new", "customized", "auto-updating", "flagged"], hint: "watched, favorite, hidden, new" },
  has: { kind: "flag", values: () => ["dlc", "tag", "note", "old", "extras"], hint: "dlc, tag, note, old" },
};
const FLAGS = {
  "is:watched": (g) => g.watched, "is:favorite": (g) => g.favorite, "is:hidden": (g) => g.hidden, "is:new": (g) => g.is_new, "is:customized": (g) => g.custom,
  "is:auto-updating": (g, ctx) => (g.auto_update === null ? ctx.autoUpdate : g.auto_update), "is:flagged": (g) => g.gog_flag,
  "has:dlc": (g) => g.dlc > 0, "has:tag": (g) => g.tags.length, "has:note": (g) => g.note, "has:old": (g) => g.old_count > 0,
  "has:extras": (g) => /\.zip\b/.test(g.names || ""),
};
export const SORTS = {
  title: { label: "Title", get: (g) => fold(g.title).replace(/^(the|a|an) /, "") },
  added: { label: "Recently added", get: (g) => g.first_seen, desc: true },
  updated: { label: "Recently changed on GOG", get: (g) => g.changed_at || 0, desc: true },
  size: { label: "Download size", get: (g) => g.size, desc: true },
  disk: { label: "Space used", get: (g) => g.local, desc: true },
  year: { label: "Release year", get: (g) => g.year || 0, desc: true },
  rating: { label: "GOG rating", get: (g) => g.rating || 0, desc: true },
};

export function parseSize(s) {
  const m = /^([\d.]+)\s*([kmgt]?b)?$/.exec(s.toLowerCase());
  return m ? Number(m[1]) * UNITS[m[2] || "gb"] : NaN;
}
function parseDate(s) {
  const rel = /^(\d+)([dwmy])$/.exec(s);
  if (rel) return { ago: Number(rel[1]) * { d: 1, w: 7, m: 30, y: 365 }[rel[2]] * 86400 };
  const t = Date.parse(s.length === 4 ? `${s}-01-01` : s);
  return { at: t / 1000 };
}

// Splits on spaces but keeps "quoted parts" together, and remembers positions for autocomplete.
export function tokenize(q) {
  const out = [];
  const re = /(-)?(?:([a-z]+):)?((?:"[^"]*"?|[^\s"])+)?/gi;
  let m;
  while (re.lastIndex < q.length && (m = re.exec(q))) {
    if (!m[0]) { re.lastIndex++; continue; }
    out.push({ start: m.index, end: re.lastIndex, not: !!m[1], key: m[2]?.toLowerCase(), raw: m[3] || "" });
  }
  return out;
}
const splitValues = (raw) => (raw.match(/(?:"[^"]*"?|[^,"])+/g) || []).map((v) => v.replace(/"/g, "").trim()).filter(Boolean);
const quote = (v) => (/[\s,"]/.test(v) ? `"${v.replace(/"/g, "")}"` : v);

function compare(field, spec) {
  const range = /^(.+?)\.\.(.+)$/.exec(spec);
  if (range) {
    const lo = field.parse(range[1]), hi = field.parse(range[2]);
    return isNaN(lo) || isNaN(hi) ? null : (v) => v >= lo && v <= hi;
  }
  const m = /^(>=|<=|>|<|=)?(.+)$/.exec(spec);
  const n = field.parse(m[2]);
  if (isNaN(n)) return null;
  return { ">": (v) => v > n, "<": (v) => v < n, ">=": (v) => v >= n, "<=": (v) => v <= n }[m[1]] || ((v) => v === n);
}
function compareDate(spec) {
  const m = /^(>=|<=|>|<)?(.+)$/.exec(spec);
  const d = parseDate(m[2]);
  if (d.ago !== undefined) {
    const older = m[1]?.startsWith(">");
    return (v) => (Date.now() / 1000 - v <= d.ago) !== !!older;
  }
  return isNaN(d.at) ? null : (v) => (m[1]?.startsWith("<") ? v < d.at : v >= d.at);
}

export function compile(query) {
  const tests = [], problems = [];
  let sort = null, showHidden = false;
  for (const t of tokenize(query)) {
    if (!t.key) {
      const word = fold(t.raw.replace(/"/g, ""));
      if (word) tests.push({ not: t.not, fn: (g) => g._text.includes(word) || (word.length > 1 && g._initials.startsWith(word)) });
      continue;
    }
    if (t.key === "sort") {
      const m = /^(-)?([a-z]+)$/.exec(t.raw);
      if (m && SORTS[m[2]]) sort = { by: m[2], flip: !!m[1] };
      else if (t.raw) problems.push(`Can't sort by “${t.raw}”. Try ${Object.keys(SORTS).join(", ")}.`);
      continue;
    }
    const f = FIELDS[t.key];
    if (!f) { problems.push(`There's no “${t.key}:” filter. Try ${Object.keys(FIELDS).slice(0, 8).map((k) => k + ":").join(" ")}`); continue; }
    const values = splitValues(t.raw);
    if (!values.length) continue;
    const any = [];
    for (const v of values) {
      if (f.kind === "flag") {
        const fn = FLAGS[`${t.key}:${v.toLowerCase().replace("favourite", "favorite")}`];
        if (!fn) { problems.push(`“${t.key}:” takes ${f.values().join(", ")}.`); continue; }
        if (t.key === "is" && v.toLowerCase() === "hidden" && !t.not) showHidden = true;
        any.push(fn);
      } else if (f.kind === "number" || f.kind === "date") {
        const fn = f.kind === "date" ? compareDate(v) : compare(f, v);
        if (!fn) { problems.push(`“${t.key}:${v}” isn't a value I can compare. Use it ${f.hint}.`); continue; }
        any.push((g) => { const x = f.get(g); return x != null && fn(x); });
      } else {
        const want = fold(v);
        any.push((g) => list(f.get(g) || []).some((x) => (f.kind === "exact" ? fold(x) === want : fold(x).includes(want))));
      }
    }
    if (any.length) tests.push({ not: t.not, key: t.key, fn: (g, ctx) => any.some((fn) => fn(g, ctx)) });
  }
  return { tests, sort, problems, showHidden };
}

export function prepare(g) {
  g._text = fold(list(g.title, g.slug.replace(/_/g, " "), g.developers, g.publishers, g.series, g.tags).join(" \n "));
  g._initials = fold(g.title).replace(/['’]/g, "").split(/[^a-z0-9]+/).filter(Boolean).map((w) => (/^\d+$/.test(w) ? w : w[0])).join("");
  return g;
}

export function run(games, compiled, ctx, ignoreKey) {
  return games.filter((g) => (compiled.showHidden || !g.hidden) &&
    compiled.tests.every((t) => (ignoreKey && t.key === ignoreKey && !t.not) || !!t.fn(g, ctx) !== t.not));
}
export function sorted(games, sort) {
  const { by, flip } = sort || { by: "title" };
  const s = SORTS[by] || SORTS.title;
  const dir = (s.desc ? -1 : 1) * (flip ? -1 : 1);
  const keyed = games.map((g) => [s.get(g), SORTS.title.get(g), g]);
  keyed.sort((a, b) => (a[0] < b[0] ? -dir : a[0] > b[0] ? dir : a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0));
  return keyed.map((k) => k[2]);
}

// ---- editing the query from facets
export function selected(query, key) {
  return tokenize(query).filter((t) => t.key === key && !t.not).flatMap((t) => splitValues(t.raw));
}
export function setValues(query, key, values) {
  const toks = tokenize(query);
  let out = "", pos = 0, placed = false;
  const piece = values.length ? `${key}:${values.map(quote).join(",")}` : "";
  for (const t of toks) {
    if (t.key !== key || t.not) continue;
    out += query.slice(pos, t.start) + (placed ? "" : piece);
    placed = true;
    pos = t.end;
  }
  out += query.slice(pos);
  if (!placed && piece) out += ` ${piece}`;
  return out.replace(/\s{2,}/g, " ").trim();
}
export function toggleValue(query, key, value) {
  const cur = selected(query, key), v = fold(value);
  return setValues(query, key, cur.some((x) => fold(x) === v) ? cur.filter((x) => fold(x) !== v) : [...cur, value]);
}

// ---- autocomplete
export function suggest(query, caret, games) {
  const tok = tokenize(query).find((t) => t.start <= caret && caret <= t.end);
  if (!tok) return null;
  const typed = query.slice(tok.start, caret).replace(/^-/, "");
  const neg = tok.not ? "-" : "";
  if (!tok.key) {
    if (!typed || typed.startsWith('"')) return null;
    const keys = [...Object.keys(FIELDS), "sort"].filter((k) => k.startsWith(typed.toLowerCase()));
    return { start: tok.start, end: tok.end, items: keys.slice(0, 6).map((k) => ({ insert: `${neg}${k}:`, label: `${k}:`, hint: FIELDS[k]?.hint || "order the results", open: true })) };
  }
  const f = FIELDS[tok.key];
  const last = typed.slice(typed.indexOf(":") + 1).split(",").pop().replace(/"/g, "");
  const head = tok.raw.includes(",") ? tok.raw.slice(0, tok.raw.lastIndexOf(",") + 1) : "";
  let values;
  if (tok.key === "sort") values = Object.keys(SORTS).map((v) => [v, SORTS[v].label]);
  else if (f?.values) values = f.values().map((v) => [v, STATUS[v] || LINUX[v] || STEAM[v] || ""]);
  else if (f?.kind === "text" && !["title", "file", "note"].includes(tok.key)) {
    const counts = new Map();
    for (const g of games) for (const v of list(f.get(g) || [])) counts.set(v, (counts.get(v) || 0) + 1);
    values = [...counts].sort((a, b) => b[1] - a[1]).map(([v, n]) => [v, `${n}`]);
  } else return null;
  const want = fold(last);
  const items = values.filter(([v]) => fold(v).includes(want) && fold(v) !== want).slice(0, 8)
    .map(([v, hint]) => ({ insert: `${neg}${tok.key}:${head}${quote(v)} `, label: v, hint }));
  return { start: tok.start, end: tok.end, items };
}
