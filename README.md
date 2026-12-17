# Market — Plateforme Data end-to-end

Plateforme data pour un acteur fictif du retail e-commerce (**Market**), développée dans le cadre du
Mastère Spécialisé *Data & Generative AI Engineering* (Bloc 1 — Fondations Techniques).

Le projet couvre quatre volets :

| Volet | Thème | Dossier |
|-------|-------|---------|
| 1 | Stockage des données (SQL & NoSQL) | `volet1-storage/` |
| 2 | Data Lake & Lakehouse | `lakehouse/` |
| 3 | Plateforme scalable & API (microservices) | `services/` |
| 4 | Traitement temps réel (Kafka + Spark) | `streaming/` |

La maquette d'interface cible est `market-dashboard-reactif.html` (à ouvrir dans un navigateur).
**Règle d'or du jury : tout ce qui s'affiche vient de vraies bases, de vraies API et d'un vrai flux
Kafka — aucun chiffre écrit à la main.**

---

## Démarrage rapide (une seule commande)

Prérequis : Docker + Docker Compose.

```bash
cp .env.example .env        # puis éditez les mots de passe
make up                     # ou : docker compose up -d
```

Ce qui démarre :

| Service | Port | Rôle |
|---------|------|------|
| PostgreSQL | 5432 | OLTP — schémas `orders`, `inventory`, `payments`, `auth` |
| MongoDB | 27017 | Catalogue produits (collection `catalog`) |
| Mongo Express | 8081 | UI MongoDB (dev) |
| Kafka (KRaft) | 9092 | Bus d'événements temps réel |
| Kafka UI | 8080 | UI du cluster Kafka |
| MinIO | 9000 / 9001 | Stockage objet pour le lakehouse (API / console) |
| Prometheus | 9090 | Métriques |
| Grafana | 3000 | Tableaux de bord d'observabilité |

Arrêt : `make down` (ajoutez `make clean` pour supprimer aussi les volumes de données).

---

## État d'avancement

- [x] Squelette du dépôt + `docker-compose` (infra complète)
- [x] **Volet 1** — schémas PostgreSQL (4 schémas + rôles), collection MongoDB, données de seed, ADR
- [x] Volet 3 (cœur) — 5 microservices + gateway NGINX + JWT/RBAC + saga + résilience (voir `docs/PROJECT_STATUS.md`)
- [ ] Volet 4 — Kafka + Spark Structured Streaming + cas d'usage temps réel
- [ ] Volet 2 — zones du data lake + Delta/Iceberg + qualité + catalogue
- [ ] Observabilité (Prometheus / Grafana / OpenTelemetry) + CI

---

## Volet 1 — Stockage des données

### PostgreSQL : un serveur, un schéma + un rôle SQL par service

Un seul serveur PostgreSQL héberge quatre schémas isolés. **Un service ne lit jamais les tables
d'un autre** : il a son propre rôle SQL qui n'a de droits que sur son schéma.

| Schéma | Service | Rôle SQL |
|--------|---------|----------|
| `orders` | Commandes | `orders_svc` |
| `inventory` | Stock | `inventory_svc` |
| `payments` | Paiement | `payments_svc` |
| `auth` | Authentification (bonus) | `auth_svc` |

Pas de clé étrangère **entre** schémas : `product_id` et `order_id` sont des liens que le **code**
des services doit vérifier (via les API).

### MongoDB : le catalogue (NoSQL)

Une collection `catalog`, un document par produit, avec un champ `attributes` **libre**
(caractéristiques variables selon la catégorie — un casque a `autonomie_h`, une chaussure a
`pointure`) et un champ `status` (`active` / `inactive` pour l'archivage). C'est la justification du
NoSQL : schéma souple impossible à modéliser proprement en SQL (voir ADR-002).

- **Validation de schéma** (`$jsonSchema`) : les champs fixes (`product_id`, `name`, `category`,
  `price_cents`, `status`) sont contrôlés ; `attributes` reste libre.
- **Index** : `product_id` unique, `category`, `status`, et un **index texte français** sur
  `name`/`description` (recherche produit).
- **Utilisateur applicatif** `catalog_svc` (droits `readWrite` sur cette base uniquement — même
  principe d'isolation que les rôles SQL).

Le lien avec PostgreSQL passe par `product_id` (unique, attribué par l'application, **sans clé
étrangère** : vérifié par le code).

### Charger / recharger le Volet 1

Les scripts d'init s'exécutent automatiquement au premier démarrage des conteneurs. Pour (re)jouer
manuellement :

```bash
make seed            # applique schémas + données de démonstration
make psql            # ouvre un shell psql
make mongosh         # ouvre un shell mongosh
make explain         # démos de requêtes EXPLAIN (avant/après index)
```

### Données : seed vs stream

- **Données de référence** (produits, commandes, entrepôts, utilisateurs/rôles) : fournies en seed,
  tirées des documents du projet. Aucune donnée publique à télécharger.
- **Données temps réel** (clics, commandes, paiements) : **générées** par un producteur Kafka
  (Volet 4), pas téléchargées.

---

## ADR (Architecture Decision Records)

Une fiche par décision d'architecture, dans `docs/adr/`. Au moins une par volet.

- [ADR-001 — PostgreSQL pour commandes/stock/paiement](docs/adr/ADR-001-postgresql-oltp.md)
- [ADR-002 — MongoDB pour le catalogue](docs/adr/ADR-002-mongodb-catalog.md)
- [ADR-003 — API REST + GraphQL, passerelle, JWT/RBAC, résilience](docs/adr/ADR-003-api-gateway-resilience.md)

---

## Structure du dépôt

```
infra/                 Configs d'infrastructure partagées
volet1-storage/        Volet 1 — PostgreSQL + MongoDB (schémas, seed, scripts)
services/              Volet 3 — microservices (orders, stock, payment, catalog, auth)
streaming/             Volet 4 — producteurs Kafka + jobs Spark
lakehouse/             Volet 2 — zones du lake + transformations
observability/         Prometheus + Grafana
docs/                  ADR + schémas d'architecture
docker-compose.yml     Toute la plateforme démarre d'ici
Makefile               Raccourcis (up, down, seed, psql, mongosh, ...)
.env.example           Modèle de variables d'environnement (jamais de secret commité)
```
