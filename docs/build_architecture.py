#!/usr/bin/env python3
"""Génère docs/architecture-globale.svg et .html (logos intégrés, fichier autonome)."""
import base64, pathlib, re

HERE = pathlib.Path(__file__).parent
LOGOS = HERE / "logos"
W, H = 1700, 1290

def b64(path, mime):
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()

def logo_uri(name):
    p = LOGOS / f"{name}.svg"
    if p.exists():
        raw = p.read_text()
        if name == "minio":  # icône monochrome : on la colore
            raw = raw.replace("<svg ", '<svg fill="#C72C48" ', 1)
            return "data:image/svg+xml;base64," + base64.b64encode(raw.encode()).decode()
        return b64(p, "image/svg+xml")
    return b64(LOGOS / f"{name}.png", "image/png")

# Delta Lake : pas de logo officiel libre, on dessine un triangle de la même teinte
DELTA = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
         '<polygon points="50,8 94,88 6,88" fill="#00ADD4"/>'
         '<polygon points="50,34 74,78 26,78" fill="#fff"/></svg>')
DELTA_URI = "data:image/svg+xml;base64," + base64.b64encode(DELTA.encode()).decode()

def uri(name):
    return DELTA_URI if name == "delta" else logo_uri(name)

out = []
def add(s): out.append(s)

def esc(t): return t.replace("&", "&amp;").replace("<", "&lt;")

def text(x, y, lines, size=11, weight="400", fill="#334155", anchor="start", dy=14):
    if isinstance(lines, str): lines = [lines]
    for i, l in enumerate(lines):
        add(f'<text x="{x}" y="{y + i*dy}" font-size="{size}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{esc(l)}</text>')

def logo(name, x, y, s=28):
    add(f'<image href="{uri(name)}" x="{x}" y="{y}" width="{s}" height="{s}" preserveAspectRatio="xMidYMid meet"/>')

PAL = {  # fill, stroke
    "svc": ("#e8f1fb", "#2f6db5"),
    "db": ("#e6f4ea", "#2e7d4f"),
    "stream": ("#fff1e0", "#d9822b"),
    "lake": ("#e4f6f8", "#1f8a99"),
    "obs": ("#f1ecf8", "#6b4fa0"),
    "src": ("#f3f4f6", "#6b7280"),
    "gw": ("#dfe9f7", "#1e4f8f"),
    "ext": ("#ffffff", "#374151"),
}

def box(x, y, w, h, title, sub=(), kind="svc", lg=None, lg2=None, dashed=False, tsize=13):
    f, s = PAL[kind]
    d = ' stroke-dasharray="5 4"' if dashed else ""
    add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{f}" stroke="{s}" stroke-width="1.6"{d}/>')
    tx = x + 10
    if lg:
        logo(lg, x + 8, y + 8, 28); tx = x + 44
    if lg2:
        logo(lg2, x + 40, y + 8, 28); tx = x + 76
    text(tx, y + 27, title, size=tsize, weight="700", fill="#111827")
    text(x + 10, y + 50, list(sub), size=11, fill="#374151", dy=14)

def group(x, y, w, h, title, kind, lgs=()):
    f, s = PAL[kind]
    add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="none" stroke="{s}" stroke-width="1.6" stroke-dasharray="7 5"/>')
    tx = x + 12
    for l in lgs:
        logo(l, tx, y + 6, 24); tx += 30
    text(tx, y + 24, title, size=12.5, weight="700", fill=s)

