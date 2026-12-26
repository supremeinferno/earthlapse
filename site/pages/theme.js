// White or black, before anything is drawn: a page that turns dark only once its own script runs would flash.
try {
  const kept = localStorage.getItem("theme");
  if (kept === "light" || kept === "dark") document.documentElement.dataset.theme = kept;
} catch { /* a browser can refuse to remember */ }
