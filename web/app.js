// Market web app. Every number on screen comes from the API gateway (same origin): nothing is hard-coded.
const API = '';
const EUR = c => (c / 100).toLocaleString('fr-FR', { style: 'currency', currency: 'EUR' });
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const $ = s => document.querySelector(s);

const STAFF_TABS = {
  admin:           ['overview', 'orders', 'catalog', 'logistics', 'antiwaste', 'observability', 'access'],
  catalog_manager: ['overview', 'catalog', 'antiwaste'],
  analyst:         ['overview', 'orders', 'catalog', 'logistics', 'antiwaste', 'observability'],
  logistics:       ['overview', 'orders', 'catalog', 'logistics', 'antiwaste'],
};
const TABS = {
  shop:          ['Boutique', 'Produits anti-gaspi près de chez vous', 'Catalogue public (GraphQL, sans connexion) · offres calculées par le service Stock'],
  myorders:      ['Mes commandes', 'Mes commandes', 'Service Orders · un client ne voit que ses commandes'],
  overview:      ["Vue d'ensemble", "Vue d'ensemble, temps réel", 'Kafka → Spark Structured Streaming → API dashboard'],
  orders:        ['Commandes', 'Commandes', 'PostgreSQL, schéma orders · API REST /v1/orders'],
  catalog:       ['Catalogue', 'Catalogue produits', 'MongoDB · CRUD en GraphQL'],
  logistics:     ['Logistique', 'Entrepôts et magasins', 'Taux de remplissage · alerte au-dessus de 90 %'],
  antiwaste:     ['Anti-gaspillage', 'Lots à risque', 'Lots proches de leur date limite · actions suggérées'],
  observability: ['Observabilité', 'Santé de la plateforme', 'Prometheus · Grafana · Jaeger'],
  access:        ['Accès & rôles', 'Accès & rôles', 'Service Auth · schéma PostgreSQL auth'],
};
const S = {
  token: localStorage.getItem('mk_token'), roles: JSON.parse(localStorage.getItem('mk_roles') || '[]'), email: localStorage.getItem('mk_email'),
  tab: 'shop', loginOpen: false, registering: false, cart: {}, pos: null, q: '', cat: '', data: {}, timer: null,
};
const isStaff = () => S.roles.some(r => STAFF_TABS[r]);
const isCustomer = () => S.roles.includes('customer');
const role = () => S.roles.find(r => STAFF_TABS[r]);
const staffTabs = () => (role() ? STAFF_TABS[role()] : []);

function toast(msg, err) {
  const z = $('#toast-zone'); z.innerHTML = `<div class="toast ${err ? 'err' : ''}">${esc(msg)}</div>`;
  clearTimeout(toast.t); toast.t = setTimeout(() => z.innerHTML = '', 3800);
}

