# Market : plateforme data de bout en bout

Projet du Mastère Spécialisé Data & Generative AI Engineering. Plateforme pour un e-commerçant fictif (Market) : bases SQL et NoSQL, microservices REST et GraphQL,
temps réel Kafka et Spark, data lake Delta, supervision, et un module anti-gaspillage.

Documentation : [architecture](docs/ARCHITECTURE.md) · [mesures de performance](docs/performance.md) · [déroulé de la démonstration](docs/DEMO.md) ·
[ADR](docs/adr) · [contrats d'API](docs/contracts.md) · [fiches des services](docs/services) · [catalogue de données](docs/lake/data_catalog.md)

## Démarrage

Prérequis : Docker Desktop, Python 3.9 ou plus récent (pour les scripts de chargement).

```bash
cp .env.example .env     # puis changer les mots de passe
make up                  # bases, Kafka, MinIO, Prometheus, Grafana, microservices, gateway
make streaming           # topic Kafka et job Spark
python3 loaders/load_stores.py && python3 loaders/load_openfoodfacts.py     # magasins et produits réels (environ 5 min)
python3 loaders/instacart_sample.py   # échantillon des commandes Instacart (fichiers Kaggle dans ~/Downloads/archive-2, ou INSTACART_DIR)
make lake                # data lake : raw, staging, curated, consumption
make replica             # réplica PostgreSQL en lecture seule
python3 loaders/cache_images.py   # photos produits (à relancer si le serveur d'Open Food Facts ne répond pas)
```

Les commandes utiles : `make help`. Tests : `python3 tests/e2e/smoke.py` (plateforme démarrée), `python3 tests/e2e/concurrency.py`,
tests unitaires dans `services/*/tests`.

## Adresses

| Service | URL |
|---|---|
| Application web | http://localhost:8000/app/ |
| Gateway (API) | http://localhost:8000 |
| Jaeger (traces) | http://localhost:16686 |
| Grafana | http://localhost:3000 (admin / admin) |
| Prometheus | http://localhost:9090 |
| MinIO | http://localhost:9001 |
| Mongo Express | http://localhost:8081 |
| Pages Swagger et GraphiQL (`make docs-up`) | http://localhost:8101 à 8106 |

Comptes de démonstration : `admin@`, `catalog@`, `analyst@`, `logistics@`, `customer@market.test` (mot de passe : `DEMO_PASSWORD` du `.env`).

## Organisation du dépôt

```
contracts/         contrats OpenAPI 3.1 et GraphQL (référence des API)
services/          auth, catalog, orders, stock, payment, dashboard (+ code commun)
streaming/spark/   job Spark Structured Streaming (Kafka vers PostgreSQL)
lakehouse/         pipeline du data lake, retour arrière, compaction
loaders/           chargement des données réelles, rejeu Instacart, test de charge
volet1-storage/    scripts SQL et MongoDB, sauvegarde et restauration
observability/     règles Prometheus, tableau Grafana
infra/gateway/     configuration NGINX
tests/e2e/         tests de bout en bout et de concurrence
docs/              ADR, architecture, mesures, fiches
```

## Limites connues
Bascule de la base manuelle (la réplica existe). Prix, durées de conservation et dates limites sont générés.
L'image MinIO utilisée est une version Bitnami ancienne. Voir `docs/DEMO.md` pour la liste complète.
