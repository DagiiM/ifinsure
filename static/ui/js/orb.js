/* orb.js — a simulated globe of points for .c-orb[data-ui="orb"].
   Zero dependencies, CSP-safe (no inline styles or eval), 2D canvas.

   What it draws, back to front:
     a soft atmosphere; the far side of the globe, faint; a veil; the near
     side, where land (procedural continents) is dense and bright and sea is
     sparse; ground links that arc between places with a travelling pulse;
     satellites on tilted orbits that pass behind the globe; and signal
     beams from a satellite down to a place, which then lights up and
     ripples, as if it had just come online.

   Behaviour: colours come from the theme tokens and follow theme changes;
   the view leans toward the pointer; it draws one still frame under reduced
   motion; it stops drawing off-screen and in background tabs.

   Options (data attributes on the element):
     data-orb-satellites  number of satellites (default 3, 0 to hide)
     data-orb-links       ground links alive at once (default 5)
     data-orb-speed       rotation multiplier (default 1)
     data-orb-tilt        axial tilt in radians (default 0.41)
     data-orb-seed        changes the continents (default 7)
   API: window.ui.orb(element) starts one by hand; returns { stop() }.   */
(function () {
  "use strict";
  const TAU = Math.PI * 2;
  const media = window.matchMedia("(prefers-reduced-motion: reduce)");
  const reduced = () => (window.ui && window.ui.motionReduced ? window.ui.motionReduced() : media.matches);

  // ---- small maths ----
  function seeded(seed) { let s = seed % 2147483647 || 1; return () => { s = (s * 16807) % 2147483647; return (s - 1) / 2147483646; }; }
  function noise3(seedRnd) {
    // value noise on a 3D lattice, smooth, enough for continents
    const P = 256, perm = new Uint8Array(P * 2), val = new Float32Array(P);
    for (let i = 0; i < P; i++) { perm[i] = i; val[i] = seedRnd(); }
    for (let i = P - 1; i > 0; i--) { const j = Math.floor(seedRnd() * (i + 1)); [perm[i], perm[j]] = [perm[j], perm[i]]; }
    for (let i = 0; i < P; i++) perm[P + i] = perm[i];
    const h = (x, y, z) => val[perm[perm[perm[x & 255] + (y & 255)] + (z & 255)]];
    const f = (t) => t * t * (3 - 2 * t);
    const lerp = (a, b, t) => a + (b - a) * t;
    return (x, y, z) => {
      const xi = Math.floor(x), yi = Math.floor(y), zi = Math.floor(z);
      const u = f(x - xi), v = f(y - yi), w = f(z - zi);
      return lerp(
        lerp(lerp(h(xi, yi, zi), h(xi + 1, yi, zi), u), lerp(h(xi, yi + 1, zi), h(xi + 1, yi + 1, zi), u), v),
        lerp(lerp(h(xi, yi, zi + 1), h(xi + 1, yi, zi + 1), u), lerp(h(xi, yi + 1, zi + 1), h(xi + 1, yi + 1, zi + 1), u), v), w);
    };
  }
  const norm = (v) => { const l = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0] / l, v[1] / l, v[2] / l]; };
  function slerp(a, b, t) {
    const d = Math.min(1, Math.max(-1, a[0] * b[0] + a[1] * b[1] + a[2] * b[2])), om = Math.acos(d);
    if (om < 1e-4) return a.slice();
    const s = Math.sin(om), ka = Math.sin((1 - t) * om) / s, kb = Math.sin(t * om) / s;
    return [a[0] * ka + b[0] * kb, a[1] * ka + b[1] * kb, a[2] * ka + b[2] * kb];
  }

  function orb(el) {
    const canvas = el.querySelector("canvas") || el.appendChild(document.createElement("canvas"));
    canvas.setAttribute("aria-hidden", "true");
    const ctx = canvas.getContext("2d");
    if (!ctx) return { stop() {} };
    const num = (name, d) => { const v = parseFloat(el.getAttribute("data-orb-" + name)); return Number.isFinite(v) ? v : d; };
    const opt = { sats: num("satellites", 3), links: num("links", 5), speed: num("speed", 1), tilt: num("tilt", 0.41), seed: num("seed", 7) };

    // ---- colours from tokens (resolved through a probe: tokens are light-dark()/relative colours) ----
    const probe = document.createElement("span");
    probe.hidden = true;
    el.appendChild(probe);
    const resolve = (token) => { probe.style.setProperty("color", "var(" + token + ")"); return getComputedStyle(probe).color; };
    // Any CSS colour (oklch, color(), rgb) to an "r,g,b" triplet via a 1 px canvas.
    const px = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
    const rgb = (css) => { px.clearRect(0, 0, 1, 1); px.fillStyle = "#000"; px.fillStyle = css; px.fillRect(0, 0, 1, 1); const d = px.getImageData(0, 0, 1, 1).data; return d[0] + "," + d[1] + "," + d[2]; };
    let C = {};
    const colours = () => { C = { land: rgb(resolve("--color-fg-muted")), sea: rgb(resolve("--color-border-strong")), accent: rgb(resolve("--color-fg-accent")) }; };
    const rgba = (c, a) => "rgba(" + c + "," + Math.max(0, Math.min(1, a)).toFixed(3) + ")";
    const withAlpha = (c, a) => { ctx.globalAlpha = 1; return rgba(c, a); };
    colours();

    // ---- the globe: Fibonacci points, land from noise ----
    let pts = [], N = 0, w = 0, h = 0, dpr = 1, R = 0, cx = 0, cy = 0;
    function build() {
      const r = canvas.getBoundingClientRect();
      dpr = Math.min(2, window.devicePixelRatio || 1);
      w = r.width; h = r.height;
      canvas.width = Math.max(1, Math.round(w * dpr)); canvas.height = Math.max(1, Math.round(h * dpr));
      R = Math.min(w, h) * 0.34; cx = w / 2; cy = h / 2;
      N = Math.round(Math.min(5200, Math.max(900, R * R * 0.2)));
      const rnd = seeded(opt.seed * 7919);
      const n3 = noise3(rnd);
      const golden = Math.PI * (3 - Math.sqrt(5));
      pts = [];
      for (let i = 0; i < N; i++) {
        const y = 1 - 2 * (i + 0.5) / N, rr = Math.sqrt(1 - y * y), ph = i * golden;
        const j = 0.55 * Math.sqrt(4 * Math.PI / N);           // jitter breaks the Fibonacci spirals
        const p = norm([Math.cos(ph) * rr + (rnd() - 0.5) * j, y + (rnd() - 0.5) * j, Math.sin(ph) * rr + (rnd() - 0.5) * j]);
        const q = 1.6;
        const n = 0.62 * n3(p[0] * q + 9, p[1] * q + 9, p[2] * q + 9) + 0.28 * n3(p[0] * q * 2.3 + 3, p[1] * q * 2.3 + 3, p[2] * q * 2.3 + 3) + 0.1 * n3(p[0] * 9, p[1] * 9, p[2] * 9);
        const polar = Math.abs(y) > 0.9 ? 0.12 : 0;            // a little ice at the poles
        const land = n + polar > 0.53;
        pts.push({ p, land, lit: 0 });
      }
      landIdx = pts.map((q, i) => (q.land ? i : -1)).filter((i) => i >= 0);
    }
    let landIdx = [];

    // ---- view: spin about the globe's axis, then tilt, then lean toward the pointer ----
    let spin = 0.6, leanX = 0, leanY = 0, goalX = 0, goalY = 0;
    let M = [1, 0, 0, 0, 1, 0, 0, 0, 1];
    function viewMatrix() {
      const cs = Math.cos(spin), ss = Math.sin(spin);
      const ct = Math.cos(opt.tilt + leanY), st = Math.sin(opt.tilt + leanY);
      const cl = Math.cos(leanX), sl = Math.sin(leanX);
      // Ry(spin) then Rx(tilt) then Ry(lean)
      const a = [cs, 0, ss, 0, 1, 0, -ss, 0, cs];
      const b = [1, 0, 0, 0, ct, -st, 0, st, ct];
      const c = [cl, 0, sl, 0, 1, 0, -sl, 0, cl];
      const mul = (m, n) => [0, 1, 2].flatMap((r) => [0, 1, 2].map((k) => m[r * 3] * n[k] + m[r * 3 + 1] * n[3 + k] + m[r * 3 + 2] * n[6 + k]));
      M = mul(c, mul(b, a));
    }
    // world (inertial) frame: tilt + lean only — satellites do not turn with the ground
    let W = [1, 0, 0, 0, 1, 0, 0, 0, 1];
    function worldMatrix() {
      const ct = Math.cos(opt.tilt * 0.5 + leanY), st = Math.sin(opt.tilt * 0.5 + leanY), cl = Math.cos(leanX), sl = Math.sin(leanX);
      W = [cl, sl * st, sl * ct, 0, ct, -st, -sl, cl * st, cl * ct];
    }
    const apply = (m, v) => [m[0] * v[0] + m[1] * v[1] + m[2] * v[2], m[3] * v[0] + m[4] * v[1] + m[5] * v[2], m[6] * v[0] + m[7] * v[1] + m[8] * v[2]];
    const screen = (v, k) => [cx + v[0] * R * k, cy - v[1] * R * k, v[2]];

    // ---- satellites, links, signals ----
    const rnd = seeded(opt.seed * 104729);
    const sats = Array.from({ length: Math.max(0, Math.round(opt.sats)) }, (_, i) => ({
      k: 1.26 + 0.14 * i + rnd() * 0.05,
      inc: (i % 2 ? -1 : 1) * (0.35 + rnd() * 0.6),
      node: rnd() * TAU,
      ph: rnd() * TAU,
      w: (0.00016 + rnd() * 0.00012) * (i % 2 ? -1 : 1),
    }));
    function satPos(s) {
      const c = Math.cos(s.ph), si = Math.sin(s.ph);
      let v = [c, 0, si];
      v = [v[0], -v[2] * Math.sin(s.inc), v[2] * Math.cos(s.inc)];
      const cn = Math.cos(s.node), sn = Math.sin(s.node);
      v = [v[0] * cn + v[2] * sn, v[1], -v[0] * sn + v[2] * cn];
      return v;
    }
    let links = [], beams = [], ripples = [], nextBeam = 600;
    const pickLand = (frontOnly) => {
      for (let tries = 0; tries < 40; tries++) {
        const i = landIdx[Math.floor(Math.random() * landIdx.length)];
        if (i === undefined) return -1;
        if (!frontOnly || apply(M, pts[i].p)[2] > 0.35) return i;
      }
      return -1;
    };
    function newLink() {
      const a = pickLand(true);
      if (a < 0) return null;
      for (let tries = 0; tries < 30; tries++) {
        const b = landIdx[Math.floor(Math.random() * landIdx.length)];
        const pa = pts[a].p, pb = pts[b].p;
        const d = Math.acos(Math.min(1, pa[0] * pb[0] + pa[1] * pb[1] + pa[2] * pb[2]));
        if (d > 0.22 && d < 0.7 && apply(M, pb)[2] > 0.3) return { a, b, t: 0, life: 4200 + Math.random() * 3600 };
      }
      return null;
    }

    // ---- drawing ----
    function dot(x, y, r, colour, a) { const ga = ctx.globalAlpha; ctx.fillStyle = withAlpha(colour, a); ctx.beginPath(); ctx.arc(x, y, r, 0, TAU); ctx.fill(); ctx.globalAlpha = ga; }
    function frame(dt) {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      viewMatrix(); worldMatrix();
      const unit = Math.max(0.7, R / 160);

      // Flat atmospheric ring and solid disc: volume through geometry, never gradients.
      ctx.globalAlpha = 1;
      ctx.fillStyle = rgba(C.accent, 0.08);
      ctx.beginPath(); ctx.arc(cx, cy, R * 1.14, 0, TAU);
      ctx.arc(cx, cy, R * 0.99, 0, TAU, true); ctx.fill("evenodd");
      ctx.fillStyle = rgba(C.accent, 0.05);
      ctx.beginPath(); ctx.arc(cx, cy, R, 0, TAU); ctx.fill();

      // orbits and satellites behind the globe
      const satScreen = sats.map((s) => { s.ph += s.w * dt; return screen(apply(W, satPos(s)), s.k); });
      const drawOrbit = (s, back) => {
        ctx.strokeStyle = rgba(C.accent, 1); ctx.lineWidth = 1;
        ctx.setLineDash([2, 5]);
        ctx.beginPath();
        let pen = false;
        for (let i = 0; i <= 96; i++) {
          const v = apply(W, satPos({ ...s, ph: (i / 96) * TAU }));
          const hidden = v[2] < 0 && Math.hypot(v[0] * s.k, v[1] * s.k) < 1.0;
          const isBack = v[2] < 0;
          if (isBack !== back || hidden) { pen = false; continue; }
          const [x, y] = screen(v, s.k);
          if (pen) ctx.lineTo(x, y); else { ctx.moveTo(x, y); pen = true; }
        }
        ctx.globalAlpha = back ? 0.12 : 0.28;
        ctx.stroke();
        ctx.setLineDash([]);
      };
      sats.forEach((s) => drawOrbit(s, true));
      sats.forEach((s, i) => { const [x, y, z] = satScreen[i]; if (z < 0 && Math.hypot(x - cx, y - cy) > R) dot(x, y, 2 * unit, C.accent, 0.35); });

      // far side, faint
      const proj = new Array(N);
      for (let i = 0; i < N; i++) {
        const q = pts[i], v = apply(M, q.p);
        proj[i] = v;
        if (v[2] < 0 && q.land && i % 2 === 0) dot(cx + v[0] * R, cy - v[1] * R, 0.7 * unit, C.land, 0.06);
      }
      // near side
      for (let i = 0; i < N; i++) {
        const q = pts[i], v = proj[i];
        if (v[2] < 0) continue;
        const x = cx + v[0] * R, y = cy - v[1] * R, limb = 0.25 + 0.75 * v[2];
        if (q.lit > 0) {
          q.lit -= dt;
          const k = Math.min(1, q.lit / 1500);
          dot(x, y, (1.5 + 1.3 * k) * unit, C.accent, (0.55 + 0.45 * k) * limb);
          continue;
        }
        if (q.land) dot(x, y, (0.75 + 0.5 * v[2]) * unit, C.land, 0.2 + 0.65 * limb * limb);
        else if (i % 3 === 0) { ctx.fillStyle = withAlpha(C.sea, 0.22 * limb); ctx.fillRect(x - 0.45 * unit, y - 0.45 * unit, 0.9 * unit, 0.9 * unit); }
      }

      // ground links: raised great-circle arcs with a travelling pulse
      while (links.length < opt.links) { const l = newLink(); if (!l) break; links.push(l); }
      links = links.filter((l) => (l.t += dt) < l.life);
      for (const l of links) {
        const a = pts[l.a].p, b = pts[l.b].p, fade = Math.min(1, l.t / 600, (l.life - l.t) / 800);
        ctx.strokeStyle = rgba(C.accent, 1); ctx.lineWidth = Math.max(0.8, unit * 0.9);
        ctx.beginPath();
        let pen = false, head = null;
        const pulse = (l.t / 1600) % 1;
        for (let i = 0; i <= 32; i++) {
          const t = i / 32, s = slerp(a, b, t), lift = 1 + 0.1 * Math.sin(Math.PI * t);
          const v = apply(M, s);
          if (v[2] < 0.02) { pen = false; continue; }
          const x = cx + v[0] * R * lift, y = cy - v[1] * R * lift;
          if (pen) ctx.lineTo(x, y); else { ctx.moveTo(x, y); pen = true; }
          if (Math.abs(t - pulse) < 1 / 64) head = [x, y];
        }
        ctx.globalAlpha = 0.35 * fade; ctx.stroke();
        if (head) dot(head[0], head[1], 1.8 * unit, C.accent, 0.9 * fade);
      }

      // beams: a satellite in front lights a place below it
      nextBeam -= dt;
      if (nextBeam <= 0 && sats.length) {
        nextBeam = 1100 + Math.random() * 1500;
        const front = sats.map((s, i) => i).filter((i) => satScreen[i][2] > 0);
        const target = pickLand(true);
        if (front.length && target >= 0) beams.push({ s: front[Math.floor(Math.random() * front.length)], i: target, t: 0 });
      }
      beams = beams.filter((bm) => (bm.t += dt) < 1400);
      for (const bm of beams) {
        const [sx, sy, sz] = satScreen[bm.s], v = proj[bm.i];
        if (sz < 0 || v[2] < 0) continue;
        const gx = cx + v[0] * R, gy = cy - v[1] * R;
        const k = Math.min(1, bm.t / 650), fade = bm.t < 650 ? 1 : 1 - (bm.t - 650) / 750;
        const hx = sx + (gx - sx) * k, hy = sy + (gy - sy) * k;
        ctx.strokeStyle = rgba(C.accent, 0.9 * fade);
        ctx.lineWidth = 1.4 * unit; ctx.globalAlpha = 1;
        ctx.beginPath(); ctx.moveTo(sx, sy); ctx.lineTo(hx, hy); ctx.stroke();
        if (k >= 1 && !bm.hit) { bm.hit = true; pts[bm.i].lit = 5200; ripples.push({ i: bm.i, t: 0 }); }
      }
      ripples = ripples.filter((r) => (r.t += dt) < 1300);
      for (const r of ripples) {
        const v = proj[r.i];
        if (v[2] < 0) continue;
        const k = r.t / 1300;
        ctx.strokeStyle = rgba(C.accent, 1); ctx.lineWidth = 1; ctx.globalAlpha = (1 - k) * 0.8;
        ctx.beginPath(); ctx.ellipse(cx + v[0] * R, cy - v[1] * R, (3 + 16 * k) * unit, (3 + 16 * k) * unit * Math.max(0.25, v[2]), 0, 0, TAU); ctx.stroke();
      }

      // orbits and satellites in front
      sats.forEach((s) => drawOrbit(s, false));
      sats.forEach((s, i) => {
        const [x, y, z] = satScreen[i];
        if (z < 0) return;
        ctx.globalAlpha = 0.95; ctx.fillStyle = rgba(C.accent, 1);
        ctx.fillRect(x - 1.6 * unit, y - 1.6 * unit, 3.2 * unit, 3.2 * unit);
        ctx.globalAlpha = 0.6; ctx.fillRect(x - 5 * unit, y - 0.5 * unit, 2.6 * unit, unit); ctx.fillRect(x + 2.4 * unit, y - 0.5 * unit, 2.6 * unit, unit);
      });
      ctx.globalAlpha = 1;
    }

    // ---- loop ----
    let raf = 0, last = 0, visible = true, stopped = false;
    function tick(t) {
      const dt = last ? Math.min(64, t - last) : 16; last = t;
      leanX += (goalX - leanX) * 0.04; leanY += (goalY - leanY) * 0.04;
      spin += 0.00011 * opt.speed * dt;
      frame(dt);
      raf = !stopped && visible && !reduced() && !document.hidden ? requestAnimationFrame(tick) : 0;
    }
    const start = () => { if (!raf && !stopped) { last = 0; raf = requestAnimationFrame(tick); } };
    const still = () => { viewMatrix(); worldMatrix(); for (let i = 0; i < 3; i++) { const l = newLink(); if (l) { l.t = 1500; links.push(l); } } frame(0); };
    build();
    if (reduced()) still(); else start();

    const onMove = (e) => {
      const r = el.getBoundingClientRect();
      goalX = Math.max(-1, Math.min(1, (e.clientX - (r.left + r.width / 2)) / innerWidth)) * 0.35;
      goalY = Math.max(-1, Math.min(1, (e.clientY - (r.top + r.height / 2)) / innerHeight)) * 0.2;
      start();
    };
    window.addEventListener("pointermove", onMove, { passive: true });
    const ro = new ResizeObserver(() => { build(); if (reduced()) still(); else start(); });
    ro.observe(canvas);
    const io = new IntersectionObserver((e) => { visible = e[0].isIntersecting; if (visible) start(); });
    io.observe(el);
    const refresh = () => { colours(); if (reduced()) still(); else start(); };
    const mo = new MutationObserver(refresh);
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "data-brand", "data-motion", "style"] });
    const dark = window.matchMedia("(prefers-color-scheme: dark)");
    dark.addEventListener("change", refresh);
    media.addEventListener("change", refresh);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) start(); });
    return {
      stop() { stopped = true; cancelAnimationFrame(raf); ro.disconnect(); io.disconnect(); mo.disconnect(); window.removeEventListener("pointermove", onMove); },
    };
  }

  window.ui = window.ui || {};
  window.ui.orb = orb;
  const boot = () => document.querySelectorAll('[data-ui="orb"]').forEach((el) => { if (!el.uiOrb) el.uiOrb = orb(el); });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();
