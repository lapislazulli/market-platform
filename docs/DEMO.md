# Déroulé de la démonstration (environ 20 minutes)

## Avant de commencer (une seule fois)

```bash
make all          # tout, depuis un clone neuf (environ 15 min la première fois) ; peut être relancé sans risque
make docs-up      # facultatif : pages Swagger et GraphiQL sur les ports 8101 à 8106
python3 loaders/cache_images.py   # photos produits, si le serveur d'Open Food Facts répond
```

Onglets à ouvrir : **l'application http://localhost:8000/app/**, Grafana http://localhost:3000 (admin / admin, tableau « Market - platform health »), Prometheus http://localhost:9090,
MinIO http://localhost:9001 (identifiants dans `.env`), Mongo Express http://localhost:8081, DBeaver connecté à PostgreSQL.
Pour les pages Swagger : `make docs-up` (ports 8101 à 8106).

```bash
export G=http://localhost:8000
ADMIN=$(make -s token EMAIL=admin@market.test); ANALYST=$(make -s token EMAIL=analyst@market.test)
```

## 0. L'application (3 min)
http://localhost:8000/app/ : boutique sans connexion (produits réels, recherche, offres anti-gaspi autour de Paris / Lyon / Marseille, « où le trouver »),
inscription client et commande (prix remisé recalculé par le serveur), « Mes commandes ». Puis `analyst@market.test` : vue d'ensemble en direct (rafraîchie toutes les 5 s),
carte des sites dans Logistique. Puis `logistics@market.test` : bouton « Donner » ou « Transférer » dans Anti-gaspillage.

## 1. Architecture et bases (3 min)
* `docs/ARCHITECTURE.md` : 7 microservices, un gateway, une base par service.
* DBeaver : les schémas `orders`, `inventory`, `payments`, `auth`, `analytics`. Isolation : `docker exec market-postgres psql -U orders_svc -d market -c "SELECT * FROM payments.payments;"` → *permission denied*.
* Mongo Express : deux produits avec des attributs différents (c'est l'argument du NoSQL, ADR-002). 31 formes d'attributs différentes sur les produits réels.
* `make explain` puis `docs/performance.md` : 14 ms → 0,17 ms avec un index ; pgbench 68 → 13 894 transactions/s.

## 2. API, sécurité, rôles (4 min)
```bash
curl -i $G/v1/orders                                                         # 401
curl -s -H "Authorization: Bearer $ANALYST" "$G/v1/orders?limit=2"           # 200
curl -s -o /dev/null -w "%{http_code}\n" -X POST $G/v1/orders -H "Authorization: Bearer $ANALYST" -H 'Content-Type: application/json' -H 'Idempotency-Key: x1' -d '{"customer":{"email":"a@b.test","full_name":"T"},"lines":[{"product_id":1,"qty":1}]}'   # 403
curl -s -X POST $G/v1/graphql -H 'Content-Type: application/json' -d '{"query":"{ products(search:\"yaourt\", limit:3) { name priceCents attributes } }"}'   # catalogue public, sans jeton
```
* Client : `python3 tests/e2e/smoke.py` montre l'inscription, ses propres commandes (403 sur celles d'un autre), la remise payée.
* GraphiQL http://localhost:8105/v1/graphql (après `make docs-up`) : requêtes de `docs/services/catalog.md`.

## 3. Résilience (3 min)
* `python3 tests/e2e/concurrency.py` : 80 acheteurs, 30 unités → 30 payées, 50 refusées proprement, aucune survente.
* `make scale-demo` : 3 copies d'Orders, une arrêtée pendant les requêtes, 0 échec.
* Circuit breaker : `docker stop market-stock`, passer 4 commandes (rejet en 0,04 s à la 4e), `docker start market-stock`.
* Grafana : le service arrêté passe à DOWN et l'alerte `ServiceDown` se déclenche en 2 à 5 s.
* Jaeger http://localhost:16686 (service `orders`) : une commande traverse orders, catalog, stock et payment.
* Base : `make replica` puis `make failover-demo` (copie promue en 0,3 s, aucune commande perdue).

## 4. Temps réel (5 min)
```bash
make replay        # une journée réelle Instacart en 6 minutes, avec 8 paiements refusés au milieu
```
Le rejeu envoie aussi les visites du site (`clicks.events`) et un panier abandonné pour 4 commandes.
Pendant ce temps, dans Grafana : commandes par minute (Spark), retard de lecture par requête, alertes métier (`payment_failures`, `order_spike`, `abandoned_carts`),
puis une ligne par rôle (admin, service_account, logistics, analyst, catalog_manager) avec ses indicateurs.
Dans l'onglet Vue d'ensemble de l'application : trafic, conversion, paniers abandonnés et remplissage des sites en direct.
Livraison : en `logistics`, `POST /v1/orders/{ref}/status` avec `preparing`, puis `shipped`, puis `delivered` ; sauter une étape donne 409.
Puis la panne volontaire :
```bash
docker stop market-streaming          # passer quelques commandes avec le script, ou make replay dans un autre terminal
docker start market-streaming         # rattrapage en une dizaine de secondes, mêmes totaux
```
Rapprochement : `docker exec market-postgres psql -U market_admin -d market -c "SELECT sum(orders), sum(revenue_cents) FROM analytics.kpi_minute"`
doit correspondre à `SELECT count(*) ... FROM orders.orders` pour la même période. API : `curl -H "Authorization: Bearer $ANALYST" $G/v1/dashboard/summary`.

## 5. Data lake (4 min)
* MinIO : bucket `market-lake`, dossiers `raw`, `staging`, `curated`, `quarantine`, `consumption`.
* `docs/lake/data_catalog.md` et `docs/lake/quality_report.md`.
* `make lake-demo` : lignes volontairement fausses mises en quarantaine, retour arrière (476 → 74 → 476), compaction (80 fichiers → 1).
* Données personnelles : colonnes de `raw/pg_customers` (e-mail) contre `staging/customers` (pseudonyme seul).

## 6. Anti-gaspillage et géolocalisation (2 min)
```bash
curl -s -H "Authorization: Bearer $ADMIN" "$G/v1/inventory/at-risk?days=3&limit=5"
curl -s -X POST $G/v1/graphql -H 'Content-Type: application/json' -d '{"query":"{ antiWasteOffers(lat: 48.8566, lon: 2.3522, radiusKm: 15, limit: 3) { name store distanceKm daysLeft priceCents offerPriceCents } }"}'
```

## Ce qu'il faut dire avec franchise
* Les prix, durées de conservation, dates limites et quantités sont générés. Les produits (Open Food Facts), les commandes (Instacart) et les coordonnées des rues sont réels.
* Le jeu Instacart est un échantillon de 2 988 clients, rejoué en temps accéléré (une journée en 6 minutes).
* La bascule de la base est manuelle (pas de Patroni). Les photos produits n'apparaissent qu'une fois copiées (`python3 loaders/cache_images.py`).
* La publication Kafka est « au mieux » (pas d'outbox), voir ADR-004.
* L'image MinIO est une version Bitnami ancienne (l'image officielle n'est plus publiée).
