# Market : plateforme data de bout en bout

Projet du Mastère Spécialisé Data & Generative AI Engineering. Plateforme pour un e-commerçant fictif (Market) : bases SQL et NoSQL, microservices REST et GraphQL,
temps réel Kafka et Spark, data lake Delta, supervision, et un module anti-gaspillage.

Documentation : [architecture](docs/ARCHITECTURE.md) · [mesures de performance](docs/performance.md) · [déroulé de la démonstration](docs/DEMO.md) ·
[dossier technique](docs/dossier/dossier-technique.pdf) · [ADR](docs/adr) · [contrats d'API](docs/contracts.md) · [fiches des services](docs/services) · [catalogue de données](docs/lake/data_catalog.md)

## Démarrage

Prérequis : Docker Desktop et Python 3.9 ou plus récent. Pour les commandes réelles : les fichiers Instacart de Kaggle dans `~/Downloads/archive-2` (ou `INSTACART_DIR`).

```bash
make all
```

Une seule commande, depuis un clone neuf : crée le `.env` à partir de `.env.example`, construit et démarre les conteneurs, charge les données de démonstration,
crée le topic Kafka, démarre le job Spark et la réplica PostgreSQL, charge les magasins (API Adresse) et les produits réels (Open Food Facts), prépare l'échantillon
Instacart, remplit le data lake, puis vérifie le tout. Environ 7 minutes, et elle peut être relancée sans rien dupliquer (testé depuis un clone vide).
Ensuite : `make replay` pour faire passer une journée de commandes réelles dans Kafka et Spark.

Les commandes utiles : `make help`. Tests : `make contract-test`, `python3 tests/e2e/smoke.py`, `python3 tests/e2e/concurrency.py`, tests unitaires dans `services/*/tests`.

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