async function api(method, path, body, extra = {}) {
  const headers = { 'Content-Type': 'application/json', ...extra };
  if (S.token) headers.Authorization = 'Bearer ' + S.token;
  const r = await fetch(API + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  if (r.status === 401 && S.token) { logout(); toast('Session expirée, reconnectez-vous', true); }
  let data = null; try { data = await r.json(); } catch (_) { /* empty body */ }
  return { status: r.status, data };
}
async function gql(query, variables) {
  const { status, data } = await api('POST', '/v1/graphql', { query, variables });
  if (data && data.errors) throw new Error(data.errors[0].message);
  if (status !== 200) throw new Error('HTTP ' + status);
  return data.data;
}

// ---------------------------------------------------------------- site events (tracking service -> kafka clicks.events)
// random visit id kept in the browser, no personal data; sent in small batches
const SID = localStorage.getItem('mk_sid') || (() => { const v = crypto.randomUUID().replace(/-/g, ''); localStorage.setItem('mk_sid', v); return v; })();
const EVQ = [];
function track(type, extra = {}) {
  EVQ.push({ type, session_id: SID, ts: new Date().toISOString(), ...extra });
  if (EVQ.length >= 20 || type === 'checkout') flushEvents();
}
function flushEvents() {
  if (!EVQ.length) return;
  const events = EVQ.splice(0, 50), headers = { 'Content-Type': 'application/json' };
  if (S.token) headers.Authorization = 'Bearer ' + S.token;
  fetch(API + '/v1/events', { method: 'POST', headers, body: JSON.stringify({ events }), keepalive: true }).catch(() => {});
}
setInterval(flushEvents, 3000);
addEventListener('pagehide', flushEvents);
// ---------------------------------------------------------------- session
async function login(email, password) {
  const { status, data } = await api('POST', '/v1/auth/login', { email, password });
  if (status !== 200) return toast(status === 429 ? 'Trop de tentatives, attendez une minute' : 'E-mail ou mot de passe incorrect', true);
  S.token = data.access_token; S.roles = data.roles; S.email = email.toLowerCase();
  localStorage.setItem('mk_token', S.token); localStorage.setItem('mk_roles', JSON.stringify(S.roles)); localStorage.setItem('mk_email', S.email);
  S.loginOpen = false; S.tab = isStaff() ? 'overview' : 'shop';
  toast('Connecté : ' + S.roles.join(', ')); go(S.tab);
}
async function register(email, password) {
  const { status } = await api('POST', '/v1/auth/register', { email, password });
  if (status === 201) return login(email, password);
  toast(status === 409 ? 'Un compte existe déjà avec cet e-mail' : status === 422 ? 'E-mail invalide ou mot de passe trop court (8 caractères)' : 'Inscription impossible (' + status + ')', true);
}
function logout() {
  S.token = null; S.roles = []; S.email = null; S.cart = {};
  ['mk_token', 'mk_roles', 'mk_email'].forEach(k => localStorage.removeItem(k));
  go('shop');
}

// ---------------------------------------------------------------- loading
async function load(tab) {
  const d = S.data;
  try {
    if (tab === 'shop') {
      const near = S.pos ? `lat: ${S.pos[0]}, lon: ${S.pos[1]}, radiusKm: 50,` : '';
      const res = await gql(`query($q: String, $c: String) {
        products(search: $q, category: $c, limit: 60) { productId name category priceCents effectivePriceCents discountPercent attributes }
        antiWasteOffers(${near} daysAhead: 3, limit: 12) { productId name store city distanceKm daysLeft priceCents offerPriceCents discountPercent imageUrl }
      }`, { q: S.q || null, c: S.cat || null });
      d.products = res.products.filter(p => (p.attributes || {}).source === 'openfoodfacts' || !S.q);
      d.offers = res.antiWasteOffers;
      const byId = Object.fromEntries(res.products.map(p => [p.productId, p]));
      const missing = d.offers.filter(o => !byId[o.productId]).map(o => o.productId);
      if (missing.length) (await gql('{ products(limit: 500) { productId category attributes } }')).products.forEach(p => byId[p.productId] = p);
      d.offers.forEach(o => { o.attrs = (byId[o.productId] || {}).attributes; });
    }
    if (tab === 'myorders' || tab === 'orders') d.orders = (await api('GET', '/v1/orders?limit=50')).data || [];
    if (tab === 'overview') {
      d.summary = (await api('GET', '/v1/dashboard/summary')).data;
      if (!d.warehouses) { const r = await api('GET', '/v1/warehouses'); d.warehouses = r.status === 200 ? r.data : []; }
      d.names = d.names || Object.fromEntries((await gql('{ products(includeArchived: true, limit: 500) { productId name } }')).products.map(p => [p.productId, p.name]));
    }
    if (tab === 'catalog') d.catalog = (await gql('{ products(includeArchived: true, limit: 300) { productId name category priceCents effectivePriceCents discountPercent status attributes } }')).products;
    if (tab === 'logistics') d.warehouses = (await api('GET', '/v1/warehouses')).data || [];
    if (tab === 'antiwaste') {
      d.risk = (await api('GET', '/v1/inventory/at-risk?days=3&limit=60')).data || [];
      d.waste = (await api('GET', '/v1/inventory/waste-summary?days=30')).data;
      d.names = d.names || Object.fromEntries((await gql('{ products(includeArchived: true, limit: 500) { productId name } }')).products.map(p => [p.productId, p.name]));
    }
    if (tab === 'access') d.users = (await api('GET', '/v1/admin/users')).data || [];
  } catch (e) { toast(e.message, true); }
}

// ---------------------------------------------------------------- views
let PHOTOS = {};   // barcode -> clean studio photo (loaders/spoonacular_images.py)
fetch('img/map.json').then(r => r.ok ? r.json() : {}).then(m => { PHOTOS = m; if (Object.keys(m).length) render(); }).catch(() => {});
const NOIMG = '<div class="ph"><svg viewBox="0 0 24 24" width="38" height="38" fill="none" stroke="#B9BDB0" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="9" cy="10" r="1.8"/><path d="M21 16l-5-5-8 9"/></svg></div>';
const photoOf = (attrs, category) => {   // own studio photo, else the category photo; never a user-submitted shot
  const a = attrs || {}, f = (a.barcode && PHOTOS[a.barcode]) || PHOTOS['category:' + category];
  return f ? 'img/' + f : null;
};
const img = (attrs, category) => {
  const src = photoOf(attrs, category);
  return src ? `<img src="${esc(src)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="imgFail(this)">` : NOIMG;
};
window.imgFail = el => { el.outerHTML = NOIMG; };
const nutri = a => a && a.nutriscore ? `<span class="ns ns-${esc(a.nutriscore)}" title="Nutri-Score">${esc(a.nutriscore)}</span>` : '';
const price = p => p.discountPercent ? `<span class="old">${EUR(p.priceCents)}</span><b>${EUR(p.effectivePriceCents)}</b>` : `<b>${EUR(p.effectivePriceCents ?? p.priceCents)}</b>`;

const SHOP_CATS = ['Produits laitiers', 'Boulangerie', 'Charcuterie', 'Plats préparés', 'Surgelés', 'Boissons', 'Fruits et légumes'];
const inCart = id => (S.cart[id] || {}).qty || 0;
const addBtn = (id, name) => `<button class="addb ${inCart(id) ? 'has' : ''}" data-act="add" data-id="${id}" data-name="${esc(name)}">${inCart(id) ? inCart(id) : '+ Ajouter'}</button>`;
function shelf(title, sub, cards) {
  return `<section class="shelf"><div class="sh-h"><h2>${title}${sub ? ` <small>${sub}</small>` : ''}</h2>
    <span class="arr"><button data-act="shelf" data-dir="-1" aria-label="Précédent">‹</button><button data-act="shelf" data-dir="1" aria-label="Suivant">›</button></span></div>
    <div class="track-h">${cards}</div></section>`;
}
function viewShop() {
  const d = S.data, offers = d.offers || [], prods = d.products || [];
  const offerCard = o => `<article class="pc">
      <div class="pimg">${img(o.attrs, o.category)}${addBtn(o.productId, o.name)}<span class="tag ${o.daysLeft <= 1 ? 'hot' : ''}">${o.daysLeft === 0 ? "Aujourd'hui" : `J-${o.daysLeft}`}</span></div>
      <div class="pp"><span class="deal">${EUR(o.offerPriceCents)}</span><span class="old">${EUR(o.priceCents)}</span><span class="pct">-${o.discountPercent} %</span></div>
      <div class="pn">${esc(o.name)}</div><div class="ps">${esc(o.store)}${o.distanceKm != null ? ` · ${o.distanceKm} km` : ''}</div></article>`;
  const prodCard = p => { const a = p.attributes || {};
    return `<article class="pc">
      <div class="pimg">${img(a, p.category)}${addBtn(p.productId, p.name)}${p.discountPercent ? `<span class="tag hot">-${p.discountPercent} %</span>` : ''}</div>
      <div class="pp">${p.discountPercent ? `<span class="deal">${EUR(p.effectivePriceCents)}</span><span class="old">${EUR(p.priceCents)}</span>` : `<b>${EUR(p.effectivePriceCents ?? p.priceCents)}</b>`}</div>
      <div class="pn">${esc(p.name)}</div>
      <div class="ps">${esc(a.brand || p.category)}${a.quantity ? ' · ' + esc(a.quantity) : ''} ${nutri(a)}
        <button class="pin-btn" data-act="where" data-id="${p.productId}" title="Où le trouver ?">📍</button></div></article>`; };
  const ALLIC = '<svg viewBox="0 0 24 24" width="30" height="30" fill="none" stroke="#0D0F0A" stroke-width="2" stroke-linecap="round"><rect x="3.5" y="3.5" width="7" height="7" rx="2"/><rect x="13.5" y="3.5" width="7" height="7" rx="2"/><rect x="3.5" y="13.5" width="7" height="7" rx="2"/><rect x="13.5" y="13.5" width="7" height="7" rx="2"/></svg>';
  const catTiles = [['', ALLIC, 'Tout'], ...SHOP_CATS.map(c => [c, photoOf(null, c) ? `<img src="img/${esc(photoOf(null, c).slice(4))}" alt="">` : '', c])].map(([c, ic, label]) =>
    `<button class="ctile ${S.cat === c ? 'on' : ''}" data-act="cat" data-cat="${esc(c)}"><span>${ic}</span>${esc(label)}</button>`).join('');
  let shelves = '';
  if (offers.length && !S.q && !S.cat) shelves += shelf('Anti-gaspi : à sauver avant la date limite', `${offers.length} offre(s)`, offers.map(offerCard).join(''));
  if (S.q || S.cat) shelves += `<section class="shelf"><div class="sh-h"><h2>${S.q ? `Résultats pour « ${esc(S.q)} »` : esc(S.cat)} <small>${prods.length} produit(s)</small></h2></div>
      ${prods.length ? `<div class="pgrid2">${prods.map(prodCard).join('')}</div>` : '<p class="empty">Aucun produit.</p>'}</section>`;
  else SHOP_CATS.forEach(c => { const l = prods.filter(p => p.category === c); if (l.length) shelves += shelf(esc(c), '', l.map(prodCard).join('')); });
  const lines = Object.entries(S.cart), count = lines.reduce((n, [, l]) => n + l.qty, 0);
  const drawer = `<div class="dback ${S.cartOpen ? 'open' : ''}" data-act="cart"></div>
    <aside class="drawer ${S.cartOpen ? 'open' : ''}"><div class="row space"><h2>Panier <small>${count} article(s)</small></h2><button class="btn sm" data-act="cart">Fermer</button></div>
      ${lines.length ? `<table class="tbl">${lines.map(([id, l]) => `<tr><td>${esc(l.name)}</td><td class="mono">x${l.qty}</td><td><button class="btn sm" data-act="rm" data-id="${id}">✕</button></td></tr>`).join('')}</table>
        <p class="sub">Le prix est recalculé par le serveur (remise comprise). Le client n'envoie jamais de prix.</p>
        <button class="btn pri" style="width:100%" data-act="checkout">${isCustomer() || isStaff() ? 'Commander' : 'Se connecter pour commander'}</button>`
      : '<p class="empty">Votre panier est vide.</p>'}
      <div id="where"></div></aside>`;
  return `
    <div class="shopbar"><input type="search" id="q" placeholder="Rechercher un produit…" value="${esc(S.q)}">
      <button class="btn sm" data-act="locate">📍 Ma position</button><button class="btn sm" data-act="paris">Paris</button><button class="btn sm" data-act="lyon">Lyon</button><button class="btn sm" data-act="marseille">Marseille</button></div>
    <div class="note">${S.pos ? `Position : ${S.pos[0].toFixed(3)}, ${S.pos[1].toFixed(3)} · offres dans un rayon de 50 km` : 'Partagez votre position pour voir les offres les plus proches.'}</div>
    <div class="ctiles">${catTiles}</div>
    ${shelves}${drawer}`;
}

function viewMyOrders() {
  const o = S.data.orders || [];
  return `<div class="card"><h2>Mes commandes <small>${esc(S.email)}</small></h2><div class="scroll"><table class="tbl">
    <thead><tr><th>Référence</th><th>Montant</th><th>Statut</th><th>Date</th></tr></thead><tbody>
    ${o.map(x => `<tr><td class="mono">${esc(x.reference)}</td><td class="mono">${EUR(x.total_cents)}</td><td>${statusPill(x.status)}</td><td class="sub">${new Date(x.created_at).toLocaleString('fr-FR')}</td></tr>`).join('') || '<tr><td colspan="4" class="empty">Aucune commande.</td></tr>'}
    </tbody></table></div></div>`;
}

const STATUS = { paid: ['Payée', 'p-ok'], payment_failed: ['Paiement refusé', 'p-bad'], cancelled: ['Annulée', 'p-grey'], preparing: ['En préparation', 'p-info'], shipped: ['Expédiée', 'p-info'], delivered: ['Livrée', 'p-grey'], pending: ['En attente', 'p-warn'] };
const NEXT_STEP = { paid: ['preparing', 'Préparer'], preparing: ['shipped', 'Expédier'], shipped: ['delivered', 'Livrée'] };   // same order as the Orders service
const statusPill = s => `<span class="pill ${(STATUS[s] || [s, 'p-grey'])[1]}">${(STATUS[s] || [s])[0]}</span>`;

function heroGauge(d, t) {
  const pm = d.orders_per_minute || [], tot = pm.reduce((n, m) => n + m.orders, 0), bad = pm.reduce((n, m) => n + m.payment_failed, 0);
  const conv = t && t.conversion_pct != null ? +t.conversion_pct : null;
  const pct = Math.max(0, Math.min(100, Math.round(conv != null ? conv : tot ? 100 * (tot - bad) / tot : 0)));
  const label = conv != null ? 'Taux de conversion' : 'Paiements réussis';
  const sub = conv != null ? `visites avec <em>${t.checkouts ?? 0}</em> paniers validés` : `sur <em>${tot}</em> commandes récentes`;
  const p = pct / 100, x = 150 - 120 * Math.cos(Math.PI * p), y = 150 - 120 * Math.sin(Math.PI * p);
  const who = S.email ? esc(S.email.split('@')[0]) : 'Market';
  return `<div class="hero"><h2>Salut, ${who}</h2><p>Voilà où en sont les ventes, en direct</p>
    <div class="gauge"><svg viewBox="0 0 300 170"><path d="M30 150 A120 120 0 0 1 270 150" pathLength="100" fill="none" stroke="#DFF0B4" stroke-width="40" stroke-linecap="round"/>
      <path d="M30 150 A120 120 0 0 1 270 150" pathLength="100" fill="none" stroke="#C6F432" stroke-width="40" stroke-linecap="round" stroke-dasharray="${pct} 100"/>
      <path d="M30 150 A120 120 0 0 1 270 150" pathLength="100" fill="none" stroke="#EAF6DA" stroke-width="42" stroke-dasharray=".7 2.3"/></svg>
      <div class="bubble" style="left:${(x / 3).toFixed(1)}%;top:${(y / 1.7).toFixed(1)}%"><b>${tot}<i>commandes</i></b><br>dernières minutes</div>
      <div class="cursor" style="left:${(x / 3).toFixed(1)}%;top:${(y / 1.7).toFixed(1)}%"></div>
      <div class="mid"><b>${pct}%</b><span>${label}</span><br><span>${sub}</span></div></div></div>`;
}

function mapCard(ws, title) {
  const top = [...ws].sort((a, b) => b.fill_pct - a.fill_pct).slice(0, 5);
  return `<div class="card mapcard"><div class="head">${title}</div><div class="mapslot" id="mapslot"></div>
    <div class="bars-side">${top.map(x => `<div class="bs"><div class="t"><span>${esc(x.name)}</span><b>${x.fill_pct} %</b></div><div class="track"><div class="fill ${x.fill_pct > 90 ? 'hot' : ''}" style="width:${Math.min(100, x.fill_pct)}%"></div></div></div>`).join('') || '<p class="empty">Aucun site.</p>'}</div></div>`;
}

function viewOverview() {
  const d = S.data.summary;
  if (!d) return '<div class="card">Chargement…</div>';
  const pm = d.orders_per_minute || [], max = Math.max(1, ...pm.map(m => m.orders));
  const bars = pm.map(m => `<div class="bar" title="${m.minute} : ${m.orders} commandes, ${m.payment_failed} paiements refusés"><b style="height:${Math.round(110 * (m.orders - m.payment_failed) / max)}px"></b>${m.payment_failed ? `<b class="f" style="height:${Math.round(110 * m.payment_failed / max)}px;border-radius:0"></b>` : ''}${esc(m.minute)}</div>`).join('');
  const pipe = d.pipeline || {}, w = d.waste || {}, t = d.traffic || {};
  const whName = id => ((S.data.warehouses || []).find(x => x.id === id) || {}).name || 'Site ' + id;
  const fresh = d.data_freshness ? Math.round((Date.now() - new Date(d.data_freshness)) / 1000) : null;
  return `
    <div class="bento">${heroGauge(d, t)}
      <div class="kgrid">
        <div class="kpi"><div class="row0"><span class="l">Commandes</span><span class="arrow">↗</span></div><span class="v">${d.orders_today.toLocaleString('fr-FR')}</span><span class="chip">En direct</span><span class="d">Aujourd'hui, par fenêtres d'une minute (Spark)</span></div>
        <div class="kpi"><div class="row0"><span class="l">Chiffre d'affaires</span><span class="arrow">↗</span></div><span class="v">${EUR(d.revenue_cents)}</span><span class="chip y">Commandes payées</span><span class="d">Total du jour</span></div>
        <div class="kpi"><div class="row0"><span class="l">Panier moyen</span><span class="arrow">↗</span></div><span class="v">${EUR(d.avg_basket_cents)}</span><span class="chip s">CA ÷ commandes</span><span class="d">Sur les commandes payées</span></div>
        <div class="kpi"><div class="row0"><span class="l">Rupture de stock</span><span class="arrow">↗</span></div><span class="v">${d.stockout_rate_pct ?? '—'} %</span><span class="chip ${(d.stockout_rate_pct ?? 0) > 5 ? 'c' : ''}">${(d.stockout_rate_pct ?? 0) > 5 ? 'À surveiller' : 'Sous contrôle'}</span><span class="d">Lu avec l'API Stock</span></div>
      </div></div>
    ${mapCard(S.data.warehouses || [], 'Remplissage par site')}
    <div class="grid two">
      <div class="grid" style="align-content:start">
        <div class="card"><h2>Commandes par minute <small>rouge = paiements refusés</small></h2><div class="bars">${bars || '<p class="empty">Pas encore de données : lancez make replay</p>'}</div></div>
        <div class="card"><h2>Commandes heure par heure <small>aujourd'hui · fenêtres Spark regroupées par heure</small></h2><div class="bars">${hourBars(d.orders_per_hour || []) || '<p class="empty">Pas encore de commandes aujourd\'hui.</p>'}</div></div>
        <div class="card"><h2>Parcours sur le site aujourd'hui <small>topic clicks.events → Spark</small></h2><table class="tbl">
          <tr><td>Pages vues</td><td class="mono">${(t.page_views ?? 0).toLocaleString('fr-FR')}</td></tr>
          <tr><td>Produits consultés</td><td class="mono">${(t.product_views ?? 0).toLocaleString('fr-FR')}</td></tr>
          <tr><td>Ajouts au panier</td><td class="mono">${(t.add_to_cart ?? 0).toLocaleString('fr-FR')}</td></tr>
          <tr><td>Paniers validés</td><td class="mono">${(t.checkouts ?? 0).toLocaleString('fr-FR')}</td></tr>
          <tr><td>Conversion (visites avec panier)</td><td class="mono">${t.conversion_pct ?? '—'} %</td></tr>
          <tr><td>Paniers abandonnés</td><td class="mono">${t.abandoned_carts ?? 0}</td></tr></table></div>
        <div class="card"><h2>Produits en tension de stock</h2><div class="scroll"><table class="tbl"><thead><tr><th>Produit</th><th>Disponible</th><th>Prochaine DLC</th><th>Site</th></tr></thead><tbody>
          ${(d.low_stock || []).map(s => `<tr><td>${esc((S.data.names || {})[s.product_id] || '#' + s.product_id)}</td><td class="mono">${s.available}</td><td>${s.next_expiry || '—'}</td><td>${esc(s.warehouse)}</td></tr>`).join('')}</tbody></table></div></div>
      </div>
      <div class="grid" style="align-content:start">
        <div class="card"><h2>Alertes temps réel</h2><div class="list">
          ${(d.alerts || []).map(a => `<div class="it"><span class="dot" style="background:${a.severity === 'critical' ? '#DC2626' : '#B45309'};margin-top:5px"></span><div>${esc(a.message)}<small>${esc(a.kind)} · ${new Date(a.window_start).toLocaleTimeString('fr-FR')}</small></div></div>`).join('') || '<p class="empty">Aucune alerte.</p>'}
        </div></div>
        <div class="card"><h2>Remplissage des sites <small>topic stock.events → Spark</small></h2><table class="tbl">
          ${(d.warehouses_live || []).slice(0, 6).map(x => `<tr><td>${esc(whName(x.warehouse_id))}</td><td class="mono"${x.fill_pct > 90 ? ' style="color:#DC2626"' : ''}>${x.fill_pct} %</td></tr>`).join('') || '<tr><td class="empty">Aucun mouvement de stock reçu.</td></tr>'}</table></div>
        <div class="card"><h2>Pipeline Kafka → Spark</h2><table class="tbl">
          <tr><td>Retard (messages)</td><td class="mono">${pipe.lag_messages ?? '—'}</td></tr>
          <tr><td>Durée du dernier batch</td><td class="mono">${pipe.batch_ms ?? '—'} ms</td></tr>
          <tr><td>Fraîcheur des chiffres</td><td class="mono">${fresh != null ? fresh + ' s' : '—'}</td></tr>
          <tr><td>Lots à risque (3 jours)</td><td class="mono">${w.lots_at_risk_3_days ?? '—'}</td></tr></table></div>
      </div>
    </div>`;
}

function hourBars(ph) {
  const max = Math.max(1, ...ph.map(h => h.orders));
  return ph.map(h => `<div class="bar" title="${h.hour} h : ${h.orders} commandes, ${EUR(h.revenue_cents)}"><b style="height:${Math.round(110 * h.orders / max)}px"></b>${esc(h.hour)}h</div>`).join('');
}

function viewOrders() {
  const o = S.data.orders || [], canMove = ['admin', 'logistics'].includes(role());
  return `<div class="card"><h2>Commandes récentes <small>${o.length} affichées</small></h2><div class="scroll"><table class="tbl">
    <thead><tr><th>Référence</th><th>Client</th><th>Montant</th><th>Statut</th><th>Date</th>${canMove ? '<th>Livraison</th>' : ''}</tr></thead><tbody>
    ${o.map(x => `<tr><td class="mono">${esc(x.reference)}</td><td>${esc(x.customer)}</td><td class="mono">${EUR(x.total_cents)}</td><td>${statusPill(x.status)}</td><td class="sub">${new Date(x.created_at).toLocaleString('fr-FR')}</td>${canMove ? `<td>${NEXT_STEP[x.status] ? `<button class="btn sm" data-act="step" data-id="${esc(x.reference)}" data-to="${NEXT_STEP[x.status][0]}">${NEXT_STEP[x.status][1]}</button>` : ''}</td>` : ''}</tr>`).join('')}
    </tbody></table></div><p class="sub">Lecture : admin, analyst, logistics. Création : admin, client (pour lui-même) ou compte de service. Livraison (une étape à la fois, publiée dans deliveries.events) : admin, logistics.</p></div>`;
}

const ALL_CATEGORIES = ['Produits laitiers', 'Boulangerie', 'Charcuterie', 'Plats préparés', 'Surgelés', 'Boissons', 'Fruits et légumes',
                        'Audio', 'Chaussures', 'Accessoires', 'Bagagerie', 'Wearable'];

function viewCatalog() {
  const all = S.data.catalog || [], canWrite = ['admin', 'catalog_manager'].includes(role());
  const q = (S.cq || '').trim().toLowerCase();
  const c = all.filter(p => (!q || p.name.toLowerCase().includes(q)) && (S.showArchived || p.status === 'active'));
  const shapes = new Set(all.map(p => Object.keys(p.attributes || {}).sort().join(','))).size;
  return `<div class="card"><h2>Produits <small>${c.length} affichés sur ${all.length} · ${shapes} combinaisons d'attributs (schéma souple MongoDB)</small>
      ${canWrite ? '<button class="btn pri" data-act="newProd">+ Nouveau produit</button>' : ''}</h2>
    <div class="row" style="margin-bottom:12px"><input type="search" id="cq" placeholder="Filtrer par nom" value="${esc(S.cq || '')}">
      <label class="row" style="gap:6px;font-size:13px"><input type="checkbox" id="showArchived" ${S.showArchived ? 'checked' : ''}> Voir les archivés</label></div>
    ${canWrite ? '' : '<div class="note" style="margin-bottom:12px">Lecture seule : seuls admin et catalog_manager modifient le catalogue (sinon FORBIDDEN).</div>'}
    <div class="scroll"><table class="tbl"><thead><tr><th>#</th><th>Produit</th><th>Catégorie</th><th>Prix</th><th>Statut</th><th>Attributs</th>${canWrite ? '<th></th>' : ''}</tr></thead><tbody>
    ${c.slice(0, 150).map(p => `<tr><td class="mono">${p.productId}</td><td>${esc(p.name)}</td><td>${esc(p.category)}</td><td class="mono">${price(p)}</td>
      <td>${p.status === 'active' ? '<span class="pill p-ok">actif</span>' : '<span class="pill p-grey">archivé</span>'}</td>
      <td class="sub">${esc(Object.keys(p.attributes || {}).slice(0, 4).join(', '))}</td>
      ${canWrite ? `<td><div class="row" style="gap:4px;flex-wrap:nowrap">
        <button class="btn sm" data-act="editProd" data-id="${p.productId}">Modifier</button>
        ${p.status === 'active' ? `<button class="btn sm" data-act="archive" data-id="${p.productId}">Archiver</button>`
                                : `<button class="btn sm" data-act="restore" data-id="${p.productId}">Réactiver</button>`}
        ${p.discountPercent ? `<button class="btn sm" data-act="unmark" data-id="${p.productId}">Sans remise</button>` : `<button class="btn sm" data-act="mark" data-id="${p.productId}">-30 %</button>`}
        <button class="btn sm dng" data-act="delProd" data-id="${p.productId}" data-name="${esc(p.name)}">Supprimer</button></div></td>` : ''}</tr>`).join('')}
    </tbody></table></div>
    <p class="sub">Un produit déjà commandé ne se supprime pas : on l'archive (refus ALREADY_ORDERED du service Catalog).</p></div>`;
}

function viewProductForm() {
  const f = S.modal; if (!f) return '';
  const e = S.errors || {}, bad = k => e[k] ? 'aria-invalid="true"' : '';
  const err = k => `<div class="e">${e[k] ? esc(e[k]) : ''}</div>`;
  return `<div class="back" data-act="closeBg"><form class="modal" id="pform" novalidate role="dialog" aria-modal="true">
    <h2>${f.id ? 'Modifier le produit #' + f.id : 'Nouveau produit'}</h2>
    <div class="f"><label for="f-name">Nom *</label><input id="f-name" name="name" maxlength="80" value="${esc(f.name)}" ${bad('name')}>${err('name')}</div>
    <div class="f2">
      <div class="f"><label for="f-cat">Catégorie *</label><select id="f-cat" name="category" ${bad('category')}><option value="">Choisir…</option>
        ${ALL_CATEGORIES.map(c => `<option ${f.category === c ? 'selected' : ''}>${c}</option>`).join('')}</select>${err('category')}</div>
      <div class="f"><label for="f-price">Prix (€) *</label><input id="f-price" name="price" inputmode="decimal" placeholder="2,49" value="${esc(f.price)}" ${bad('price')}>${err('price')}</div>
    </div>
    <div class="f"><label for="f-desc">Description</label><input id="f-desc" name="description" maxlength="200" value="${esc(f.description)}"></div>
    <div class="f"><label for="f-stock">${f.id ? 'Stock (géré par le service Stock, par lot)' : 'Stock initial *'}</label>
      <input id="f-stock" name="stock" inputmode="numeric" value="${esc(f.stock)}" ${f.id ? 'disabled' : ''} ${bad('stock')}>${err('stock')}
      ${f.id ? '' : '<div class="h">Crée aussi la ligne de stock (saga : le produit est annulé si le stock échoue).</div>'}</div>
    <div class="f"><label for="f-attrs">Caractéristiques (JSON, propres à la catégorie)</label>
      <textarea id="f-attrs" name="attributes" rows="4" ${bad('attributes')}>${esc(f.attributes)}</textarea>${err('attributes')}
      <div class="h">Exemple : {"marque": "Danone", "quantite": "4 x 125 g", "refrigere": true}</div></div>
    ${e.server ? `<div class="note" style="margin-bottom:10px">${esc(e.server)}</div>` : ''}
    <div class="row space"><button type="button" class="btn" data-act="closeModal">Annuler</button>
      <button class="btn pri" type="submit">${f.id ? 'Enregistrer' : 'Créer le produit'}</button></div>
  </form></div>`;
}

function validateProduct(f) {
  const e = {}, price = parseFloat(String(f.price).replace(',', '.'));
  if (!f.name.trim()) e.name = 'Le nom est obligatoire.'; else if (f.name.trim().length < 3) e.name = '3 caractères minimum.';
  if (!ALL_CATEGORIES.includes(f.category)) e.category = 'Choisissez une catégorie.';
  if (!(price > 0) || !isFinite(price)) e.price = 'Entrez un prix supérieur à 0 (ex. 2,49).';
  if (!f.id && !/^\d+$/.test(String(f.stock).trim())) e.stock = 'Entrez un nombre entier (0 ou plus).';
  let attrs = {};
  if (String(f.attributes).trim()) {
    try { attrs = JSON.parse(f.attributes); if (attrs === null || typeof attrs !== 'object' || Array.isArray(attrs)) throw 0; }
    catch (_) { e.attributes = 'JSON invalide : un objet entre accolades, par exemple {"marque": "Danone"}.'; }
  }
  return [e, Math.round(price * 100), attrs];
}

async function saveProduct(f) {
  const [e, cents, attrs] = validateProduct(f); S.errors = e;
  if (Object.keys(e).length) { render(); const el = $(`[name=${Object.keys(e)[0]}]`); if (el) el.focus(); return; }
  try {
    if (f.id) {
      await gql('mutation($i: Int!, $p: ProductPatch!) { updateProduct(productId: $i, patch: $p) { productId } }',
        { i: f.id, p: { name: f.name.trim(), category: f.category, priceCents: cents, description: f.description || null, attributes: attrs } });
      toast('Produit modifié (updateProduct)');
    } else {
      const r = await gql('mutation($in: ProductInput!) { createProduct(input: $in) { productId } }',
        { in: { name: f.name.trim(), category: f.category, priceCents: cents, description: f.description || null, attributes: attrs, initialStock: parseInt(f.stock, 10) } });
      toast(`Produit #${r.createProduct.productId} créé avec sa ligne de stock (createProduct)`);
    }
    S.modal = null; S.errors = {}; go('catalog');
  } catch (err) { S.errors = { server: err.message }; render(); }
}

function viewLogistics() {
  const w = S.data.warehouses || [];
  const rows = w.map(x => `<tr><td><b>${esc(x.name)}</b></td><td>${esc(x.city || '')}</td><td>${x.kind === 'store' ? 'magasin' : 'entrepôt'}</td>
    <td><div class="track"><div class="fill ${x.fill_pct > 90 ? 'hot' : ''}" style="width:${Math.min(100, x.fill_pct)}%"></div></div></td>
    <td class="mono">${x.fill_pct} %</td><td>${x.status === 'saturation_proche' ? '<span class="pill p-warn">Saturation proche</span>' : '<span class="pill p-ok">Normal</span>'}</td></tr>`).join('');
  return `<div class="grid half"><div class="card"><h2>Taux de remplissage <small>stock ÷ capacité</small></h2><div class="scroll"><table class="tbl">
    <thead><tr><th>Site</th><th>Ville</th><th>Type</th><th>Remplissage</th><th></th><th>Statut</th></tr></thead><tbody>${rows}</tbody></table></div></div>
    <div class="card"><h2>Carte des sites <small>coordonnées réelles (API Adresse)</small></h2><div class="mapslot tall" id="mapslot" style="border-radius:20px;overflow:hidden"></div></div></div>`;
}

const ACTION = { donate: ['Don', 'p-info'], transfer: ['Transfert', 'p-warn'], markdown: ['Remise', 'p-green'] };
function viewAntiWaste() {
  const r = S.data.risk || [], names = S.data.names || {}, ws = (S.data.waste || {}).by_reason || [];
  const canAct = ['admin', 'logistics'].includes(role()), canMark = ['admin', 'catalog_manager'].includes(role());
  const totals = Object.fromEntries(ws.map(x => [x.reason, x.units]));
  return `
    <div class="grid kpis">
      <div class="kpi"><span class="l">Lots à risque (3 jours)</span><span class="v">${r.length}</span><span class="d">plus de stock que de ventes prévues</span></div>
      <div class="kpi"><span class="l">Unités données (30 j)</span><span class="v">${totals.donated || 0}</span><span class="d">associations</span></div>
      <div class="kpi"><span class="l">Unités transférées (30 j)</span><span class="v">${totals.transferred || 0}</span><span class="d">vers un magasin proche</span></div>
      <div class="kpi"><span class="l">Unités périmées (30 j)</span><span class="v">${totals.expired || 0}</span><span class="d">perte</span></div>
    </div>
    <div class="card"><h2>Lots à traiter <small>premier périmé, premier sorti (FEFO)</small>
      ${canMark ? '<button class="btn sm grn" data-act="applyall">Appliquer les remises suggérées</button>' : ''}</h2>
      <div class="scroll"><table class="tbl"><thead><tr><th>Produit</th><th>Magasin</th><th>Disponible</th><th>DLC</th><th>Ventes / jour</th><th>Surplus</th><th>Action suggérée</th><th></th></tr></thead><tbody>
      ${r.map(x => { const s = x.suggestion, a = ACTION[s.action] || [s.action, 'p-grey'];
        const label = s.action === 'markdown' ? `-${s.percent} %` : s.action === 'transfer' ? `→ ${esc(s.to_name)} (${s.distance_km} km)` : '';
        const btn = canAct && s.action === 'donate' ? `<button class="btn sm" data-act="donate" data-lot="${x.lot_id}" data-qty="${x.available}">Donner</button>`
                  : canAct && s.action === 'transfer' ? `<button class="btn sm" data-act="transfer" data-lot="${x.lot_id}" data-qty="${x.available}" data-to="${s.to_warehouse_id}">Transférer</button>` : '';
        return `<tr><td>${esc(names[x.product_id] || '#' + x.product_id)}</td><td>${esc(x.store)}</td><td class="mono">${x.available}</td>
          <td><span class="pill ${x.days_left <= 0 ? 'p-bad' : 'p-warn'}">${x.days_left === 0 ? "aujourd'hui" : 'J-' + x.days_left}</span></td>
          <td class="mono">${x.sales_per_day}</td><td class="mono">${x.surplus}</td><td><span class="pill ${a[1]}">${a[0]}</span> <span class="sub">${label}</span></td><td>${btn}</td></tr>`; }).join('')}
      </tbody></table></div></div>`;
}

function viewObs() {
  const links = [['Grafana', 'http://localhost:3000/d/market-overview', 'état des services, latence, erreurs, flux Spark'],
                 ['Prometheus', 'http://localhost:9090/alerts', 'règles d\'alerte (ServiceDown, erreurs, circuit breaker)'],
                 ['Jaeger', 'http://localhost:16686/search?service=orders', 'traces OpenTelemetry d\'une commande à travers les services'],
                 ['Kafka UI', 'http://localhost:8080', 'topic orders.events'], ['MinIO', 'http://localhost:9001', 'data lake : raw, staging, curated, consumption']];
  return `<div class="card"><h2>Outils de supervision</h2><table class="tbl">${links.map(l => `<tr><td><b>${l[0]}</b></td><td class="sub">${l[2]}</td><td><a class="btn sm" href="${l[1]}" target="_blank" rel="noopener">Ouvrir</a></td></tr>`).join('')}</table></div>`;
}

function viewAccess() {
  const u = S.data.users || [];
  const m = [['Lire le catalogue', '111111'], ['Créer / modifier un produit', '110000'], ['Lire les commandes', '101101'], ['Créer une commande', '100011'],
             ['Lire les entrepôts', '101100'], ['Agir sur les lots (don, transfert)', '100100'], ['Gérer utilisateurs et rôles', '100000']];
  const cols = ['admin', 'catalog_manager', 'analyst', 'logistics', 'service_account', 'customer'];
  return `<div class="grid two"><div class="card"><h2>Matrice des droits</h2><div class="scroll"><table class="tbl"><thead><tr><th>Action</th>${cols.map(c => `<th>${c.replace('_', '_<wbr>')}</th>`).join('')}</tr></thead><tbody>
    ${m.map(([n, v]) => `<tr><td>${n}</td>${[...v].map(x => `<td style="text-align:center">${x === '1' ? '<span class="pill p-ok">oui</span>' : '<span style="color:#9CA3AF">—</span>'}</td>`).join('')}</tr>`).join('')}
    </tbody></table></div><p class="sub">Client : ses propres commandes seulement (403 sinon). Visiteur sans compte : lecture du catalogue.</p></div>
    <div class="card"><h2>Utilisateurs (auth.users) <small>${u.length}</small></h2><div class="scroll"><table class="tbl"><tbody>
    ${u.map(x => `<tr><td class="mono">${esc(x.email)}</td><td>${(x.roles || []).map(r => `<span class="pill p-info">${esc(r)}</span>`).join(' ')}</td></tr>`).join('')}</tbody></table></div></div></div>`;
}

function viewLogin() {
  return `<div class="card login"><h2>${S.registering ? 'Créer un compte client' : 'Connexion'}</h2>
    <form id="loginform"><div class="f"><label>E-mail</label><input type="email" name="email" required autocomplete="username"></div>
    <div class="f"><label>Mot de passe</label><input type="password" name="password" required minlength="${S.registering ? 8 : 1}" autocomplete="current-password"></div>
    <button class="btn pri" style="width:100%">${S.registering ? "S'inscrire" : 'Se connecter'}</button></form>
    <p class="sub"><a href="#" data-act="toggleReg">${S.registering ? "J'ai déjà un compte" : 'Pas de compte ? Inscription client'}</a></p>
    <p class="sub">Comptes de démonstration : admin@, catalog@, analyst@, logistics@, customer@market.test</p>
    <button class="btn sm" data-act="closeLogin">Retour à la boutique</button></div>`;
}

// ---------------------------------------------------------------- render
function render() {
  const root = $('#root');
  if (S.loginOpen) { root.innerHTML = viewLogin(); return; }
  const allowed = ['shop', ...(isCustomer() ? ['myorders'] : []), ...staffTabs()];
  if (!allowed.includes(S.tab)) S.tab = 'shop';
  const [, title, sub] = TABS[S.tab];
  const navBtn = id => `<button class="${id === S.tab ? 'on' : ''}" data-act="tab" data-id="${id}">${TABS[id][0]}</button>`;
  const nav = navBtn('shop') + (isCustomer() ? navBtn('myorders') : '') + (staffTabs().length ? '<span class="sep"></span>' + staffTabs().map(navBtn).join('') : '');
  const body = { shop: viewShop, myorders: viewMyOrders, overview: viewOverview, orders: viewOrders, catalog: viewCatalog, logistics: viewLogistics,
                 antiwaste: viewAntiWaste, observability: viewObs, access: viewAccess }[S.tab]();
  const logo = '<svg width="28" height="28" viewBox="0 0 28 28" fill="none" stroke="#0D0F0A" stroke-width="4"><circle cx="9" cy="14" r="6"/><circle cx="19" cy="14" r="6"/></svg>';
  root.innerHTML = `<div class="shell"><header class="bar"><div class="brand"><span class="logo">${logo}</span>Market</div><nav class="pills">${nav}</nav>
      <div class="who"><span class="live ${S.tab === 'overview' ? '' : 'off'}"><i></i>${S.tab === 'overview' ? 'En direct' : 'API'}</span>
      ${S.tab === 'shop' ? `<button class="cartbtn" data-act="cart">🛒 <b>${Object.values(S.cart).reduce((n, l) => n + l.qty, 0)}</b></button>` : ''}${S.token ? `<button class="btn sm" data-act="logout">Déconnexion</button><span class="avatar" title="${esc(S.email)} · ${esc(S.roles.join(', '))}">${esc((S.email || '?')[0].toUpperCase())}</span>`
                : '<button class="btn sm pri" data-act="openLogin">Connexion</button>'}</div></header>
    <main class="main"><div class="top"><div><h1 class="title">${title}</h1><div class="sub">${sub}</div></div></div>${body}
    <div class="foot">Données réelles : Open Food Facts, Instacart, API Adresse. Toutes les valeurs viennent des API.</div></main></div>`;
  if (S.modal) root.insertAdjacentHTML('beforeend', viewProductForm());
  if (S.tab === 'logistics' || S.tab === 'overview') drawMap();
}

// one Leaflet map, kept alive between renders (overview refreshes every 5 s) and re-attached to whichever slot is on screen
let MAP = null, MAPEL = null, PINS = null;
function keepScroll(fn) {   // re-render without jumping back to the top or resetting shelves
  const y = scrollY, sh = [...document.querySelectorAll('.track-h')].map(t => t.scrollLeft);
  fn(); document.querySelectorAll('.track-h').forEach((t, i) => t.scrollLeft = sh[i] || 0); scrollTo(0, y);
}
function drawMap() {
  const slot = $('#mapslot'); if (!window.L || !slot) return;
  const w = (S.data.warehouses || []).filter(x => x.lat != null);
  if (!MAP) {
    MAPEL = document.createElement('div'); MAPEL.style.cssText = 'position:absolute;inset:0';
    slot.appendChild(MAPEL);
    MAP = L.map(MAPEL, { zoomControl: false, scrollWheelZoom: false }).setView([46.6, 2.4], 5);
    L.control.zoom({ position: 'bottomleft' }).addTo(MAP);
    L.tileLayer('https://basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png?key=cb1_5s02_1_f127da2e66db1f12ce41947b', { maxZoom: 18, attribution: '© OpenStreetMap © CARTO' }).addTo(MAP);
    PINS = L.layerGroup().addTo(MAP);
  } else slot.appendChild(MAPEL);
  MAP.invalidateSize();
  PINS.clearLayers();
  const hot = [...w].sort((a, b) => b.fill_pct - a.fill_pct)[0];
  w.forEach(x => {
    const big = x.kind !== 'store', sz = big ? 20 : 14, cls = `pin ${x.fill_pct > 90 ? '' : 'ok'} ${big ? 'big' : ''}`;
    const m = L.marker([x.lat, x.lon], { icon: L.divIcon({ className: '', html: `<div class="${cls}"><i></i></div>`, iconSize: [sz, sz] }) }).addTo(PINS)
      .bindTooltip(`<b>${x.fill_pct}<small> %</small></b><br>${esc(x.name)} · ${esc(x.city || '')}`, { className: 'mk-tip', direction: 'top', offset: [0, -10], permanent: x === hot });
  });
  if (w.length && !MAP._fitted) { MAP.fitBounds(L.latLngBounds(w.map(x => [x.lat, x.lon])).pad(.25), { maxZoom: 8 }); MAP._fitted = true; }
}

async function go(tab) {
  if (tab !== S.tab || !go.started) track('page_view', { page: tab }); go.started = true;
  S.tab = tab; clearInterval(S.timer);
  render(); await load(tab); render();
  if (tab === 'overview') S.timer = setInterval(async () => { await load('overview'); if (S.tab === 'overview') render(); }, 5000);
}

async function showWhere(id) {
  track('product_view', { product_id: +id });
  const pos = S.pos || [48.8566, 2.3522];
  try {
    const res = await gql('query($i: Int!, $a: Float, $o: Float) { availability(productId: $i, lat: $a, lon: $o) { name city distanceKm available nextExpiry } }', { i: +id, a: pos[0], o: pos[1] });
    $('#where').innerHTML = `<h2 style="margin-top:18px">Où le trouver ?</h2><table class="tbl">${res.availability.slice(0, 5).map(l => `<tr><td>${esc(l.name)}</td><td class="mono">${l.distanceKm} km</td><td class="mono">${l.available}</td></tr>`).join('') || '<tr><td class="empty">Plus en stock.</td></tr>'}</table>`;
  } catch (e) { toast(e.message, true); }
}

async function checkout() {
  if (!S.token) { S.loginOpen = true; return render(); }
  const lines = Object.entries(S.cart).map(([id, l]) => ({ product_id: +id, qty: l.qty }));
  const { status, data } = await api('POST', '/v1/orders', { customer: { email: S.email, full_name: S.email.split('@')[0] }, lines }, { 'Idempotency-Key': 'web-' + crypto.randomUUID() });
  if (status === 201) { track('checkout'); S.cart = {}; toast(`Commande ${data.reference} : ${(STATUS[data.status] || [data.status])[0]} (${EUR(data.total_cents)})`, data.status !== 'paid'); go(isCustomer() ? 'myorders' : 'shop'); }
  else toast((data && data.detail) || 'Commande refusée (' + status + ')', true);
}

// ---------------------------------------------------------------- events
document.addEventListener('click', async ev => {
  const b = ev.target.closest('[data-act]'); if (!b) return;
  const a = b.dataset.act, id = b.dataset.id;
  if (a === 'closeBg' && ev.target !== b) return;
  if (a === 'newProd') { S.modal = { id: null, name: '', category: '', price: '', description: '', stock: '0', attributes: '' }; S.errors = {}; render(); return $('#f-name').focus(); }
  if (a === 'editProd') {
    const p = (S.data.catalog || []).find(x => x.productId == id);
    S.modal = { id: p.productId, name: p.name, category: p.category, price: (p.priceCents / 100).toFixed(2).replace('.', ','),
                description: p.description || '', stock: '', attributes: JSON.stringify(p.attributes || {}, null, 1) };
    S.errors = {}; render(); return $('#f-name').focus();
  }
  if (a === 'closeModal' || a === 'closeBg') { S.modal = null; S.errors = {}; return render(); }
  if (a === 'toggleReg') { ev.preventDefault(); S.registering = !S.registering; return render(); }
  if (a === 'tab') return go(id);
  if (a === 'openLogin') { S.loginOpen = true; S.registering = false; return render(); }
  if (a === 'closeLogin') { S.loginOpen = false; return render(); }
  if (a === 'logout') return logout();
  if (a === 'add') { const l = S.cart[id] || { name: b.dataset.name, qty: 0 }; l.qty = Math.min(l.qty + 1, 9); S.cart[id] = l; track('add_to_cart', { product_id: +id, qty: 1 }); toast('Ajouté : ' + l.name); return keepScroll(render); }
  if (a === 'rm') { track('remove_from_cart', { product_id: +id, qty: S.cart[id].qty }); delete S.cart[id]; return render(); }
  if (a === 'checkout') return checkout();
  if (a === 'where') { S.cartOpen = true; render(); return showWhere(id); }
  if (a === 'cart') { S.cartOpen = !S.cartOpen; return render(); }
  if (a === 'cat') { S.cat = b.dataset.cat; return go('shop'); }
  if (a === 'shelf') { const t = b.closest('.shelf').querySelector('.track-h'); return t.scrollBy({ left: +b.dataset.dir * t.clientWidth * .8, behavior: 'smooth' }); }
  if (a === 'locate') return navigator.geolocation ? navigator.geolocation.getCurrentPosition(p => { S.pos = [p.coords.latitude, p.coords.longitude]; go('shop'); }, () => toast('Position refusée', true)) : null;
  if (a === 'paris') { S.pos = [48.8566, 2.3522]; return go('shop'); }
  if (a === 'lyon') { S.pos = [45.764, 4.8357]; return go('shop'); }
  if (a === 'marseille') { S.pos = [43.2965, 5.3698]; return go('shop'); }
  if (a === 'step') {
    const { status, data } = await api('POST', `/v1/orders/${encodeURIComponent(id)}/status`, { status: b.dataset.to });
    toast(status === 200 ? `${id} : ${(STATUS[data.status] || [data.status])[0]}` : (data && data.detail) || 'Refusé (' + status + ')', status !== 200);
    return go('orders');
  }
  try {
    if (a === 'archive') { await gql('mutation($i: Int!) { archiveProduct(productId: $i) { productId } }', { i: +id }); toast('Produit archivé (status = inactive)'); }
    if (a === 'restore') { await gql('mutation($i: Int!) { restoreProduct(productId: $i) { productId } }', { i: +id }); toast('Produit réactivé'); }
    if (a === 'delProd') {
      if (!confirm('Supprimer « ' + b.dataset.name + ' » ?')) return;
      await gql('mutation($i: Int!) { deleteProduct(productId: $i) }', { i: +id }); toast('Produit supprimé, ligne de stock supprimée aussi');
    }
    if (a === 'mark') { await gql('mutation($i: Int!) { applyMarkdown(productId: $i, percent: 30, days: 3) { productId } }', { i: +id }); toast('Remise de 30 % appliquée'); }
    if (a === 'unmark') { await gql('mutation($i: Int!) { clearMarkdown(productId: $i) { productId } }', { i: +id }); toast('Remise retirée'); }
    if (a === 'applyall') { const r = await gql('mutation { applySuggestedMarkdowns(daysAhead: 3) { productId percent } }'); toast(r.applySuggestedMarkdowns.length + ' remise(s) appliquée(s)'); }
    if (a === 'donate' || a === 'transfer') {
      const body = { action: a, qty: +b.dataset.qty, ...(a === 'transfer' ? { to_warehouse_id: +b.dataset.to } : {}) };
      const { status, data } = await api('POST', `/v1/inventory/lots/${b.dataset.lot}/action`, body);
      toast(status === 200 ? (a === 'donate' ? `${body.qty} unités données` : `${body.qty} unités transférées`) : (data && data.detail) || 'Refusé (' + status + ')', status !== 200);
    }
    if (['mark', 'unmark', 'applyall', 'donate', 'transfer', 'archive', 'restore', 'delProd'].includes(a)) return go(S.tab);
  } catch (e) { toast(e.message, true); }
});
document.addEventListener('submit', ev => {
  if (ev.target.id === 'pform') {
    ev.preventDefault(); const d = new FormData(ev.target), f = S.modal;
    Object.assign(f, { name: d.get('name') || '', category: d.get('category') || '', price: d.get('price') || '', description: d.get('description') || '',
                       attributes: d.get('attributes') || '' });
    if (!f.id) f.stock = d.get('stock') || '';
    return saveProduct(f);
  }
  if (ev.target.id !== 'loginform') return; ev.preventDefault();
  const f = new FormData(ev.target);
  (S.registering ? register : login)(f.get('email').trim(), f.get('password'));
});
let qTimer;
document.addEventListener('input', ev => {
  if (ev.target.id === 'cq') { S.cq = ev.target.value; const pos = ev.target.selectionStart; render(); const el = $('#cq'); el.focus(); el.setSelectionRange(pos, pos); return; } if (ev.target.id === 'q') { S.q = ev.target.value; clearTimeout(qTimer); qTimer = setTimeout(() => { if (S.q.trim()) track('search', { query: S.q.trim().slice(0, 80) }); go('shop'); }, 350); } });
document.addEventListener('keydown', ev => { if (ev.key === 'Escape' && S.modal) { S.modal = null; S.errors = {}; render(); } });
document.addEventListener('change', ev => {
  if (ev.target.id === 'showArchived') { S.showArchived = ev.target.checked; return render(); } if (ev.target.id === 'cat') { S.cat = ev.target.value; go('shop'); } });

go(S.token && isStaff() ? 'overview' : 'shop');
