# Architecture de la plateforme Market

Chaque élément est marqué **construit et testé** ou **prévu**. Les décisions sont dans `docs/adr/` (ADR-001 à ADR-006) et les mesures dans `docs/performance.md`.

## Vue d'ensemble

```
 clients / équipe Market ──▶ Gateway NGINX :8000 (JWT, 401, limite de débit)
                                   │
        ┌───────────┬──────────────┼───────────────┬──────────────┬────────────┬────────────┐
        ▼           ▼              ▼               ▼              ▼            ▼            ▼
      Auth       Catalog         Orders           Stock        Dashboard    Tracking   (Payment, interne)
     (REST)     (GraphQL)        (REST)           (REST)         (REST)     (REST, public)   (REST)
        │           │              │ ▲              │              │              │
        ▼           ▼              │ │ appelle      ▼              ▼              ▼
   PG: auth     MongoDB     PG: orders │ Catalog, Stock,   PG: inventory   PG: analytics   PG: payments
                                       │ Payment (saga)    (lots, sites)   (résultats Spark)
                                       ▼
          Kafka (3 partitions chacun) : orders.events · clicks.events (Tracking) · stock.events (Stock) · deliveries.events (Orders)
                                 │                │
                                 ▼                ▼
                     Spark Structured        Spark batch + streaming "availableNow"
                     Streaming, 4 requêtes :         │
                     commandes, trafic, visites      ▼
                     (fenêtre de session), stock
                                 │          Data lake MinIO (Delta) :
                                 ▼          raw → staging → curated → consumption (+ quarantine)
                     PG analytics (kpi, alertes,   sources : PostgreSQL, API catalogue, Kafka, fichiers Instacart
                     retard du pipeline)

 Supervision : Prometheus (/metrics, règles d'alerte) → Grafana (état des services, latence, erreurs, flux Spark) · traces OpenTelemetry → Jaeger
 Interface web : http://localhost:8000/app/ (servie par le gateway, appelle les mêmes API)
```

## Composants

| Composant | Rôle | Techno | État |
|---|---|---|---|
| Gateway | entrée unique, JWT (401), limite de débit | NGINX | construit et testé |
| Auth | connexion, JWT 15 min, inscription client, utilisateurs et rôles | FastAPI, bcrypt | construit et testé |
| Catalog | produits, remises, offres anti-gaspillage, disponibilité par magasin | FastAPI + Strawberry (GraphQL), MongoDB | construit et testé |
| Orders | commandes, saga, idempotence, étapes de livraison, publication Kafka | FastAPI, PostgreSQL (pool) | construit et testé (28 tests) |
| Stock | lots, FEFO, sites géolocalisés, lots à risque, don et transfert | FastAPI, PostgreSQL | construit et testé |
| Payment | encaissement, refus au-delà de 200 € (service interne) | FastAPI, PostgreSQL | construit et testé |
| Dashboard | chiffres de la vue d'ensemble (ventes, trafic, paniers abandonnés, remplissage en direct) | FastAPI, PostgreSQL `analytics` | construit et testé |
| Tracking | événements du site (public) vers `clicks.events` | FastAPI, Kafka | construit et testé |
| Kafka | événements de commande, de navigation, de stock et de livraison (4 topics) | Kafka 3.9 (KRaft) | construit et testé |
| Job de streaming | 4 requêtes : KPIs par minute, trafic, paniers abandonnés, remplissage des sites ; alertes ; indicateurs du flux | Spark 3.5 Structured Streaming | construit et testé |
| Data lake | 4 zones + quarantaine, Delta, qualité, catalogue | Spark, Delta Lake 3.2, MinIO | construit et testé |
| Prometheus, Grafana | métriques, règles d'alerte, tableau de bord | Prometheus, Grafana 13 | construit et testé |
| Réplica PostgreSQL | copie en lecture seule, réplication en continu, exercice de bascule | PostgreSQL 16 (hot standby) | construit et testé |
| Traces | une commande = une trace à travers orders, catalog, stock, payment et la base | OpenTelemetry, Jaeger | construit et testé |
| Interface web | boutique publique, compte client, 7 onglets équipe, carte des sites | HTML/JS servi par le gateway (`/app/`), Leaflet | construit et testé (31 vérifications navigateur) |

## Données
* PostgreSQL : un serveur, un schéma et un rôle SQL par service (`orders`, `inventory`, `payments`, `auth`, `analytics`). Aucune clé étrangère entre services.
  Rôle `lake_reader` en lecture seule (sans accès à `auth`) pour le lake.
* MongoDB : collection `catalog`, attributs libres par catégorie, 251 produits (241 réels d'Open Food Facts + 6 produits de démonstration + produits de test archivés).
* Sources réelles : Open Food Facts (produits), Instacart (commandes, échantillon de 2 988 clients), API Adresse (coordonnées des rues). Générés : prix, durées de conservation, lots, dates limites.

Schémas détaillés (tables, clés, liens entre services, document MongoDB, zones du lac) : `docs/schemas/data-model.md`.
## Sécurité
Matrice complète des droits : `docs/security.md`. 401 au gateway (jeton absent ou invalide), 403 dans chaque service (rôle ou propriétaire). Six rôles : `admin`, `catalog_manager`, `analyst`, `logistics`, `service_account`, `customer`.
Mots de passe en bcrypt, secrets dans `.env`. Le catalogue se lit sans compte. Les e-mails ne quittent pas PostgreSQL : le lake et Kafka n'ont qu'un pseudonyme (hash avec clé secrète).

## Résilience et mise à l'échelle
Timeout, 2 nouvelles tentatives, circuit breaker, bulkhead avec attente courte, idempotence, saga avec compensation. Services sans état : `make scale-demo` en lance 3 copies derrière le gateway
(requêtes réparties, une instance arrêtée sans échec). Kafka à 3 partitions, checkpoint Spark sur volume. Réplica PostgreSQL en lecture seule (`make replica`), à environ 200 ms du primaire. Exercice de bascule (`make failover-demo`) : la copie est promue en 0,3 s sans perte. La bascule reste manuelle (pas de Patroni) : c'est la limite à connaître.

## Démarrer
Voir `README.md` et `docs/DEMO.md`.
