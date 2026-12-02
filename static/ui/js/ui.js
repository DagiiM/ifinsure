/* ui.js — progressive enhancement for the kit. No dependencies, ~6 KB.
   Load with <script src="/assets/js/ui.js" defer></script>.
   Every page must work without it; this file only makes things nicer.

   Hooks are data attributes (never classes, which are for styling):
     data-ui="theme-picker"     radio group named "theme" (auto|light|dark|dim|contrast)
     data-ui="pref"             any radio group; its name is the axis (brand, density, motion)
     data-ui="tabs"             ARIA tabs: roving focus, arrows, Home/End
     data-ui="sidebar-toggle"   collapses the closest .c-shell to the rail
     data-ui="copy"             copies data-copy-target's text (or data-copy-text)
     data-ui="menu"             a <details> menu: closes on Escape / outside click
     data-ui="tilt"             pointer-driven 3D tilt (.c-tilt)
     data-ui="flip"             a button inside .c-flip that flips it
     data-ui="toast"            a button that shows data-toast-message
     data-ui="sheet"            a <dialog class="c-dialog c-dialog--sheet"> with resting heights
     data-ui="seed"             an <input type=color> that sets the seed colour
     data-ui="header"           a .c-site-header--quiet: data-scroll="top" | "scrolled"
     (ripples are automatic inside data-feel="tonal")
     commandfor / command       invoker commands for <dialog> (polyfilled)
   API: window.ui.toast(message, { tone: "ok" | "bad" | "info", timeout: ms }) returns the toast */
