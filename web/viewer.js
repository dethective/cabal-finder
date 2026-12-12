// Loads one result file (?data=sample/<x>.json or out/<wallet>.json), fills the page header, then runs
// cabal.js: the same chart script as dethective.com, which reads the data from #cabal-data.
// Data only ever goes through textContent / attributes, never innerHTML.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const SAFE = /^(sample|out)\/[A-Za-z0-9_.-]{1,80}\.json$/;
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const dayMonth = (ms) => { const d = new Date(ms); return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`; };
  const day = (ms) => `${dayMonth(ms)} ${new Date(ms).getUTCFullYear()}`;

  function message(text) {
    $("message").textContent = text;
    $("message").hidden = false;
  }

  function avatar(src, name) {
    const box = $("avatar");
    if (src && /^https:\/\/[^\s"'<>]+$/.test(src)) {
      const img = document.createElement("img");
      Object.assign(img, { className: "av", src, alt: "", width: 56, height: 56, referrerPolicy: "no-referrer" });
      box.replaceChildren(img);
    } else {
      const ph = document.createElement("span");
      ph.className = "av ph";
      ph.style.width = ph.style.height = "56px";
      ph.textContent = (name || "?").slice(0, 1).toUpperCase();
      ph.setAttribute("aria-hidden", "true");
      box.replaceChildren(ph);
    }
  }

  function show(D) {
    const K = D.kol;
    document.title = `Cabal Finder: ${K.name}`;
    avatar(K.avatar, K.name);
    const sub = $("sub");
    sub.replaceChildren("Wallets that made money on the same tokens as ");
    const b = document.createElement("b");
    b.textContent = K.name;
    sub.append(b, ` · ${dayMonth(K.window_from)} – ${dayMonth(K.window_to)}`);
    if (K.tokens_kept) $("how-tokens").textContent = `The ${K.tokens_kept} memecoins ${K.name} traded most, launched in the last 30 days`;
    $("updated").textContent = ` Computed ${day(K.computed_at)}.`;
    if (!D.wallets || !D.wallets.length) {
      return message(K.status === "no_trades"
        ? `No trades from ${K.name}'s wallet in the 30 days up to ${day(K.window_to)}.`
        : `No wallet made money on two or more of the same tokens as ${K.name} in the 30 days up to ${day(K.window_to)}. Only memecoins launched in that window count.`);
    }
    $("show-all").textContent = `Show all ${D.wallets.length.toLocaleString("en")} wallets`;
    $("cabal-data").textContent = JSON.stringify(D);
    $("results").hidden = false;
    const s = document.createElement("script");
    s.src = "cabal.js";
    document.body.append(s);
  }

  function picker(files, current) {
    const sel = $("pick");
    for (const f of files) {
      const o = document.createElement("option");
      o.value = f.path;
      o.textContent = `${f.name} · ${Number(f.cowinners || 0).toLocaleString("en")} wallets${f.path.startsWith("sample/") ? " (sample)" : ""}`;
      if (f.path === current) o.selected = true;
      sel.append(o);
    }
    sel.addEventListener("change", () => { location.search = "?data=" + encodeURIComponent(sel.value); });
  }

  const asked = new URLSearchParams(location.search).get("data");
  fetch("files.json").then((r) => (r.ok ? r.json() : [])).catch(() => []).then((files) => {
    const path = asked || (files[0] && files[0].path) || "sample/cupsey.json";
    picker(files, path);
    if (!SAFE.test(path)) return message("That isn't a result file. Pick one from the list.");
    fetch(path)
      .then((r) => { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
      .then(show)
      .catch(() => message(`Couldn't load ${path}. Run \`cabal-finder analyse <wallet>\` first, or pick the sample.`));
  });
})();
