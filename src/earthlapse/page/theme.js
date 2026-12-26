// White or black, for the page of `earthlapse web` and for every page of the website. This runs before anything is
// drawn, since a page that turned black later would flash. What the look is stands in one place, <html data-theme>:
// page.css takes the colours and the sign on the button from there.
"use strict";

{
  const root = document.documentElement;

  function kept() {
    try {
      return localStorage.getItem("theme") === "dark" ? "dark" : "light";
    } catch {
      return root.dataset.theme || "light"; // a browser can refuse to remember
    }
  }

  function wear(look) {
    if (root.dataset.theme !== look) {
      root.classList.add("turning"); // nothing fades: a label would be white on white until its button is black
      root.dataset.theme = look;
      document.querySelector('meta[name="color-scheme"]').content = look; // what a browser draws before it has page.css
      requestAnimationFrame(() => requestAnimationFrame(() => root.classList.remove("turning")));
    }
    const button = document.getElementById("theme"), bar = document.querySelector('meta[name="theme-color"]');
    if (button) button.setAttribute("aria-label", look === "dark" ? "Switch to white" : "Switch to black");
    if (button && bar) bar.content = getComputedStyle(root).getPropertyValue("--paper").trim(); // a phone's address bar
  }

  wear(kept());
  addEventListener("DOMContentLoaded", () => wear(kept())); // now there is a button
  addEventListener("pageshow", () => wear(kept())); // Back brings a page as it was left, in the look it had then
  addEventListener("storage", () => wear(kept())); // turned in another tab

  addEventListener("click", (event) => {
    if (!event.target.closest("#theme")) return;
    event.stopImmediatePropagation(); // an older page.js that a browser still has would turn it back
    const next = root.dataset.theme === "dark" ? "light" : "dark";
    try { localStorage.setItem("theme", next); } catch { /* only until the page closes */ }
    wear(next);
  }, true);
}
