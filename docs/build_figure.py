#!/usr/bin/env python3
"""Architecture Market dans le style « figure de publication » :
noir = composants principaux, orange = services et tâches internes, bleu = données et sources externes.
Sortie : docs/figure-architecture.(svg|html)"""
import pathlib

HERE = pathlib.Path(__file__).parent
W, H = 1400, 930
BLK, ORG, BLU, ARW = "#111111", "#f08a1c", "#2a9de0", "#1f5fbf"
o = []
def add(s): o.append(s)
def esc(t): return t.replace("&", "&amp;").replace("<", "&lt;")

def txt(x, y, t, size=15, weight="400", fill=BLK, anchor="middle", rot=None, dy=17):
    lines = t if isinstance(t, list) else [t]
    for i, l in enumerate(lines):
        tr = f' transform="rotate({rot} {x} {y})"' if rot else ""
        add(f'<text x="{x}" y="{y+i*dy}" font-size="{size}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}"{tr}>{esc(l)}</text>')

def box(x, y, w, h, title, sub=None, color=BLK, sw=1.6, rx=4, tsize=15):
    add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="#fff" stroke="{color}" stroke-width="{sw}"/>')
    if sub:
        txt(x + w/2, y + h/2 - 2, title, tsize, "700"); txt(x + w/2, y + h/2 + 16, sub, 11.5, "400", "#555")
    else:
        txt(x + w/2, y + h/2 + 5, title, tsize, "700")

def arrow(pts, label=None, lx=None, ly=None, rot=None, both=False, anchor="middle", dashed=False):
    d = "M" + " L".join(f"{a},{b}" for a, b in pts)
    ms = ' marker-start="url(#ah)"' if both else ""
    da = ' stroke-dasharray="5 4"' if dashed else ""
    add(f'<path d="{d}" fill="none" stroke="{ARW}" stroke-width="1.3"{da} marker-end="url(#ah)"{ms}/>')
    if label:
        txt(lx, ly, label, 12.5, "400", ARW, anchor, rot, dy=15)

