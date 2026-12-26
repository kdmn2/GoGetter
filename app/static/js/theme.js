// Runs before first paint so the chosen colors never flash. The choices are listed in look.js.
try {
  const theme = localStorage.getItem("theme"), icon = localStorage.getItem("icon");
  if (/^[a-z]+$/.test(theme || "")) document.documentElement.dataset.theme = theme;
  if (/^[a-z]+$/.test(icon || "")) document.querySelector("link[rel=icon]").href = `icons/${icon}.svg`;
} catch { /* storage blocked: use the defaults */ }
