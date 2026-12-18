#!/usr/bin/env python3
"""Génère deux diapositives autonomes :
  docs/architecture-simple.(svg|html)  schéma d'architecture sans nom de technologie
  docs/tech-stack.(svg|html)           stack technique avec logos, séparée
"""
import base64, pathlib

HERE = pathlib.Path(__file__).parent
LOGOS = HERE / "logos"

def esc(t): return t.replace("&", "&amp;").replace("<", "&lt;")

def logo_uri(name):
    if name == "delta":
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><polygon points="50,8 94,88 6,88" fill="#00ADD4"/>'
               '<polygon points="50,34 74,78 26,78" fill="#fff"/></svg>')
        return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()
    p = LOGOS / f"{name}.svg"
    if p.exists():
        raw = p.read_text()
        if name == "minio":
            raw = raw.replace("<svg ", '<svg fill="#C72C48" ', 1)
        return "data:image/svg+xml;base64," + base64.b64encode(raw.encode()).decode()
    return "data:image/png;base64," + base64.b64encode((LOGOS / f"{name}.png").read_bytes()).decode()

class Slide:
    def __init__(self, w, h):
        self.w, self.h, self.o = w, h, []
        self.add(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" font-family="Helvetica Neue, Helvetica, Arial, sans-serif">')
        self.add('<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse">'
                 '<path d="M0,0 L10,5 L0,10 z" fill="#111"/></marker></defs>')
        self.add(f'<rect width="{w}" height="{h}" fill="#fff"/>')
    def add(self, s): self.o.append(s)
    def text(self, x, y, t, size=14, weight="400", fill="#111", anchor="start", italic=False, serif=False, dy=18):
        lines = t if isinstance(t, list) else [t]
        fam = ' font-family="Georgia, Times New Roman, serif"' if serif else ""
        st = ' font-style="italic"' if italic else ""
        for i, l in enumerate(lines):
            self.add(f'<text x="{x}" y="{y+i*dy}" font-size="{size}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}"{fam}{st}>{esc(l)}</text>')
    def box(self, x, y, w, h, title, sub=None, fill="#fff", stroke="#111", dashed=False, tsize=16):
        d = ' stroke-dasharray="6 4"' if dashed else ""
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="1.8"{d}/>')
        cy = y + h / 2
        if sub:
            self.text(x + w/2, cy - 4, title, size=tsize, weight="700", anchor="middle")
            self.text(x + w/2, cy + 16, sub, size=12.5, fill="#444", anchor="middle", dy=15)
        else:
            self.text(x + w/2, cy + 5, title, size=tsize, weight="700", anchor="middle")
    def arrow(self, pts, label=None, lx=None, ly=None, dashed=False, anchor="middle"):
        d = "M" + " L".join(f"{x},{y}" for x, y in pts)
        da = ' stroke-dasharray="7 5"' if dashed else ""
        self.add(f'<path d="{d}" fill="none" stroke="#111" stroke-width="2"{da} marker-end="url(#ah)"/>')
        if label:
            tw = len(label) * 6.6 + 10
            x0 = lx - tw/2 if anchor == "middle" else lx - 4
            self.add(f'<rect x="{x0}" y="{ly-12}" width="{tw}" height="17" fill="#fff"/>')
            self.text(lx, ly + 1, label, size=12, weight="600", fill="#222", anchor=anchor)
    def logo(self, name, x, y, s): self.add(f'<image href="{logo_uri(name)}" x="{x}" y="{y}" width="{s}" height="{s}" preserveAspectRatio="xMidYMid meet"/>')
    def save(self, base, title):
        self.add("</svg>")
        svg = "\n".join(self.o)
        (HERE / f"{base}.svg").write_text(svg)
        (HERE / f"{base}.html").write_text(
            f'<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><title>{title}</title>'
            '<style>@page{size:A4 landscape;margin:0}body{margin:0;background:#fff}svg{width:100%;height:auto;display:block}</style>'
            f'</head><body>{svg}</body></html>')

# couleurs sobres
BLUE, GREEN, ORANGE, TEAL, GREY = "#e3eefb", "#e4f3e8", "#fdeedc", "#e0f3f5", "#f1f1f1"

# =================================================================== 1. ARCHITECTURE SIMPLE
s = Slide(1600, 940)
s.text(40, 52, "Architecture de la plateforme Market", size=30, weight="700")
s.text(40, 80, "Flux des données, de l'utilisateur jusqu'à l'analyse. Les technologies sont présentées sur la diapositive suivante.", size=15, fill="#555")

def rowlabel(y, t):
    s.text(40, y, t, size=19, italic=True, serif=True, weight="700", fill="#222", dy=22)

# rangées
rowlabel(150, ["Utilisateurs"])
rowlabel(262, ["Point d'entrée"])
rowlabel(378, ["Services", "métier"])
rowlabel(528, ["Stockage", "et événements"])
rowlabel(690, ["Traitement", "et analyse"])

# R1 utilisateurs
s.box(260, 112, 300, 70, "Équipe Market", "tableau de bord, 5 onglets", "#fff")
s.box(600, 112, 300, 70, "Clients", "boutique en ligne", "#fff")
s.arrow([(410, 182), (410, 232)])
s.arrow([(750, 182), (750, 232)])
# R2 gateway
s.box(260, 232, 640, 62, "API Gateway", "authentification (JWT), limite de débit, point d'entrée unique", BLUE)
s.arrow([(580, 294), (580, 340)], "requêtes /v1", 650, 322)
# R3 services
svc = [("Authentification", ""), ("Catalogue", "GraphQL"), ("Commandes", "orchestre"), ("Stock", ""), ("Paiement", ""), ("Tableau de bord", ""), ("Suivi des clics", "")]
sx = 260; sw = 118; gap = 12
s.add(f'<rect x="250" y="340" width="{7*sw+6*gap+20}" height="102" rx="10" fill="none" stroke="#2f6db5" stroke-width="1.6" stroke-dasharray="7 5"/>')
for i, (t, sub) in enumerate(svc):
    s.box(sx + i*(sw+gap), 366, sw, 62, t, sub or None, BLUE, tsize=13)
s.text(262, 358, "7 microservices, chacun avec ses propres données", size=12, weight="700", fill="#2f6db5")

# R4 stockage
s.box(260, 500, 290, 82, "Base documents", "catalogue produits (attributs libres)", GREEN)
s.box(590, 500, 330, 82, "Base relationnelle", "commandes, stock, paiements, comptes", GREEN)
s.box(960, 500, 290, 82, "Bus d'événements", "commandes, clics, stock, livraisons", ORANGE)
s.arrow([(405, 442), (405, 500)], None)
s.arrow([(755, 442), (755, 500)], "lecture / écriture", 755, 475)
s.arrow([(1105, 442), (1105, 500)], "événements", 1105, 475)

# R5 temps réel + lake
s.box(960, 660, 290, 90, "Traitement temps réel", "fenêtres d'une minute, alertes", ORANGE)
s.arrow([(1105, 582), (1105, 660)], "lecture du flux", 1105, 625)
s.arrow([(960, 690), (930, 690), (930, 541), (920, 541)], None)
s.text(938, 604, ["chiffres", "du jour,", "alertes"], size=11.5, weight="600", fill="#222", dy=14)

s.add('<rect x="250" y="640" width="640" height="130" rx="10" fill="none" stroke="#1f8a99" stroke-width="1.6" stroke-dasharray="7 5"/>')
s.text(262, 660, "Data lake : 4 zones", size=12, weight="700", fill="#1f8a99")
zn = [("Brute", "données telles quelles"), ("Nettoyage", "e-mail pseudonymisé"), ("Propre", "qualité validée"), ("Prête BI", "agrégats")]
zx = 262
for i, (t, sb) in enumerate(zn):
    s.box(zx + i*156, 676, 140, 72, t, sb, TEAL, tsize=14)
    if i < 3: s.arrow([(zx + i*156 + 140, 712), (zx + (i+1)*156, 712)])
s.arrow([(405, 582), (405, 640)], "copie des données", 405, 615, dashed=True)
s.arrow([(755, 582), (755, 640)], None, dashed=True)
s.arrow([(960, 725), (890, 725)], "archivage", 925, 765, dashed=True)
s.text(262, 790, "Lignes invalides mises de côté en quarantaine", size=11.5, fill="#555", italic=True)

# analystes
s.box(560, 830, 330, 60, "Analystes, marketing, logistique", None, "#fff", tsize=14)
s.arrow([(690, 770), (690, 830)], "lecture", 720, 805)

# supervision
s.add('<rect x="1330" y="232" width="236" height="538" rx="10" fill="#f6f6f6" stroke="#6b4fa0" stroke-width="1.6" stroke-dasharray="7 5"/>')
s.text(1348, 256, "Supervision", size=15, weight="700", fill="#6b4fa0")
for i, (t, sb) in enumerate([("Métriques", "santé des services"), ("Tableau de bord", "latence, erreurs, flux"), ("Traces", "suivre une commande"), ("Alertes", "service dégradé")]):
    s.box(1348, 276 + i*114, 200, 90, t, sb, "#fff", tsize=15)
s.arrow([(1250, 391), (1330, 391)], "métriques, traces", 1290, 378, dashed=True)

# bandeau propriétés
s.add('<line x1="40" y1="905" x2="1560" y2="905" stroke="#ddd"/>')
s.text(40, 928, "À retenir :  une seule entrée sécurisée  ·  chaque service possède ses données  ·  commande atomique avec annulation (saga)  ·  alertes en moins de 5 s  ·  lake en 4 zones", size=13.5, fill="#333", weight="600")
s.save("architecture-simple", "Market : architecture")

# =================================================================== 2. STACK TECHNIQUE
t = Slide(1600, 940)
t.text(40, 52, "Stack technique de la plateforme Market", size=30, weight="700")
t.text(40, 80, "Une technologie par besoin, avec la raison du choix.", size=15, fill="#555")

rows = [
    ("Services et API", [("python", "Python 3.12"), ("fastapi", "FastAPI"), ("graphql", "GraphQL")], "Contrats OpenAPI générés, validation des données, GraphQL pour le catalogue."),
    ("Gateway et sécurité", [("nginx", "NGINX"), ("text:JWT", "JWT"), ("text:RBAC", "6 rôles")], "Une entrée unique, jeton vérifié, limite de débit."),
    ("Bases de données", [("postgresql", "PostgreSQL 16"), ("mongodb", "MongoDB 7")], "Transactions fiables pour les commandes, schéma souple pour le catalogue."),
    ("Temps réel", [("apachekafka", "Kafka 3.9"), ("apachespark", "Spark Streaming 3.5")], "Flux d'événements, fenêtres, reprise après panne sans doublon."),
    ("Data lake", [("minio", "MinIO (S3)"), ("delta", "Delta Lake 3.2"), ("apachespark", "Spark batch")], "4 zones, retour à une version précédente, qualité contrôlée."),
    ("Observabilité", [("prometheus", "Prometheus"), ("grafana", "Grafana"), ("opentelemetry", "OpenTelemetry"), ("jaeger", "Jaeger")], "Métriques, tableau de bord, traces de bout en bout, alertes."),
    ("Déploiement et qualité", [("docker", "Docker Compose"), ("githubactions", "GitHub Actions"), ("text:make", "Make")], "Tout démarre avec une seule commande, tests à chaque commit."),
]
y0, rh = 110, 106
for i, (lab, items, why) in enumerate(rows):
    y = y0 + i * rh
    t.add(f'<line x1="40" y1="{y}" x2="1560" y2="{y}" stroke="#d9d9d9"/>')
    t.text(60, y + rh/2 + 6, lab, size=21, italic=True, serif=True, weight="700", fill="#222")
    x = 380
    for n, name in items:
        if n.startswith("text:"):
            t.add(f'<rect x="{x}" y="{y+16}" width="62" height="62" rx="12" fill="#f1f1f1" stroke="#9ca3af" stroke-width="1.5"/>')
            t.text(x + 31, y + 53, n[5:], size=14, weight="800", fill="#374151", anchor="middle")
        else:
            t.logo(n, x, y + 14, 66)
        t.text(x + 33, y + 98, name, size=12.5, weight="600", fill="#333", anchor="middle")
        x += 135
    t.text(900, y + rh/2 + 6, why, size=14, fill="#555", italic=True, serif=True)
t.add(f'<line x1="40" y1="{y0 + len(rows)*rh}" x2="1560" y2="{y0 + len(rows)*rh}" stroke="#d9d9d9"/>')
t.text(40, 928, "Détail des choix : docs/adr (ADR-001 à ADR-006)", size=12.5, fill="#777")
t.save("tech-stack", "Market : stack technique")
print("ok")
