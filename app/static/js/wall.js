// The storage page's wall: every game on disk as a tile whose area is the space it takes, biggest first.
import { html, useLayoutEffect, useMemo, useRef, useState } from "../vendor/preact-htm.js";
import { bytes, plural } from "./ui.js";

// Squarified treemap (Bruls, Huizing, van Wijk). `sizes` must run from big to small. Returns [x, y, w, h] for each.
export function layout(sizes, width, height) {
  const scale = (width * height) / sizes.reduce((a, b) => a + b, 0), areas = sizes.map((s) => s * scale), out = [];
  let x = 0, y = 0, w = width, h = height, i = 0;
  while (i < areas.length) {
    const side = Math.min(w, h);
    let end = i, sum = 0, worst = Infinity;
    while (end < areas.length) { // extend the row while its tiles get closer to square
      const s = sum + areas[end], next = Math.max((side * side * areas[i]) / (s * s), (s * s) / (side * side * areas[end]));
      if (next > worst) break;
      sum = s; worst = next; end++;
    }
    const across = w >= h, thick = end === areas.length ? Math.max(w, h) : sum / side;
    for (let at = 0; i < end; i++) {
      const long = areas[i] / (sum / side);
      out.push(across ? [x, y + at, thick, long] : [x + at, y, long, thick]);
      at += long;
    }
    if (across) { x += thick; w -= thick; } else { y += thick; h -= thick; }
  }
  return out;
}

const GB = 1024 ** 3;
const ZOOMS = [["All games", Infinity], ["Under 20 GB", 20 * GB], ["Under 5 GB", 5 * GB], ["Under 1 GB", GB]];

function Tile({ game, box: [x, y, w, h], point }) {
  const [broken, setBroken] = useState(false);
  const gap = Math.min(2, w / 10, h / 10), size = w > 230 && h > 170 ? "large" : w > 84 && h > 62 ? "small" : "bare";
  const show = () => point(size === "bare" ? { game, x: x + w / 2, y } : null), off = () => point(null);
  return html`<li class="tile" data-size=${size} data-status=${game.status} style=${{ left: `${x + gap}px`, top: `${y + gap}px`, width: `${w - 2 * gap}px`, height: `${h - 2 * gap}px`, background: game.color || undefined }}>
    <a href=${`#/game/${game.slug}`} aria-label=${`${game.title}, ${bytes(game.local)}${game.status === "update" ? ", update available" : ""}`} onPointerEnter=${show} onPointerLeave=${off} onFocus=${show} onBlur=${off}>
      ${game.cover && !broken && html`<img src=${`api/img/${game.product_id}/${w > h && w > 200 ? "hero" : "cover"}`} alt="" decoding="async" onError=${() => setBroken(true)} />`}
      ${size !== "bare" && html`<span class="tile-text"><strong>${game.title}</strong><span>${bytes(game.local)}</span></span>`}</a></li>`;
}

export function Wall({ games }) {
  const ref = useRef(), [width, setWidth] = useState(0), [limit, setLimit] = useState(Infinity), [tip, setTip] = useState(null);
  useLayoutEffect(() => {
    const watch = new ResizeObserver(([e]) => setWidth(Math.floor(e.contentRect.width)));
    watch.observe(ref.current);
    return () => watch.disconnect();
  }, []);
  const zooms = ZOOMS.map(([label, top]) => [label, top, games.filter((g) => g.local < top).length]).filter(([, top, n], i, all) => top === Infinity || (n > 2 && n < all[0][2]));
  const top = zooms.some((z) => z[1] === limit) ? limit : Infinity;
  const shown = useMemo(() => games.filter((g) => g.local < top).sort((a, b) => b.local - a.local), [games, top]);
  const height = Math.round(width < 640 ? width * 1.9 : Math.min(840, Math.max(440, width * 0.56)));
  const boxes = useMemo(() => (width ? layout(shown.map((g) => g.local), width, height) : []), [shown, width, height]);
  const total = shown.reduce((n, g) => n + g.local, 0);
  return html`<section class="wall-section"><header class="section-head"><div><h2>What takes the space</h2><p class="dim" role="status">${plural(shown.length, "game")}, ${bytes(total)}. Each tile's area is the space that game takes.</p></div>
      ${zooms.length > 1 && html`<div class="segmented" role="group" aria-label="Games to show">${zooms.map(([label, t]) => html`<button aria-pressed=${t === top} onClick=${() => { setTip(null); setLimit(t); }}>${label}</button>`)}</div>`}</header>
    <div class="wall" ref=${ref} style=${{ height: `${height}px` }}><ul>${boxes.map((box, i) => html`<${Tile} key=${shown[i].slug} game=${shown[i]} box=${box} point=${setTip} />`)}</ul>
      ${tip && html`<p class="wall-tip" aria-hidden="true" data-below=${String(tip.y < 60)} style=${{ left: `${Math.min(Math.max(tip.x, 130), width - 130)}px`, top: `${tip.y}px` }}><strong>${tip.game.title}</strong><span>${bytes(tip.game.local)}</span></p>`}</div></section>`;
}
