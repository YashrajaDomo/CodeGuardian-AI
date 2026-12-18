// Applies the persisted / preferred colour theme before first paint (external file so the CSP needs no inline script).
(function () {
  try {
    var t = localStorage.getItem("cg.theme");
    if (t !== "light" && t !== "dark") {
      t = window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
    }
    document.documentElement.dataset.theme = t;
    document.documentElement.classList.toggle("dark", t === "dark");
  } catch (e) {}
})();
    
