// Colors and icon. Chosen per browser, so they live in localStorage and not in the server's settings.
export const THEMES = [["", "Match my device"], ["dark", "Bottle green"], ["light", "Pale green"], ["amethyst", "Amethyst"], ["lilac", "Lilac"],
  ["galaxy", "Galaxy"], ["oxblood", "Oxblood"], ["midnight", "Midnight"]];
// The first of each is the default; index.html names the default icon too.
export const ICONS = [["dpad", "D-pad"], ["shelf", "Shelf"], ["fetch", "Fetch"], ["letter", "Letter G"], ["planet", "Planet"]];

const read = (key, list) => {
  let v = "";
  try { v = localStorage.getItem(key) || ""; } catch { /* storage blocked */ }
  return list.some(([id]) => id === v) ? v : list[0][0];
};
export const savedLook = () => ({ theme: read("theme", THEMES), icon: read("icon", ICONS) });
export function showLook({ theme, icon }) {
  if (theme) document.documentElement.dataset.theme = theme; else delete document.documentElement.dataset.theme;
  document.querySelector("link[rel=icon]").href = `icons/${icon}.svg`;
}
export function keepLook({ theme, icon }) {
  try { localStorage.setItem("theme", theme); localStorage.setItem("icon", icon); } catch { /* this visit only */ }
}