def arrow(pts, label=None, lx=None, ly=None, dashed=False, color="#1f2937", both=False, anchor="start", rot=None, w=1.8, lw=None):
    d = "M" + " L".join(f"{x},{y}" for x, y in pts)
    da = ' stroke-dasharray="6 4"' if dashed else ""
    ms = ' marker-start="url(#ah)"' if both else ""
    add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{w}"{da} marker-end="url(#ah)"{ms}/>')
    if label:
        lines = label if isinstance(label, list) else [label]
        for i, l in enumerate(lines):
            tw = lw or (len(l) * 5.7 + 8)
            xx = lx if anchor == "start" else lx - tw / 2
            tr = f' transform="rotate({rot} {lx} {ly})"' if rot else ""
            if rot is None:
                add(f'<rect x="{xx-3}" y="{ly + i*13 - 10}" width="{tw}" height="14" fill="#ffffff" opacity="0.92"/>')
            add(f'<text x="{lx}" y="{ly + i*13}" font-size="10.5" font-weight="600" fill="{color}" text-anchor="{anchor}"{tr}>{esc(l)}</text>')

def num(x, y, n):
    add(f'<circle cx="{x}" cy="{y}" r="10" fill="#111827"/>')
    add(f'<text x="{x}" y="{y+4}" font-size="11" font-weight="700" fill="#fff" text-anchor="middle">{n}</text>')

# ---------------------------------------------------------------- canvas
add(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
    'font-family="Helvetica Neue, Helvetica, Arial, sans-serif">')
add('<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse">'
    '<path d="M0,0 L10,5 L0,10 z" fill="#1f2937"/></marker></defs>')
add(f'<rect width="{W}" height="{H}" fill="#ffffff"/>')

# titre
text(30, 38, "Market : architecture globale de la plateforme data", size=24, weight="700", fill="#111827")
text(30, 58, "Un point d'entrée, un propriétaire par donnée, PostgreSQL et MongoDB pour le transactionnel, Kafka et Spark pour le temps réel, un lakehouse pour l'analyse.", size=12.5, fill="#4b5563")
OY = 40  # décalage vertical du schéma sous le titre

def Y(v): return v + OY

# ------------------------------------------------------------ web + gateway
box(30, Y(60), 190, 90, "Application web", ["/app/ : boutique et 7", "onglets équipe", "rôles RBAC (6)"], kind="ext")
box(300, Y(60), 480, 90, "API Gateway NGINX :8000", ["JWT vérifié via Auth (401) · limite de débit", "CORS · routes /v1/* · masque Payment et /metrics"], kind="gw", lg="nginx")
arrow([(220, Y(105)), (300, Y(105))], "HTTPS + JWT", 224, Y(97))
num(260, Y(122), 1)
arrow([(540, Y(150)), (540, Y(190))], "routage /v1", 552, Y(174))
num(522, Y(172), 2)

# ------------------------------------------------------------ services
group(270, Y(190), 510, 380, "Microservices FastAPI (Docker, sans état)", "svc", ("fastapi", "python"))
box(290, Y(235), 145, 75, "Auth", ["REST · JWT 15 min", "bcrypt · rôles"], "svc", dashed=False)
box(452, Y(235), 145, 75, "Dashboard", ["REST · chiffres du jour", "alertes · remplissage"], "svc")
box(614, Y(235), 145, 75, "Tracking", ["REST public", "clics du site"], "svc")
box(452, Y(345), 145, 75, "Orders", ["REST · saga", "idempotence"], "svc")
box(290, Y(470), 145, 75, "Stock", ["REST · lots FEFO", "sites géolocalisés"], "svc")
box(452, Y(470), 145, 75, "Payment", ["REST interne", "refus > 200 EUR"], "svc")
box(614, Y(470), 145, 75, "Catalog", ["GraphQL", "remises, anti-gaspi"], "svc", lg2=None)
logo("graphql", 727, Y(474), 22)
# saga
arrow([(524, Y(420)), (524, Y(470))], color="#2f6db5")
arrow([(524, Y(440)), (362, Y(440)), (362, Y(470))], color="#2f6db5")
arrow([(524, Y(440)), (686, Y(440)), (686, Y(470))], color="#2f6db5")
text(540, Y(437), "saga : prix, réserver, encaisser, rendre", size=10.5, weight="600", fill="#2f6db5")
num(524, Y(458) + 0, 3)
# résilience note
text(290, Y(335), ["Orders appelle avec :", "timeout · 2 retries", "circuit breaker · bulkhead"], size=10.5, fill="#6b7280")

# ------------------------------------------------------------ bases
box(880, Y(190), 380, 245, "PostgreSQL 16 : OLTP", [], "db", lg="postgresql")
text(892, Y(236), ["Un schéma et un rôle SQL par service, aucune FK entre services :",
                   "auth · orders (partition mensuelle) · inventory (lots)",
                   "payments · analytics (résultats Spark)",
                   "ACID, CHECK, index (EXPLAIN), sauvegarde et restauration testées"], size=11, dy=15)
box(895, Y(330), 350, 90, "Réplica en lecture seule", ["streaming replication (~200 ms)", "bascule manuelle en 0,3 s sans perte"], "db", tsize=12)
box(880, Y(460), 270, 100, "MongoDB 7 : catalogue", ["1 document par produit", "attributes libres · $jsonSchema", "lien PG par product_id"], "db", lg="mongodb")
arrow([(780, Y(300)), (880, Y(300))], "SQL", 818, Y(292))
arrow([(759, Y(507)), (880, Y(507))], "Mongo", 805, Y(499))
num(830, Y(318), 4)

# ------------------------------------------------------------ observabilité
group(1350, Y(190), 310, 370, "Observabilité", "obs")
box(1370, Y(225), 270, 75, "Prometheus", ["scrape /metrics toutes les 5 s", "règles d'alerte (service dégradé)"], "obs", lg="prometheus")
box(1370, Y(312), 270, 75, "Grafana", ["santé des services, latence, erreurs", "lag et débit du flux Spark"], "obs", lg="grafana")
box(1370, Y(399), 270, 70, "OpenTelemetry", ["1 commande = 1 trace de bout en bout"], "obs", lg="opentelemetry")
box(1370, Y(481), 270, 62, "Jaeger", ["visualisation des traces"], "obs", lg="jaeger")
arrow([(700, Y(190)), (700, Y(165)), (1505, Y(165)), (1505, Y(190))], "métriques /metrics, traces OTLP, logs", 1100, Y(160), anchor="middle", dashed=True, color="#6b4fa0")

# ------------------------------------------------------------ kafka + spark
box(270, Y(640), 510, 130, "Apache Kafka 3.9 (KRaft)", [], "stream", lg="apachekafka")
chips = ["orders.events", "clicks.events", "stock.events", "deliveries.events"]
cx = 285
for c in chips:
    wch = len(c) * 6.3 + 14
    add(f'<rect x="{cx}" y="{Y(690)}" width="{wch}" height="22" rx="11" fill="#fff" stroke="#d9822b" stroke-width="1.2"/>')
    add(f'<text x="{cx + wch/2}" y="{Y(705)}" font-size="10.5" font-weight="600" fill="#92400e" text-anchor="middle">{c}</text>')
    cx += wch + 8
text(285, Y(738), ["3 partitions par topic · producteur idempotent (acks=all) · contrat AsyncAPI"], size=11)
arrow([(525, Y(570)), (525, Y(640))], ["publient : Tracking (clics), Orders", "(commandes, livraisons), Stock"], 540, Y(600), color="#d9822b")
num(507, Y(615), 5)

box(860, Y(640), 400, 130, "Spark 3.5 Structured Streaming", ["4 requêtes : KPIs par minute (watermark 2 min),",
    "trafic, paniers abandonnés (session), remplissage > 90 %",
    "checkpoint sur volume · reprise en 9 s · alertes en 2 à 5 s"], "stream", lg="apachespark")
arrow([(780, Y(705)), (860, Y(705))], "lecture", 797, Y(697), color="#d9822b")
num(820, Y(722), 6)
arrow([(1215, Y(640)), (1215, Y(435))], None, color="#d9822b")
text(1226, Y(520), ["upserts", "idempotents", "kpi, alertes,", "retard"], size=10.5, weight="600", fill="#92400e", dy=13)
num(1215, Y(545), 7)

# ------------------------------------------------------------ lake
group(270, Y(830), 1010, 215, "Lakehouse : MinIO (S3) + Delta Lake + Spark batch", "lake", ("minio", "delta", "apachespark"))
zones = [("raw", "brut, immuable", 290), ("staging", "typage, e-mail pseudonymisé", 490),
         ("curated", "qualité validée", 690), ("consumption", "agrégats prêts BI", 890)]
for n, s, x in zones:
    box(x, Y(880), 170, 75, n, [s], "lake")
for i in range(3):
    arrow([(460 + i*200, Y(917)), (490 + i*200, Y(917))])
box(490, Y(975), 170, 55, "quarantine", ["lignes rejetées + motif"], "lake", dashed=True, tsize=12)
arrow([(575, Y(955)), (575, Y(975))], None, dashed=True)
text(672, Y(1008), ["Catalogue de données · rapport qualité · time travel · compaction · rôle lake_reader (lecture seule)"], size=10.5, fill="#0f5f6b")
arrow([(1060, Y(770)), (1060, Y(830))], ["Kafka incrémental", "(availableNow)"], 1072, Y(800), color="#d9822b")
num(1042, Y(812), 8)
# PG -> lake
arrow([(1260, Y(250)), (1318, Y(250)), (1318, Y(868)), (1280, Y(868))], None, dashed=True, color="#1f8a99")
text(1327, Y(600), ["snapshots", "JDBC", "(lake_reader)"], size=10.5, weight="600", fill="#1f8a99", dy=13)
# sources -> lake
arrow([(125, Y(560)), (125, Y(930)), (270, Y(930))], None, dashed=True, color="#6b7280")
text(135, Y(700), ["fichiers batch", "(Instacart, produits)"], size=10.5, weight="600", fill="#4b5563", dy=13)
# BI
box(1350, Y(830), 310, 130, "BI et consommateurs", ["lecture de la zone consumption", "analystes, marketing, logistique"], "ext")
arrow([(1280, Y(935)), (1350, Y(935))], None)

# ------------------------------------------------------------ sources
group(30, Y(190), 190, 370, "Sources de données", "src")
srcs = [("Open Food Facts", "241 produits réels"), ("Instacart", "2 988 clients, commandes"),
        ("API Adresse", "coordonnées des magasins"), ("Données générées", "prix, lots, dates limites")]
for i, (t, s) in enumerate(srcs):
    box(45, Y(230) + i * 82, 160, 68, t, [s], "src", tsize=12)
arrow([(220, Y(375)), (270, Y(375))], "loaders", 222, Y(367))

# ------------------------------------------------------------ légende
LX, LY = 830, Y(62)
add(f'<rect x="{LX}" y="{LY}" width="820" height="86" rx="6" fill="#fff" stroke="#9ca3af" stroke-width="1"/>')
text(LX+12, LY+22, "Légende", size=12, weight="700", fill="#111827")
add(f'<line x1="{LX+12}" y1="{LY+42}" x2="{LX+52}" y2="{LY+42}" stroke="#1f2937" stroke-width="1.8" marker-end="url(#ah)"/>')
text(LX+60, LY+46, "appel synchrone (REST, GraphQL, SQL)", size=10.5)
add(f'<line x1="{LX+12}" y1="{LY+64}" x2="{LX+52}" y2="{LY+64}" stroke="#1f2937" stroke-width="1.8" stroke-dasharray="6 4" marker-end="url(#ah)"/>')
text(LX+60, LY+68, "flux de données (fichiers, métriques)", size=10.5)
for i, (k, t) in enumerate([("svc", "services"), ("db", "bases OLTP"), ("stream", "temps réel"), ("lake", "lakehouse"), ("obs", "observabilité")]):
    f, st = PAL[k]
    x0 = LX + 330 + (i % 3) * 160; y0 = LY + 32 + (i // 3) * 26
    add(f'<rect x="{x0}" y="{y0}" width="16" height="13" fill="{f}" stroke="{st}" stroke-width="1.4"/>')
    text(x0 + 24, y0 + 11, t, size=10.5)
text(LX + 330, LY + 22, "Couleurs", size=11, weight="700", fill="#111827")
text(LX + 12, LY + 82 - 4, "", size=1)

# ------------------------------------------------------------ stack
SY = 1150
add(f'<line x1="30" y1="{SY-20}" x2="{W-30}" y2="{SY-20}" stroke="#d1d5db"/>')
text(30, SY, "Stack technique", size=15, weight="700", fill="#111827")
stack = [("python", "Python 3.12"), ("fastapi", "FastAPI"), ("graphql", "GraphQL (Strawberry)"), ("nginx", "NGINX"),
         ("postgresql", "PostgreSQL 16"), ("mongodb", "MongoDB 7"), ("apachekafka", "Kafka 3.9"), ("apachespark", "Spark 3.5"),
         ("delta", "Delta Lake 3.2"), ("minio", "MinIO"), ("prometheus", "Prometheus"), ("grafana", "Grafana"),
         ("opentelemetry", "OpenTelemetry"), ("jaeger", "Jaeger"), ("docker", "Docker Compose"), ("githubactions", "GitHub Actions")]
step = (W - 60) / len(stack)
for i, (n, t) in enumerate(stack):
    cx = 30 + step * i + step / 2
    logo(n, cx - 22, SY + 18, 44)
    text(cx, SY + 82, t, size=10.5, weight="600", fill="#374151", anchor="middle")
text(30, H - 14, "Projet final : Mastère Spécialisé Data et Generative AI Engineering · détail dans docs/ARCHITECTURE_COMPLETE.md", size=10.5, fill="#6b7280")

add("</svg>")
svg = "\n".join(out)
(HERE / "architecture-globale.svg").write_text(svg)
(HERE / "architecture-globale.html").write_text(
    '<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><title>Market : architecture globale</title>'
    '<style>@page{size:A3 landscape;margin:0}body{margin:0;background:#fff}svg{width:100%;height:auto;display:block}</style>'
    f'</head><body>{svg}</body></html>')
print("ok", len(svg) // 1024, "Ko")
