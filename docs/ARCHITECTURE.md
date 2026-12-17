# Architecture de la plateforme Market

Chaque élément est marqué **construit et testé** ou **prévu**. Les décisions sont dans `docs/adr/` (ADR-001 à ADR-006) et les mesures dans `docs/performance.md`.

## Vue d'ensemble

```
 clients / équipe Market ──▶ Gateway NGINX :8000 (JWT, 401, limite de débit)
                                   │
        ┌───────────┬──────────────┼───────────────┬──────────────┬────────────┐
        ▼           ▼              ▼               ▼              ▼            ▼
      Auth       Catalog         Orders           Stock        Dashboard    (Payment, interne)
     (REST)     (GraphQL)        (REST)           (REST)         (REST)          (REST)
        │           │              │ ▲              │              │              │
        ▼           ▼              │ │ appelle      ▼              ▼              ▼
   PG: auth     MongoDB     PG: orders │ Catalog, Stock,   PG: inventory   PG: analytics   PG: payments
                                       │ Payment (saga)    (lots, sites)   (résultats Spark)
                                       ▼
                              Kafka  orders.events (3 partitions)
                                 │                │
                                 ▼                ▼
                     Spark Structured        Spark batch + streaming "availableNow"
                     Streaming (1 min,               │
                     watermark, checkpoint)          ▼
                                 │          Data lake MinIO (Delta) :
                                 ▼          raw → staging → curated → consumption (+ quarantine)
                     PG analytics (kpi, alertes,   sources : PostgreSQL, API catalogue, Kafka, fichiers Instacart
                     retard du pipeline)

 Supervision : Prometheus (/metrics de chaque service, règles d'alerte) → Grafana (état des services, latence, erreurs, flux Spark)
```

## Composants

| Composant | Rôle | Techno | État |
|---|---|---|---|
| Gateway | entrée unique, JWT (401), limite de débit | NGINX | construit et testé |
| Auth | connexion, JWT 15 min, inscription client, utilisateurs et rôles | FastAPI, bcrypt | construit et testé |
| Catalog | produits, remises, offres anti-gaspillage, disponibilité par magasin | FastAPI + Strawberry (GraphQL), MongoDB | construit et testé |
| Orders | commandes, saga, idempotence, publication Kafka | FastAPI, PostgreSQL (pool) | construit et testé (23 tests) |
| Stock | lots, FEFO, sites géolocalisés, lots à risque, don et transfert | FastAPI, PostgreSQL | construit et testé |
| Payment | encaissement, refus au-delà de 200 € (service interne) | FastAPI, PostgreSQL | construit et testé |
| Dashboard | chiffres de la vue d'ensemble | FastAPI, PostgreSQL `analytics` | construit et testé |
| Kafka | événements de commande | Kafka 3.9 (KRaft) | construit et testé |
| Job de streaming | KPIs par minute, alertes, indicateurs du flux | Spark 3.5 Structured Streaming | construit et testé |
| Data lake | 4 zones + quarantaine, Delta, qualité, catalogue | Spark, Delta Lake 3.2, MinIO | construit et testé |
| Prometheus, Grafana | métriques, règles d'alerte, tableau de bord | Prometheus, Grafana 13 | construit et testé |
| Réplica PostgreSQL, traces OpenTelemetry | haute disponibilité de la base, traçage | | **prévu, non fait** |
| Interface web branchée aux API | la maquette du cours reste un exemple | | **prévu, non fait** |

## Données
* PostgreSQL : un serveur, un schéma et un rôle SQL par service (`orders`, `inventory`, `payments`, `auth`, `analytics`). Aucune clé étrangère entre services.
  Rôle `lake_reader` en lecture seule (sans accès à `auth`) pour le lake.
* MongoDB : collection `catalog`, attributs libres par catégorie, 251 produits (241 réels d'Open Food Facts + 6 produits de démonstration + produits de test archivés).
* Sources réelles : Open Food Facts (produits), Instacart (commandes, échantillon de 2 988 clients), API Adresse (coordonnées des rues). Générés : prix, durées de conservation, lots, dates limites.

## Sécurité
401 au gateway (jeton absent ou invalide), 403 dans chaque service (rôle ou propriétaire). Six rôles : `admin`, `catalog_manager`, `analyst`, `logistics`, `service_account`, `customer`.
Mots de passe en bcrypt, secrets dans `.env`. Le catalogue se lit sans compte. Les e-mails ne quittent pas PostgreSQL : le lake et Kafka n'ont qu'un pseudonyme (hash avec clé secrète).

## Résilience et mise à l'échelle
Timeout, 2 nouvelles tentatives, circuit breaker, bulkhead avec attente courte, idempotence, saga avec compensation. Services sans état : `make scale-demo` en lance 3 copies derrière le gateway
(requêtes réparties, une instance arrêtée sans échec). Kafka à 3 partitions, checkpoint Spark sur volume. Pas de réplica de base : c'est la limite de haute disponibilité à connaître.

## Démarrer
Voir `README.md` et `docs/DEMO.md`.
