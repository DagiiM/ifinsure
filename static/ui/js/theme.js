/* theme.js — load synchronously in <head>, before any stylesheet paints:
     <script src="/assets/js/theme.js"></script>
   Applies the saved mode, brand, density and motion choices to <html> so
   the first paint is already correct (no flash of the wrong theme).
   A query string overrides storage for previews and screenshots:
     ?theme=dark&brand=forest&density=compact&motion=reduce&feel=tonal&seed=e11d48
   Storage can be unavailable (private mode, blocked cookies): every access
   is wrapped and the page still renders in auto mode. */
(function () {
  "use strict";
  var root = document.documentElement;
  var axes = {
    theme: ["light", "dark", "dim", "contrast"],
    brand: ["violet", "forest", "ember", "seed"],
    feel: ["glass", "tonal"],
    density: ["compact", "comfortable"],
    motion: ["reduce", "full"]
  };
  var params;
  try { params = new URLSearchParams(window.location.search); } catch (e) { params = null; }

  Object.keys(axes).forEach(function (axis) {
    var value = params && params.get(axis);
    if (!value) {
      try { value = window.localStorage.getItem("ui:" + axis); } catch (e) { value = null; }
    }
    if (value && axes[axis].indexOf(value) !== -1) {
      root.setAttribute("data-" + axis, value);
    }
  });
  // A saved seed colour (#rrggbb) for the seed brand; set through the CSSOM.
  var seed = params && params.get("seed");
  if (!seed) { try { seed = window.localStorage.getItem("ui:seed"); } catch (e) { seed = null; } }
  if (seed && /^#?[0-9a-f]{6}$/i.test(seed)) root.style.setProperty("--seed", seed.charAt(0) === "#" ? seed : "#" + seed);
})();
