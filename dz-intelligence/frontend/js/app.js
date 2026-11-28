/* DZ Intelligence — single-page app (vanilla JS, hash router). */
(function () {
  "use strict";
  const { esc } = Charts;
  const $ = (sel, el = document) => el.querySelector(sel);
  const store = {
    get(k, d) { try { const v = localStorage.getItem("dzi." + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem("dzi." + k, JSON.stringify(v)); } catch { /* private mode */ } },
    del(k) { try { localStorage.removeItem("dzi." + k); } catch { /* ignore */ } },
  };
  const S = { token: store.get("token", null), lang: store.get("lang", "ar"), storeId: store.get("store", null), me: null, days: store.get("days", 30), chat: [] };
  const t = (k) => (I18N[S.lang] && I18N[S.lang][k]) ?? I18N.ar[k] ?? k;

  // ------------------------------------------------------------------ formatting
  const nf = () => new Intl.NumberFormat(S.lang === "ar" ? "en-US" : "fr-FR", { maximumFractionDigits: 0 });
  const money = (v) => v == null ? "—" : `<span class="num">${nf().format(v)}</span> ${S.lang === "ar" ? "دج" : "DA"}`;
  const moneyTxt = (v) => v == null ? "—" : `${nf().format(v)} ${S.lang === "ar" ? "دج" : "DA"}`;
  const num = (v, d = 0) => v == null ? "—" : `<span class="num">${Number(v).toLocaleString("en-US", { maximumFractionDigits: d, minimumFractionDigits: d })}</span>`;
  const pct = (v, d = 0) => v == null ? "—" : `<span class="num">${(v * 100).toFixed(d)}%</span>`;
  const delta = (v, invert = false, pp = false) => {
    if (v == null || !isFinite(v)) return `<span class="flat">—</span>`;
    const good = invert ? v < 0 : v > 0;
    const txt = pp ? `${v > 0 ? "+" : ""}${(v * 100).toFixed(1)} pt` : `${v > 0 ? "+" : ""}${(v * 100).toFixed(1)}%`;
    return `<span class="${Math.abs(v) < 0.005 ? "flat" : good ? "up" : "down"}"><span class="num">${v > 0 ? "▲" : v < 0 ? "▼" : ""} ${txt}</span></span>`;
  };
  const shortDate = (s) => { const d = new Date(s); return `${d.getDate()}/${d.getMonth() + 1}`; };
  const wname = (code) => { const w = (window.__wilayas || []).find((x) => x.code === code); return w ? (S.lang === "ar" ? w.ar : w.fr) : (code ?? "—"); };
  const badge = (cls, txt) => `<span class="badge ${cls}">${esc(txt)}</span>`;
  const statusBadge = (s) => badge({ delivered: "b-green", returned: "b-red", cancelled: "b-red", shipped: "b-brand", confirmed: "b-brand", pending: "b-gray" }[s] || "b-gray", t("s_" + s));

  function toast(msg) {
    const el = document.createElement("div");
    el.className = "toast";
    el.textContent = msg;
    document.body.appendChild(el);
    setTimeout(() => el.remove(), 2800);
  }

  // ------------------------------------------------------------------ API
  class ApiError extends Error { constructor(status, body) { super(body?.error || body?.detail?.error || String(status)); this.status = status; this.body = body; } }
  async function api(path, opts = {}) {
    const headers = {};
    if (S.token) headers.Authorization = "Bearer " + S.token;
    let body;
    if (opts.form) body = opts.form;
    else if (opts.body !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(opts.body); }
    const r = await fetch(path, { method: opts.method || (body ? "POST" : "GET"), headers, body });
    const ct = r.headers.get("content-type") || "";
    const data = ct.includes("json") ? await r.json() : await r.text();
    if (r.status === 401 && S.token) { logout(); throw new ApiError(401, data); }
    if (!r.ok) throw new ApiError(r.status, data);
    return data;
  }
  const sapi = (p, o) => api(`/api/stores/${S.storeId}${p}`, o);

  function setLang(l) {
    S.lang = l; store.set("lang", l);
    document.documentElement.lang = l;
    document.documentElement.dir = l === "ar" ? "rtl" : "ltr";
  }

  function logout() {
    if (S.token) api("/api/auth/logout", { method: "POST" }).catch(() => {});
    S.token = null; S.me = null; S.chat = []; store.del("token");
    location.hash = "";
    render();
  }

  // ------------------------------------------------------------------ icons
  const I = (d) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
  const ICONS = {
    dashboard: I('<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>'),
    forecast: I('<path d="M3 17l5-5 4 3 8-9"/><path d="M15 6h5v5"/>'),
    risk: I('<path d="M12 3l9 16H3z"/><path d="M12 10v4M12 17.5v.5"/>'),
    delivery: I('<path d="M3 7h11v9H3z"/><path d="M14 10h4l3 3v3h-7"/><circle cx="7" cy="17.5" r="1.8"/><circle cx="17" cy="17.5" r="1.8"/>'),
    customers: I('<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.5 3.4-5.5 6.5-5.5s5.7 2 6.5 5.5"/><path d="M16 4.5a3.5 3.5 0 010 7M18 14.8c1.9.8 3.1 2.6 3.5 5.2"/>'),
    products: I('<path d="M3 7l9-4 9 4-9 4z"/><path d="M3 7v10l9 4 9-4V7"/><path d="M12 11v10"/>'),
    ads: I('<path d="M3 11v3a1 1 0 001 1h2l5 4V6L6 10H4a1 1 0 00-1 1z"/><path d="M16 8.5a5 5 0 010 7M19 6a8.5 8.5 0 010 12"/>'),
    profit: I('<circle cx="12" cy="12" r="9"/><path d="M15 9.5c-.5-1-1.6-1.5-3-1.5-1.7 0-3 .9-3 2.2 0 3 6 1.6 6 4.6 0 1.3-1.3 2.2-3 2.2-1.5 0-2.7-.6-3.2-1.7M12 6.5V8M12 16.8v1.7"/>'),
    wilayas: I('<path d="M12 21s-7-6.2-7-11.5A7 7 0 0119 9.5C19 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/>'),
    reviews: I('<path d="M4 5h16v11H9l-5 4z"/><path d="M8 9h8M8 12.5h5"/>'),
    assistant: I('<path d="M12 3l1.8 4.2L18 9l-4.2 1.8L12 15l-1.8-4.2L6 9l4.2-1.8z"/><path d="M19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9z"/>'),
    data: I('<ellipse cx="12" cy="5.5" rx="8" ry="2.8"/><path d="M4 5.5v6c0 1.5 3.6 2.8 8 2.8s8-1.3 8-2.8v-6M4 11.5v6c0 1.5 3.6 2.8 8 2.8s8-1.3 8-2.8v-6"/>'),
    settings: I('<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z"/>'),
    models: I('<path d="M4 19V9M10 19V5M16 19v-7M22 19H2"/>'),
    orders: I('<path d="M6 3h12l1 4H5z"/><path d="M5 7v12a2 2 0 002 2h10a2 2 0 002-2V7"/><path d="M9 11h6M9 15h4"/>'),
    menu: I('<path d="M4 6h16M4 12h16M4 18h16"/>'),
  };
  const ROUTES = [
    { group: "nav_main", items: [["dashboard", "overview"], ["orders", "overview"], ["assistant", "assistant"]] },
    { group: "nav_ai", items: [["forecast", "forecast"], ["risk", "risk"], ["delivery", "delivery"], ["customers", "customers"], ["profit", "profit"]] },
    { group: "nav_ops", items: [["products", "products"], ["ads", "ads"], ["wilayas", "wilayas"], ["reviews", "reviews"]] },
    { group: "nav_admin", items: [["data", "import"], ["models", "models"], ["settings", null]] },
  ];

  // ------------------------------------------------------------------ landing
  function renderLanding() {
    const root = $("#root");
    root.innerHTML = `
    <div class="landing">
      <nav class="land-nav">
        <div class="brand"><div class="brand-logo">DZ</div><div>${t("app")}<small>${t("tagline")}</small></div></div>
        <div class="spacer"></div>
        <div class="seg" id="langSeg"><button data-l="ar" class="${S.lang === "ar" ? "on" : ""}">العربية</button><button data-l="fr" class="${S.lang === "fr" ? "on" : ""}">Français</button></div>
      </nav>
      <section class="hero">
        <div>
          <span class="badge b-brand">AI + Data Science · E-commerce DZ</span>
          <h1 style="margin-top:14px">${t("landing_title")}</h1>
          <p class="lead">${t("landing_lead")}</p>
          <div class="cta"><button class="btn primary" id="demoBtn">${t("try_demo")}</button><a class="btn" href="#register" id="regLink">${t("register")}</a></div>
        </div>
        <div class="auth-card" id="authCard"></div>
      </section>
      <section class="section">
        <h2>${t("how_title")}</h2>
        <div class="pipeline">
          ${[["📥", "Data Collection", S.lang === "ar" ? "الطلبات، المنتجات، الإعلانات، التوصيل" : "Commandes, produits, pubs, livraison"],
             ["🧹", "Data Engine", S.lang === "ar" ? "تنظيف وتوحيد الولايات والهواتف والحالات" : "Nettoyage : wilayas, téléphones, statuts"],
             ["🧠", "Machine Learning", S.lang === "ar" ? "تنبؤ، تصنيف، تجميع، كشف الشذوذ" : "Prévision, classification, clustering, anomalies"],
             ["🎯", "AI Decision Agent", S.lang === "ar" ? "تحويل التوقعات إلى قرارات مع الأسباب" : "Des prévisions aux décisions, avec preuves"],
             ["📈", "Business Owner", S.lang === "ar" ? "قرارات أفضل وربح أعلى" : "Meilleures décisions, plus de profit"]]
            .map(([i, b, s]) => `<div class="pipe"><div style="font-size:22px">${i}</div><b>${b}</b><span>${s}</span></div>`).join("")}
        </div>
      </section>
      <section class="section">
        <h2>${t("features_title")}</h2>
        <div class="features">
          ${(S.lang === "ar" ? [
            ["📊", "Sales Prediction", "توقع الطلبات والمبيعات مع مجال ثقة، واختيار أفضل نموذج تلقائياً بعد اختباره."],
            ["🚚", "Delivery Intelligence", "أفضل شركة توصيل لكل ولاية مع الأدلة: نسبة التسليم، المدة، التكلفة."],
            ["⚠️", "Order Risk", "احتمال رفض كل طلب قبل شحنه، مع أسباب واضحة والإجراء المناسب."],
            ["👥", "Customer Intelligence", "شرائح RFM، الزبائن الأوفياء، المهددون بالمغادرة، والأرقام التي ترفض الطرود."],
            ["🛍️", "Product Intelligence", "المنتجات الرابحة، توقع المخزون وإعادة الشراء، والمنتجات التي تُشترى معاً."],
            ["📣", "Ad Intelligence", "العائد الحقيقي لكل حملة بالطلبات المُسلّمة فقط، وأفضل وقت للإطلاق."],
            ["💰", "Profit Intelligence", "الربح الصافي بعد المرتجعات والتوصيل والإعلانات، والسعر الأمثل لكل منتج."],
            ["🤖", "AI Assistant", "اسأل بالعربية أو الدارجة أو الفرنسية، والإجابة من بيانات متجرك."]] : [
            ["📊", "Sales Prediction", "Prévision des commandes avec intervalle de confiance ; meilleur modèle choisi par backtest."],
            ["🚚", "Delivery Intelligence", "Le meilleur transporteur par wilaya, preuves à l'appui : taux, délai, coût."],
            ["⚠️", "Order Risk", "Probabilité de refus de chaque commande avant expédition, avec les raisons."],
            ["👥", "Customer Intelligence", "Segments RFM, clients fidèles, à risque, et numéros qui refusent."],
            ["🛍️", "Product Intelligence", "Produits gagnants, prévision de stock et produits achetés ensemble."],
            ["📣", "Ad Intelligence", "ROAS réel sur les commandes livrées uniquement, et meilleur moment pour lancer."],
            ["💰", "Profit Intelligence", "Profit net après retours, livraison et pub ; prix optimal par produit."],
            ["🤖", "AI Assistant", "Posez vos questions en arabe, darija ou français ; réponses tirées de vos données."]])
            .map(([i, h, p]) => `<div class="feature"><div class="fi">${i}</div><h4>${h}</h4><p>${p}</p></div>`).join("")}
        </div>
      </section>
      <section class="section" id="pricing"><h2>${t("pricing_title")}</h2><div class="grid g-3" id="planCards"></div><p class="note" style="margin-top:10px">${t("plans_note")}</p></section>
      <div class="footer">DZ Intelligence · FastAPI · Pandas · Scikit-learn · XGBoost</div>
    </div>`;
    $("#langSeg").onclick = (e) => { const l = e.target.dataset.l; if (l) { setLang(l); renderLanding(); } };
    $("#demoBtn").onclick = demoLogin;
    $("#regLink").onclick = (e) => { e.preventDefault(); authForm("register"); };
    authForm(location.hash === "#register" ? "register" : "login");
    api("/api/meta").then((m) => { window.__wilayas = m.wilayas; $("#planCards").innerHTML = planCards(m.plans, null); }).catch(() => {});
  }

  function authForm(mode) {
    const card = $("#authCard");
    card.innerHTML = `
      <div class="seg"><button data-m="login" class="${mode === "login" ? "on" : ""}">${t("login")}</button><button data-m="register" class="${mode === "register" ? "on" : ""}">${t("register")}</button></div>
      <form id="authForm" style="display:grid;gap:12px">
        ${mode === "register" ? `<label class="field">${t("name")}<input class="input" name="name" autocomplete="name"></label>
          <label class="field">${t("store_name")}<input class="input" name="store_name"></label>` : ""}
        <label class="field">${t("email")}<input class="input" name="email" type="email" required autocomplete="email" dir="ltr"></label>
        <label class="field">${t("password")}<input class="input" name="password" type="password" required minlength="8" autocomplete="${mode === "login" ? "current-password" : "new-password"}" dir="ltr"></label>
        ${mode === "register" ? `<label style="display:flex;gap:8px;align-items:center;font-size:13px;color:var(--muted)"><input type="checkbox" name="with_demo_data" checked> ${t("with_demo")}</label>` : ""}
        <div class="err" id="authErr"></div>
        <button class="btn primary" type="submit">${mode === "login" ? t("login") : t("register")}</button>
        <button class="btn ghost" type="button" id="demoBtn2">${t("try_demo")}</button>
      </form>`;
    card.querySelector(".seg").onclick = (e) => { const m = e.target.dataset.m; if (m) authForm(m); };
    $("#demoBtn2").onclick = demoLogin;
    $("#authForm").onsubmit = async (e) => {
      e.preventDefault();
      const f = new FormData(e.target);
      const body = Object.fromEntries(f.entries());
      body.with_demo_data = f.get("with_demo_data") === "on";
      const btn = e.target.querySelector("button[type=submit]");
      btn.disabled = true; btn.textContent = t("loading");
      try {
        const r = await api(mode === "login" ? "/api/auth/login" : "/api/auth/register", { body });
        S.token = r.token; store.set("token", r.token);
        if (r.store_id) { S.storeId = r.store_id; store.set("store", r.store_id); }
        location.hash = "#/dashboard";
        render();
      } catch (err) {
        const map = { invalid_credentials: S.lang === "ar" ? "البريد أو كلمة المرور غير صحيحة" : "E-mail ou mot de passe incorrect",
          email_taken: S.lang === "ar" ? "هذا البريد مستعمل" : "E-mail déjà utilisé", weak_password: S.lang === "ar" ? "كلمة المرور 8 أحرف على الأقل" : "8 caractères minimum",
          invalid_email: S.lang === "ar" ? "بريد غير صالح" : "E-mail invalide", too_many_attempts: S.lang === "ar" ? "محاولات كثيرة، انتظر قليلاً" : "Trop de tentatives" };
        $("#authErr").textContent = map[err.body?.error || err.body?.detail] || t("error");
        btn.disabled = false; btn.textContent = mode === "login" ? t("login") : t("register");
      }
    };
  }

  async function demoLogin() {
    try {
      const m = await api("/api/meta");
      const r = await api("/api/auth/login", { body: { email: m.demo.email, password: m.demo.password } });
      S.token = r.token; store.set("token", r.token); S.storeId = null; store.del("store");
      location.hash = "#/dashboard";
      render();
    } catch (err) {
      toast(S.lang === "ar" ? "الحساب التجريبي قيد التحضير… أعد المحاولة بعد ثوانٍ" : "Compte démo en préparation… réessayez dans quelques secondes");
    }
  }

  function planCards(plans, current) {
    const F = S.lang === "ar" ? {
      starter: ["تحليل المبيعات", "لوحة القيادة", "تحليل الولايات والمنتجات", "الربح الصافي الحقيقي", "التقارير"],
      professional: ["كل مميزات Starter", "التنبؤ بالمبيعات والمخزون", "ذكاء التوصيل", "مخاطر الطلبات", "تحليل الزبائن والإعلانات والتعليقات", "المساعد الذكي"],
      business: ["كل مميزات Professional", "السعر الأمثل (مرونة الطلب)", "حتى 5 متاجر", "Webhook و API", "شفافية النماذج وتقارير مخصصة"],
    } : {
      starter: ["Analyse des ventes", "Tableau de bord", "Wilayas et produits", "Profit net réel", "Rapports"],
      professional: ["Tout Starter", "Prévision des ventes et du stock", "Intelligence livraison", "Risque des commandes", "Clients, pubs et avis", "Assistant IA"],
      business: ["Tout Professional", "Prix optimal (élasticité)", "Jusqu'à 5 boutiques", "Webhook & API", "Transparence des modèles, rapports sur mesure"],
    };
    return Object.entries(plans).map(([k, p]) => `
      <div class="plan-card ${current === k ? "current" : ""}">
        <div style="display:flex;align-items:center;gap:8px"><h3 style="text-transform:capitalize">${k}</h3>${current === k ? badge("b-brand", t("current_plan")) : ""}</div>
        <div class="price"><span class="num">${p.price_dzd.toLocaleString("en")}</span> <span style="font-size:13px;color:var(--muted)">${t("per_month")}</span></div>
        <ul>${F[k].map((x) => `<li>${x}</li>`).join("")}</ul>
        ${current !== null ? `<button class="btn ${current === k ? "" : "primary"}" data-plan="${k}" ${current === k ? "disabled" : ""}>${t("choose")}</button>` : ""}
      </div>`).join("");
  }

  // ------------------------------------------------------------------ shell
  async function renderShell() {
    try {
      const [me, meta] = await Promise.all([api("/api/me"), api("/api/meta")]);
      S.me = me; window.__wilayas = meta.wilayas; S.meta = meta;
    } catch { return; }
    if (!S.me.stores.length) { S.storeId = null; }
    else if (!S.me.stores.find((s) => s.id === S.storeId)) { S.storeId = S.me.stores[0].id; S.chat = []; store.set("store", S.storeId); }
    const st = currentStore();
    const feats = new Set(st ? st.features : []);
    const route = (location.hash.replace("#/", "") || "dashboard").split("?")[0];
    $("#root").innerHTML = `
    <div class="shell">
      <aside class="sidebar" id="sidebar">
        <div class="brand"><div class="brand-logo">DZ</div><div>${t("app")}<small>${t("tagline")}</small></div></div>
        ${ROUTES.map((g) => `<div class="nav-group">${t(g.group)}</div><nav class="nav">${g.items.map(([r, f]) =>
          `<a href="#/${r}" class="${route === r ? "active" : ""}">${ICONS[r]}<span>${t(r)}</span>${f && !feats.has(f) ? '<span class="lock">🔒</span>' : ""}</a>`).join("")}</nav>`).join("")}
        <div class="sidebar-foot">
          ${st ? `<div class="plan-chip"><span class="muted">${t("plan")}</span><b style="text-transform:capitalize">${esc(st.plan)}</b></div>` : ""}
          <button class="btn ghost" id="logoutBtn">${t("logout")}</button>
        </div>
      </aside>
      <main class="main">
        <header class="topbar">
          <button class="btn ghost menu-btn" id="menuBtn" aria-label="menu">${ICONS.menu}</button>
          <div><h1 id="pageTitle">${t(route === "report" ? "report_title" : route)}</h1><div class="sub hide-sm">${esc(st ? st.name : "")}${S.me.is_demo ? " · " + t("demo_ro") : ""}</div></div>
          <div class="spacer"></div>
          ${S.me.stores.length > 1 ? `<select class="select hide-sm" id="storeSel">${S.me.stores.map((s) => `<option value="${s.id}" ${s.id === S.storeId ? "selected" : ""}>${esc(s.name)}</option>`).join("")}</select>` : ""}
          <div class="seg" id="langSeg"><button data-l="ar" class="${S.lang === "ar" ? "on" : ""}">ع</button><button data-l="fr" class="${S.lang === "fr" ? "on" : ""}">FR</button></div>
        </header>
        <section class="content" id="view"></section>
      </main>
    </div>`;
    $("#logoutBtn").onclick = logout;
    $("#menuBtn").onclick = () => $("#sidebar").classList.toggle("open");
    $("#langSeg").onclick = (e) => { const l = e.target.dataset.l; if (l) { setLang(l); render(); } };
    const sel = $("#storeSel");
    if (sel) sel.onchange = () => { S.storeId = Number(sel.value); S.chat = []; store.set("store", S.storeId); render(); };
    $("#sidebar").addEventListener("click", (e) => { if (e.target.closest("a")) $("#sidebar").classList.remove("open"); });
    const page = PAGES[route] || PAGES.dashboard;
    const view = $("#view");
    view.innerHTML = `<div class="grid g-4">${'<div class="skeleton"></div>'.repeat(4)}</div><div class="skeleton" style="min-height:280px"></div>`;
    try {
      await page(view);
    } catch (err) {
      if (!view.isConnected) return; // the user already navigated elsewhere: ignore the stale render
      if (err.status === 402) view.innerHTML = lockedView(err.body?.detail?.plan);
      else if (err.status !== 401) { console.error(err); view.innerHTML = `<div class="card empty"><div class="big">⚠️</div>${t("error")}<div class="faint" style="margin-top:6px">${esc(err.message)}</div></div>`; }
    }
  }
  const currentStore = () => S.me && S.me.stores.find((s) => s.id === S.storeId);

  function lockedView(plan) {
    return `<div class="card locked"><div class="big">🔒</div><h2 style="margin:10px 0">${t("locked_title")}</h2>
      <p class="muted">${S.lang === "ar" ? "متاحة ابتداءً من خطة" : "Disponible à partir de l'offre"} <b style="text-transform:capitalize">${esc(plan || "professional")}</b></p>
      <a class="btn primary" href="#/settings" style="margin-top:12px">${t("upgrade")}</a></div>`;
  }

  function emptyView() {
    return `<div class="card empty"><div class="big">📭</div><h3>${t("no_data")}</h3><p>${t("no_data_hint")}</p>
      <div style="display:flex;gap:10px;justify-content:center;margin-top:10px"><a class="btn primary" href="#/data">${t("import_title")}</a></div></div>`;
  }

  function periodSeg(onChange, opts = [7, 30, 90, 365]) {
    const id = "per" + Math.random().toString(36).slice(2, 7);
    setTimeout(() => {
      const el = document.getElementById(id);
      if (el) el.onclick = (e) => { const d = Number(e.target.dataset.d); if (d) { S.days = d; store.set("days", d); onChange(d); } };
    });
    return `<div class="seg" id="${id}">${opts.map((d) => `<button data-d="${d}" class="${S.days === d ? "on" : ""}">${d === 365 ? (S.lang === "ar" ? "سنة" : "1 an") : d + (S.lang === "ar" ? " يوم" : " j")}</button>`).join("")}</div>`;
  }

  const sevIcon = { critical: "⛔", warning: "⚠️", opportunity: "💡", info: "📈" };
  function insightCards(list) {
    return `<div class="insights">${list.map((i) => `
      <div class="insight ${i.severity}"><div class="ico">${sevIcon[i.severity]}</div>
        <div><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><h4>${esc(i.title)}</h4>${badge({ critical: "b-red", warning: "b-amber", opportunity: "b-green", info: "b-brand" }[i.severity], t("sev_" + i.severity))}</div>
        <p>${esc(i.body)}</p><div class="act">${esc(i.action)}</div>
        ${i.impact ? `<div class="impact">${S.lang === "ar" ? "الأثر المقدّر" : "Impact estimé"}: ~${moneyTxt(i.impact)}</div>` : ""}</div></div>`).join("")}</div>`;
  }

  // ================================================================== PAGES
  const PAGES = {};

  // ------------------------------------------------------------------ dashboard
  PAGES.dashboard = async (view) => {
    const draw = async (days) => {
      const [ov, ins] = await Promise.all([sapi(`/overview?days=${days}&lang=${S.lang}`), sapi(`/insights?lang=${S.lang}`).catch(() => [])]);
      if (!ov.has_data) { view.innerHTML = emptyView(); return; }
      const k = ov.kpis, c = k.current, ch = k.change;
      const series = ov.series.slice(-Math.max(days, 30));
      const fc = ov.forecast;
      const salesBars = series.map((d) => ({ label: shortDate(d.date), value: d.sales, tip: `${d.date}: ${moneyTxt(d.sales)} · ${d.orders} ${t("orders")}` }));
      if (fc && days <= 30) fc.next.forEach((f) => salesBars.push({ label: shortDate(f.date), value: f.value * (c.aov || 0), ghost: true,
        tip: `${f.date} (${t("predicted")}): ~${Math.round(f.value)} ${t("orders")}` }));
      const status = Object.entries(ov.status).map(([s, v]) => ({ label: t("s_" + s), value: v,
        color: { delivered: "#34d399", returned: "#f87171", cancelled: "#fb923c", shipped: "#38bdf8", confirmed: "#a78bfa", pending: "#9aa5cf" }[s] }));
      const final = (c.delivered_orders + c.returned_orders + c.cancelled_orders) || 1;
      view.innerHTML = `
        <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">${periodSeg(draw)}<span class="spacer" style="flex:1"></span>
          <a class="btn sm" href="#/report">🖨 ${S.lang === "ar" ? "تقرير للطباعة" : "Rapport imprimable"}</a>
          <a class="btn sm" href="/api/stores/${S.storeId}/report.csv?days=${days}" id="csvLink">⬇ ${t("report")}</a></div>
        <div class="grid g-4">
          ${kpiCard(t("sales"), money(c.gross_sales), delta(ch.gross_sales), series.map((d) => d.sales))}
          ${kpiCard(t("orders"), num(c.orders), delta(ch.orders), series.map((d) => d.orders))}
          ${kpiCard(t("delivery_rate"), pct(c.delivery_rate), delta(ch.delivery_rate, false, true), series.slice(0, -5).map((d) => d.delivered / Math.max(d.delivered + d.failed, 1)))}
          ${kpiCard(t("net_profit"), money(c.net_profit), delta(ch.net_profit), series.map((d) => d.profit))}
        </div>
        <div class="grid g-4">
          ${miniCard(t("today"), `${num(k.today.orders)} ${t("orders")} · ${money(k.today.gross_sales)}`)}
          ${miniCard(t("aov"), money(c.aov) + " " + delta(ch.aov))}
          ${miniCard(t("ad_spend"), money(c.ad_spend) + ` <span class="faint" style="font-size:12px">· ${moneyTxt(c.cost_per_delivered)} / ${S.lang === "ar" ? "طلب مسلّم" : "livraison"}</span>`)}
          ${fc ? miniCard(t("forecast_7"), `${num(fc.total)} ${t("orders")} <span class="faint" style="font-size:12px">· ${t("accuracy")} ${pct(fc.accuracy)}</span>`) : miniCard(t("active_customers"), num(c.customers))}
        </div>
        <div class="grid g-21">
          <div class="card"><div class="card-h"><h3>${t("revenue_30")}</h3><span class="spacer"></span><span class="hint">${fc && days <= 30 ? (S.lang === "ar" ? "الأعمدة المنقطة = توقع AI" : "Barres pointillées = prévision IA") : ""}</span></div>
            ${Charts.bars(salesBars, { height: 250, labels: 10 })}</div>
          <div class="card"><div class="card-h"><h3>${t("status_mix")}</h3></div>
            <div style="display:grid;place-items:center">${Charts.donut(status, { center: Math.round(c.delivery_rate * 100) + "%", sub: t("delivery_rate") })}</div>
            ${Charts.legend(status.map((s) => ({ ...s, label: `${s.label} ${Math.round((s.value / Math.max(c.orders, 1)) * 100)}%` })))}
          </div>
        </div>
        <div class="grid g-21">
          <div class="card ai-banner"><div class="card-h"><h3>✨ ${t("ai_insights")}</h3><span class="spacer"></span><a href="#/assistant" class="hint">${t("assistant")} ←</a></div>
            ${ins.length ? insightCards(ins.slice(0, 5)) : `<div class="faint">${t("loading")}</div>`}
            ${ins.length > 5 ? `<details style="margin-top:10px"><summary class="muted" style="cursor:pointer">${t("see_all")} (${ins.length})</summary><div style="margin-top:10px">${insightCards(ins.slice(5))}</div></details>` : ""}
          </div>
          <div class="grid" style="align-content:start">
            <div class="card"><div class="card-h"><h3>${t("top_wilayas")}</h3></div>
              ${Charts.hbars(ov.wilayas.slice(0, 7).map((w) => ({ label: w.name, value: w.orders, display: `${w.orders} · ${w.delivery_rate == null ? "—" : Math.round(w.delivery_rate * 100) + "%"}`,
                tip: `${w.name}: ${w.orders} ${t("orders")} · ${t("delivery_rate")} ${w.delivery_rate == null ? "—" : Math.round(w.delivery_rate * 100) + "%"}` })), { labelW: "92px" })}</div>
            <div class="card"><div class="card-h"><h3>${S.lang === "ar" ? "مصادر الطلبات" : "Sources des commandes"}</h3></div>
              ${Charts.hbars(ov.sources.map((s) => ({ label: s.source, value: s.orders, display: `${Math.round(s.share * 100)}% · ${s.delivery_rate == null ? "—" : Math.round(s.delivery_rate * 100) + "%"}` })), { labelW: "70px" })}</div>
          </div>
        </div>
        <div class="card"><div class="card-h"><h3>${t("top_products")}</h3><span class="spacer"></span><a class="hint" href="#/products">${t("see_all")}</a></div>
          <div class="table-wrap"><table><thead><tr><th>${t("product")}</th><th class="r">${t("units")}</th><th class="r">${t("sales")}</th><th>${t("delivery_rate")}</th><th class="r">${t("trend")}</th><th class="r">${t("stock")}</th></tr></thead>
          <tbody>${ov.top_products.map((p) => `<tr><td>${esc(p.name)}<div class="faint" style="font-size:11px">${esc(p.sku)}</div></td><td class="r">${num(p.units)}</td><td class="r">${money(p.sales)}</td>
            <td>${rateBar(p.delivery_rate)}</td><td class="r">${delta(p.trend)}</td><td class="r">${p.stock == null ? "—" : num(p.stock)}</td></tr>`).join("")}</tbody></table></div></div>`;
      const link = $("#csvLink");
      if (link) link.onclick = async (e) => { e.preventDefault(); downloadAuth(link.getAttribute("href"), `dzi_report_${days}d.csv`); };
    };
    await draw(S.days);
  };

  function kpiCard(label, value, deltaHtml, spark) {
    return `<div class="card kpi"><div class="label">${label}</div><div class="value">${value}</div><div class="delta">${deltaHtml} <span class="faint">${t("vs_prev")}</span></div>
      <div class="spark">${Charts.sparkline(spark.slice(-30))}</div></div>`;
  }
  const miniCard = (label, html) => `<div class="card"><div class="muted" style="font-size:12px">${label}</div><div style="margin-top:6px;font-weight:600">${html}</div></div>`;
  const rateBar = (r) => r == null ? "—" : `<div style="display:flex;align-items:center;gap:8px"><div class="bar" style="flex:1"><i style="width:${r * 100}%;background:${r >= 0.75 ? "var(--green)" : r >= 0.6 ? "var(--amber)" : "var(--red)"}"></i></div>${pct(r)}</div>`;

  async function downloadAuth(url, name) {
    const r = await fetch(url, { headers: { Authorization: "Bearer " + S.token } });
    const blob = await r.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }

  window.__dzi = { S, t, api, sapi, PAGES, money, moneyTxt, num, pct, delta, badge, statusBadge, wname, shortDate, rateBar, insightCards, emptyView, periodSeg, toast, planCards, currentStore, render: () => render(), downloadAuth, $ };

  // ------------------------------------------------------------------ boot
  function render() {
    setLang(S.lang);
    if (!S.token) renderLanding();
    else renderShell();
  }
  window.addEventListener("hashchange", () => { if (S.token) renderShell(); });
  Charts.initTooltips();
  window.__dziBoot = render;
})();