(function () {
  "use strict";
  var root = document.documentElement;
  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

  function store(key, value) {
    try {
      if (value === null) window.localStorage.removeItem(key);
      else window.localStorage.setItem(key, value);
    } catch (e) { /* storage unavailable: the choice lasts for this page only */ }
  }
  function read(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return null; }
  }
  function each(selector, fn, scope) {
    Array.prototype.forEach.call((scope || document).querySelectorAll(selector), fn);
  }
  function motionReduced() {
    return root.getAttribute("data-motion") === "reduce" ||
      (reduceMotion.matches && root.getAttribute("data-motion") !== "full");
  }

  /* ---- Preferences: theme, brand, density, motion ---------------------- */
  function bindPref(group, axis) {
    var current = root.getAttribute("data-" + axis) || "auto";
    each("input[type=radio]", function (input) {
      input.checked = input.value === current || (input.value === "auto" && current === "auto");
      input.addEventListener("change", function () {
        if (!input.checked) return;
        var apply = function () {
          if (input.value === "auto" || input.value === "default") {
            root.removeAttribute("data-" + axis);
            store("ui:" + axis, null);
          } else {
            root.setAttribute("data-" + axis, input.value);
            store("ui:" + axis, input.value);
          }
          syncPrefs(axis, input.value);
        };
        if (document.startViewTransition && !motionReduced() && axis === "theme") {
          document.startViewTransition(apply);
        } else {
          apply();
        }
      });
    }, group);
    group.hidden = false; /* pickers ship hidden so no-JS users never see a dead control */
  }
  function syncPrefs(axis, value) {
    each('[data-ui="theme-picker"], [data-ui="pref"]', function (group) {
      var name = group.getAttribute("data-axis") || (group.getAttribute("data-ui") === "theme-picker" ? "theme" : null);
      if (name !== axis) return;
      each("input[type=radio]", function (input) { input.checked = input.value === value; }, group);
    });
  }
  each('[data-ui="theme-picker"]', function (g) { bindPref(g, "theme"); });
  each('[data-ui="pref"]', function (g) { bindPref(g, g.getAttribute("data-axis")); });

  /* ---- Tabs (WAI-ARIA Authoring Practices: automatic activation) -------- */
  each('[data-ui="tabs"]', function (tabs) {
    var list = tabs.querySelector('[role="tablist"]');
    if (!list) return;
    var tabEls = Array.prototype.slice.call(list.querySelectorAll('[role="tab"]'));
    function select(tab, focus) {
      tabEls.forEach(function (t) {
        var on = t === tab;
        t.setAttribute("aria-selected", on ? "true" : "false");
        t.tabIndex = on ? 0 : -1;
        var panel = document.getElementById(t.getAttribute("aria-controls"));
        if (panel) panel.hidden = !on;
      });
      if (focus) tab.focus();
    }
    tabEls.forEach(function (tab, i) {
      tab.addEventListener("click", function () { select(tab, false); });
      tab.addEventListener("keydown", function (e) {
        var vertical = list.getAttribute("aria-orientation") === "vertical";
        var next = vertical ? "ArrowDown" : "ArrowRight";
        var prev = vertical ? "ArrowUp" : "ArrowLeft";
        var rtl = getComputedStyle(list).direction === "rtl" && !vertical;
        var target = null;
        if (e.key === (rtl ? prev : next)) target = tabEls[(i + 1) % tabEls.length];
        else if (e.key === (rtl ? next : prev)) target = tabEls[(i - 1 + tabEls.length) % tabEls.length];
        else if (e.key === "Home") target = tabEls[0];
        else if (e.key === "End") target = tabEls[tabEls.length - 1];
        if (target) { e.preventDefault(); select(target, true); }
      });
    });
    select(tabEls.filter(function (t) { return t.getAttribute("aria-selected") === "true"; })[0] || tabEls[0], false);
  });

  /* ---- Sidebar collapse ---------------------------------------------- */
  each('[data-ui="sidebar-toggle"]', function (btn) {
    var shell = btn.closest(".c-shell");
    if (!shell) return;
    var saved = read("ui:sidebar");
    if (saved) shell.setAttribute("data-collapsed", saved);
    function sync() {
      var collapsed = shell.getAttribute("data-collapsed") === "true";
      btn.setAttribute("aria-expanded", collapsed ? "false" : "true");
      btn.setAttribute("aria-label", collapsed ? "Expand sidebar" : "Collapse sidebar");
    }
    btn.hidden = false;
    sync();
    btn.addEventListener("click", function () {
      var next = shell.getAttribute("data-collapsed") === "true" ? "false" : "true";
      shell.setAttribute("data-collapsed", next);
      store("ui:sidebar", next);
      sync();
    });
  });

  /* ---- <details> menus: Escape and outside click close them ------------ */
  function closeMenus(except) {
    each('details[data-ui="menu"][open]', function (d) { if (d !== except) d.open = false; });
  }
  document.addEventListener("click", function (e) {
    var inside = e.target.closest && e.target.closest('details[data-ui="menu"]');
    closeMenus(inside);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    var open = document.querySelector('details[data-ui="menu"][open]');
    if (open) { open.open = false; var s = open.querySelector("summary"); if (s) s.focus(); }
  });

  /* ---- Invoker commands polyfill for dialogs -------------------------- */
  var nativeCommands = "command" in HTMLButtonElement.prototype;
  if (!nativeCommands) {
    document.addEventListener("click", function (e) {
      var btn = e.target.closest && e.target.closest("button[commandfor]");
      if (!btn) return;
      var target = document.getElementById(btn.getAttribute("commandfor"));
      var cmd = btn.getAttribute("command");
      if (!target || typeof target.showModal !== "function") return;
      if (cmd === "show-modal" && !target.open) target.showModal();
      else if (cmd === "close" && target.open) target.close(btn.value || "");
    });
  }
  /* Light dismiss: a click on the backdrop closes a dialog marked for it. */
  each("dialog[data-dismiss=backdrop]", function (dlg) {
    dlg.addEventListener("click", function (e) {
      if (e.target !== dlg) return;
      var r = dlg.getBoundingClientRect();
      var inside = e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom;
      if (!inside) dlg.close("dismiss");
    });
  });

  /* ---- Toasts --------------------------------------------------------- */
  var region;
  function toast(message, opts) {
    opts = opts || {};
    if (!region) {
      region = document.createElement("div");
      region.className = "c-toast-region";
      region.setAttribute("role", "status");
      region.setAttribute("aria-live", "polite");
      document.body.appendChild(region);
    }
    var tone = opts.tone || "info";
    var el = document.createElement("div");
    el.className = "c-toast c-toast--" + tone;
    var icon = { ok: "i-check-circle", bad: "i-alert-circle", info: "i-info" }[tone] || "i-info";
    var sprite = document.querySelector("meta[name=ui-sprite]");
    var href = (sprite ? sprite.content : "assets/icons/sprite.svg") + "#" + icon;
    el.innerHTML = '<svg class="c-toast__icon" aria-hidden="true"><use href=""></use></svg><div class="c-toast__body"></div>';
    el.querySelector("use").setAttribute("href", href);
    el.querySelector(".c-toast__body").textContent = message; /* text, never HTML */
    region.appendChild(el);
    var ms = opts.timeout || Math.min(10000, 4000 + message.length * 50);
    setTimeout(function () {
      el.classList.add("is-leaving");
      el.addEventListener("animationend", function () { el.remove(); }, { once: true });
      setTimeout(function () { el.remove(); }, 600);
    }, ms);
    return el; /* remove it to dismiss early */
  }
  each('[data-ui="toast"]', function (btn) {
    btn.addEventListener("click", function () {
      toast(btn.getAttribute("data-toast-message") || "Done", { tone: btn.getAttribute("data-toast-tone") || "ok" });
    });
  });

  /* ---- Copy ------------------------------------------------------------ */
  function readText(el) {
    return (el.tagName === "TEXTAREA" || el.tagName === "INPUT") ? el.value : el.innerText;
  }
  each('[data-ui="copy"]', function (btn) {
    btn.hidden = false;
    btn.addEventListener("click", function () {
      var target = btn.getAttribute("data-copy-target");
      var text = btn.getAttribute("data-copy-text") ||
        (target && document.querySelector(target) ? readText(document.querySelector(target)) : "");
      var done = function () {
        var label = btn.querySelector(".c-button__label");
        var before = label ? label.textContent : null;
        if (label) label.textContent = "Copied";
        toast("Copied to clipboard", { tone: "ok", timeout: 2000 });
        setTimeout(function () { if (label) label.textContent = before; }, 1600);
      };
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(done, function () { toast("Copy failed. Select the text and copy it.", { tone: "bad" }); });
      } else {
        toast("Copy is not available here. Select the text and copy it.", { tone: "bad" });
      }
    });
  });

  /* ---- Tilt ------------------------------------------------------------ */
  each('[data-ui="tilt"]', function (card) {
    var max = parseFloat(card.getAttribute("data-tilt-max") || "8");
    var frame = 0;
    card.addEventListener("pointermove", function (e) {
      if (motionReduced() || e.pointerType === "touch") return;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(function () {
        var r = card.getBoundingClientRect();
        var x = (e.clientX - r.left) / r.width;
        var y = (e.clientY - r.top) / r.height;
        card.classList.add("is-tilting");
        card.style.setProperty("--ry", ((x - 0.5) * 2 * max).toFixed(2) + "deg");
        card.style.setProperty("--rx", ((0.5 - y) * 2 * max).toFixed(2) + "deg");
        card.style.setProperty("--mx", (x * 100).toFixed(1) + "%");
        card.style.setProperty("--my", (y * 100).toFixed(1) + "%");
      });
    });
    card.addEventListener("pointerleave", function () {
      cancelAnimationFrame(frame);
      card.classList.remove("is-tilting");
      card.style.setProperty("--rx", "0deg");
      card.style.setProperty("--ry", "0deg");
    });
  });

  /* ---- Flip ------------------------------------------------------------ */
  each('[data-ui="flip"]', function (btn) {
    var card = btn.closest(".c-flip");
    if (!card) return;
    var front = card.querySelector(".c-flip__face--front");
    var back = card.querySelector(".c-flip__face--back");
    function sync() {
      var flipped = card.getAttribute("data-flipped") === "true";
      if (front) front.inert = flipped;
      if (back) back.inert = !flipped;
      each('[data-ui="flip"]', function (b) { b.setAttribute("aria-pressed", flipped ? "true" : "false"); }, card);
    }
    sync();
    btn.addEventListener("click", function () {
      card.setAttribute("data-flipped", card.getAttribute("data-flipped") === "true" ? "false" : "true");
      sync();
      var face = card.getAttribute("data-flipped") === "true" ? back : front;
      var focusable = face && face.querySelector('[data-ui="flip"]');
      if (focusable) focusable.focus({ preventScroll: true });
    });
  });

  /* ---- Ripple: press feedback from the touch point (tonal feel) ------- */
  var RIPPLE = ".c-button, .c-chip, .c-group__row, .c-tabbar__item, .c-fab, .c-sidebar__item, .c-menu__item";
  document.addEventListener("pointerdown", function (e) {
    if (motionReduced() || e.button > 0) return;
    var host = e.target.closest && e.target.closest(RIPPLE);
    if (!host || !host.closest('[data-feel="tonal"]')) return;
    var r = host.getBoundingClientRect();
    var size = Math.hypot(r.width, r.height) * 2;
    var wave = document.createElement("span");
    wave.className = "c-ripple__wave";
    wave.setAttribute("aria-hidden", "true");
    var x = e.clientX - r.left;
    if (getComputedStyle(host).direction === "rtl") x = r.right - e.clientX;
    wave.style.setProperty("--rx", x + "px");
    wave.style.setProperty("--ry", e.clientY - r.top + "px");
    wave.style.setProperty("--rs", size + "px");
    host.appendChild(wave);
    wave.addEventListener("animationend", function () { wave.remove(); });
  });

  /* ---- Sheet with resting heights: drag the grabber, or use it as a button */
  each('dialog[data-ui="sheet"]', function (sheet) {
    var grab = sheet.querySelector(".c-dialog__grabber");
    if (!grab) return;
    var start = null;
    function setDetent(d) {
      sheet.setAttribute("data-detent", d);
      grab.setAttribute("aria-label", d === "large" ? "Make the sheet smaller" : "Make the sheet larger");
    }
    setDetent(sheet.getAttribute("data-detent") || "medium");
    grab.addEventListener("click", function () { if (!start || !start.moved) setDetent(sheet.getAttribute("data-detent") === "large" ? "medium" : "large"); });
    grab.addEventListener("keydown", function (e) {
      if (e.key === "ArrowUp") { e.preventDefault(); setDetent("large"); }
      if (e.key === "ArrowDown") { e.preventDefault(); if (sheet.getAttribute("data-detent") === "large") setDetent("medium"); else sheet.close(); }
    });
    grab.addEventListener("pointerdown", function (e) {
      start = { y: e.clientY, h: sheet.getBoundingClientRect().height, moved: false };
      grab.setPointerCapture(e.pointerId);
      sheet.classList.add("is-dragging");
    });
    grab.addEventListener("pointermove", function (e) {
      if (!start) return;
      var dy = e.clientY - start.y;
      if (Math.abs(dy) > 4) start.moved = true;
      sheet.style.setProperty("--sheet-h", Math.max(80, start.h - dy) + "px");
    });
    grab.addEventListener("pointerup", function (e) {
      if (!start) return;
      sheet.classList.remove("is-dragging");
      var h = start.h - (e.clientY - start.y), vh = window.innerHeight;
      sheet.style.removeProperty("--sheet-h");
      if (start.moved) {
        if (h < vh * 0.3) sheet.close();
        else setDetent(h > vh * 0.72 ? "large" : "medium");
      }
      setTimeout(function () { start = null; }, 0);
    });
  });

  /* ---- Header: data-scroll="top" until the page scrolls ----------------- */
  each('[data-ui="header"]', function (header) {
    var ticking = false;
    function sync() {
      ticking = false;
      header.setAttribute("data-scroll", window.scrollY > 8 ? "scrolled" : "top");
    }
    sync();
    window.addEventListener("scroll", function () {
      if (!ticking) { ticking = true; window.requestAnimationFrame(sync); }
    }, { passive: true });
  });

  /* ---- Seed colour: one colour themes the whole kit ------------------- */
  each('input[data-ui="seed"]', function (input) {
    var current = getComputedStyle(root).getPropertyValue("--seed").trim();
    if (/^#[0-9a-f]{6}$/i.test(current)) input.value = current;
    input.addEventListener("input", function () {
      root.style.setProperty("--seed", input.value);
      root.setAttribute("data-brand", "seed");
      store("ui:seed", input.value);
      store("ui:brand", "seed");
      syncPrefs("brand", "seed");
    });
  });

  window.ui = Object.assign(window.ui || {}, { toast: toast, motionReduced: motionReduced }); /* keep what other kit scripts added (orb.js) */
})();
