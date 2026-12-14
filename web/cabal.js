// Cabal Finder (dethective.com/tailers/<caller>/cabal): orbit chart + timing strip + table.
// The data is inline in the page (<script type="application/json" id="cabal-data">, rendered by the
// Worker: src/cabal.ts); there is no JSON API. Data values only ever go through textContent /
// attributes (never innerHTML), as on the rest of the site.
(function () {
  "use strict";
  const DAY = 86400, CHART_MAX = 60;
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ---------- formatting ----------
  const usd = (v) => {
    const a = Math.abs(v), s = v < 0 ? "−$" : "$";
    if (a >= 1e6) return s + (a / 1e6).toFixed(a >= 1e7 ? 0 : 1) + "M";
    if (a >= 1e3) return s + (a / 1e3).toFixed(a >= 1e5 ? 0 : 1) + "k";
    return s + Math.round(a);
  };
  const dur = (sec) => {
    const a = Math.abs(sec);
    if (a < 60) return Math.round(a) + " s";
    if (a < 3600) return Math.round(a / 60) + " min";
    if (a < DAY) return (a / 3600).toFixed(a < 36000 ? 1 : 0) + " h";
    return (a / DAY).toFixed(a < 10 * DAY ? 1 : 0) + " d";
  };
  const leadText = (sec) => sec == null ? "–" : sec === 0 ? "with the KOL" : dur(sec) + (sec < 0 ? " before" : " after");
  const short = (w) => w.slice(0, 4) + "…" + w.slice(-4);
  const nameOf = (w) => w.known ? w.known.handle : short(w.wallet);
  const side = (w) => (w.lead_s < 0 ? "before" : "after");
  const el = (tag, attrs, text) => {
    const e = document.createElement(tag);
    for (const k in attrs || {}) e.setAttribute(k, attrs[k]);
    if (text != null) e.textContent = text;
    return e;
  };

  const $ = (id) => document.getElementById(id);
  const day = (ms) => new Date(ms).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  const PUMP = (w) => `https://pump.fun/profile/${w}?signup=1&referral=dethective`;
  const COIN = (mint) => `https://pump.fun/coin/${encodeURIComponent(mint)}?signup=1&referral=dethective`;
  const SOLANA_MINT = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;

  const node = $("cabal-data");
  if (!node || typeof d3 === "undefined") return;
  let D;
  try { D = JSON.parse(node.textContent); } catch { return; }
  if (!D || !D.wallets || !D.wallets.length) return;

  // ---------- takeaway: the headline numbers as a stat row, with a before/after split ----------
  function lede(D) {
    const K = D.kol, kname = K.name, W = D.wallets, row = $("lede");
    const stat = (label, value, note, cls) => {
      const d = el("div", cls ? { class: cls } : {});
      d.append(el("dt", {}, label), el("dd", {}, value));
      if (note) d.append(el("small", {}, note));
      row.append(d);
      return d;
    };
    const n = K.cowinners, known = W.filter((w) => w.known).length;
    stat("Made money alongside", n.toLocaleString("en"), `${n === 1 ? "wallet" : "wallets"}, 2+ of the same tokens`);
    if (known) stat("Known KOLs", known.toLocaleString("en"), "among them");
    const best = W.reduce((a, w) => (w.pnl > a.pnl ? w : a), W[0]);
    if (best && best.pnl > 0) stat("Biggest winner", usd(best.pnl), `on ${best.wins} shared tokens`);
    // timing is looked up for the wallets with the most tokens in common (the top of the ranking)
    const timed = W.filter((w) => w.lead_s != null), before = timed.filter((w) => w.lead_s < 0).length;
    if (timed.length >= 3) {
      const pct = Math.round((100 * before) / timed.length);
      const d = stat(`Bought before ${kname}`, `${pct}%`, null, "early");
      const bar = el("span", { class: "split", role: "img",
        "aria-label": `${before} of the top ${timed.length} bought before ${kname}, ${timed.length - before} after` });
      const b = el("i", { class: "b" }), a = el("i", { class: "a" });
      b.style.flexGrow = String(before);
      a.style.flexGrow = String(timed.length - before);
      bar.append(b, a);
      d.append(bar, el("small", {}, `${before} of the top ${timed.length} · ${timed.length - before} after`));
    }
  }

  render(D);

  function render(D) {
    const K = D.kol;
    lede(D);

    const charted = D.wallets.filter((w) => w.lead_s != null).slice(0, CHART_MAX);
    const api = orbit(D, charted, select);
    const tbl = table(D, select);
    function select(w, byUser) {
      api.select(w);
      tbl.select(w);
      strip(D, w);
      // picked from the table (or under the chart on a phone) while the panel is off screen: bring it into view
      const r = $("strip").getBoundingClientRect();
      if (byUser && (r.top < 0 || r.top > window.innerHeight * 0.6)) {
        $("strip").scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "start" });
      }
    }
    select(charted[0] || D.wallets[0]);
  }

  // ---------- orbit ----------
  function orbit(D, wallets, onSelect) {
    const S = 720, C = S / 2, R_IN = 78, R_OUT = 290, A0 = 14, A1 = 166;  // degrees from 12 o'clock
    const maxWins = Math.max(4, d3.max(wallets, (w) => w.wins) || 4);
    const rWins = d3.scaleLog().domain([2, maxWins]).range([R_OUT, R_IN + 26]);
    const size = d3.scaleSqrt().domain([0, d3.max(wallets, (w) => w.pnl) || 1]).range([3.5, 21]);
    // the clock spans this KOL's own range (at least ±1 day), so the whole circle is used
    const span = Math.max(DAY, 1.15 * (d3.max(wallets, (w) => Math.abs(w.lead_s)) || DAY));
    const tNorm = d3.scaleLog().domain([1, span]).range([0, 1]).clamp(true);
    const rad = (deg) => (deg * Math.PI) / 180;
    const pos = (deg, r) => [C + Math.sin(rad(deg)) * r, C - Math.cos(rad(deg)) * r];
    const angleOf = (sec) => A0 + tNorm(Math.max(1, Math.abs(sec))) * (A1 - A0);

    const nodes = wallets.map((w) => {
      const deg = (w.lead_s < 0 ? -1 : 1) * angleOf(w.lead_s);
      const [tx, ty] = pos(deg, rWins(w.wins));
      const r = w.known && w.known.avatar ? Math.max(11, size(w.pnl)) : size(w.pnl);
      return { w, tx, ty, x: tx, y: ty, r };
    });
    const sim = d3.forceSimulation(nodes)
      .force("x", d3.forceX((d) => d.tx).strength(0.32))
      .force("y", d3.forceY((d) => d.ty).strength(0.32))
      .force("collide", d3.forceCollide((d) => d.r + 2).iterations(4))
      .stop();
    for (let i = 0; i < 320; i++) sim.tick();

    const wrap = document.getElementById("orbit");
    const svg = d3.select(wrap).append("svg").attr("viewBox", `0 0 ${S} ${S}`)
      .attr("role", "img").attr("aria-label", "Wallets that made money alongside this KOL: closer means more tokens won together, left bought before the KOL, right after. The table lists the same data.");
    const defs = svg.append("defs");

    // backdrop: the before half warm, the after half cool, fading out towards the centre; a glow behind the KOL
    const grad = (id, color, stops) => {
      const g = defs.append("radialGradient").attr("id", id).attr("gradientUnits", "userSpaceOnUse")
        .attr("cx", C).attr("cy", C).attr("r", R_OUT + 20);
      for (const [off, op] of stops) g.append("stop").attr("offset", off).style("stop-color", color).style("stop-opacity", op);
    };
    grad("cf-before", "var(--before)", [[0.25, 0], [1, 0.13]]);
    grad("cf-after", "var(--after)", [[0.25, 0], [1, 0.13]]);
    grad("cf-glow", "var(--thread)", [[0, 0.45], [0.28, 0]]);
    const half = (sign) => `M${C},${C - R_OUT - 20} A${R_OUT + 20},${R_OUT + 20} 0 0 ${sign < 0 ? 0 : 1} ${C},${C + R_OUT + 20} Z`;
    const bg = svg.append("g").attr("class", "backdrop");
    bg.append("path").attr("d", half(-1)).attr("fill", "url(#cf-before)");
    bg.append("path").attr("d", half(1)).attr("fill", "url(#cf-after)");
    bg.append("circle").attr("cx", C).attr("cy", C).attr("r", R_OUT + 20).attr("fill", "url(#cf-glow)");

    // rings: tokens won together
    const g0 = svg.append("g");
    for (const v of [2, 3, 5, 10, 20, 50].filter((v) => v <= maxWins)) {
      g0.append("circle").attr("class", "ring").attr("cx", C).attr("cy", C).attr("r", rWins(v));
      g0.append("text").attr("class", "ring-label").attr("x", C + 5).attr("y", C + rWins(v) - 4)
        .text(v === 2 ? "2 tokens" : v);
    }
    // time spokes
    for (const sign of [-1, 1]) {
      for (const [sec, lab] of [[60, "1m"], [3600, "1h"], [DAY, "1d"], [7 * DAY, "7d"]].filter(([sec]) => sec < span * 0.8 && sec >= 3600)) {
        const a = sign * angleOf(sec);
        const [x1, y1] = pos(a, R_IN + 14), [x2, y2] = pos(a, R_OUT + 8), [lx, ly] = pos(a, R_OUT + 20);
        g0.append("line").attr("class", "spoke").attr("x1", x1).attr("y1", y1).attr("x2", x2).attr("y2", y2);
        g0.append("text").attr("class", "tick-label").attr("x", lx).attr("y", ly + 3)
          .attr("text-anchor", sign < 0 ? "end" : "start").text((sign < 0 ? "−" : "+") + lab);
      }
    }
    g0.append("line").attr("class", "spoke").attr("x1", C).attr("y1", C - R_IN).attr("x2", C).attr("y2", C - R_OUT - 12);
    const [kx, ky] = pos(0, R_OUT + 26);
    g0.append("text").attr("class", "axis-label").attr("x", kx).attr("y", ky).attr("text-anchor", "middle").text("KOL buys");
    // side labels carry the colour key: a dot beside the text (text stays ink)
    for (const [cls, deg, anchor, text] of [["before", -30, "end", "bought before"], ["after", 30, "start", "bought after"]]) {
      const [x, y] = pos(deg, R_OUT + 34), dx = anchor === "end" ? -1 : 1;
      g0.append("circle").attr("cx", x + dx * 2).attr("cy", y - 4).attr("r", 5).style("fill", `var(--${cls})`);
      g0.append("text").attr("class", "axis-label").attr("x", x + dx * 12).attr("y", y).attr("text-anchor", anchor).text(text);
    }

    const linkG = svg.append("g");
    const g = svg.append("g").attr("class", "nodes");
    const color = (w) => `var(--${side(w)})`;
    const sel = g.selectAll("g.node").data(nodes).join("g").attr("class", "node")
      .attr("tabindex", 0).attr("role", "button")
      .attr("aria-label", (d) => `${nameOf(d.w)}: ${d.w.wins} tokens, ${usd(d.w.pnl)}, bought ${leadText(d.w.lead_s)} the KOL`)
      .attr("transform", (d) => reduceMotion ? `translate(${d.x},${d.y})` : `translate(${C},${C}) scale(0.2)`)
      .style("opacity", reduceMotion ? 1 : 0);
    sel.append("circle").attr("class", "hit").attr("r", (d) => Math.max(12, d.r + 4));
    sel.each(function (d, i) {
      const n = d3.select(this);
      if (d.w.known && d.w.known.avatar) {
        const id = "av" + i;
        defs.append("clipPath").attr("id", id).append("circle").attr("r", d.r);
        n.append("circle").attr("class", "dot").attr("r", d.r).style("fill", "var(--raised)");
        n.append("image").attr("href", d.w.known.avatar).attr("x", -d.r).attr("y", -d.r)
          .attr("width", d.r * 2).attr("height", d.r * 2).attr("clip-path", `url(#${id})`).attr("preserveAspectRatio", "xMidYMid slice");
        n.append("circle").attr("class", "ring2").attr("r", d.r + 1).style("stroke", color(d.w));
      } else {
        n.append("circle").attr("class", "dot").attr("r", d.r).style("fill", color(d.w));
      }
    });

    // names: known KOLs and the top three, by rank; tries four spots, skips a name that would collide
    const placed = [{ x: C - 40, y: C - 40, w: 80, h: 100 }];  // the KOL's avatar and name in the centre
    const hits = (b) => placed.some((p) => b.x < p.x + p.w && p.x < b.x + b.w && b.y < p.y + p.h && p.y < b.y + b.h)
      || nodes.some((n) => n.x > b.x - n.r && n.x < b.x + b.w + n.r && n.y > b.y - n.r && n.y < b.y + b.h + n.r);
    sel.filter((d) => d.w.known || d.w.rank <= 3).sort((a, b) => a.w.rank - b.w.rank).each(function (d) {
      const out = d.x < C ? -1 : 1;
      const spots = [[out * (d.r + 5), 4, out < 0 ? "end" : "start"], [-out * (d.r + 5), 4, out < 0 ? "start" : "end"],
                     [0, -d.r - 5, "middle"], [0, d.r + 13, "middle"]];
      const t = d3.select(this).append("text").attr("class", "name").text(nameOf(d.w));
      for (const [x, y, anchor] of spots) {
        t.attr("x", x).attr("y", y).attr("text-anchor", anchor);
        const bb = t.node().getBBox();
        const box = { x: d.x + bb.x - 2, y: d.y + bb.y - 1, w: bb.width + 4, h: bb.height + 2 };
        if (!hits(box)) { placed.push(box); return; }
      }
      t.remove();
    });

    if (!reduceMotion) {
      sel.transition().delay((d) => 120 + 520 * Math.hypot(d.x - C, d.y - C) / R_OUT).duration(700).ease(d3.easeCubicOut)
        .attr("transform", (d) => `translate(${d.x},${d.y})`).style("opacity", 1);
    }

    // centre: the KOL
    const K = D.kol, cg = svg.append("g").attr("transform", `translate(${C},${C})`);
    defs.append("clipPath").attr("id", "kolclip").append("circle").attr("r", 34);
    cg.append("circle").attr("r", 34).style("fill", "var(--paper)");
    // the caller's initial, under the avatar: shown when there is no avatar or it fails to load
    cg.append("text").attr("class", "center-initial").attr("y", 11).attr("text-anchor", "middle")
      .text((K.name || "?").slice(0, 1).toUpperCase());
    if (K.avatar) cg.append("image").attr("href", K.avatar).attr("x", -34).attr("y", -34).attr("width", 68).attr("height", 68)
      .attr("clip-path", "url(#kolclip)").attr("preserveAspectRatio", "xMidYMid slice");
    cg.append("circle").attr("class", "center-ring").attr("r", 36);
    cg.append("text").attr("class", "center-name").attr("y", 54).attr("text-anchor", "middle").text(K.name);

    const key = el("p", { class: "orbit-key" });
    key.append(el("span", {}, "Closer: more tokens in common"), el("span", {}, "Bigger: more profit"),
      el("span", {}, "Avatar: a known KOL"));
    wrap.append(key);

    // tooltip
    const tip = el("div", { class: "tip", role: "tooltip" });
    wrap.append(tip);
    function hover(d) {
      svg.classed("dim", !!d);
      sel.classed("on", (n) => n === d);
      linkG.selectAll("line").remove();
      if (!d) { tip.classList.remove("on"); return; }
      linkG.append("line").attr("class", "link").attr("x1", C).attr("y1", C).attr("x2", d.x).attr("y2", d.y);
      tip.replaceChildren(el("b", {}, nameOf(d.w)),
        el("div", {}, `${d.w.wins} tokens · ${usd(d.w.pnl)}`),
        el("div", {}, `Bought ${leadText(d.w.lead_s)} the KOL (median)`));
      const box = wrap.getBoundingClientRect(), k = box.width / S;
      let x = d.x * k + 14;
      if (x + 240 > box.width) x = d.x * k - 14 - (tip.offsetWidth || 200);
      tip.style.left = x + "px"; tip.style.top = (d.y * k - 10) + "px";
      tip.classList.add("on");
    }
    sel.on("mouseenter", (e, d) => hover(d)).on("mouseleave", () => hover(null))
      .on("focus", (e, d) => hover(d)).on("blur", () => hover(null))
      .on("click", (e, d) => onSelect(d.w, true))
      .on("keydown", (e, d) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(d.w, true); } });

    return { select: (w) => sel.classed("sel", (d) => d.w === w) };
  }

  // ---------- timing strip ----------
  function strip(D, w) {
    const box = document.getElementById("strip");
    box.replaceChildren();
    const h = el("h2");
    if (w.known && w.known.avatar) h.append(el("img", { src: w.known.avatar, alt: "" }));
    h.append(nameOf(w));
    const line = el("div", { class: "line" });
    line.append(el("span", {}, `${w.wins} tokens · ${usd(w.pnl)}`));
    // one way out: the wallet's pump.fun profile, with the referral code (disclosed in the footer)
    const btn = el("a", { class: "chip small", href: PUMP(w.wallet), target: "_blank", rel: "noopener" }, "Show profile ");
    btn.append(el("span", { "aria-hidden": "true" }, "→"));
    // name and numbers on the left, the button on the right, centred across both lines
    const who = el("div", { class: "who-text" });
    who.append(h, line);
    const head = el("div", { class: "strip-head" });
    head.append(who, btn);
    box.append(head);

    const trades = (D.trades[w.wallet] || []).filter((t) => D.tokens[t.mint]).slice()
      .sort((a, b) => (D.tokens[a.mint].kol_first_buy || 0) - (D.tokens[b.mint].kol_first_buy || 0));
    const W = 328, L = 96, Rpad = 50, ROW = 26, TOP = 22;
    // fit the axis to this wallet's trades (at least ±1 day around the KOL's buy)
    const offs = trades.flatMap((t) => { const k0 = D.tokens[t.mint].kol_first_buy;
      return k0 ? [t.first_buy, t.last_sell].filter(Boolean).map((v) => Math.abs(v - k0) / 1000) : []; });
    const span = Math.max(DAY, 1.1 * (d3.max(offs) || DAY));
    const x = d3.scaleSymlog().constant(30).domain([-span, span]).range([L, W - Rpad]).clamp(true);
    const Hh = TOP + trades.length * ROW + 6;
    const svg = d3.select(box).append("svg").attr("viewBox", `0 0 ${W} ${Hh}`)
      .attr("role", "img").attr("aria-label", `Buy and sell times of ${nameOf(w)} relative to the KOL's first buy, per token`);
    const sTicks = [[-7 * DAY, "−7d"], [-DAY, "−1d"], [-3600, "−1h"], [3600, "+1h"], [DAY, "+1d"], [7 * DAY, "+7d"]]
      .filter(([s]) => Math.abs(s) < span * 0.8)
      .filter(([s], i, a) => Math.abs(x(s) - x(0)) >= 22 && a.every(([o]) => o === s || Math.abs(o) > Math.abs(s)
        || Math.sign(o) !== Math.sign(s) || Math.abs(x(s) - x(o)) >= 26));
    for (const [s, lab] of sTicks) {
      svg.append("line").attr("class", "grid").attr("x1", x(s)).attr("x2", x(s)).attr("y1", TOP - 6).attr("y2", Hh - 4);
      svg.append("text").attr("class", "tick").attr("x", x(s)).attr("y", TOP - 10).attr("text-anchor", "middle").text(lab);
    }
    svg.append("line").attr("class", "zero").attr("x1", x(0)).attr("x2", x(0)).attr("y1", TOP - 6).attr("y2", Hh - 4);
    svg.append("text").attr("class", "tick").attr("x", x(0)).attr("y", TOP - 10).attr("text-anchor", "middle").text("KOL");

    trades.forEach((t, i) => {
      const tok = D.tokens[t.mint], y = TOP + i * ROW + ROW / 2, k0 = tok.kol_first_buy;
      const why = t.first_buy ? "" : t.timing === "no_buy" ? " · received the tokens, no buy"
        : t.timing === "outside_window" ? " · bought more than 15 days away" : " · timing not checked";
      const label = `${tok.symbol || short(t.mint)}: ${usd(t.pnl)}${why}`;
      // the whole row opens the token's chart on pump.fun (referral code, disclosed in the footer)
      const row = SOLANA_MINT.test(t.mint)
        ? svg.append("a").attr("class", "tok-row").attr("href", COIN(t.mint)).attr("target", "_blank")
          .attr("rel", "noopener").attr("aria-label", `${label}. Open the chart on pump.fun`)
        : svg.append("g");
      row.append("title").text(SOLANA_MINT.test(t.mint) ? `${label} · open on pump.fun` : label);
      row.append("rect").attr("class", "row-hit").attr("x", -6).attr("y", y - ROW / 2 + 1)
        .attr("width", W + 12).attr("height", ROW - 2).attr("rx", 6);
      if (tok.image) row.append("image").attr("href", tok.image).attr("x", 0).attr("y", y - 8).attr("width", 16).attr("height", 16);
      row.append("text").attr("class", "sym").attr("x", 22).attr("y", y + 4).text((tok.symbol || short(t.mint)).slice(0, 8));
      row.append("text").attr("class", "pnl").attr("x", W).attr("y", y + 4).attr("text-anchor", "end").text(usd(t.pnl));
      if (t.first_buy && k0) {
        const b = (t.first_buy - k0) / 1000, cls = b < 0 ? "before" : "after";
        const end = t.last_sell ? (t.last_sell - k0) / 1000 : span;
        row.append("line").attr("class", "hold").attr("x1", x(b)).attr("x2", x(end)).attr("y1", y).attr("y2", y)
          .style("stroke", `var(--${cls})`);
        if (t.last_sell) row.append("path").attr("class", "sell").attr("d", d3.symbol(d3.symbolDiamond, 46)())
          .attr("transform", `translate(${x(end)},${y})`);
        row.append("circle").attr("class", "buy").attr("cx", x(b)).attr("cy", y).attr("r", 5).style("fill", `var(--${cls})`);
      } else {
        row.append("circle").attr("class", "nobuy").attr("cx", L).attr("cy", y).attr("r", 4.5);
      }
    });
    box.append(el("p", { class: "key" }, "● buy   ◆ sell   ○ no buy   ·   click a token for its pump.fun chart"));
  }

  // ---------- table (the accessible twin of the chart) ----------
  function table(D, onSelect) {
    const t = document.getElementById("table");
    const hr = el("tr");
    for (const [h, cls] of [["Wallet", "lead"], ["Tokens", ""], ["Profit", ""], ["Bought (median)", "l"]]) {
      hr.append(el("th", Object.assign({ scope: "col" }, cls ? { class: cls } : {}), h));
    }
    t.tHead.append(hr);
    const rows = new Map();
    for (const w of D.wallets) {
      const tr = el("tr", { tabindex: 0 });
      const who = el("th", { scope: "row", class: "lead" });
      if (w.known) who.append(el("span", {}, w.known.handle + " "));
      who.append(el("span", { class: "wallet" }, short(w.wallet)));
      tr.append(who, el("td", {}, w.wins), el("td", {}, usd(w.pnl)), el("td", { class: "l" }, leadText(w.lead_s)));
      tr.addEventListener("click", () => onSelect(w, true));
      tr.addEventListener("keydown", (e) => { if (e.key === "Enter") onSelect(w, true); });
      t.tBodies[0].append(tr);
      rows.set(w, tr);
    }
    return { select: (w) => rows.forEach((tr, k) => tr.classList.toggle("sel", k === w)) };
  }
})();
