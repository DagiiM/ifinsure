/* ifinsure behaviours on top of ui.js. CSP-safe: no inline handlers, no eval.
   Hooks:  data-app="search-open"   opens #app-search (also Ctrl/Cmd+K)
           data-confirm="text"      asks before a link follows or a form submits
           data-app="autosubmit"    submits its form when the control changes */
(function () {
  "use strict";
  var SPRITE = (document.querySelector('meta[name="ui-sprite"]') || {}).content || "";
  var SVGNS = "http://www.w3.org/2000/svg";

  function icon(name, cls) {
    var svg = document.createElementNS(SVGNS, "svg");
    svg.setAttribute("class", cls || "c-icon c-icon--sm");
    svg.setAttribute("aria-hidden", "true");
    var use = document.createElementNS(SVGNS, "use");
    use.setAttribute("href", SPRITE + "#i-" + name);
    svg.appendChild(use);
    return svg;
  }
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  /* ---- confirm ---- */
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a[data-confirm], button[data-confirm]");
    if (a && a.tagName === "A" && !window.confirm(a.getAttribute("data-confirm"))) e.preventDefault();
  });
  document.addEventListener("submit", function (e) {
    var f = e.target;
    var msg = f.getAttribute && f.getAttribute("data-confirm");
    var sub = e.submitter && e.submitter.getAttribute("data-confirm");
    if ((msg || sub) && !window.confirm(sub || msg)) e.preventDefault();
  });
  document.addEventListener("change", function (e) {
    var c = e.target.closest && e.target.closest('[data-app="autosubmit"]');
    if (c && c.form) c.form.requestSubmit ? c.form.requestSubmit() : c.form.submit();
  });

  /* data-app="back": history.back() without a javascript: URL (CSP-safe). */
  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest('[data-app="back"]');
    if (b) { e.preventDefault(); if (history.length > 1) history.back(); else window.location.href = b.getAttribute("href") || "/"; }
  });


  /* data-app="print": opens the print dialog without an inline handler. */
  document.addEventListener("click", function (e) {
    if (e.target.closest && e.target.closest('[data-app="print"]')) { e.preventDefault(); window.print(); }
  });

  /* data-reveal-when="name=value": shown only while that radio/select value is chosen. */
  (function () {
    var targets = document.querySelectorAll("[data-reveal-when]");
    if (!targets.length) return;
    function current(name) {
      var r = document.querySelector('input[name="' + name + '"]:checked');
      if (r) return r.value;
      var s = document.querySelector('select[name="' + name + '"]');
      return s ? s.value : "";
    }
    function sync() {
      targets.forEach(function (t) {
        var parts = t.getAttribute("data-reveal-when").split("=");
        t.hidden = current(parts[0]) !== parts[1];
      });
    }
    document.addEventListener("change", sync);
    sync();
  })();

  /* ---- global search ---- */
  var dlg = document.getElementById("app-search");
  if (!dlg) return;
  var input = document.getElementById("app-search-input");
  var results = document.getElementById("app-search-results");
  var initial = results ? results.innerHTML : "";
  var timer = null, seq = 0;

  function open() {
    if (!dlg.open) dlg.showModal();
    input.focus();
    loadRecent();
  }
  function reset() { input.value = ""; results.innerHTML = initial; }
  document.addEventListener("click", function (e) {
    if (e.target.closest('[data-app="search-open"]')) { e.preventDefault(); open(); }
  });
  document.addEventListener("keydown", function (e) {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); open(); }
  });
  dlg.addEventListener("close", reset);

  function fetchJSON(url) {
    return fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" }, credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error("http " + r.status); return r.json(); });
  }
  function note(text, cls) { results.replaceChildren(el("p", cls || "u-muted", text)); }

  function loadRecent() {
    var box = results.querySelector("[data-app='recent']");
    if (!box) return;
    fetchJSON("/search/api/?recent=true").then(function (data) {
      var list = data && data.success && data.data && data.data.recent;
      if (!list || !list.length) return;
      box.replaceChildren();
      list.forEach(function (item) {
        var b = el("button", "c-chip", item.query);
        b.type = "button";
        b.addEventListener("click", function () { input.value = item.query; run(item.query); });
        box.appendChild(b);
      });
    }).catch(function () {});
  }

  function render(data) {
    var frag = document.createDocumentFragment();
    frag.appendChild(el("p", "u-muted u-text-sm", data.total + (data.total === 1 ? " result" : " results")));
    Object.keys(data.categories || {}).forEach(function (cat) {
      var g = el("div");
      g.appendChild(el("h3", "app-search__group-title", cat));
      data.categories[cat].forEach(function (item) {
        var a = el("a", "app-search__hit");
        a.href = item.url || "#";
        a.appendChild(icon("arrow-right"));
        var t = el("span", "app-search__hit-text");
        t.appendChild(el("span", null, item.title));
        if (item.subtitle) t.appendChild(el("span", "app-search__hit-sub", item.subtitle));
        a.appendChild(t);
        g.appendChild(a);
      });
      frag.appendChild(g);
    });
    results.replaceChildren(frag);
  }

  function run(q) {
    var mine = ++seq;
    note("Searching…");
    results.setAttribute("aria-busy", "true");
    fetchJSON("/search/api/?q=" + encodeURIComponent(q)).then(function (data) {
      if (mine !== seq) return;
      results.removeAttribute("aria-busy");
      if (data.success && data.data && data.data.all && data.data.all.length) render(data.data);
      else note("No results for “" + q + "”.");
    }).catch(function () {
      if (mine !== seq) return;
      results.removeAttribute("aria-busy");
      note("Search failed. Check your connection and try again.", "u-muted");
    });
  }
  input.addEventListener("input", function () {
    clearTimeout(timer);
    var q = input.value.trim();
    if (q.length < 2) { seq++; results.innerHTML = initial; loadRecent(); return; }
    timer = setTimeout(function () { run(q); }, 200);
  });
  /* data-app="customer-type": shows the individual or corporate fieldset of the CRM customer form. */
  (function () {
    var form = document.querySelector('[data-app="customer-type"]');
    if (!form) return;
    function sync() {
      var picked = form.querySelector('input[name="customer_type"]:checked');
      var kind = picked ? picked.value : "individual";
      form.querySelectorAll("[data-customer-type]").forEach(function (box) {
        box.hidden = box.getAttribute("data-customer-type") !== kind;
      });
    }
    form.addEventListener("change", function (e) {
      if (e.target.name === "customer_type") sync();
    });
    sync();
  })();
})();
