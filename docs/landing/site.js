/* Facetmark v3 landing runtime: theme toggle & copy buttons */
(function () {
  var root = document.documentElement;
  document.querySelectorAll("[data-theme-toggle]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      try { localStorage.setItem("fm-theme", next); } catch (e) {}
    });
  });
  document.querySelectorAll("[data-copy]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var box = btn.closest(".code-win");
      var code = box && box.querySelector("pre code");
      if (!code || !navigator.clipboard) return;
      navigator.clipboard.writeText(code.textContent || "").then(function () {
        var orig = btn.getAttribute("data-label") || "Copy";
        btn.textContent = btn.getAttribute("data-done") || "Copied";
        setTimeout(function () { btn.textContent = orig; }, 1600);
      });
    });
  });
})();
