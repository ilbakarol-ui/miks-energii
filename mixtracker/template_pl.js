  // ---------- zakładki tradera: Polska (D-20261226-1) ----------
  const PL = DATA.pl || {};
  const PLS = { day: null, res: store.get("plres", "hourly"), unit: store.get("plunit", "abs"), cu: store.get("plcu", "rate"), src: store.get("plsrc", "solar"), psrc: store.get("plpsrc", "solar"), pvar: "std" };
  const PLN = { solar: "Fotowoltaika", wind_onshore: "Wiatr na lądzie", wind_offshore: "Wiatr na morzu", gas: "Gaz", hard_coal: "Węgiel kamienny", lignite: "Węgiel brunatny", biomass: "Biomasa", hydro: "Woda", storage: "Magazyny i ESP", load: "Zużycie", resid: "Obciążenie rezydualne", price: "Cena day-ahead", other: "Inne cieplne" };
  const PLC = (k) => css("--p-" + k.replace(/_/g, "-"));
  const sg = (v, f = fmt1) => (isNum(v) ? (v > 0 ? "+" : v < 0 ? "−" : "") + f.format(Math.abs(v)) : "–");
  const n1 = (v) => (isNum(v) ? fmt1.format(v).replace("-", "−") : "–");
  const n0 = (v) => (isNum(v) ? fmt0.format(v).replace("-", "−") : "–");
  const mlab = (s) => { const [y, mm] = s.split("-"); return `${MONTHS[+mm - 1]} ${y}`; };
  const wdl = (s) => WEEKDAYS[new Date(s + "T12:00:00").getDay()];
  const dshort = (s) => `${wdl(s)} ${+s.slice(8)}.${s.slice(5, 7)}`;
  const lastOf = (a, k = 1) => (a && a.length >= k ? a[a.length - k] : null);
  const avgOf = (a) => { const v = (a || []).filter(isNum); return v.length ? v.reduce((x, y) => x + y, 0) / v.length : null; };
  const failed = (id) => { const e = $(id); if (e) e.innerHTML = '<p class="empty">Brak danych w tym przebiegu.</p>'; };
  function press(id, v) { document.querySelectorAll(`#${id} button`).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.k === v))); }
  function lines(id, idx, ser, o = {}) {
    if (!idx || !idx.length) return failed(id);
    legend($(id + "-l"), ser.map((s) => ({ line: 1, color: s.color, dash: s.dash, label: s.label })));
    lineChart($(id), { n: idx.length, lines: ser, unit: o.unit || "", H: o.H, zero: o.zero, ticks: o.ticks, xlab: o.xlab, tlab: o.tlab || o.xlab, split: o.split,
      rows: (i) => ser.map((s) => [s.label, (o.fmt || n1)(s.values[i]), s.color]).concat(o.more ? o.more(i) : []) });
  }
  const yearTicks = (idx) => idx.map((s, i) => [s, i]).filter(([s], j) => s.endsWith("-01") || j === 0).map(([, i]) => i);
  const monthsOpt = (idx, o) => Object.assign({ ticks: yearTicks(idx), xlab: (i) => idx[i].slice(0, 4), tlab: (i) => mlab(idx[i]) }, o);
  // słupki ze znakiem albo zwykłe
  function bars(id, idx, vals, o) {
    const el = $(id); if (!idx || !idx.length) return failed(id);
    const { svg, tip, W } = frame(el, o.H || 210), H = o.H || 210, L = 46, R = W - 8, T = 24, B = H - 24, n = idx.length;
    const v = vals.filter(isNum), tk = niceTicks(Math.min(0, ...v), Math.max(1, ...v), 4), y = (q) => B - ((q - tk[0]) / (tk[tk.length - 1] - tk[0])) * (B - T);
    yAxis(svg, tk, y, L, R, o.unit);
    const s = (R - L) / n, w = Math.max(1.5, s - (s > 6 ? 2 : 0.8));
    vals.forEach((q, i) => { if (isNum(q) && q) mk("rect", { x: L + s * i + (s - w) / 2, y: Math.min(y(q), y(0)), width: w, height: Math.max(0.8, Math.abs(y(q) - y(0))), fill: o.color }, svg); });
    let lx = -99; yearTicks(idx).forEach((i) => { const x = L + s * i; if (x - lx < 40) return; lx = x; const t = mk("text", { x, y: H - 6 }, svg); t.textContent = idx[i].slice(0, 4); });
    const hit = mk("rect", { x: L, y: T, width: R - L, height: B - T, fill: "transparent" }, svg);
    const show = (e) => { const r = svg.getBoundingClientRect(), i = Math.max(0, Math.min(n - 1, Math.floor((((e.clientX - r.left) / r.width) * W - L) / s)));
      placeTip(tip, el, ((L + s * i + s) / W) * r.width, 10, `<b>${mlab(idx[i])}</b><div class="r"><span>${esc(o.label)}</span><span>${n0(vals[i])}</span></div>`); };
    hit.addEventListener("pointermove", show); hit.addEventListener("pointerdown", show); hit.addEventListener("pointerleave", () => { tip.hidden = true; });
  }
  // chmura punktów: pts [{x,y,c,r,t}], curves [{x[],y[],color,dash}]
  function scatter(id, pts, curves, o) {
    const el = $(id); if (!pts.length) return failed(id);
    const H = o.H || (el.clientWidth < 520 ? 280 : 360), { svg, tip, W } = frame(el, H), L = 46, R = W - 12, T = 24, B = H - 34;
    const xs = pts.map((p) => p.x), ys = pts.map((p) => p.y), tx = niceTicks(Math.min(...xs), Math.max(...xs), 6), ty = niceTicks(Math.min(...ys, o.y0 ?? Infinity), Math.max(...ys), 5);
    const x = (v) => L + ((v - tx[0]) / (tx[tx.length - 1] - tx[0])) * (R - L), y = (v) => B - ((v - ty[0]) / (ty[ty.length - 1] - ty[0])) * (B - T);
    yAxis(svg, ty, y, L, R, o.unit);
    tx.forEach((v) => { const t = mk("text", { x: x(v), y: B + 14, "text-anchor": "middle" }, svg); t.textContent = fmt1.format(v).replace(/,0$/, ""); });
    const xt = mk("text", { x: R, y: H - 4, "text-anchor": "end" }, svg); xt.textContent = o.xname;
    pts.forEach((p) => mk("circle", { cx: x(p.x), cy: y(p.y), r: p.r || 2.4, fill: p.c, "fill-opacity": p.o || 0.55, stroke: p.ring ? css("--surface") : "none", "stroke-width": p.ring ? 1.5 : 0 }, svg));
    (curves || []).forEach((c) => { let d = ""; c.x.forEach((v, i) => { if (isNum(c.y[i])) d += (d ? "L" : "M") + x(v).toFixed(1) + "," + y(c.y[i]).toFixed(1); }); const p = mk("path", { d, fill: "none", stroke: c.color, "stroke-width": 2.5, "stroke-linejoin": "round" }, svg); if (c.dash) p.setAttribute("stroke-dasharray", "6 4"); });
    const hit = mk("rect", { x: L, y: T, width: R - L, height: B - T, fill: "transparent" }, svg);
    const show = (e) => { const r = svg.getBoundingClientRect(), k = W / r.width, mx = (e.clientX - r.left) * k, my = (e.clientY - r.top) * k; let b = null, bd = 400;
      pts.forEach((p) => { const q = (x(p.x) - mx) ** 2 + (y(p.y) - my) ** 2; if (q < bd) { bd = q; b = p; } });
      if (!b) { tip.hidden = true; return; } placeTip(tip, el, x(b.x) / k, y(b.y) / k, b.t); };
    hit.addEventListener("pointermove", show); hit.addEventListener("pointerdown", show); hit.addEventListener("pointerleave", () => { tip.hidden = true; });
  }
  const row = (c, first) => `<tr>${c.map((v, i) => (i === 0 || first ? `<th scope="${first ? "col" : "row"}"${i === 0 ? "" : ""}>${v}</th>` : `<td>${v}</td>`)).join("")}</tr>`;
  const table = (id, head, rows) => { $(id).innerHTML = `<thead>${row(head, true)}</thead><tbody>${rows.map((x) => row(x)).join("")}</tbody>`; };

  // ----- Dziś -----
  function briefLines() {
    const D = PL.daily, T = PL.today, out = [];
    if (!D) return out;
    const i = D.idx.length - 1, d = D.idx[i], w = T && T.why && T.why[0], o = PL.outlook && PL.outlook.plan;
    out.push(`<b>${dshort(d)}: base ${n1(D.base[i])} €/MWh</b>, ${sg(D.base[i] - D.base[i - 1])} wobec poprzedniej doby; średnia z 7 poprzednich dni ${n1(avgOf(D.base.slice(-8, -1)))}. Rozpiętość godzin od ${n0(D.min[i])} do ${n0(D.max[i])}.`);
    if (w && isNum(w.resid)) out.push(`Obciążenie rezydualne ${n1(D.resid_fc[i])} GW (${sg(D.resid_fc[i] - D.resid_fc[i - 1])} GW: zapotrzebowanie ${sg(w.d_load)}, wiatr ${sg(w.d_wind)}, słońce ${sg(w.d_solar)}) tłumaczy ${sg(w.resid)} €/MWh z ${sg(w.delta)} €/MWh zmiany.`);
    if (isNum(D.css[i]) && isNum(D.cds[i])) out.push(`Czysty spread base: gaz ${sg(D.css[i])}, węgiel ${sg(D.cds[i])} €/MWh. Koszt krańcowy gazu ${n0(D.gas[i])}, węgla ${n0(D.coal[i])} €/MWh.`);
    if (isNum(D.de[i])) out.push(`Polska wobec Niemiec ${sg(D.base[i] - D.de[i])}, wobec Czech ${sg(D.base[i] - D.cz[i])} €/MWh.`);
    if (o && o.rows.length) {
      const r = o.rows.filter((x) => x.date > d && isNum(x.base));
      if (r.length) { const hi = r.reduce((a, b) => (b.base > a.base ? b : a)), lo = r.reduce((a, b) => (b.base < a.base ? b : a));
        out.push(hi === lo ? `Plan PSE wskazuje na ${dshort(hi.date)} ok. ${n0(hi.base)} €/MWh (szacunek modelu).` : `Z planu PSE wychodzi najdrożej ${dshort(hi.date)} (ok. ${n0(hi.base)} €/MWh, wiatr ${n1(hi.wind)} GW), najtaniej ${dshort(lo.date)} (ok. ${n0(lo.base)}, wiatr ${n1(lo.wind)} GW). To szacunek modelu.`); }
    }
    return out;
  }
  function tile(label, val, unit, dl) {
    return `<div class="panel kpi"><span class="label">${label}</span><span class="value">${val}<small>${unit}</small></span><dl class="deltas">${dl.map(([a, b]) => `<dt>${a}</dt><dd>${b}</dd>`).join("")}</dl></div>`;
  }
  function renderToday() {
    const D = PL.daily, T = PL.today;
    if (!D || !T || !T.days) { failed("t-brief"); return; }
    const i = D.idx.length - 1, a7 = (k) => avgOf(D[k].slice(-8, -1)), d = D.idx[i];
    $("t-asof").textContent = `ceny do ${dshort(d)}, produkcja do ${PL.asof.gen || "–"}`;
    $("t-brief").innerHTML = briefLines().map((x) => `<li>${x}</li>`).join("");
    const cmp = (k, dg = n1) => [["poprz. doba", dg(D[k][i - 1])], ["śr. 7 dni", dg(a7(k))]];
    const nd = D.base.map((v, j) => (isNum(v) && isNum(D.de[j]) ? v - D.de[j] : null));
    $("t-kpis").innerHTML = [
      tile(`Base, ${dshort(d)}`, n1(D.base[i]), "€/MWh", cmp("base")),
      tile(isNum(D.peak[i]) ? "Peak (8–20)" : "Godziny 8–20 (bez peak: dzień wolny)", n1(D.day[i]), "€/MWh", [["poza 8–20", n1(D.night[i])], ["śr. 7 dni", n1(a7("day"))]]),
      tile("Spread TB2 / TB4", `${n0(D.tb2[i])} / ${n0(D.tb4[i])}`, "€/MWh", [["śr. 7 dni", `${n0(a7("tb2"))} / ${n0(a7("tb4"))}`], ["godz. ujemne", n0(D.neg[i])]]),
      tile("Obciążenie rezydualne", n1(D.resid_fc[i]), "GW", cmp("resid_fc")),
      tile("Polska − Niemcy", sg(nd[i]), "€/MWh", [["poprz. doba", sg(nd[i - 1])], ["śr. 7 dni", sg(avgOf(nd.slice(-8, -1)))]]),
      tile("Czysty spread gaz / węgiel", `${sg(D.css[i], fmt0)} / ${sg(D.cds[i], fmt0)}`, "€/MWh", [["TTF", `${n1(D.ttf[i])} €/MWh`], ["CO₂", `${n1(D.eua[i])} €/t`]]),
    ].join("");
    if (!PLS.day || !T.h[PLS.day]) PLS.day = lastOf(T.days);
    $("t-days").innerHTML = T.days.map((x) => `<button type="button" data-k="${x}" aria-pressed="${x === PLS.day}">${dshort(x)}</button>`).join("");
    $("t-days").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { PLS.day = b.dataset.k; renderToday(); }));
    const h = T.h[PLS.day], hx = { xlab: (j) => String(h.hr[j]), tlab: (j) => `${dshort(PLS.day)}, ${h.hr[j]}:00–${h.hr[j] + 1}:00` };
    lines("t-price", h.hr, [{ label: "Polska", values: h.price, color: css("--accent"), width: 3 }, { label: "Niemcy", values: h.price_de, color: css("--p-de") }, { label: "Czechy", values: h.price_cz, color: css("--p-cz"), dash: 1 }, { label: "Szwecja SE4", values: h.price_se4, color: css("--muted"), dash: 1 }], { ...hx, unit: "€/MWh" });
    lines("t-res", h.hr, [{ label: "Zapotrzebowanie", values: h.load_fc, color: css("--ink") }, { label: "Obciążenie rezydualne", values: h.resid_fc, color: css("--accent"), width: 3 }, { label: "Wiatr", values: h.wind_fc, color: PLC("wind_onshore") }, { label: "Fotowoltaika", values: h.solar_fc, color: PLC("solar") }], { ...hx, unit: "GW" });
    if ((T.why || []).length) {
      $("t-why-d").textContent = `${dshort(T.why[0].day)}, €/MWh i GW`;
      table("t-why", ["Porównanie z", "Zmiana ceny", "Obciążenie rezydualne", "Reszta", "Zapotrzebowanie, GW", "Wiatr, GW", "Słońce, GW", "Cena w Niemczech"], T.why.map((w) => [w.ref, `<b>${sg(w.delta)}</b>`, sg(w.resid), sg(w.rest), sg(w.d_load), sg(w.d_wind), sg(w.d_solar), sg(w.d_de)]));
    } else failed("t-why");
    renderOutlook();
    const k = D.idx.length, from = Math.max(0, k - 14), rs = [];
    for (let j = k - 1; j >= from; j--) rs.push([dshort(D.idx[j]), `<b>${n1(D.base[j])}</b>`, n1(D.peak[j]), n0(D.min[j]), n0(D.max[j]), n0(D.tb2[j]), n0(D.neg[j]), sg(D.base[j] - D.de[j]), sg(isNum(D.cz[j]) ? D.base[j] - D.cz[j] : null), n1(D.load_fc[j]), n1(D.wind_fc[j]), n1(D.solar_fc[j]), n1(D.resid_fc[j]), sg(D.imp[j]), sg(D.css[j], fmt0), sg(D.cds[j], fmt0)]);
    table("t-14", ["Doba", "Base", "Peak", "Min", "Maks", "TB2", "Godz. &lt; 0", "PL−DE", "PL−CZ", "Zapotrz.", "Wiatr", "PV", "Rezyd.", "Import netto", "Spread gaz", "Spread węgiel"], rs);
  }
  function renderOutlook() {
    const O = PL.outlook || {}, P = O.plan;
    if (P && P.rows.length) {
      const b = (O.backtest || {})["3"] || (O.backtest || {})["1"], ch = P.change ? P.change.rows : {};
      $("t-out-s").textContent = `plan PSE z ${P.published} UTC; cena to szacunek modelu`;
      table("t-out", ["Doba", b ? `Base: szacunek, ±${n0(b.mae)}` : "Base: szacunek", "8–20", "Poza 8–20", "Wynik aukcji", "Zapotrz., GW", "Wiatr, GW", "PV, GW", "Rezydualne, GW", "Maks. rezyd., GW", "Zapas mocy ponad wymagany, GW"],
        P.rows.map((r) => { const c = ch[r.date] || {}, z = (v) => (isNum(v) && Math.abs(v) >= 0.05 ? ` <span class="muted">(${sg(v)})</span>` : "");
          return [dshort(r.date), `<b>${n0(r.base)}</b>`, n0(r.day), n0(r.night), isNum(r.actual) ? n1(r.actual) : "–", n1(r.load) + z(c.load), n1(r.wind) + z(c.wind), n1(r.solar) + z(c.solar), n1(r.resid), n1(r.resid_max), `${n1(r.margin)} <span class="muted">(godz. ${r.margin_h})</span>`]; }));
      $("t-out-n").textContent = `Szacunek ceny: krzywa cena–obciążenie rezydualne z ostatnich 8 tygodni zastosowana do planu PSE.` + (b ? ` Średni błąd base w teście na ${b.n} dobach: ${n1(b.mae)} €/MWh przy 3 dniach wyprzedzenia (przyjęcie ostatniej znanej ceny: ${n1(b.naive)}). Test korzysta z prognoz popytu i OZE na dzień następny, więc realny błąd na dalsze dni jest większy.` : "") + (P.change ? ` W nawiasach zmiana wobec planu z ${fdate(P.change.from)}.` : "");
    } else failed("t-out");
    const M = O.models;
    if (!M) { ["t-wm", "t-sm", "t-tm"].forEach(failed); return; }
    const C = { ECMWF: css("--accent"), ICON: css("--p-de"), GFS: css("--p-cz") }, xo = { xlab: (j) => `${+M.idx[j].slice(8)}.${M.idx[j].slice(5, 7)}`, tlab: (j) => dshort(M.idx[j]) };
    const ser = (k) => ["ECMWF", "ICON", "GFS"].filter((m) => M[m]).map((m) => ({ label: m, values: M[m][k], color: C[m], width: m === "ECMWF" ? 2.6 : 2 })).concat(O.norm ? [{ label: "Norma", values: O.norm[k], color: css("--muted"), dash: 1 }] : []);
    lines("t-wm", M.idx, ser("wind"), { ...xo, unit: "GW" }); lines("t-sm", M.idx, ser("solar"), { ...xo, unit: "GW" }); lines("t-tm", M.idx, ser("temp"), { ...xo, unit: "°C" });
    $("t-wm-n").textContent = `Średnie dobowe. Norma to pogoda z tych samych dni (±7) w latach ${O.norm ? O.norm.years : "–"} przeliczona na dzisiejszą moc wiatraków i paneli. Rozjazd modeli pokazuje niepewność. Pogoda: Open-Meteo (CC BY 4.0).`;
  }

  // ----- Cenotwórczość -----
  function renderDrivers() {
    const X = PL.drivers; if (!X) { failed("d-sc"); return; }
    const s = X.scatter, N = css("--p-night"), Dn = css("--p-day");
    legend($("d-sc-l"), [{ color: Dn, label: "Godziny 8–20" }, { color: N, label: "Pozostałe godziny" }, { color: css("--up"), label: `Doba ${dshort(s.to)}` }, { line: 1, color: css("--ink"), label: "Krzywa, godz. 18" }, { line: 1, dash: 1, color: css("--ink"), label: "Krzywa, godz. 12" }]);
    $("d-sc-s").textContent = `godziny od ${dshort(s.from)} do ${dshort(s.to)}`;
    const pts = s.x.map((x, i) => ({ x, y: s.p[i], c: s.last[i] ? css("--up") : s.h[i] >= 8 && s.h[i] < 20 ? Dn : N, r: s.last[i] ? 4.5 : 2.4, o: s.last[i] ? 1 : 0.5, ring: s.last[i], t: `<b>${n1(s.p[i])} €/MWh</b><div class="r"><span>Rezydualne</span><span>${fmt1.format(x)} GW</span></div><div class="r"><span>Godzina</span><span>${s.h[i]}:00</span></div>` })).filter((p) => isNum(p.x) && isNum(p.y));
    pts.sort((a, b) => a.r - b.r);
    scatter("d-sc", pts, s.curve ? [{ x: s.curve.x, y: s.curve.eve, color: css("--ink") }, { x: s.curve.x, y: s.curve.day, color: css("--ink"), dash: 1 }] : [], { unit: "€/MWh", xname: "obciążenie rezydualne, GW" });
    if (s.curve) { const c = s.curve, n = c.x.length, q = Math.floor(n * 0.65), e = c.eve, sl = (e[n - 2] - e[q]) / (c.x[n - 2] - c.x[q]), z = (e[q] - e[2]) / (c.x[q] - c.x[2]);
      $("d-sc-n").textContent = `Wrażliwość wieczorem: przy obciążeniu rezydualnym ponad ${n1(c.x[q])} GW każdy dodatkowy GW to ok. ${sg(sl)} €/MWh, poniżej ok. ${sg(z)} €/MWh. Punkty wysoko nad krzywą to zwykle ograniczona dostępność bloków albo drogi import.`; }
    const f = PL.fuel || {}; $("d-fuel").textContent = `gaz ${n1(f.gas)} €/MWh (${f.gas_src}, ${f.gas_d}) · CO₂ ${n1(f.eua)} €/t (${f.eua_d}) · węgiel ${n0(f.coal)} USD/t (${f.coal_d})`;
    const m = X.monthly, mo = monthsOpt(m.idx, { unit: "€/MWh" }), A = css("--accent"), g = PLC("gas"), hc = PLC("hard_coal"), li = PLC("lignite");
    lines("d-mc", m.idx, [{ label: "Base Polska", values: m.base, color: A, width: 2.6 }, { label: "Koszt gazu", values: m.gas, color: g }, { label: "Koszt węgla kamiennego", values: m.coal, color: hc }, { label: "Koszt CO₂ węgla brunatnego", values: m.lignite, color: li, dash: 1 }], { ...mo, more: (i) => [["Cena prądu / TTF", isNum(m.ihr[i]) ? fmt2.format(m.ihr[i]) : "–"]] });
    lines("d-sp", m.idx, [{ label: "Gaz (clean spark)", values: m.css, color: g }, { label: "Węgiel (clean dark)", values: m.cds, color: hc }], mo);
    const b = X.buckets, BK = [["neg", "Cena ≤ 0", "--dv3"], ["res", "Poniżej kosztu cieplnych", "--dv2"], ["lignite", "Blisko węgla brunatnego", "--p-lignite"], ["coal", "Blisko węgla kamiennego", "--p-hard-coal"], ["gas", "Blisko gazu", "--p-gas"], ["above", "Powyżej kosztu gazu i węgla", "--p-above"]];
    const sr = BK.map(([k, l, c]) => ({ key: k, label: l, color: css(c), values: b.v[k] }));
    legend($("d-bk-l"), sr.map((q) => ({ color: q.color, label: q.label })));
    stacked($("d-bk"), b.idx, sr, { pct: true, xlab: (i) => mlab(b.idx[i]), tlab: (i) => mlab(b.idx[i]), fmt: (v) => fmt0.format(v) + "%", totalLabel: "Razem", H: 230 });
    const df = (k) => m.base.map((v, i) => (isNum(v) && isNum(m[k][i]) ? +(v - m[k][i]).toFixed(1) : null));
    lines("d-nb", m.idx, [{ label: "− Niemcy", values: df("de"), color: css("--p-de") }, { label: "− Czechy", values: df("cz"), color: css("--p-cz") }, { label: "− Szwecja SE4", values: df("se4"), color: css("--muted"), dash: 1 }], { ...mo, fmt: (v) => sg(v) });
    lines("d-cv", m.idx, [{ label: "z Niemcami", values: m.conv_de, color: css("--p-de") }, { label: "z Czechami", values: m.conv_cz, color: css("--p-cz") }], { ...mo, unit: "%", fmt: n0 });
    lines("d-tb", m.idx, [{ label: "TB2", values: m.tb2, color: A }, { label: "TB4", values: m.tb4, color: css("--p-de") }], mo);
    bars("d-ng", m.idx, m.neg, { unit: "h", color: css("--dv2"), label: "Godziny < 0" });
    const B = PL.balance || {};
    if (B.daily) {
      const y = B.daily; lines("d-cn", y.idx, [{ label: "Niezbilansowanie (CEN)", values: y.cen, color: css("--up") }, { label: "Day-ahead", values: y.da, color: A }], { unit: "€/MWh", xlab: (i) => dayLab(y.idx[i]), tlab: (i) => dshort(y.idx[i]), more: (i) => [["CEN min–maks", `${n0(y.min[i])}–${n0(y.max[i])}`], ["Zakontraktowanie", `${sg(y.sk[i], fmt2)} GW`]] });
      const q = B.monthly, z = [{ key: "w", label: "Wiatr", color: PLC("wind_onshore"), values: q.wr }, { key: "p", label: "Fotowoltaika", color: PLC("solar"), values: q.pr }];
      legend($("d-cu-l"), z.map((t) => ({ color: t.color, label: t.label })));
      stacked($("d-cu"), q.idx, z, { xlab: (i) => mlab(q.idx[i]), tlab: (i) => mlab(q.idx[i]), totalLabel: "Razem", fmt: (v) => fmt0.format(v) + " GWh" });
    } else ["d-cn", "d-cu"].forEach(failed);
    const O = PL.outages || {};
    if (O.idx) {
      $("d-ou-s").textContent = `GW, średnio w dobie; stan z ${O.updated.replace("T", " ").replace("Z", " UTC")}, ENTSO-E`;
      const F = [["lignite", "Węgiel brunatny"], ["hard_coal", "Węgiel kamienny"], ["gas", "Gaz"], ["other", "Inne"]].filter(([k]) => O.v[k]);
      const z = F.map(([k, l]) => ({ key: k, label: l, color: PLC(k), values: O.v[k].planned.map((v, i) => (v + O.v[k].forced[i]) / 1000) }));
      legend($("d-ou-l"), z.map((t) => ({ color: t.color, label: t.label })));
      stacked($("d-ou"), O.idx, z, { unit: "GW", xlab: (i) => dayLab(O.idx[i]), tlab: (i) => dshort(O.idx[i]) + (O.idx[i] === O.updated.slice(0, 10) ? " (dziś)" : ""), totalLabel: "Niedostępne", fmt: (v) => fmt1.format(v) + " GW", extra: (i) => `<div class="r"><span>w tym awarie</span><span>${fmt1.format(F.reduce((a, [k]) => a + O.v[k].forced[i], 0) / 1000)} GW</span></div>` });
      table("d-un", ["Blok", "Paliwo", "Moc, MW", "Ubytek, MW", "Od", "Do", "Rodzaj"], O.units.slice(0, 25).map((u) => [esc(u.unit), PLN[u.group] || "Inne", n0(u.mw), n0(u.out_mw), u.now ? "trwa" : fdate(u.start), fdate(u.end), u.forced ? "awaria" : "planowe"]));
    } else { failed("d-ou"); $("d-un").innerHTML = ""; }
  }

  // ----- Miks -----
  function renderPlMix() {
    const M = PL.mix; if (!M) { failed("m-c"); return; }
    const src = Object.keys(M.sources), Y = M.ytd, a = Y.v[Y.years[0]], b = Y.v[Y.years[1]];
    $("m-ytd-s").textContent = `od 1 stycznia do ${fdate(Y.to)}, TWh; to samo okno rok wcześniej`;
    const line = (l, k) => [l, `<b>${isNum(a[k]) ? fmt1.format(a[k]) : "–"}</b>`, isNum(b[k]) ? fmt1.format(b[k]) : "–", isNum(a[k]) && isNum(b[k]) ? sg(a[k] - b[k]) : "–", k !== "imp" && isNum(a[k]) && b[k] > 0.05 ? sg((a[k] / b[k] - 1) * 100, fmt0) + "%" : "–", k === "load" || k === "imp" || !isNum(a[k]) ? "" : fmt1.format((100 * a[k]) / a.gen) + "%"];
    table("m-ytd", ["", String(Y.years[0]), String(Y.years[1]), "Zmiana, TWh", "Zmiana, %", "Udział"], src.map((k) => line(M.sources[k], k)).concat([line("Produkcja razem", "gen"), line("Zużycie", "load"), line("Import netto", "imp")]));
    press("m-res", PLS.res); press("m-unit", PLS.unit);
    const Q = M[PLS.res], v = Q.v, idx = PLS.res === "hourly" ? v.load.map((_, i) => new Date(new Date(Q.start).getTime() + i * 36e5)) : Q.idx;
    const cut = PLS.res === "daily" ? Math.max(0, idx.length - 120) : 0, ix = idx.slice(cut);
    const w = new Intl.DateTimeFormat("pl-PL", { timeZone: "Europe/Warsaw", day: "numeric", month: "2-digit", hour: "2-digit", minute: "2-digit" }), wd = new Intl.DateTimeFormat("pl-PL", { timeZone: "Europe/Warsaw", day: "numeric", month: "2-digit" });
    const lab = { hourly: [(i) => wd.format(ix[i]), (i) => w.format(ix[i])], daily: [(i) => dayLab(ix[i]), (i) => dshort(ix[i])], monthly: [(i) => mlab(ix[i]), (i) => mlab(ix[i])], yearly: [(i) => String(ix[i]), (i) => String(ix[i])] }[PLS.res];
    const un = { hourly: "GW", daily: "GWh", monthly: "TWh", yearly: "TWh" }[PLS.res], kf = PLS.res === "hourly" ? 1000 : 1;
    const se = src.map((k) => ({ key: k, label: M.sources[k], color: PLC(k), values: v[k].slice(cut).map((q) => (isNum(q) ? Math.max(0, q) / kf : null)) }));
    const ld = v.load.slice(cut).map((q) => (isNum(q) ? q / kf : null)), im = v.imp.slice(cut);
    legend($("m-l"), se.map((s) => ({ color: s.color, label: s.label })).concat(PLS.unit === "abs" ? [{ line: 1, color: css("--ink"), label: "Zużycie" }] : []));
    const ff = (q) => `${(un === "GWh" ? fmt0 : fmt1).format(q)} ${un}`;
    stacked($("m-c"), ix, se, { unit: un, pct: PLS.unit === "pct", H: 320, tight: PLS.res === "hourly", per: PLS.res === "hourly" ? 24 : 0, xlab: lab[0], tlab: lab[1], fmt: ff, line: { label: "", values: ld, color: css("--ink") },
      extra: (i) => `<div class="r"><span>Zużycie</span><span>${isNum(ld[i]) ? ff(ld[i]) : "–"}</span></div><div class="r"><span>Import netto</span><span>${isNum(im[i]) ? sg(im[i] / kf) + " " + un : "–"}</span></div>` + (PLS.res === "hourly" ? `<div class="r"><span>Cena</span><span>${n1(v.price[i])} €/MWh</span></div>` : "") });
    $("m-n").textContent = "Produkcja według ENTSO-E (jednostki objęte raportowaniem). Fotowoltaika jest raportowana od 2020 r., więc wcześniejsze lata jej nie zawierają.";
    const yy = M.yearly; table("m-yt", ["Rok", ...src.map((k) => M.sources[k]), "Produkcja, TWh", "Import netto, TWh"], yy.idx.map((y, i) => [String(y), ...src.map((k) => (isNum(yy.v[k][i]) ? fmt1.format((100 * yy.v[k][i]) / yy.v.gen[i]) : "–")), fmt1.format(yy.v.gen[i]), sg(yy.v.imp[i])]).reverse());
    const B = M.borders, bk = Object.keys(B.names); table("m-bt", ["Miesiąc", ...bk.map((k) => B.names[k]), "Razem"], B.idx.map((x, i) => [mlab(x), ...bk.map((k) => sg(B.v[k][i], fmt0)), `<b>${sg(bk.reduce((q, k) => q + (B.v[k][i] || 0), 0), fmt0)}</b>`]).reverse().slice(0, 18));
  }

  // ----- Capture i profile -----
  function heatCell(v, lo, mid, hi, txt) {
    if (!isNum(v)) return '<td class="na">–</td>';
    const t = v < mid ? (mid - v) / (mid - lo || 1) : (v - mid) / (hi - mid || 1), q = Math.min(1, Math.max(0, t)), c = v < mid ? "--dv-2" : "--dv2";
    return `<td style="background:color-mix(in srgb, var(${c}) ${Math.round(q * 62)}%, var(--surface))">${txt}</td>`;
  }
  function seqCell(v, lo, hi, txt) {
    if (!isNum(v)) return '<td class="na">–</td>';
    return `<td style="background:color-mix(in srgb, var(--dv2) ${Math.round((65 * (v - lo)) / (hi - lo || 1))}%, var(--surface))">${txt}</td>`;
  }
  function renderCapture() {
    const C = PL.capture; if (!C) { failed("c-tab"); return; }
    press("c-unit", PLS.cu);
    const m = C.month, y = C.year, val = (t, s, i) => (PLS.cu === "rate" ? (isNum(t.cp[s][i]) && t.base[i] > 0 ? n0((100 * t.cp[s][i]) / t.base[i]) + "%" : "–") : n1(t.cp[s][i]));
    const mi = m.idx.map((_, i) => i).slice(-3), rowOf = (l, t, i) => [l, `<b>${n1(t.base[i])}</b>`, ...C.sources.map((s) => val(t, s, i)), n0(t.neg[i])];
    table("c-tab", ["Okres", "Base, €/MWh", ...C.sources.map((s) => PLN[s]), "Godz. &lt; 0"], [...mi.reverse().map((i) => rowOf(mlab(m.idx[i]) + (m.idx[i] === C.partial_month ? " (do dziś)" : ""), m, i)), rowOf("Ostatnie 12 mies.", C.last12, 0), ...y.idx.map((q, i) => rowOf(q + (q === C.partial_year ? " (do dziś)" : y.from[i] ? ` (od ${MONTHS[y.from[i] - 1]})` : ""), y, i)).reverse()]);
    const cs = $("c-src"); if (!cs.options.length) { cs.innerHTML = C.sources.map((s) => `<option value="${s}">${PLN[s]}</option>`).join(""); cs.addEventListener("change", () => { PLS.src = cs.value; store.set("plsrc", cs.value); renderCapture(); }); }
    if (!C.sources.includes(PLS.src)) PLS.src = C.sources[0]; cs.value = PLS.src;
    const rate = (s) => m.cp[s].map((v, i) => (isNum(v) && m.base[i] > 0 ? +((100 * v) / m.base[i]).toFixed(1) : null)), R = rate(PLS.src);
    $("c-line-h").textContent = `${PLN[PLS.src]}, % ceny base`; $("c-heat-h").textContent = `${PLN[PLS.src]}: capture rate według miesięcy, %`;
    const r12 = R.map((_, i) => { if (i < 11) return null; let a = 0, b = 0, w = 0; for (let j = i - 11; j <= i; j++) { const g = m.gwh[PLS.src][j]; if (!isNum(m.cp[PLS.src][j]) || !isNum(g)) return null; a += m.cp[PLS.src][j] * g; w += g; b += m.base[j]; } return w > 0 ? +((100 * a) / w / (b / 12)).toFixed(1) : null; });
    lines("c-line", m.idx, [{ label: "Miesiąc", values: R, color: PLC(PLS.src), width: 1.8 }, { label: "Kroczące 12 miesięcy", values: r12, color: css("--ink"), width: 2.4 }], monthsOpt(m.idx, { unit: "%", fmt: n0, more: (i) => [["Capture price", `${n1(m.cp[PLS.src][i])} €/MWh`], ["Base", `${n1(m.base[i])} €/MWh`]] }));
    const yrs = [...new Set(m.idx.map((s) => s.slice(0, 4)))].reverse(), at = Object.fromEntries(m.idx.map((s, i) => [s, R[i]]));
    $("c-heat").innerHTML = `<thead><tr><th></th>${MONTHS.map((q) => `<th>${q}</th>`).join("")}</tr></thead><tbody>${yrs.map((q) => `<tr><th>${q}</th>${MONTHS.map((_, j) => { const v = at[`${q}-${String(j + 1).padStart(2, "0")}`]; return heatCell(v, 50, 100, 150, n0(v)); }).join("")}</tr>`).join("")}</tbody>`;
    const mm = PL.mix.monthly, gi = Object.fromEntries(mm.idx.map((s, i) => [s, i])), pts = [];
    [["solar", "Fotowoltaika"], ["wind_onshore", "Wiatr na lądzie"]].forEach(([s, l]) => rate(s).forEach((v, i) => { const j = gi[m.idx[i]]; if (isNum(v) && j != null && isNum(mm.v[s][j])) { const x = (100 * mm.v[s][j]) / mm.v.gen[j]; pts.push({ x, y: v, c: PLC(s), r: 4, o: 0.75, ring: 1, t: `<b>${l}, ${mlab(m.idx[i])}</b><div class="r"><span>Udział</span><span>${fmt1.format(x)}%</span></div><div class="r"><span>Capture rate</span><span>${n0(v)}%</span></div>` }); } }));
    legend($("c-can-l"), [{ color: PLC("solar"), label: "Fotowoltaika" }, { color: PLC("wind_onshore"), label: "Wiatr na lądzie" }]);
    scatter("c-can", pts, [], { unit: "%", xname: "udział źródła w produkcji miesiąca, %", H: 300 });
    renderProfiles();
  }
  function renderProfiles() {
    const P = PL.profiles; if (!P || !Object.keys(P.series || {}).length) { failed("p-heat"); return; }
    const ks = Object.keys(P.series), s1 = $("p-src"), s2 = $("p-var");
    if (!s1.options.length) { s1.innerHTML = ks.map((k) => `<option value="${k}">${PLN[k]}</option>`).join(""); s1.addEventListener("change", () => { PLS.psrc = s1.value; store.set("plpsrc", s1.value); renderProfiles(); }); s2.addEventListener("change", () => { PLS.pvar = s2.value; renderProfiles(); }); $("p-csv").addEventListener("click", copyProfile); }
    if (!ks.includes(PLS.psrc)) PLS.psrc = ks[0]; s1.value = PLS.psrc;
    const X = P.series[PLS.psrc], vs = Object.keys(X).sort((a, b) => (a === "std" ? -1 : b === "std" ? 1 : a === "12m" ? -1 : b === "12m" ? 1 : b - a));
    if (!vs.includes(PLS.pvar)) PLS.pvar = vs[0];
    const vn = (k) => (k === "std" ? `Standardowy (${X.std.years[0]}–${lastOf(X.std.years)})` : k === "12m" ? "Ostatnie 12 miesięcy" : k);
    s2.innerHTML = vs.map((k) => `<option value="${k}"${k === PLS.pvar ? " selected" : ""}>${vn(k)}</option>`).join("");
    const f = X[PLS.pvar].f, all = f.flat().filter(isNum), hi = Math.max(...all), lo = Math.min(...all);
    $("p-h").textContent = `${PLN[PLS.psrc]}, ${vn(PLS.pvar).toLowerCase()}: miesiąc × godzina, 100 = średnia roczna`;
    $("p-heat").innerHTML = `<thead><tr><th></th>${f[0].map((_, h) => `<th>${h}</th>`).join("")}<th>Śr.</th></tr></thead><tbody>${f.map((r, i) => `<tr><th>${MONTHS[i]}</th>${r.map((v) => seqCell(v, lo, hi, n0(v * 100))).join("")}<td><b>${n0(avgOf(r) * 100)}</b></td></tr>`).join("")}</tbody>`;
    $("p-n").textContent = `Godziny czasu polskiego (0 = 0:00–1:00).` + (isNum(X[PLS.pvar].avg) ? ` Średnia: ${fmt0.format(X[PLS.pvar].avg)} ${PLS.psrc === "price" ? "€/MWh" : "MW"}.` : "") + " Aby dostać profil wolumenu, pomnóż wartość/100 przez średnią moc roczną.";
    const mean = (ms) => f[0].map((_, h) => avgOf(ms.map((q) => f[q][h])) * 100), S4 = [["Zima (XII–II)", [11, 0, 1], "--p-de"], ["Wiosna (III–V)", [2, 3, 4], "--p-wind-onshore"], ["Lato (VI–VIII)", [5, 6, 7], "--p-solar"], ["Jesień (IX–XI)", [8, 9, 10], "--p-gas"]];
    lines("p-se", f[0], S4.map(([l, q, c]) => ({ label: l, values: mean(q), color: css(c) })), { unit: "%", fmt: n0, xlab: (i) => String(i), tlab: (i) => `${i}:00–${i + 1}:00` });
    const ps = P.price_shape || {}, yy = Object.keys(ps), pick = yy.filter((q) => ["2019"].includes(q)).concat(yy.slice(-3)), cc = [css("--muted"), css("--p-cz"), css("--p-de"), css("--accent")].slice(-pick.length);
    lines("p-pr", ps[pick[0]], pick.map((q, i) => ({ label: q, values: ps[q], color: cc[i], width: i === pick.length - 1 ? 3 : 2 })), { unit: "%", fmt: n0, xlab: (i) => String(i), tlab: (i) => `${i}:00–${i + 1}:00` });
    $("p-method").innerHTML = `<p><b>Ceny, produkcja, zużycie, prognozy i przepływy:</b> ENTSO-E Transparency Platform, godzinowo od ${fdate(PL.asof.first)}. Ceny Polski są od marca 2017, bo wcześniej w źródle brakuje godzin nocnych; notowania w złotych przeliczone średnim kursem NBP. Produkcja bywa korygowana przez operatora przez kilka dni.</p><p><b>Plan pracy, rynek bilansujący, redukcje OZE i cena CO₂:</b> Polskie Sieci Elektroenergetyczne S.A. (raporty.pse.pl). Rynek bilansujący od 14 czerwca 2024, czyli od zmiany jego zasad.</p><p><b>Pogoda:</b> Open-Meteo (CC BY 4.0): ECMWF, ICON, GFS i ERA5 w 19 punktach ważonych mocą wiatrową, słoneczną i ludnością, w tym dwa na Bałtyku.</p><p><b>Paliwa:</b> gaz: TTF spot (EEX), dla historii średnie miesięczne z FRED; węgiel: notowanie australijskie z FRED; CO₂: aukcje EEX i cena referencyjna PSE. Sprawności: gaz 55%, węgiel kamienny 40%, brunatny 38%. Koszt brunatnego obejmuje tylko CO₂.</p><p><b>Profil standardowy</b> to średnia z trzech ostatnich pełnych lat, każdy sprowadzony do średniej rocznej, więc przyrost mocy nie zniekształca kształtu.</p><p>To materiał informacyjny, nie rekomendacja.</p>`;
  }
  function copyProfile() {
    const X = PL.profiles.series[PLS.psrc][PLS.pvar].f, t = ["miesiąc\\godzina\t" + X[0].map((_, h) => h).join("\t"), ...X.map((r, i) => `${i + 1}\t${r.map((v) => String(v).replace(".", ",")).join("\t")}`)].join("\n"), b = $("p-csv");
    const ok = (q) => { b.textContent = q; setTimeout(() => { b.textContent = "Kopiuj jako tabelę"; }, 2000); };
    try { navigator.clipboard.writeText(t).then(() => ok("Skopiowano"), () => ok("Przeglądarka zablokowała kopiowanie")); } catch (e) { ok("Przeglądarka zablokowała kopiowanie"); }
  }
  document.querySelectorAll("#m-res button").forEach((b) => b.addEventListener("click", () => { PLS.res = b.dataset.k; store.set("plres", PLS.res); renderPlMix(); }));
  document.querySelectorAll("#m-unit button").forEach((b) => b.addEventListener("click", () => { PLS.unit = b.dataset.k; store.set("plunit", PLS.unit); renderPlMix(); }));
  document.querySelectorAll("#c-unit button").forEach((b) => b.addEventListener("click", () => { PLS.cu = b.dataset.k; store.set("plcu", PLS.cu); renderCapture(); }));
  const PLR = { today: renderToday, drivers: renderDrivers, plmix: renderPlMix, capture: renderCapture };
  function renderPl(t) { try { PLR[t](); } catch (e) { console.error("zakładka " + t, e); } }
