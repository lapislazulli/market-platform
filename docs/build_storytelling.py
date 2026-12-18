#!/usr/bin/env python3
"""Figure « Market data storytelling dashboard » : couches avec logos, flèches courbes, extraits de données.
Sortie : docs/storytelling-architecture.(svg|html)"""
import base64, pathlib

HERE = pathlib.Path(__file__).parent
LOGOS = HERE / "logos"
W, H = 1200, 1110
o = []
def add(s): o.append(s)
def esc(t): return t.replace("&", "&amp;").replace("<", "&lt;")

def uri(name):
    if name == "delta":
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><polygon points="50,8 94,88 6,88" fill="#00ADD4"/>'
               '<polygon points="50,34 74,78 26,78" fill="#fff"/></svg>')
        return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()
    p = LOGOS / f"{name}.svg"
    if p.exists():
        raw = p.read_text()
        if name == "minio": raw = raw.replace("<svg ", '<svg fill="#C72C48" ', 1)
        return "data:image/svg+xml;base64," + base64.b64encode(raw.encode()).decode()
    return "data:image/png;base64," + base64.b64encode((LOGOS / f"{name}.png").read_bytes()).decode()

def logo(name, cx, cy, s=80):
    add(f'<image href="{uri(name)}" x="{cx-s/2}" y="{cy-s/2}" width="{s}" height="{s}" preserveAspectRatio="xMidYMid meet"/>')

def txt(x, y, t, size=15, weight="400", fill="#222", anchor="middle", serif=False, italic=False, dy=18, mono=False):
    lines = t if isinstance(t, list) else [t]
    if mono: lines = [l.replace('  ', '\u00a0\u00a0') for l in lines]
    fam = ' font-family="Georgia, Times New Roman, serif"' if serif else (' font-family="Menlo, Courier New, monospace"' if mono else "")
    it = ' font-style="italic"' if italic else ""
    for i, l in enumerate(lines):
        add(f'<text x="{x}" y="{y+i*dy}" font-size="{size}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}"{fam}{it}>{esc(l)}</text>')

def curve(d, label=None, lx=0, ly=0, anchor="middle", both=False):
    ms = ' marker-start="url(#ah)"' if both else ""
    add(f'<path d="{d}" fill="none" stroke="#1a1a1a" stroke-width="2" stroke-linecap="round" marker-end="url(#ah)"{ms}/>')
    if label: txt(lx, ly, label, 15, "400", "#222", anchor, serif=True, italic=True)

