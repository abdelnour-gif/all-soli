/* Module pages. Uses helpers exported by app.js on window.__dzi. */
(function () {
  "use strict";
  const D = window.__dzi;
  const { S, t, sapi, api, PAGES, money, moneyTxt, num, pct, delta, badge, statusBadge, wname, shortDate, rateBar, emptyView, periodSeg, toast, $ } = D;
  const { esc } = Charts;
  const ar = () => S.lang === "ar";
  const card = (title, body, extra = "") => `<div class="card"><div class="card-h"><h3>${title}</h3><span class="spacer"></span>${extra}</div>${body}</div>`;
  const table = (head, rows) => `<div class="table-wrap"><table><thead><tr>${head.map((h) => `<th class="${h.r ? "r" : ""}">${h.t ?? h}</th>`).join("")}</tr></thead><tbody>${rows.join("") || `<tr><td colspan="${head.length}" class="faint">${t("none")}</td></tr>`}</tbody></table></div>`;
  const lvlBadge = (l) => badge({ high: "b-red", medium: "b-amber", low: "b-green" }[l], t("lvl_" + l));
  const stBadge = (s) => badge({ out: "b-red", critical: "b-red", low: "b-amber", ok: "b-green", unknown: "b-gray" }[s] || "b-gray", t("st_" + s));
  const confBadge = (c) => badge({ high: "b-green", medium: "b-amber", low: "b-gray" }[c], c);
  const fname = (f) => t("f_" + f);

  // ------------------------------------------------------------------ forecast
  PAGES.forecast = async (view) => {
    const draw = async (horizon, metric) => {
      const r = await sapi(`/forecast?horizon=${horizon}&metric=${metric}`);
      if (!r.available) { view.innerHTML = emptyView(); return; }
      const f = r.store;
      const fmtV = metric === "sales" ? moneyTxt : (v) => Math.round(v);
      const hist = f.history.map((d) => ({ label: shortDate(d.date), value: d.value, tip: `${d.date}: ${fmtV(d.value)}` }));
      const fc = f.forecast.map((d) => ({ label: shortDate(d.date), value: d.value, lower: d.lower, upper: d.upper, tip: `${d.date}: ${fmtV(d.value)} (${fmtV(d.lower)}–${fmtV(d.upper)})` }));
      const metrics = Object.entries(f.metrics).sort((a, b) => a[1].wape - b[1].wape);
      view.innerHTML = `
        <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
          <div class="seg" id="hz">${[7, 14, 30].map((h) => `<button data-h="${h}" class="${h === horizon ? "on" : ""}">${h} ${ar() ? "يوم" : "j"}</button>`).join("")}</div>
          <div class="seg" id="mt"><button data-m="orders" class="${metric === "orders" ? "on" : ""}">${t("orders")}</button><button data-m="sales" class="${metric === "sales" ? "on" : ""}">${t("sales")}</button></div>
        </div>
        <div class="grid g-4">
          ${mini(t("predicted") + ` (${horizon} ${ar() ? "يوم" : "j"})`, metric === "sales" ? money(f.total) : num(f.total) + " " + t("orders"))}
          ${mini(t("accuracy"), pct(f.accuracy) + (f.metrics[f.model] ? ` <span class="faint" style="font-size:12px">(WAPE ${pct(f.metrics[f.model].wape, 1)})</span>` : ` <span class="faint" style="font-size:12px">${ar() ? "تاريخ قصير" : "historique court"}</span>`))}
          ${mini(t("model"), esc(t("m_" + f.model)) + (f.improvement_vs_naive > 0 ? ` <span class="up" style="font-size:12px">+${Math.round(f.improvement_vs_naive * 100)}% vs baseline</span>` : ""))}
          ${mini(t("delivery_rate"), pct(f.expected_delivery_rate) + (f.expected_delivered_orders ? ` <span class="faint" style="font-size:12px">→ ${Math.round(f.expected_delivered_orders)} ${t("delivered")}</span>` : ""))}
        </div>
        ${card(t("forecast"), Charts.forecastLine(hist, fc, { height: 280, labels: 12, fmt: metric === "sales" ? Charts.short : undefined }) +
          Charts.legend([{ label: t("history"), color: "#a78bfa" }, { label: t("predicted"), color: "#38bdf8" }, { label: t("interval"), color: "rgba(56,189,248,.35)" }]),
          f.reliable ? badge("b-green", ar() ? "موثوق" : "Fiable") : badge("b-amber", ar() ? "دقة محدودة" : "Précision limitée"))}
        <div class="grid g-12">
          ${card(t("model_compare"), table([t("model"), { t: t("wape"), r: 1 }, { t: t("mae"), r: 1 }, { t: "Bias", r: 1 }],
            metrics.map(([m, v]) => `<tr><td>${esc(t("m_" + m))} ${m === f.model ? badge("b-brand", "✓") : ""}</td><td class="r">${pct(v.wape, 1)}</td><td class="r">${num(v.mae, 1)}</td><td class="r">${pct(v.bias, 1)}</td></tr>`))
            + `<p class="note">${ar() ? "تقييم بأصل متحرك: نتدرّب على الماضي ونتنبأ بأسابيع لم يرها النموذج، ثم نختار الأقل خطأ." : "Évaluation à origine glissante : entraînement sur le passé, prévision de semaines jamais vues, choix du modèle le plus précis."}</p>`)}
          ${card(t("anomalies"), r.anomalies.events.length ? table([ar() ? "التاريخ" : "Date", ar() ? "المؤشر" : "Indicateur", { t: t("actual"), r: 1 }, { t: t("expected"), r: 1 }, { t: "z", r: 1 }],
            r.anomalies.events.map((e) => `<tr><td class="num">${e.date}</td><td>${esc(e.metric)}</td><td class="r">${e.metric === "delivery_rate" ? pct(e.actual) : num(e.actual)}</td><td class="r">${e.metric === "delivery_rate" ? pct(e.expected) : num(e.expected)}</td><td class="r ${e.z > 0 ? "up" : "down"}">${num(e.z, 1)}</td></tr>`))
            : `<div class="faint">${t("none")}</div>`)}
        </div>
        ${card(t("product_forecast"), table([t("product"), { t: ar() ? "آخر 7 أيام" : "7 derniers j", r: 1 }, { t: t("predicted"), r: 1 }, { t: ar() ? "يومياً" : "/jour", r: 1 }, { t: t("stock"), r: 1 }, { t: t("days_cover"), r: 1 }, { t: t("reorder"), r: 1 }, t("status")],
          r.products.map((p) => `<tr><td>${esc(p.name)}<div class="faint" style="font-size:11px">${esc(p.sku)} · ${esc(t("m_" + p.model))}</div></td><td class="r">${num(p.last7)} ${p.momentum != null ? delta(p.momentum) : ""}</td>
            <td class="r">${num(p.forecast_units)}</td><td class="r">${num(p.daily_rate, 1)}</td><td class="r">${p.stock == null ? "—" : num(p.stock)}</td>
            <td class="r">${p.days_of_cover == null ? "—" : num(p.days_of_cover, 1)}</td><td class="r">${p.reorder_qty ? num(p.reorder_qty) : "—"}</td><td>${stBadge(p.stock_status)}</td></tr>`)))}`;
      $("#hz").onclick = (e) => { const h = Number(e.target.dataset.h); if (h) draw(h, metric); };
      $("#mt").onclick = (e) => { const m = e.target.dataset.m; if (m) draw(horizon, m); };
    };
    await draw(14, "orders");
  };
  const mini = (label, html) => `<div class="card"><div class="muted" style="font-size:12px">${label}</div><div style="margin-top:6px;font-weight:600;font-size:17px">${html}</div></div>`;

  // ------------------------------------------------------------------ orders
  PAGES.orders = async (view) => {
    const st = { status: "", wilaya: "", courier: "", q: "", page: 1 };
    let couriers = null;
    const draw = async () => {
      const qs = new URLSearchParams(Object.entries(st).filter(([, v]) => v !== "" && v != null)).toString();
      const r = await sapi(`/orders?${qs}&size=25`);
      couriers = couriers || r.couriers;
      const pages = Math.max(1, Math.ceil(r.total / r.size));
      const body = table([ar() ? "الطلب" : "Commande", ar() ? "التاريخ" : "Date", t("customer"), t("wilaya"), t("courier"), t("product"), { t: t("total"), r: 1 }, t("status")],
        r.rows.map((o) => `<tr><td class="num">${esc(o.external_id)}</td><td class="num faint">${esc(String(o.created_at).slice(0, 16).replace("T", " "))}</td>
          <td>${esc(o.customer || "—")}${o.phone ? `<div><a href="#" class="num" data-phone="${esc(o.phone)}" style="font-size:12px">${esc(o.phone)}</a></div>` : ""}</td>
          <td>${esc(wname(o.wilaya))}</td><td>${esc(o.courier)}<div class="faint" style="font-size:11px">${o.delivery_type === "stopdesk" ? t("stopdesk") : t("home")}</div></td>
          <td class="num">${esc(o.product)}${o.items > 1 ? ` <span class="faint">+${o.items - 1}</span>` : ""}<div class="faint" style="font-size:11px">${esc(o.campaign || o.source || "")}</div></td>
          <td class="r">${money(o.total)}</td><td>${statusBadge(o.status)}</td></tr>`));
      view.innerHTML = `
        <div class="card"><form id="flt" style="display:flex;gap:10px;flex-wrap:wrap;align-items:end">
          <label class="field" style="flex:1;min-width:180px">${ar() ? "بحث (رقم الطلب، الهاتف، الاسم)" : "Recherche (n°, téléphone, nom)"}<input class="input" name="q" value="${esc(st.q)}"></label>
          <label class="field">${t("status")}<select class="select" name="status"><option value="">${ar() ? "الكل" : "Tous"}</option>${["pending", "confirmed", "shipped", "delivered", "returned", "cancelled"].map((x) => `<option value="${x}" ${st.status === x ? "selected" : ""}>${t("s_" + x)}</option>`).join("")}</select></label>
          <label class="field">${t("wilaya")}<select class="select" name="wilaya"><option value="">${ar() ? "الكل" : "Toutes"}</option>${(window.__wilayas || []).map((w) => `<option value="${w.code}" ${String(st.wilaya) === String(w.code) ? "selected" : ""}>${w.code} - ${esc(ar() ? w.ar : w.fr)}</option>`).join("")}</select></label>
          <label class="field">${t("courier")}<select class="select" name="courier"><option value="">${ar() ? "الكل" : "Tous"}</option>${couriers.map((c) => `<option ${st.courier === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select></label>
          <button class="btn primary">${ar() ? "تصفية" : "Filtrer"}</button></form></div>
        <div id="cust"></div>
        ${card(`${t("orders")} <span class="faint num" style="font-weight:400">(${r.total.toLocaleString("en")})</span>`, body
          + `<div style="display:flex;gap:10px;justify-content:center;align-items:center;margin-top:12px">
              <button class="btn sm" id="prev" ${st.page <= 1 ? "disabled" : ""}>${ar() ? "السابق" : "Préc."}</button>
              <span class="num faint">${st.page} / ${pages}</span>
              <button class="btn sm" id="next" ${st.page >= pages ? "disabled" : ""}>${ar() ? "التالي" : "Suiv."}</button></div>`)}`;
      $("#flt").onsubmit = (e) => { e.preventDefault(); Object.assign(st, Object.fromEntries(new FormData(e.target).entries()), { page: 1 }); draw(); };
      $("#prev").onclick = () => { st.page--; draw(); };
      $("#next").onclick = () => { st.page++; draw(); };
      view.querySelectorAll("[data-phone]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); showCustomer(a.dataset.phone); }));
    };
    async function showCustomer(phone) {
      const box = $("#cust");
      try {
        const c = await sapi(`/customers/${encodeURIComponent(phone)}`);
        box.innerHTML = card(`${esc(c.name || phone)} <span class="faint num" style="font-weight:400">${esc(phone)}</span>`,
          `<div class="grid g-3"><div><dl class="kv"><dt>${t("orders")}</dt><dd>${c.orders}</dd><dt>${t("delivered")}</dt><dd class="up">${c.delivered}</dd>
            <dt>${ar() ? "مرفوضة" : "Refusées"}</dt><dd class="${c.failed ? "down" : ""}">${c.failed}</dd><dt>${t("value")}</dt><dd>${money(c.monetary)}</dd>
            <dt>${ar() ? "الشريحة" : "Segment"}</dt><dd>${c.segment ? t("seg_" + c.segment) : "—"}</dd></dl></div>
            <div style="grid-column:span 2">${table([ar() ? "الطلب" : "Cmd", ar() ? "التاريخ" : "Date", t("product"), { t: t("total"), r: 1 }, t("status")],
              c.history.map((h) => `<tr><td class="num">${esc(h.id)}</td><td class="num faint">${esc(h.date.slice(0, 10))}</td><td class="num">${esc(h.product)}</td><td class="r">${money(h.total)}</td><td>${statusBadge(h.status)}</td></tr>`))}
            ${c.recommendations.length ? `<p class="muted" style="margin-bottom:4px">${ar() ? "اقترح عليه:" : "À lui proposer :"}</p>${c.recommendations.map((x) => `<span class="chip">${esc(x.name)}</span>`).join("")}` : ""}</div></div>`,
          `<button class="btn sm ghost" id="closeCust">✕</button>`);
        $("#closeCust").onclick = () => (box.innerHTML = "");
        box.scrollIntoView({ behavior: "smooth", block: "start" });
      } catch (err) {
        toast(err.status === 402 ? t("locked_title") : t("error"));
      }
    }
    await draw();
  };

  // ------------------------------------------------------------------ risk
  PAGES.risk = async (view) => {
    const r = await sapi("/risk");
    if (!r.available) { view.innerHTML = emptyView(); return; }
    const m = r.metrics || {};
    const sel = (m.selected || "").replace("logistic", "logistic_regression");
    const best = (m.models || {})[sel] || {};
    const high = r.orders.filter((o) => o.level === "high");
    const reasonChips = (rs) => rs.map((x) => `<span class="chip ${x.impact > 0 ? "pos" : "neg"}" title="${x.impact > 0 ? "+" : ""}${x.impact.toFixed(2)}">${x.impact > 0 ? "▲" : "▼"} ${esc(fname(x.feature))}: ${esc(typeof x.value === "number" ? Math.round(x.value * 100) / 100 : x.value)}</span>`).join("");
    view.innerHTML = `
      <div class="grid g-4">
        ${mini(t("open_orders"), num(r.open_orders))}
        ${mini(t("expected_fail"), num(r.expected_failures) + ` <span class="faint" style="font-size:12px">(${pct(r.expected_failures / Math.max(r.open_orders, 1))})</span>`)}
        ${mini(t("high_risk"), num(high.length) + ` <span class="faint" style="font-size:12px">· ${moneyTxt(high.reduce((a, o) => a + o.total, 0))}</span>`)}
        ${mini(t("model_quality"), `AUC ${num(best.auc, 2)} <span class="faint" style="font-size:12px">· ${esc(m.selected || "")}</span>`)}
      </div>
      ${card(t("open_orders"), table([ar() ? "الطلب" : "Commande", t("customer"), t("wilaya"), t("courier"), { t: t("total"), r: 1 }, t("risk_level"), t("reasons"), t("best_courier"), t("action")],
        r.orders.slice(0, 100).map((o, i) => `<tr><td class="num">${esc(o.external_id)}<div class="faint" style="font-size:11px">${statusBadge(o.status)}</div></td>
          <td>${esc(o.customer || "—")}<div class="faint num" style="font-size:11px">${esc(o.phone || "")}</div></td><td>${esc(wname(o.wilaya))}</td><td>${esc(o.courier)}</td>
          <td class="r">${money(o.total)}</td><td><div style="display:flex;align-items:center;gap:6px">${lvlBadge(o.level)} ${pct(o.risk)}</div></td>
          <td style="max-width:280px">${reasonChips(o.reasons)}</td>
          <td>${o.best_courier ? `${esc(o.best_courier.courier)} <span class="faint">${pct(o.best_courier.p_success)}</span>` : "—"}</td>
          <td>${badge(o.action === "ship" ? "b-green" : o.action === "switch_courier" ? "b-brand" : "b-amber", t("a_" + o.action))}</td></tr>`.replace("<tr>", i >= 20 ? '<tr class="more-row hidden">' : "<tr>")))
        + (r.orders.length > 20 ? `<div style="text-align:center;margin-top:10px"><button class="btn sm" id="moreRows">${ar() ? "عرض المزيد" : "Voir plus"} (${Math.min(r.orders.length, 100) - 20})</button></div>` : ""),
        `<span class="hint">${ar() ? "▲ يرفع الخطر · ▼ يخفّضه" : "▲ augmente le risque · ▼ le réduit"}</span>`)}
      <div class="grid g-2">
        ${card(t("drivers"), Charts.hbars((r.importance || []).slice(0, 10).map((x) => ({ label: fname(x.feature), value: x.importance, display: Math.round(x.importance * 100) + "%" })), { labelW: "130px" }))}
        ${card(t("model_quality"), table([t("model"), { t: "AUC", r: 1 }, { t: "Log loss", r: 1 }, { t: "Brier", r: 1 }],
          Object.entries(m.models || {}).map(([k, v]) => `<tr><td>${esc(k)} ${k === sel ? badge("b-brand", "✓") : ""}</td><td class="r">${num(v.auc, 3)}</td><td class="r">${num(v.log_loss, 3)}</td><td class="r">${num(v.brier, 3)}</td></tr>`))
          + `<p class="note">${ar() ? `تقييم زمني: تدريب على أقدم 80% من الطلبات (${m.n_train}) واختبار على أحدث 20% (${m.n_test}). أخطر 20% من الطلبات تحتوي ${Math.round((m.capture_top20 || 0) * 100)}% من حالات الرفض (×${(m.lift_top20 || 0).toFixed(1)} من المعدل).`
            : `Validation temporelle : entraînement sur les 80 % plus anciennes (${m.n_train}), test sur les 20 % récentes (${m.n_test}). Les 20 % les plus risquées contiennent ${Math.round((m.capture_top20 || 0) * 100)} % des refus (×${(m.lift_top20 || 0).toFixed(1)}).`}</p>`)}
      </div>
      ${card(t("score_order"), `<form id="scoreForm" class="grid g-4" style="align-items:end">
          <label class="field">${t("phone")}<input class="input" name="phone" dir="ltr" placeholder="0555 12 34 56"></label>
          <label class="field">${t("wilaya")}<select class="select" name="wilaya">${(window.__wilayas || []).map((w) => `<option value="${w.code}" ${w.code === 16 ? "selected" : ""}>${w.code} - ${esc(ar() ? w.ar : w.fr)}</option>`).join("")}</select></label>
          <label class="field">${t("amount")}<input class="input" name="total" type="number" value="4500" min="0"></label>
          <label class="field">${t("hour")}<input class="input" name="hour" type="number" min="0" max="23" value="${new Date().getHours()}"></label>
          <label class="field">${t("delivery_type")}<select class="select" name="delivery_type"><option value="home">${t("home")}</option><option value="stopdesk">${t("stopdesk")}</option></select></label>
          <label class="field">${t("product")}<input class="input" name="sku" placeholder="SKU" dir="ltr"></label>
          <button class="btn primary">${t("evaluate")}</button></form><div id="scoreOut" style="margin-top:14px"></div>`)}`;
    const more = $("#moreRows");
    if (more) more.onclick = () => { view.querySelectorAll(".more-row").forEach((r) => r.classList.remove("hidden")); more.remove(); };
    $("#scoreForm").onsubmit = async (e) => {
      e.preventDefault();
      const f = Object.fromEntries(new FormData(e.target).entries());
      ["wilaya", "total", "hour"].forEach((k) => (f[k] = f[k] === "" ? null : Number(f[k])));
      Object.keys(f).forEach((k) => f[k] === "" && delete f[k]);
      const s = await sapi("/risk/score", { body: f });
      $("#scoreOut").innerHTML = `<div class="grid g-12"><div>${Charts.gauge(1 - s.risk, t("success_prob"))}<div style="text-align:center">${reasonChips(s.reasons)}</div>
        <p class="faint" style="text-align:center">${ar() ? "سوابق الزبون" : "Historique client"}: ${s.customer_history.orders} / ${s.customer_history.delivered} ${t("delivered")}</p></div>
        <div>${table([t("courier"), { t: t("success_prob"), r: 1 }, { t: ar() ? "التكلفة" : "Coût", r: 1 }, { t: t("exp_profit"), r: 1 }],
          s.couriers.map((c, i) => `<tr><td>${esc(c.courier)} ${i === 0 ? badge("b-green", "✓") : ""}</td><td class="r">${pct(c.p_success)}</td><td class="r">${money(c.cost)}</td><td class="r">${money(c.expected_profit)}</td></tr>`))}</div></div>`;
    };
  };

  // ------------------------------------------------------------------ delivery
  PAGES.delivery = async (view) => {
    const d = await sapi(`/delivery?lang=${S.lang}`);
    if (!d.couriers.length) { view.innerHTML = emptyView(); return; }
    const mx = d.matrix;
    const heat = `<div class="table-wrap"><table class="heat"><thead><tr><th>${t("wilaya")}</th>${mx.couriers.map((c) => `<th style="text-align:center">${esc(c)}</th>`).join("")}</tr></thead><tbody>
      ${mx.rows.map((r) => {
        const rates = Object.values(r.cells).map((c) => c.rate);
        const best = Math.max(...rates);
        return `<tr><td style="text-align:start">${esc(r.name)} <span class="faint num">${r.orders}</span></td>${mx.couriers.map((c) => {
          const cell = r.cells[c];
          if (!cell) return `<td><div class="cell faint">—</div></td>`;
          const tcol = Math.max(0, Math.min(1, (cell.rate - 0.55) / 0.35));
          return `<td><div class="cell" style="background:${Charts.heatColor(tcol, "rg")};${cell.rate === best ? "outline:1px solid #e8ecff;" : ""}" data-tip="${esc(`${r.name} · ${c}: ${Math.round(cell.rate * 100)}% (${ar() ? "خام" : "brut"} ${Math.round(cell.raw * 100)}%, n=${cell.n})`)}">${Math.round(cell.rate * 100)}%</div></td>`;
        }).join("")}</tr>`;
      }).join("")}</tbody></table></div><p class="note">${ar() ? "النسب مُعدّلة بطريقة Bayes حتى لا تخدعك الولايات قليلة الطلبات. المربع المحاط = الأفضل في الولاية." : "Taux lissés (bayésien) pour ne pas être trompé par les petits volumes. Case encadrée = meilleur de la wilaya."}</p>`;
    view.innerHTML = `
      <div class="grid g-4">
        ${mini(t("delivery_rate"), pct(d.overall_rate))}
        ${mini(t("potential"), `<span class="up">+${moneyTxt(d.potential_monthly_gain)}</span>`)}
        ${mini(ar() ? "ولايات يُنصح بتغيير شركتها" : "Wilayas à changer", num(d.switch_count))}
        ${mini(t("hotspots"), num(d.hotspots.length))}
      </div>
      ${card(t("couriers_perf"), `<div class="grid g-4">${d.couriers.map((c) => `<div class="card" style="background:var(--bg-2)"><div style="display:flex;justify-content:space-between"><b>${esc(c.courier)}</b>${badge(c.delivery_rate >= 0.75 ? "b-green" : c.delivery_rate >= 0.7 ? "b-amber" : "b-red", Math.round(c.delivery_rate * 100) + "%")}</div>
        <dl class="kv" style="margin-top:10px"><dt>${t("orders")}</dt><dd>${num(c.orders)}</dd><dt>${t("avg_days")}</dt><dd>${num(c.avg_days, 1)} <span class="faint">(p90 ${num(c.p90_days, 0)})</span></dd>
        <dt>${ar() ? "متوسط التكلفة" : "Coût moyen"}</dt><dd>${money(c.avg_cost)}</dd><dt>${t("returns_cost")}</dt><dd class="down">${money(c.returns_cost)}</dd></dl></div>`).join("")}</div>`)}
      ${card(t("switch_reco"), table([t("wilaya"), t("current"), t("recommended"), { t: t("gain_order"), r: 1 }, { t: t("monthly_gain"), r: 1 }, t("confidence"), ""],
        d.recommendations.slice(0, 20).map((r) => `<tr><td>${esc(r.name)} <span class="faint num">${r.orders}</span></td>
          <td>${esc(r.current.courier)} <span class="faint">${pct(r.current.rate)} · ${num(r.current.days, 1)}${ar() ? "ي" : "j"}</span></td>
          <td><b>${esc(r.best.courier)}</b> <span class="faint">${pct(r.best.rate)} · ${num(r.best.days, 1)}${ar() ? "ي" : "j"}</span></td>
          <td class="r ${r.gain_per_order > 0 ? "up" : ""}">${r.switch ? money(r.gain_per_order) : "—"}</td><td class="r">${r.switch ? money(r.monthly_gain) : "—"}</td>
          <td>${confBadge(r.confidence)}</td><td>${r.switch ? badge("b-brand", ar() ? "غيّر" : "Changer")
            : r.best.courier === r.current.courier ? badge("b-green", ar() ? "الأفضل" : "Optimal")
            : badge("b-gray", ar() ? "فرق غير مؤكد" : "Écart non significatif")}</td></tr>`)))}
      <div class="grid g-21">
        ${card(t("matrix"), heat)}
        ${card(t("hotspots"), d.hotspots.length ? table([t("wilaya"), t("product"), { t: ar() ? "نسبة الفشل" : "Échec", r: 1 }, { t: ar() ? "المعتاد" : "Normal", r: 1 }],
          d.hotspots.map((h) => `<tr><td>${esc(h.name)}</td><td class="num">${esc(h.sku)}</td><td class="r down">${pct(h.recent_rate)}</td><td class="r">${pct(h.baseline)}</td></tr>`)) : `<div class="faint">${t("none")}</div>`)}
      </div>`;
  };

  // ------------------------------------------------------------------ customers
  PAGES.customers = async (view) => {
    const c = await sapi("/customers");
    if (!c.available) { view.innerHTML = emptyView(); return; }
    const colors = { champions: "#a78bfa", loyal: "#7c6cff", promising: "#38bdf8", new: "#34d399", at_risk: "#fbbf24", lost: "#6b77a6", refusers: "#f87171" };
    const segs = c.segments.map((s) => ({ label: t("seg_" + s.segment), value: s.customers, color: colors[s.segment] }));
    const months = Math.max(...c.cohorts.map((x) => x.retention.length), 0);
    const maxRet = Math.max(0.01, ...c.cohorts.flatMap((x) => x.retention.slice(1).filter((v) => v != null)));
    view.innerHTML = `
      <div class="grid g-4">
        ${mini(ar() ? "عدد الزبائن" : "Clients", num(c.total_customers))}
        ${mini(t("repeat_rate"), pct(c.repeat_rate))}
        ${mini(ar() ? "عدد الشرائح (K-Means)" : "Clusters (K-Means)", `${c.k} <span class="faint" style="font-size:12px">silhouette ${num(c.silhouette[c.k], 2)}</span>`)}
        ${mini(t("blacklist"), `<span class="down">${num(c.blacklist.length)}</span>`)}
      </div>
      <div class="grid g-12">
        ${card(t("segments"), `<div style="display:grid;place-items:center">${Charts.donut(segs, { center: num(c.total_customers).replace(/<[^>]+>/g, ""), sub: ar() ? "زبون" : "clients" })}</div>${Charts.legend(segs)}`)}
        ${card(t("segments"), table([ar() ? "الشريحة" : "Segment", { t: ar() ? "الزبائن" : "Clients", r: 1 }, { t: t("revenue_share"), r: 1 }, { t: ar() ? "متوسط الطلبات" : "Cmd moy.", r: 1 }, { t: t("recency"), r: 1 }, { t: ar() ? "نسبة الرفض" : "Refus", r: 1 }, t("action")],
          c.segments.map((s) => `<tr><td><span class="badge" style="background:${colors[s.segment]}22;color:${colors[s.segment]}">${t("seg_" + s.segment)}</span></td><td class="r">${num(s.customers)}</td>
            <td class="r">${pct(s.revenue_share)}</td><td class="r">${num(s.avg_orders, 1)}</td><td class="r">${num(s.avg_recency)} ${ar() ? "ي" : "j"}</td><td class="r">${pct(s.fail_rate)}</td><td>${t("act_" + s.action)}</td></tr>`)))}
      </div>
      ${card(t("cohorts"), `<div class="table-wrap"><table class="heat"><thead><tr><th>Cohort</th><th>${ar() ? "الحجم" : "Taille"}</th>${Array.from({ length: months }, (_, i) => `<th style="text-align:center">M${i}</th>`).join("")}</tr></thead><tbody>
        ${c.cohorts.map((r) => `<tr><td class="num" style="text-align:start">${r.cohort}</td><td class="num">${r.size}</td>${r.retention.map((v, i) => v == null ? `<td><div class="cell faint">—</div></td>`
          : `<td><div class="cell" style="background:${Charts.heatColor(i === 0 ? 1 : v / maxRet)}">${Math.round(v * 100)}%</div></td>`).join("")}</tr>`).join("")}
        </tbody></table></div><p class="note">${ar() ? "نسبة زبائن كل شهر الذين عادوا للشراء بعد k أشهر." : "Part des clients de chaque mois qui ont racheté k mois plus tard."}</p>`)}
      <div class="grid g-21">
        ${card(t("top_customers"), table([t("customer"), t("phone"), t("wilaya"), { t: t("orders"), r: 1 }, { t: t("value"), r: 1 }, { t: t("recency"), r: 1 }, ar() ? "الشريحة" : "Segment"],
          c.customers.slice(0, 15).map((x) => `<tr><td>${esc(x.name || "—")}</td><td class="num">${esc(x.phone)}</td><td>${esc(wname(x.wilaya))}</td><td class="r">${x.delivered}/${x.orders}</td>
            <td class="r">${money(x.monetary)}</td><td class="r">${num(x.recency)} ${ar() ? "ي" : "j"}</td><td>${t("seg_" + x.segment)}</td></tr>`)))}
        ${card(t("blacklist"), table([t("phone"), { t: ar() ? "رفض" : "Refus", r: 1 }],
          c.blacklist.slice(0, 15).map((x) => `<tr><td class="num">${esc(x.phone)} <span class="faint">${esc(x.name || "")}</span></td><td class="r down">${x.failed}</td></tr>`)))}
      </div>`;
  };

  // ------------------------------------------------------------------ products
  PAGES.products = async (view) => {
    const draw = async (days) => {
      const r = await sapi(`/products?days=${days}`);
      if (!r.products.length) { view.innerHTML = emptyView(); return; }
      const stock = r.stock || [];
      const alerts = stock.filter((p) => ["out", "critical", "low"].includes(p.stock_status));
      view.innerHTML = `<div>${periodSeg(draw)}</div>
        <div class="grid g-21">
          ${card(t("products"), table([t("product"), { t: t("units"), r: 1 }, { t: t("sales"), r: 1 }, { t: ar() ? "الهامش (مسلّم)" : "Marge (livré)", r: 1 }, t("delivery_rate"), { t: t("trend"), r: 1 }, { t: t("stock"), r: 1 }],
            r.products.map((p) => `<tr><td>${esc(p.name)}<div class="faint" style="font-size:11px">${esc(p.sku)} · ${esc(p.category || "")}</div></td><td class="r">${num(p.units)}</td><td class="r">${money(p.sales)}</td>
              <td class="r">${money(p.gross_margin)} <span class="faint">${pct(p.margin_pct)}</span></td><td>${rateBar(p.delivery_rate)}</td><td class="r">${delta(p.trend)}</td><td class="r">${p.stock == null ? "—" : num(p.stock)}</td></tr>`)))}
          ${card(t("stock_alerts"), alerts.length ? `<div style="display:grid;gap:10px">${alerts.map((p) => `<div class="insight ${p.stock_status === "low" ? "warning" : "critical"}" style="grid-template-columns:1fr">
              <div><div style="display:flex;justify-content:space-between;gap:8px"><b>${esc(p.name)}</b>${stBadge(p.stock_status)}</div>
              <p>${t("stock")}: ${p.stock} · ${t("days_cover")}: ${p.days_of_cover == null ? 0 : p.days_of_cover.toFixed(1)}</p><div class="act">${t("reorder")}: ${p.reorder_qty}</div></div></div>`).join("")}</div>`
            : `<div class="faint">${stock.length ? "✓" : t("locked_title")}</div>`)}
        </div>
        ${r.bundles ? card(t("bundles"), table([ar() ? "إذا اشترى" : "Si achète", ar() ? "يشتري أيضاً" : "Achète aussi", { t: ar() ? "الثقة" : "Confiance", r: 1 }, { t: "Lift", r: 1 }, { t: ar() ? "عدد" : "Nb", r: 1 }, { t: ar() ? "سعر العرض" : "Prix pack", r: 1 }],
          r.bundles.map((b) => `<tr><td>${esc(b.if_name)}</td><td>${esc(b.then_name)}</td><td class="r">${pct(b.confidence)}</td><td class="r">×${num(b.lift, 2)}</td><td class="r">${num(b.count)}</td><td class="r">${money(b.bundle_price)} <s class="faint">${moneyTxt(b.full_price)}</s></td></tr>`))) : ""}`;
    };
    await draw(S.days);
  };

  // ------------------------------------------------------------------ ads
  PAGES.ads = async (view) => {
    const draw = async (days) => {
      const r = await sapi(`/ads?days=${days}`);
      const paid = r.campaigns.filter((c) => c.spend > 0);
      if (!paid.length) { view.innerHTML = `<div>${periodSeg(draw)}</div>` + emptyView(); return; }
      const tot = paid.reduce((a, c) => ({ spend: a.spend + c.spend, profit: a.profit + c.net_profit, del: a.del + c.delivered }), { spend: 0, profit: 0, del: 0 });
      const vb = { scale: "b-green", keep: "b-brand", stop: "b-red", fake_orders: "b-red", organic: "b-gray" };
      const tm = r.timing;
      const maxCell = Math.max(...tm.heatmap.map((c) => c.orders_per_week), 1);
      const grid = {};
      tm.heatmap.forEach((c) => (grid[c.dow + "-" + c.hour] = c));
      const heat = `<div class="table-wrap"><table class="heat" style="font-size:10px"><thead><tr><th></th>${Array.from({ length: 24 }, (_, h) => `<th style="text-align:center;padding:2px">${h}</th>`).join("")}</tr></thead><tbody>
        ${[0, 1, 2, 3, 4, 5, 6].map((d) => `<tr><td style="text-align:start;white-space:nowrap">${t("dow")[d]}</td>${Array.from({ length: 24 }, (_, h) => {
          const c = grid[d + "-" + h];
          const v = c ? c.orders_per_week : 0;
          return `<td style="padding:1px"><div class="cell" style="background:${Charts.heatColor(v / maxCell)};padding:6px 0" data-tip="${esc(`${t("dow")[d]} ${h}:00 · ${v.toFixed(1)} ${ar() ? "طلب/أسبوع" : "cmd/sem."} · ${t("delivery_rate")} ${c && c.delivery_rate != null ? Math.round(c.delivery_rate * 100) + "%" : "—"}`)}"></div></td>`;
        }).join("")}</tr>`).join("")}</tbody></table></div>`;
      view.innerHTML = `<div>${periodSeg(draw)}</div>
        <div class="grid g-4">
          ${mini(t("spend"), money(tot.spend))}
          ${mini(t("cost_delivered"), money(tot.spend / Math.max(tot.del, 1)))}
          ${mini(t("real_roas"), `×${(paid.reduce((a, c) => a + (c.real_roas || 0) * c.spend, 0) / Math.max(tot.spend, 1)).toFixed(1)}`)}
          ${mini(t("net_profit"), money(tot.profit))}
        </div>
        ${card(t("campaigns"), table([ar() ? "الحملة" : "Campagne", { t: t("spend"), r: 1 }, { t: "CTR", r: 1 }, { t: t("orders"), r: 1 }, t("delivery_rate"), { t: "CPA", r: 1 }, { t: t("cost_delivered"), r: 1 }, { t: "ROAS", r: 1 }, { t: t("real_roas"), r: 1 }, { t: t("net_profit"), r: 1 }, t("verdict")],
          r.campaigns.map((c) => `<tr><td>${esc(c.campaign)}<div class="faint" style="font-size:11px">${esc(c.platform)}</div></td><td class="r">${money(c.spend)}</td><td class="r">${pct(c.ctr, 1)}</td><td class="r">${num(c.orders)}</td>
            <td>${rateBar(c.delivery_rate)}</td><td class="r">${c.cpa == null ? "—" : money(c.cpa)}</td><td class="r">${c.cost_per_delivered == null ? "—" : money(c.cost_per_delivered)}</td>
            <td class="r faint">${c.roas == null ? "—" : "×" + c.roas.toFixed(1)}</td><td class="r"><b>${c.real_roas == null ? "—" : "×" + c.real_roas.toFixed(1)}</b></td>
            <td class="r ${c.net_profit >= 0 ? "up" : "down"}">${money(c.net_profit)}</td><td>${badge(vb[c.verdict], t("v_" + c.verdict))}</td></tr>`))
          + `<p class="note">${ar() ? "العائد الحقيقي = قيمة الطلبات المُسلّمة فعلاً ÷ الإنفاق. منصات الإعلان تحسب كل الطلبات حتى المرفوضة." : "ROAS réel = commandes réellement livrées ÷ dépense. Les plateformes comptent aussi les commandes refusées."}</p>`)}
        <div class="grid g-12">
          ${card(t("funnel"), Charts.funnel([{ label: t("impressions"), value: r.funnel.impressions }, { label: t("clicks"), value: r.funnel.clicks }, { label: t("orders"), value: r.funnel.orders }, { label: ar() ? "شُحنت" : "Expédiées", value: r.funnel.shipped }, { label: t("delivered"), value: r.funnel.delivered }]))}
          ${card(t("best_time"), heat + `<div style="margin-top:12px;display:flex;flex-wrap:wrap;gap:8px">${tm.best_slots.slice(0, 3).map((s, i) => badge(i ? "b-brand" : "b-green", `${i + 1}. ${t("dow")[s.dow]} ${s.start_hour}:00–${s.end_hour}:00 · ${Math.round(s.delivery_rate * 100)}%`)).join("")}</div>`)}
        </div>`;
    };
    await draw(S.days);
  };

  // ------------------------------------------------------------------ profit
  PAGES.profit = async (view) => {
    const draw = async (days) => {
      const r = await sapi(`/profit?days=${days}`);
      const w = r.waterfall;
      const series = r.series.slice(-Math.max(days, 30));
      view.innerHTML = `<div>${periodSeg(draw)}</div>
        <div class="grid g-4">
          ${mini(t("net_profit"), money(w.net_profit))}
          ${mini(ar() ? "هامش الربح" : "Marge nette", pct(w.margin))}
          ${mini(t("returns_cost"), `<span class="down">${moneyTxt(w.returns_cost)}</span>`)}
          ${mini(ar() ? "مبيعات ضائعة (رفض/إلغاء)" : "Ventes perdues (refus)", `<span class="down">${moneyTxt(w.lost_sales_from_failed)}</span>`)}
        </div>
        ${card(t("waterfall"), Charts.waterfall(w.steps.map((s) => ({ label: t("w_" + s.key), value: s.value })), t("w_net"), { height: 280 }))}
        ${card(t("profit_daily"), Charts.lines([{ name: t("sales"), color: "#a78bfa", values: series.map((d) => d.sales) }, { name: t("net_profit"), color: "#34d399", values: series.map((d) => d.profit) }, { name: t("ad_spend"), color: "#f87171", values: series.map((d) => d.ad_spend) }],
          series.map((d) => shortDate(d.date)), { height: 230, labels: 10 }) + Charts.legend([{ label: t("sales"), color: "#a78bfa" }, { label: t("net_profit"), color: "#34d399" }, { label: t("ad_spend"), color: "#f87171" }]))}
        ${r.pricing ? card(t("pricing"), table([t("product"), { t: t("price"), r: 1 }, { t: ar() ? "التكلفة" : "Coût", r: 1 }, t("delivery_rate"), { t: t("real_margin"), r: 1 }, { t: t("break_even"), r: 1 }, { t: t("elasticity"), r: 1 }, { t: t("rec_price"), r: 1 }, { t: t("monthly_gain"), r: 1 }],
          r.pricing.map((p) => `<tr><td>${esc(p.name)}</td><td class="r">${money(p.price)}</td><td class="r">${money(p.cost)}</td><td>${rateBar(p.delivery_rate)}</td>
            <td class="r ${p.real_margin_per_order >= 0 ? "" : "down"}">${money(p.real_margin_per_order)}</td><td class="r">${pct(p.break_even_delivery_rate)}</td>
            <td class="r">${p.elasticity == null ? "—" : num(p.elasticity, 2) + ` <span class="faint">±${num(p.se, 2)}</span>`}</td>
            <td class="r">${p.status === "ok" ? `<b>${money(p.recommended_price)}</b>` : `<span class="faint">${p.status === "no_price_variation" ? (ar() ? "لا تغيّر في السعر" : "prix jamais changé") : p.status === "not_significant" ? (ar() ? "غير دال إحصائياً" : "non significatif") : (ar() ? "بيانات غير كافية" : "données insuffisantes")}</span>`}</td>
            <td class="r up">${p.monthly_gain ? "+" + moneyTxt(p.monthly_gain) : "—"}</td></tr>`))
          + `<p class="note">${ar() ? "المرونة مقدّرة بانحدار لوغاريتمي على فترات التخفيضات السابقة مع ضبط أيام الأسبوع ورمضان. لا نقترح سعراً خارج المجال الذي جرّبته (+5%)، ولا نقترح شيئاً إذا لم تكن النتيجة دالة إحصائياً."
            : "Élasticité estimée par régression log-log sur les promotions passées (contrôle jour de semaine et Ramadan). Aucun prix hors de la plage déjà testée (+5 %), et rien si l'effet n'est pas significatif."}</p>`) : ""}`;
    };
    await draw(S.days);
  };

  // ------------------------------------------------------------------ wilayas
  PAGES.wilayas = async (view) => {
    const draw = async (days) => {
      const r = await sapi(`/wilayas?days=${days}&lang=${S.lang}`);
      if (!r.wilayas.length) { view.innerHTML = emptyView(); return; }
      const w = r.wilayas;
      view.innerHTML = `<div>${periodSeg(draw, [30, 90, 365])}</div>
        <div class="grid g-2">
          ${card(ar() ? "الطلبات حسب الولاية" : "Commandes par wilaya", Charts.hbars(w.slice(0, 15).map((x) => ({ label: x.name, value: x.orders, display: `${x.orders} · ${Math.round(x.share * 100)}%` })), { labelW: "110px" }))}
          ${card(ar() ? "أضعف نسب التسليم (30+ طلب)" : "Taux de livraison les plus bas (30+ cmd)", Charts.hbars(w.filter((x) => x.orders >= 30 && x.delivery_rate != null).sort((a, b) => a.delivery_rate - b.delivery_rate).slice(0, 15)
            .map((x) => ({ label: x.name, value: x.delivery_rate, display: Math.round(x.delivery_rate * 100) + "%", color: x.delivery_rate < 0.65 ? "#f87171" : x.delivery_rate < 0.75 ? "#fbbf24" : "#34d399" })), { labelW: "110px" }))}
        </div>
        ${card(t("wilayas"), table([t("wilaya"), { t: t("orders"), r: 1 }, { t: ar() ? "الحصة" : "Part", r: 1 }, { t: t("sales"), r: 1 }, t("delivery_rate"), { t: t("avg_days"), r: 1 }, { t: t("net_profit"), r: 1 }],
          w.map((x) => `<tr><td><span class="faint num">${x.code}</span> ${esc(x.name)}</td><td class="r">${num(x.orders)}</td><td class="r">${pct(x.share, 1)}</td><td class="r">${money(x.sales)}</td>
            <td>${rateBar(x.delivery_rate)}</td><td class="r">${num(x.avg_days, 1)}</td><td class="r ${x.profit >= 0 ? "" : "down"}">${money(x.profit)}</td></tr>`)))}`;
    };
    await draw(S.days >= 30 ? S.days : 90);
  };

  // ------------------------------------------------------------------ reviews
  PAGES.reviews = async (view) => {
    const r = await sapi("/reviews");
    if (!r.available) { view.innerHTML = emptyView(); return; }
    const dist = ["positive", "neutral", "negative"].map((k, i) => ({ label: t(k), value: r.distribution[k] || 0, color: ["#34d399", "#9aa5cf", "#f87171"][i] }));
    const topicN = { delivery: ar() ? "التوصيل" : "Livraison", quality: ar() ? "الجودة" : "Qualité", price: ar() ? "السعر" : "Prix", size: ar() ? "المقاس" : "Taille", service: ar() ? "الخدمة" : "Service" };
    view.innerHTML = `
      <div class="grid g-3">
        ${card(t("sentiment"), `<div style="display:grid;place-items:center">${Charts.donut(dist, { center: r.total, sub: ar() ? "تعليق" : "avis" })}</div>${Charts.legend(dist)}`)}
        ${card(t("complaints"), Charts.hbars(Object.entries(r.complaint_topics).map(([k, v]) => ({ label: topicN[k] || k, value: v, color: "#f87171" })), { labelW: "80px" })
          + `<p class="note">${ar() ? "تحليل لغوي للعربية والدارجة والفرنسية مع معالجة النفي." : "Analyse lexicale arabe / darija / français avec gestion de la négation."}${r.lexicon_accuracy_vs_stars != null ? ` · ${ar() ? "الاتفاق مع النجوم" : "Accord avec les étoiles"}: ${Math.round(r.lexicon_accuracy_vs_stars * 100)}%` : ""}</p>`)}
        ${card(ar() ? "المنتجات الأكثر انتقاداً" : "Produits les plus critiqués", table([t("product"), { t: ar() ? "سلبي" : "Négatif", r: 1 }, { t: "★", r: 1 }],
          r.products.slice(0, 6).map((p) => `<tr><td>${esc(p.name)}<div class="faint" style="font-size:11px">${p.top_complaints.map((x) => topicN[x] || x).join(" · ")}</div></td><td class="r down">${pct(p.negative)}</td><td class="r">${num(p.avg_rating, 1)}</td></tr>`)))}
      </div>
      ${card(t("recent_reviews"), table([ar() ? "التاريخ" : "Date", t("product"), ar() ? "التعليق" : "Avis", "★", ar() ? "التصنيف" : "Analyse"],
        r.recent.map((x) => `<tr><td class="num">${x.date}</td><td>${esc(x.product)}</td><td>${esc(x.text)}</td><td>${x.rating ?? "—"}</td><td>${badge({ positive: "b-green", negative: "b-red", neutral: "b-gray" }[x.label], t(x.label))}</td></tr>`)))}`;
  };

  // ------------------------------------------------------------------ assistant
  PAGES.assistant = async (view) => {
    const st = D.currentStore();
    if (st && !st.features.includes("assistant")) { const e = new Error("plan"); e.status = 402; e.body = { detail: { plan: "professional" } }; throw e; }
    const sugg = ar() ? ["كم بعت هذا الأسبوع؟", "ما توقع الطلبات للأسبوع القادم؟", "ما المنتجات التي يجب إعادة شرائها؟", "ما أفضل شركة توصيل في بسكرة؟", "ما الإعلانات التي تجلب زبائن حقيقيين؟", "كم طلباً قد يُرفض؟", "ما الربح الصافي هذا الشهر؟", "متى أطلق حملة إعلانية؟", "واش ندير باش نزيد الربح؟"]
      : ["Combien j'ai vendu cette semaine ?", "Quelle prévision pour la semaine prochaine ?", "Quels produits réapprovisionner ?", "Quel transporteur à Biskra ?", "Quelles pubs ramènent de vrais clients ?", "Combien de commandes risquent d'être refusées ?", "Quel est mon bénéfice net ce mois ?", "Quand lancer une campagne ?"];
    view.innerHTML = `<div class="card chat"><div class="chat-log" id="log"></div>
      <div><div class="suggest" id="sugg" style="margin-bottom:10px">${sugg.map((s) => `<button>${esc(s)}</button>`).join("")}</div>
      <form class="chat-input" id="askForm"><input class="input" id="q" placeholder="${esc(t("ask_placeholder"))}" autocomplete="off" maxlength="1000"><button class="btn primary">${t("send")}</button></form></div></div>`;
    const log = $("#log");
    const add = (role, html) => { const el = document.createElement("div"); el.className = "msg " + role; el.innerHTML = html; log.appendChild(el); log.scrollTop = log.scrollHeight; return el; };
    const tableHtml = (tb) => tb && tb.rows && tb.rows.length ? `<div class="table-wrap" style="margin-top:10px;background:var(--panel);border-radius:10px;padding:4px 8px"><table><thead><tr>${tb.columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>${tb.rows.map((r) => `<tr>${r.map((c) => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>` : "";
    if (!S.chat.length) add("bot", esc(t("assistant_hello")));
    S.chat.forEach((m) => add(m.role === "user" ? "user" : "bot", m.html));
    async function ask(q) {
      q = q.trim();
      if (!q) return;
      add("user", esc(q));
      S.chat.push({ role: "user", content: q, html: esc(q) });
      const wait = add("bot", `<span class="typing"><span></span><span></span><span></span></span>`);
      try {
        const r = await sapi("/assistant", { body: { question: q, lang: S.lang, history: S.chat.slice(-6).map((m) => ({ role: m.role, content: m.content })) } });
        const html = esc(r.answer) + tableHtml(r.table) + `<div class="src">${r.source === "llm" ? "Claude · " : ""}${ar() ? "من بيانات متجرك" : "d'après vos données"} · ${esc((r.intents || []).join(", "))}</div>`;
        wait.innerHTML = html;
        S.chat.push({ role: "assistant", content: r.answer, html });
        $("#sugg").innerHTML = (r.suggestions || []).map((s) => `<button>${esc(s)}</button>`).join("");
      } catch (err) { wait.textContent = t("error"); }
      log.scrollTop = log.scrollHeight;
    }
    $("#askForm").onsubmit = (e) => { e.preventDefault(); const q = $("#q").value; $("#q").value = ""; ask(q); };
    $("#sugg").onclick = (e) => { if (e.target.tagName === "BUTTON") ask(e.target.textContent); };
    $("#q").focus();
  };

  // ------------------------------------------------------------------ data
  PAGES.data = async (view) => {
    const [imports, st] = await Promise.all([sapi("/imports"), sapi("")]);
    const kinds = ["orders", "products", "ads", "reviews"];
    const webhookUrl = st.webhook_key ? `${location.origin}/api/webhook/${st.id}/${st.webhook_key}` : null;
    view.innerHTML = `
      <div class="grid g-21">
        ${card(t("import_title"), `
          <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:end;margin-bottom:14px">
            <label class="field">${t("import_kind")}<select class="select" id="kind">${kinds.map((k) => `<option value="${k}">${t("kind_" + k)}</option>`).join("")}</select></label>
            <button class="btn sm" id="tpl">⬇ ${t("template")}</button>
          </div>
          <div class="dropzone" id="drop"><div style="font-size:30px">📄</div>${t("drop")}<div class="faint" style="font-size:12px;margin-top:6px">CSV · XLSX</div></div>
          <input type="file" id="file" accept=".csv,.txt,.xlsx,.xls" class="hidden">
          <div id="impOut" style="margin-top:14px"></div>
          <p class="note">${t("columns_hint")}</p>`)}
        <div class="grid" style="align-content:start">
          ${card(ar() ? "البدء السريع" : "Démarrage rapide", `<ol style="margin:0;padding-inline-start:18px;color:var(--muted);display:grid;gap:6px;font-size:13px">
            <li>${ar() ? "صدّر الطلبات من متجرك (WooCommerce, Shopify, YouCan…) أو من شركة التوصيل بصيغة CSV/Excel." : "Exportez vos commandes (WooCommerce, Shopify, YouCan…) ou depuis votre transporteur en CSV/Excel."}</li>
            <li>${ar() ? "استورد ملف المنتجات مع التكلفة والمخزون لحساب الربح الحقيقي وإعادة الشراء." : "Importez les produits avec coût et stock pour le profit réel et le réapprovisionnement."}</li>
            <li>${ar() ? "صدّر تقرير الإنفاق اليومي من Meta Ads Manager (التاريخ، الحملة، المبلغ)." : "Exportez les dépenses quotidiennes de Meta Ads Manager (date, campagne, montant)."}</li>
            <li>${ar() ? "أعد الاستيراد أسبوعياً لتحديث حالات التوصيل." : "Réimportez chaque semaine pour mettre à jour les statuts."}</li></ol>
            ${!S.me.is_demo ? `<button class="btn" id="demoData" style="margin-top:12px">${t("load_demo")}</button>` : ""}`)}
          ${card(t("webhook"), webhookUrl ? `<p class="muted" style="font-size:13px">${ar() ? "أرسل الطلبات الجديدة وتحديثات الحالة مباشرة من متجرك (POST JSON):" : "Envoyez les nouvelles commandes et mises à jour de statut directement (POST JSON) :"}</p>
            <pre class="code">POST ${esc(webhookUrl)}
[{"order_id":"CMD-1","date":"2026-11-27 20:15","status":"pending",
  "phone":"0555123456","wilaya":16,"courier":"Transporteur A",
  "items":[{"sku":"SW-01","name":"Montre","qty":1,"price":6900,"cost":3600}]}]</pre>`
            : `<div class="faint">🔒 Business</div>`)}
        </div>
      </div>
      ${card(t("import_history"), `<div class="table-wrap"><table><thead><tr><th>${ar() ? "التاريخ" : "Date"}</th><th>${t("import_kind")}</th><th>${ar() ? "الملف" : "Fichier"}</th><th class="r">${ar() ? "الأسطر" : "Lignes"}</th><th class="r">${ar() ? "جديد" : "Créés"}</th><th class="r">${ar() ? "محدّث" : "MàJ"}</th><th>${ar() ? "ملاحظات" : "Remarques"}</th></tr></thead><tbody>
        ${imports.map((i) => `<tr><td class="num">${esc(i.created_at.slice(0, 16).replace("T", " "))}</td><td>${t("kind_" + i.kind)}</td><td>${esc(i.filename || "—")}</td><td class="r">${num(i.report.rows)}</td><td class="r">${num(i.report.created)}</td><td class="r">${num(i.report.updated)}</td><td class="faint" style="font-size:12px">${esc((i.report.warnings || []).join(" · "))}</td></tr>`).join("") || `<tr><td colspan="7" class="faint">${t("none")}</td></tr>`}
      </tbody></table></div>`)}`;
    const drop = $("#drop"), file = $("#file");
    drop.onclick = () => file.click();
    drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
    drop.ondragleave = () => drop.classList.remove("over");
    drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); if (e.dataTransfer.files[0]) upload(e.dataTransfer.files[0]); };
    file.onchange = () => file.files[0] && upload(file.files[0]);
    $("#tpl").onclick = () => D.downloadAuth(`/api/templates/${$("#kind").value}.csv`, `dzi_${$("#kind").value}_template.csv`);
    const dd = $("#demoData");
    if (dd) dd.onclick = async () => {
      dd.disabled = true; dd.textContent = t("loading");
      try { await sapi("/demo-data", { method: "POST" }); toast(t("saved")); location.hash = "#/dashboard"; }
      catch (err) { toast(err.body?.detail === "store_not_empty" ? (ar() ? "المتجر يحتوي بيانات بالفعل" : "La boutique contient déjà des données") : t("error")); dd.disabled = false; dd.textContent = t("load_demo"); }
    };
    async function upload(f) {
      const out = $("#impOut");
      out.innerHTML = `<div class="faint">${t("loading")} ${esc(f.name)}</div>`;
      const fd = new FormData();
      fd.append("kind", $("#kind").value);
      fd.append("file", f);
      try {
        const r = await sapi("/import", { form: fd, method: "POST" });
        out.innerHTML = `<div class="insight opportunity" style="grid-template-columns:34px 1fr"><div class="ico">✓</div><div><h4>${esc(f.name)}</h4>
          <p>${ar() ? "أسطر" : "Lignes"}: ${r.rows} · ${ar() ? "جديد" : "créés"}: ${r.created} · ${ar() ? "محدّث" : "mis à jour"}: ${r.updated}</p>
          <p class="faint" style="font-size:12px">${Object.entries(r.mapping || {}).map(([k, v]) => `${esc(k)} ← ${esc(v)}`).join(" · ")}</p>
          ${(r.warnings || []).map((w) => `<p class="down" style="font-size:12px">⚠ ${esc(w)}</p>`).join("")}</div></div>`;
      } catch (err) {
        const msg = err.status === 403 ? t("demo_ro") : (err.body?.detail || err.body?.error || t("error"));
        out.innerHTML = `<div class="insight critical" style="grid-template-columns:34px 1fr"><div class="ico">✕</div><div><h4>${esc(f.name)}</h4><p>${esc(typeof msg === "string" ? msg : JSON.stringify(msg))}</p></div></div>`;
      }
    }
  };

  // ------------------------------------------------------------------ models
  PAGES.models = async (view) => {
    const st = D.currentStore();
    if (st && !st.features.includes("models")) { const e = new Error("plan"); e.status = 402; e.body = { detail: { plan: "business" } }; throw e; }
    const m = await sapi("/models");
    if (!m.forecast) { view.innerHTML = emptyView(); return; }
    const sec = (title, what, how, body) => card(title, `<p class="muted" style="margin-top:0">${what}</p><p class="faint" style="font-size:12px">${how}</p>${body}`);
    view.innerHTML = `
      <div class="card ai-banner"><h3>${t("models_title")}</h3><p class="muted" style="margin-bottom:0">${ar() ? `كل نموذج يُقيَّم على بيانات لم يرها أثناء التدريب، ويُقارن بنموذج بسيط (baseline). إذا لم يتفوق، نستعمل البسيط ونقول ذلك. البيانات: ${m.rows} طلب، منها ${m.closed_orders} بحالة نهائية.`
        : `Chaque modèle est évalué sur des données jamais vues et comparé à une baseline simple. S'il ne fait pas mieux, on garde la baseline et on le dit. Données : ${m.rows} commandes dont ${m.closed_orders} clôturées.`}</p></div>
      <div class="grid g-2">
        ${sec("1 · Sales Forecasting", ar() ? "توقع عدد الطلبات اليومية." : "Prévision du nombre de commandes par jour.", ar() ? "ثلاثة نماذج: Seasonal naive، متوسط أيام الأسبوع، و HistGradientBoosting (lags + رمضان + العيد + نهاية الأسبوع). تقييم بأصل متحرك على 3 فترات × 14 يوماً، المقياس WAPE." : "Trois modèles : naïf saisonnier, moyenne par jour, HistGradientBoosting (lags + Ramadan + Aïd + week-end). Backtest à origine glissante 3 × 14 jours, métrique WAPE.",
          table(["Model", { t: "WAPE", r: 1 }, { t: "MAE", r: 1 }], Object.entries(m.forecast.metrics).map(([k, v]) => `<tr><td>${esc(k)} ${k === m.forecast.selected ? badge("b-brand", "selected") : ""}</td><td class="r">${pct(v.wape, 1)}</td><td class="r">${num(v.mae, 2)}</td></tr>`)))}
        ${m.risk ? sec("2 · Order Risk Prediction", ar() ? "احتمال رفض/إرجاع/إلغاء الطلب." : "Probabilité de refus / retour / annulation.", ar() ? `XGBoost مقابل الانحدار اللوجستي مقابل المعدل التاريخي. تقسيم زمني 80/20 (${m.risk.n_train}/${m.risk.n_test}). الشرح: مساهمات SHAP لكل طلب.` : `XGBoost vs régression logistique vs taux historique. Split temporel 80/20 (${m.risk.n_train}/${m.risk.n_test}). Explications : contributions SHAP par commande.`,
          table(["Model", { t: "AUC", r: 1 }, { t: "Log loss", r: 1 }, { t: "Brier", r: 1 }], Object.entries(m.risk.models).map(([k, v]) => `<tr><td>${esc(k)}</td><td class="r">${num(v.auc, 3)}</td><td class="r">${num(v.log_loss, 3)}</td><td class="r">${num(v.brier, 3)}</td></tr>`))
          + `<p class="note">Selected: <b>${esc(m.risk.selected)}</b> · Lift@20%: ×${num(m.risk.lift_top20, 2)} · Capture@20%: ${pct(m.risk.capture_top20)}</p>`) : ""}
        ${m.segmentation ? sec("3 · Customer Segmentation", ar() ? "RFM + نسبة الرفض، ثم K-Means." : "RFM + taux de refus, puis K-Means.", ar() ? "K يُختار بمعامل Silhouette بين 3 و 6. الشرائح التجارية تُحدد بقواعد RFM واضحة." : "K choisi par silhouette (3 à 6). Les segments métier suivent des règles RFM explicites.",
          table(["K", { t: "Silhouette", r: 1 }], Object.entries(m.segmentation.silhouette).map(([k, v]) => `<tr><td>${k} ${Number(k) === m.segmentation.k ? badge("b-brand", "✓") : ""}</td><td class="r">${num(v, 3)}</td></tr>`))) : ""}
        ${sec("4 · Price Elasticity", ar() ? "تأثير السعر على الكمية لكل منتج." : "Effet du prix sur les volumes par produit.", ar() ? "انحدار log-log (OLS) مع ضبط أيام الأسبوع والاتجاه ورمضان. التوصية فقط إذا |e| > 2×SE." : "Régression log-log (MCO) avec jour, tendance et Ramadan. Recommandation seulement si |e| > 2×SE.",
          table(["SKU", t("status"), { t: "e", r: 1 }, { t: "SE", r: 1 }], m.pricing.map((p) => `<tr><td class="num">${esc(p.sku)}</td><td>${esc(p.status)}</td><td class="r">${num(p.elasticity, 2)}</td><td class="r">${num(p.se, 2)}</td></tr>`)))}
        ${sec("5 · Delivery Intelligence", ar() ? "أفضل شركة توصيل لكل ولاية." : "Meilleur transporteur par wilaya.", ar() ? "Beta-Binomial (Empirical Bayes) نحو معدل الشركة في نفس المنطقة، والتغيير يُقترح فقط إذا تجاوز الفرق عدم اليقين، ثم الربح المتوقع لكل طلب. ونموذج المخاطر يقيّم كل طلب مع كل شركة (counterfactual)." : "Beta-Binomiale (bayésien empirique) vers le taux régional du transporteur ; changement proposé seulement si l'écart dépasse l'incertitude. Le modèle de risque évalue chaque commande avec chaque transporteur (contrefactuel).", "")}
        ${sec("6 · NLP · Anomalies · Basket", ar() ? "تحليل التعليقات، كشف الشذوذ، المنتجات المشتراة معاً." : "Avis, anomalies, paniers.", ar() ? "قاموس عربي/دارجة/فرنسي مع النفي · Robust z-score (MAD) + Isolation Forest · قواعد الارتباط (support, confidence, lift)." : "Lexique arabe/darija/français avec négation · z-score robuste (MAD) + Isolation Forest · règles d'association (support, confiance, lift).",
          m.sentiment ? `<p class="note">${ar() ? "الاتفاق مع تقييم النجوم" : "Accord avec les étoiles"}: ${pct(m.sentiment.accuracy_vs_stars)} (${m.sentiment.total})</p>` : "")}
      </div>
      ${m.risk ? card(t("drivers"), Charts.hbars(m.risk.importance.map((x) => ({ label: fname(x.feature), value: x.importance, display: Math.round(x.importance * 100) + "%" })), { labelW: "130px" })) : ""}`;
  };

  // ------------------------------------------------------------------ printable report
  PAGES.report = async (view) => {
    const days = S.days;
    const has = (f) => (D.currentStore()?.features || []).includes(f);
    const [ov, ins, pr, ads, dl] = await Promise.all([
      sapi(`/overview?days=${days}&lang=${S.lang}`), sapi(`/insights?lang=${S.lang}`).catch(() => []),
      sapi(`/profit?days=${days}`).catch(() => null), has("ads") ? sapi(`/ads?days=${days}`).catch(() => null) : null,
      has("delivery") ? sapi(`/delivery?lang=${S.lang}`).catch(() => null) : null]);
    if (!ov.has_data) { view.innerHTML = emptyView(); return; }
    const c = ov.kpis.current, ch = ov.kpis.change;
    const asOf = String(ov.as_of).slice(0, 10);
    const st = D.currentStore();
    view.innerHTML = `
      <div class="no-print" style="display:flex;gap:10px;align-items:center">${periodSeg(() => PAGES.report(view))}<span style="flex:1"></span>
        <button class="btn primary" onclick="window.print()">🖨 ${ar() ? "طباعة / حفظ PDF" : "Imprimer / PDF"}</button></div>
      <div class="report">
        <div style="display:flex;justify-content:space-between;align-items:flex-end;border-bottom:2px solid var(--brand);padding-bottom:12px">
          <div><div class="faint" style="font-size:12px">DZ Intelligence</div><h2 style="font-size:24px">${ar() ? "تقرير أداء المتجر" : "Rapport de performance"}</h2>
            <div class="muted">${esc(st ? st.name : "")}</div></div>
          <div class="muted num" style="text-align:end">${ar() ? "آخر" : "Derniers"} ${days} ${ar() ? "يوم" : "jours"}<br>${ar() ? "حتى" : "au"} ${asOf}</div></div>
        <div class="grid g-4" style="margin-top:16px">
          ${mini(t("sales"), money(c.gross_sales) + " " + delta(ch.gross_sales))}${mini(t("orders"), num(c.orders) + " " + delta(ch.orders))}
          ${mini(t("delivery_rate"), pct(c.delivery_rate) + " " + delta(ch.delivery_rate, false, true))}${mini(t("net_profit"), money(c.net_profit) + " " + delta(ch.net_profit))}
        </div>
        ${pr ? card(t("waterfall"), table([ar() ? "البند" : "Poste", { t: ar() ? "المبلغ" : "Montant", r: 1 }],
          pr.waterfall.steps.map((x) => `<tr><td>${t("w_" + x.key)}</td><td class="r ${x.value < 0 ? "down" : ""}">${money(x.value)}</td></tr>`)
          .concat([`<tr><td><b>${t("w_net")}</b></td><td class="r"><b>${money(pr.waterfall.net_profit)}</b></td></tr>`]))) : ""}
        ${card(ar() ? "التوصيات ذات الأولوية" : "Recommandations prioritaires", `<ol style="margin:0;padding-inline-start:20px;display:grid;gap:10px">${ins.slice(0, 8).map((i) =>
          `<li><b>${esc(i.title)}</b><div class="muted" style="font-size:13px">${esc(i.body)}</div><div style="font-size:13px">${esc(i.action)}</div></li>`).join("")}</ol>`)}
        <div class="grid g-2">
          ${card(t("top_products"), table([t("product"), { t: t("units"), r: 1 }, { t: t("sales"), r: 1 }, { t: t("delivery_rate"), r: 1 }],
            ov.top_products.map((p) => `<tr><td>${esc(p.name)}</td><td class="r">${num(p.units)}</td><td class="r">${money(p.sales)}</td><td class="r">${pct(p.delivery_rate)}</td></tr>`)))}
          ${card(t("top_wilayas"), table([t("wilaya"), { t: t("orders"), r: 1 }, { t: t("delivery_rate"), r: 1 }, { t: t("net_profit"), r: 1 }],
            ov.wilayas.slice(0, 8).map((w) => `<tr><td>${esc(w.name)}</td><td class="r">${num(w.orders)}</td><td class="r">${pct(w.delivery_rate)}</td><td class="r">${money(w.profit)}</td></tr>`)))}
        </div>
        ${ads && ads.campaigns.length ? card(t("campaigns"), table([ar() ? "الحملة" : "Campagne", { t: t("spend"), r: 1 }, { t: t("delivery_rate"), r: 1 }, { t: t("real_roas"), r: 1 }, { t: t("net_profit"), r: 1 }],
          ads.campaigns.filter((x) => x.spend > 0).map((x) => `<tr><td>${esc(x.campaign)}</td><td class="r">${money(x.spend)}</td><td class="r">${pct(x.delivery_rate)}</td><td class="r">×${num(x.real_roas, 1)}</td><td class="r">${money(x.net_profit)}</td></tr>`))) : ""}
        ${dl ? card(t("couriers_perf"), table([t("courier"), { t: t("orders"), r: 1 }, { t: t("delivery_rate"), r: 1 }, { t: t("avg_days"), r: 1 }, { t: t("returns_cost"), r: 1 }],
          dl.couriers.map((x) => `<tr><td>${esc(x.courier)}</td><td class="r">${num(x.orders)}</td><td class="r">${pct(x.delivery_rate)}</td><td class="r">${num(x.avg_days, 1)}</td><td class="r">${money(x.returns_cost)}</td></tr>`))) : ""}
        <p class="note">${ar() ? "الربح الصافي = المبيعات المسلّمة + رسوم التوصيل المحصّلة − تكلفة السلع − التوصيل − تكلفة المرتجعات − الإعلانات." : "Profit net = ventes livrées + frais de port encaissés − coût marchandises − livraison − retours − publicité."}</p>
      </div>`;
  };

  // ------------------------------------------------------------------ settings
  PAGES.settings = async (view) => {
    const st = await sapi("");
    const meta = S.meta || await api("/api/meta");
    view.innerHTML = `
      <div class="grid g-12">
        ${card(t("store"), `<form id="stForm" style="display:grid;gap:12px">
            <label class="field">${t("store_name")}<input class="input" name="name" value="${esc(st.name)}"></label>
            <label class="field">${t("return_fee")}<input class="input" name="return_fee" type="number" min="0" max="5000" value="${st.return_fee}"></label>
            <p class="note" style="margin:0">${ar() ? "المبلغ الذي تدفعه لشركة التوصيل عند إرجاع طرد؛ يدخل في حساب الربح الحقيقي." : "Montant payé au transporteur pour un colis retourné ; utilisé dans le profit réel."}</p>
            <button class="btn primary" ${S.me.is_demo ? "disabled" : ""}>${t("save")}</button></form>`)}
        ${card(t("plan"), `<div class="grid g-3" id="plans">${D.planCards(meta.plans, st.plan)}</div><p class="note">${t("plans_note")}</p>`)}
      </div>
      ${st.features.includes("multi_store") && !S.me.is_demo ? card(ar() ? "متاجري" : "Mes boutiques", `
        <div class="table-wrap"><table><tbody>${S.me.stores.map((x) => `<tr><td>${esc(x.name)}</td><td class="faint">#${x.id}</td><td>${x.id === S.storeId ? badge("b-brand", ar() ? "الحالي" : "Actuelle") : ""}</td></tr>`).join("")}</tbody></table></div>
        <form id="newStore" style="display:flex;gap:10px;margin-top:12px;flex-wrap:wrap"><input class="input" name="name" required maxlength="120" placeholder="${ar() ? "اسم المتجر الجديد" : "Nom de la nouvelle boutique"}" style="flex:1;min-width:200px">
        <button class="btn primary">${ar() ? "إضافة متجر" : "Ajouter"}</button></form>
        <p class="note">${ar() ? `حتى ${meta.plans.business.stores} متاجر في خطة Business.` : `Jusqu'à ${meta.plans.business.stores} boutiques avec l'offre Business.`}</p>`) : ""}`;
    $("#stForm").onsubmit = async (e) => {
      e.preventDefault();
      const f = Object.fromEntries(new FormData(e.target).entries());
      try { await sapi("", { method: "PATCH", body: { name: f.name, return_fee: Number(f.return_fee) } }); toast(t("saved")); D.render(); }
      catch { toast(t("error")); }
    };
    const ns = $("#newStore");
    if (ns) ns.onsubmit = async (e) => {
      e.preventDefault();
      try {
        const r = await api("/api/stores", { body: { name: new FormData(ns).get("name") } });
        S.storeId = r.id; S.chat = []; localStorage.setItem("dzi.store", JSON.stringify(r.id));
        toast(t("saved")); location.hash = "#/data"; D.render();
      } catch (err) { toast(err.body?.error === "store_limit" ? (ar() ? "وصلت للحد الأقصى من المتاجر" : "Limite de boutiques atteinte") : t("error")); }
    };
    $("#plans").onclick = async (e) => {
      const p = e.target.dataset.plan;
      if (!p) return;
      if (S.me.is_demo) { toast(t("demo_ro")); return; }
      try { await sapi("/plan", { body: { plan: p } }); toast(t("saved")); D.render(); } catch { toast(t("error")); }
    };
  };

  window.__dziBoot();
})();