add(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="Helvetica Neue, Helvetica, Arial, sans-serif">')
add(f'<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{ARW}"/></marker></defs>')
add(f'<rect width="{W}" height="{H}" fill="#fff"/>')
add(f'<rect x="20" y="15" width="{W-40}" height="{H-100}" fill="#fff" stroke="#bbb" stroke-width="1"/>')

# ---- haut : configuration, interface, gateway, supervision
box(130, 40, 250, 56, "Configuration", "contrats d'API, rôles, secrets", BLK)
box(450, 40, 210, 56, "Interface web", "boutique et tableau de bord", BLK)
arrow([(380, 68), (450, 68)], "contrats", 415, 58)
box(450, 130, 210, 52, "API Gateway", "JWT, limite de débit", BLK)
arrow([(555, 96), (555, 130)], "requêtes", 600, 118)
arrow([(555, 182), (555, 215)], "route /v1", 600, 204)
arrow([(300, 96), (300, 215)], "référence", 335, 160)
box(900, 40, 250, 56, "Supervision", "métriques, traces, alertes", BLK)
arrow([(740, 215), (740, 68), (900, 68)], "métriques et traces", 820, 58)

# ---- conteneur central
add(f'<rect x="250" y="215" width="520" height="395" rx="42" fill="none" stroke="{BLK}" stroke-width="1.6"/>')
txt(510, 247, "Plateforme de services", 17, "700")
svc = [("Authentification", "JWT, rôles"), ("Catalogue", "GraphQL"), ("Commandes", "orchestre la saga"), ("Stock", "lots, dates limites"),
       ("Paiement", "refus au-dessus de 200 EUR"), ("Tableau de bord", "chiffres et alertes"), ("Suivi des clics", "événements du site")]
for i, (t, s) in enumerate(svc):
    cx = 280 + (i % 2) * 235; cy = 268 + (i // 2) * 76
    box(cx, cy, 210, 58, t, s, ORG, 1.8, rx=3)
txt(515 + 0, 526 + 60, "Chaque service possède ses données :", 11.5, "400", "#555", dy=14)
txt(515 + 0, 526 + 75, "un schéma et un rôle SQL par service", 11.5, "400", "#555", dy=14)

# ---- collections de données (bleu) à droite
box(900, 220, 250, 60, "Base relationnelle", "commandes, stock, paiements", BLU, 1.8, rx=8)
box(900, 310, 250, 60, "Base documents", "catalogue (attributs libres)", BLU, 1.8, rx=8)
box(900, 400, 250, 60, "Bus d'événements", "commandes, clics, stock, livraisons", BLU, 1.8, rx=8)
arrow([(900, 250), (770, 250)], "données", 835, 242, both=True)
arrow([(900, 340), (770, 340)], "données", 835, 332, both=True)
arrow([(770, 430), (900, 430)], "événements", 835, 422)

# ---- temps réel
box(900, 520, 250, 56, "Traitement temps réel", "fenêtres d'une minute, alertes", ORG, 1.8, rx=3)
arrow([(1025, 460), (1025, 520)], "flux", 1050, 495)
arrow([(1150, 548), (1210, 548), (1210, 250), (1150, 250)], None)
txt(1222, 395, ["chiffres du", "jour, alertes"], 12.5, "400", ARW, "start", dy=15)
box(900, 640, 250, 64, "Data lake", "4 zones : brute, nettoyage, propre, prête BI", BLU, 1.8, rx=8)
arrow([(1025, 576), (1025, 640)], "archive", 1055, 615, dashed=True)
box(900, 770, 250, 50, "Analystes, BI", None, BLK)
arrow([(1025, 704), (1025, 770)], "lecture", 1055, 742)
arrow([(770, 360), (845, 360), (845, 672), (900, 672)], None, dashed=True)
txt(780, 600, ["copie des", "données"], 12, "400", ARW, "start", dy=14)

# ---- saga (losange)
box(330, 660, 230, 50, "Saga de commande", None, BLK)
arrow([(445, 660), (445, 610)], "utilise", 480, 640)
add(f'<polygon points="200,645 240,685 200,725 160,685" fill="#fff" stroke="{BLK}" stroke-width="1.6"/>')
txt(200, 690, "?", 18, "700")
txt(145, 676, ["Paiement", "accepté ?"], 13, "400", BLK, "end", dy=16)
arrow([(330, 685), (240, 685)])
arrow([(200, 645), (200, 330), (250, 330)])
txt(188, 500, "non : le stock réservé est rendu", 12.5, "400", ARW, "middle", rot=-90)
arrow([(200, 725), (200, 800), (330, 800)])
box(330, 775, 230, 50, "Commande payée", "enregistrée et publiée", BLK)
txt(215, 792, "oui : enregistre", 12.5, "400", ARW, "start")

# ---- légende + légende de figure
add(f'<line x1="20" y1="{H-70}" x2="{W-20}" y2="{H-70}" stroke="#bbb"/>')
lx = 40
for color, label in [(BLK, "composants principaux"), (ORG, "services et tâches internes"), (BLU, "données et flux externes")]:
    add(f'<rect x="{lx}" y="{H-58}" width="22" height="14" rx="3" fill="#fff" stroke="{color}" stroke-width="1.8"/>')
    txt(lx + 30, H-47, label, 12.5, "400", "#444", "start"); lx += 250
txt(40, H-18, "Figure 1. Architecture de la plateforme Market : services indépendants, données séparées, flux d'événements et data lake.", 15, "400", BLK, "start")
add("</svg>")

svg = "\n".join(o)
(HERE / "figure-architecture.svg").write_text(svg)
(HERE / "figure-architecture.html").write_text(
    '<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><title>Market : figure</title>'
    '<style>@page{size:A4 landscape;margin:0}body{margin:0;background:#fff}svg{width:100%;height:auto;display:block}</style>'
    f'</head><body>{svg}</body></html>')
print("ok")