add(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="Helvetica Neue, Helvetica, Arial, sans-serif">')
add('<defs><marker id="ah" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#1a1a1a"/></marker></defs>')
add(f'<rect width="{W}" height="{H}" fill="#fff"/>')

# ---------- étiquettes de couches (à gauche)
def layer(y, lines): txt(105, y, lines, 23, "700", "#333", serif=True, dy=28)
layer(150, ["Pipeline de", "streaming"])
layer(375, ["Stockage"])
layer(585, ["Back-end"])
layer(790, ["Front-end"])

# ---------- 1. pipeline de streaming
# source : panier + clic
add('<g transform="translate(200,100)" fill="none" stroke="#222" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M0,6 H12 L22,44 H58 L66,16 H16"/><circle cx="28" cy="56" r="5" fill="#222"/><circle cx="52" cy="56" r="5" fill="#222"/></g>')
txt(240, 188, ["clics, commandes,", "stock, livraisons"], 13, "400", "#555", dy=16)
curve("M 285,128 Q 340,100 395,128", "événements", 340, 92)
logo("apachekafka", 440, 135, 84)
txt(440, 205, "Apache Kafka", 15, "700")
txt(440, 222, "4 topics, 3 partitions", 12, "400", "#666")
curve("M 495,128 Q 550,100 600,128", "lecture", 548, 92)
logo("apachespark", 650, 135, 84)
txt(650, 205, "Spark Streaming", 15, "700")
txt(650, 222, "fenêtres d'1 min, alertes", 12, "400", "#666")
curve("M 705,128 Q 745,100 790,128", "agrégats", 748, 92)
# extrait JSON
add('<rect x="800" y="70" width="300" height="168" rx="6" fill="#faf7ff" stroke="#8b6fd0" stroke-width="1.4"/>')
txt(812, 92, "{", 18, "700", "#6b4fa0", "start", mono=True)
js = ['  "fenetre": "1 min",', '  "commandes": 126,', '  "ca_eur": 8450,', '  "alertes_stock": 2,', '  "paniers_abandonnes": 7']
txt(812, 112, js, 13, "400", "#333", "start", dy=18, mono=True)
txt(812, 224, "}", 18, "700", "#6b4fa0", "start", mono=True)
txt(950, 260, "exemple de résultat (valeurs illustratives)", 12, "400", "#777", italic=True, serif=True)

# ---------- 2. stockage
logo("postgresql", 340, 360, 84); txt(340, 424, "PostgreSQL", 17, "700"); txt(340, 442, "commandes, stock, paiements", 12, "400", "#666")
logo("mongodb", 520, 360, 84); txt(520, 424, "MongoDB", 17, "700"); txt(520, 442, "catalogue produits", 12, "400", "#666")
logo("minio", 665, 360, 64); logo("delta", 735, 360, 64)
txt(700, 424, "MinIO + Delta Lake", 17, "700"); txt(700, 442, "data lake en 4 zones", 12, "400", "#666")
curve("M 612,240 Q 590,312 410,320", "résultats (upserts)", 468, 272)
curve("M 665,232 Q 700,270 700,312", "archive", 745, 272)
# JSON -> lien vers lake visuel : flèche JSON vers Postgres (courbe)
# ---------- 3. back-end
curve("M 340,462 V 508", None, both=True)
curve("M 520,462 V 508", None, both=True)
logo("fastapi", 340, 570, 76); txt(340, 628, "FastAPI", 17, "700"); txt(340, 646, "6 services REST", 12, "400", "#666")
logo("graphql", 520, 570, 70); txt(520, 628, "GraphQL", 17, "700"); txt(520, 646, "catalogue", 12, "400", "#666")
logo("nginx", 700, 570, 96); txt(700, 628, "API Gateway", 17, "700"); txt(700, 646, "JWT, limite de débit", 12, "400", "#666")
curve("M 395,568 H 470", None, both=True)
curve("M 565,568 H 640", None, both=True)
# observabilité
add('<rect x="880" y="508" width="250" height="150" rx="8" fill="none" stroke="#999" stroke-width="1.3" stroke-dasharray="6 4"/>')
txt(1005, 530, "Observabilité", 15, "700", "#555", serif=True, italic=True)
logo("prometheus", 925, 580, 52); logo("grafana", 1005, 580, 52); logo("opentelemetry", 1085, 580, 52)
txt(925, 624, "Prometheus", 11.5, "600", "#444"); txt(1005, 624, "Grafana", 11.5, "600", "#444"); txt(1085, 624, "OpenTelemetry", 11.5, "600", "#444")
curve("M 800,575 H 880", "métriques", 840, 560)
txt(1005, 648, "1 commande = 1 trace", 11.5, "400", "#777", italic=True, serif=True)

# ---------- 4. front-end
curve("M 700,670 V 722", None, both=True)
# maquette de tableau de bord
X, Y, Wd, Ht = 470, 725, 460, 250
add(f'<rect x="{X}" y="{Y}" width="{Wd}" height="{Ht}" rx="6" fill="#fff" stroke="#bbb" stroke-width="1.2"/>')
add(f'<rect x="{X}" y="{Y}" width="{Wd}" height="26" rx="6" fill="#1e293b"/>')
txt(X+12, Y+18, "Market", 12, "700", "#fff", "start")
for i, t in enumerate(["Vue d'ensemble", "Commandes", "Catalogue", "Logistique", "Observabilité"]):
    txt(X+100+i*72, Y+18, t, 8.5, "400", "#cbd5e1", "start")
tiles = [("Commandes", "126"), ("CA", "8 450"), ("Panier moyen", "67"), ("Ruptures", "2 %")]
for i, (a, b) in enumerate(tiles):
    tx = X + 12 + i * 112
    add(f'<rect x="{tx}" y="{Y+36}" width="104" height="44" rx="4" fill="#f1f5f9"/>')
    txt(tx+8, Y+52, a, 9, "400", "#64748b", "start"); txt(tx+8, Y+72, b, 17, "700", "#0f172a", "start")
# histogramme horaire
add(f'<rect x="{X+12}" y="{Y+90}" width="250" height="100" rx="4" fill="#f8fafc" stroke="#e2e8f0"/>')
hs = [20, 28, 24, 36, 48, 42, 58, 66, 52, 44, 60, 72]
for i, hh in enumerate(hs):
    add(f'<rect x="{X+24+i*19}" y="{Y+182-hh}" width="13" height="{hh}" fill="#3b82f6"/>')
txt(X+18, Y+104, "Commandes par heure", 9, "600", "#475569", "start")
# donut
add(f'<circle cx="{X+330}" cy="{Y+140}" r="34" fill="none" stroke="#e2e8f0" stroke-width="14"/>')
add(f'<circle cx="{X+330}" cy="{Y+140}" r="34" fill="none" stroke="#10b981" stroke-width="14" stroke-dasharray="130 214" transform="rotate(-90 {X+330} {Y+140})"/>')
add(f'<circle cx="{X+330}" cy="{Y+140}" r="34" fill="none" stroke="#f59e0b" stroke-width="14" stroke-dasharray="50 214" stroke-dashoffset="-130" transform="rotate(-90 {X+330} {Y+140})"/>')
txt(X+330, Y+104, "Entrepôts", 9, "600", "#475569")
# alertes
add(f'<rect x="{X+12}" y="{Y+198}" width="{Wd-24}" height="40" rx="4" fill="#fef2f2" stroke="#fecaca"/>')
txt(X+22, Y+214, "Alerte : rupture proche", 10, "700", "#b91c1c", "start")
txt(X+22, Y+229, "Alerte : entrepôt au-dessus de 90 %", 10, "400", "#7f1d1d", "start")
txt(X+Wd/2, Y+Ht+18, "maquette de l'interface web", 12, "400", "#777", italic=True, serif=True)
# logos front
logo("html5", 260, 770, 56); logo("css3", 330, 770, 56); logo("javascript", 400, 770, 56)
txt(260, 815, "HTML5", 11.5, "600", "#444"); txt(330, 815, "CSS3", 11.5, "600", "#444"); txt(400, 815, "JavaScript", 11.5, "600", "#444")
curve("M 435,800 Q 450,840 470,850", None)
# carte (Leaflet) : épingle dessinée
add('<g transform="translate(985,745)"><path d="M0,0 C-26,0 -40,20 -40,40 C-40,66 0,104 0,104 C0,104 40,66 40,40 C40,20 26,0 0,0 Z" fill="#2d8f4e" stroke="#1d6b38" stroke-width="2"/><circle cx="0" cy="40" r="14" fill="#fff"/></g>')
txt(985, 872, "Leaflet", 15, "700"); txt(985, 890, "carte des sites", 12, "400", "#666")
curve("M 930,830 Q 950,830 962,826", None)

# ---------- titre et légende
txt(W/2, 1040, "Market data storytelling dashboard", 22, "700", "#111", serif=True)
txt(W/2, 1068, ["Architecture du tableau de bord Market : un pipeline de streaming qui agrège les événements, un stockage relationnel, documents et lakehouse,", "un back-end de services avec gateway et observabilité, et une interface web de visualisation."], 13, "400", "#333", dy=18)
add("</svg>")
svg = "\n".join(o)
(HERE / "storytelling-architecture.svg").write_text(svg)
(HERE / "storytelling-architecture.html").write_text(
    '<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><title>Market storytelling dashboard</title>'
    '<style>@page{size:A4 portrait;margin:0}body{margin:0;background:#fff}svg{width:100%;max-width:1200px;height:auto;display:block;margin:0 auto}</style>'
    f'</head><body>{svg}</body></html>')
print("ok")
