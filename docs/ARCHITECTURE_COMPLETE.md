# Market — Architecture complète et stack technique

Document de synthèse construit à partir du sujet (`Projet_final_Market.docx`), du dépôt (code, `docker-compose.yml`, contrats, ADR) et de `docs/PROJECT_STATUS.md`.
Légende : **[Construit]** = présent dans le dépôt et testé selon `PROJECT_STATUS.md`. **[Limite]** = connu et assumé. **[Cible]** = évolution proposée pour un passage en production, non construite.

---

## 1. Objectifs et exigences

### 1.1 Besoin métier
Market est un retailer e-commerce fictif (plusieurs millions d'événements par jour). Il lui faut : voir les ventes en direct, suivre les commandes, gérer le catalogue, surveiller stocks et entrepôts, vérifier la santé de la plateforme. Ces cinq usages correspondent aux cinq onglets de la maquette.

### 1.2 Exigences non fonctionnelles retenues

| Domaine | Exigence | Cible | Où elle est traitée |
|---|---|---|---|
| Cohérence | Pas de vente sans stock, commande atomique | ACID sur commandes, stock, paiement | PostgreSQL, saga, idempotence |
| Fraîcheur | Alertes rupture et remplissage | latence événement vers écran p95 < 5 s | Kafka, Spark Streaming |
| Fraîcheur BI | Ventes du jour | < 60 s | Fenêtres d'1 min, table `analytics` |
| Résilience | Panne d'un service sans cascade | timeout, retry, circuit breaker, bulkhead | `services/common/resilience.py` |
| Reprise | Redémarrage du streaming | sans perte ni doublon, < 30 s | Checkpoint Spark (mesuré : 9 s) |
| Sécurité | Authentification et droits | 401 au gateway, 403 dans le service | JWT, RBAC, 6 rôles |
| Scalabilité | Pics (soldes) | services sans état, partitions Kafka | `make scale-demo` |
| Observabilité | Retrouver l'origine d'un incident | métriques, traces, logs | Prometheus, Grafana, Jaeger |
| Reproductibilité | Démarrage en une commande | `make all` | `scripts/bootstrap.sh` |

---

## 2. Vue d'ensemble : cinq couches

```mermaid
flowchart TB
  subgraph L5["5. Consommateurs"]
    WEB["Application web /app/<br/>boutique + 7 onglets équipe"]
    BI["BI / marketing / Grafana"]
    EXT["Clients API (admin, analyst, logistics, catalog_manager, customer)"]
  end

  subgraph L4["4. Plateforme de services et API"]
    GW["Gateway NGINX :8000<br/>JWT (auth_request), rate limit, CORS"]
    AUTH["Auth (REST)"]
    CAT["Catalog (GraphQL)"]
    ORD["Orders (REST, saga)"]
    STK["Stock (REST, FEFO)"]
    PAY["Payment (REST, interne)"]
    DSH["Dashboard (REST)"]
    TRK["Tracking (REST, public)"]
  end

  subgraph L3["3. Stockage"]
    subgraph OLTP["OLTP"]
      PG[("PostgreSQL 16<br/>schémas auth, orders,<br/>inventory, payments, analytics")]
      PGR[("Réplica PG<br/>lecture seule")]
      MG[("MongoDB 7<br/>market_catalog.catalog")]
    end
    subgraph LAKE["Lakehouse MinIO + Delta"]
      RAW["raw"] --> STG["staging"] --> CUR["curated"] --> CON["consumption"]
      QUA["quarantine"]
    end
  end

  subgraph L2["2. Ingestion et streaming"]
    KF{{"Kafka 3.9 (KRaft)<br/>orders.events · clicks.events<br/>stock.events · deliveries.events"}}
    SPK["Spark Structured Streaming<br/>4 requêtes"]
    LKP["Pipeline lake<br/>Spark batch + availableNow"]
  end

  subgraph L1["1. Sources"]
    SRC1["Clics site"]
    SRC2["Commandes / paiements / stock"]
    SRC3["Open Food Facts · Instacart · API Adresse"]
  end

  SRC1 --> TRK --> KF
  SRC2 --> ORD & STK & PAY
  SRC3 --> MG
  SRC3 --> LKP
  ORD --> KF
  STK --> KF
  KF --> SPK --> PG
  KF --> LKP
  PG --> LKP
  CAT --> LKP
  LKP --> RAW
  CON --> BI

  WEB & EXT --> GW
  GW --> AUTH & CAT & ORD & STK & DSH & TRK
  ORD --> CAT & STK & PAY
  AUTH --> PG
  ORD --> PG
  STK --> PG
  PAY --> PG
  DSH --> PG
  CAT --> MG
  PG -. réplication streaming .-> PGR
```

Principe directeur : **chaque donnée a un seul propriétaire**. Les écritures transactionnelles restent dans PostgreSQL et MongoDB (cohérence). Les flux d'événements et le lac servent l'analyse et le temps réel (disponibilité, cohérence à terme). Les décisions qui doivent être exactes ne lisent jamais le lac.

---

## 3. Couche 1 : sources

| Source | Nature | Chemin d'entrée | Réel / généré |
|---|---|---|---|
| Navigation (clics, vues, panier) | événements | `POST /v1/events` (Tracking, public) vers `clicks.events` | émis par l'interface web |
| Commandes, paiements | transactions | Orders, Payment, puis `orders.events` | Instacart (2 988 clients) rejoué par `make replay` |
| Mouvements de stock, remplissage | événements | Stock vers `stock.events` | généré (lots, dates limites) |
| Livraisons | événements | Orders vers `deliveries.events` | généré |
| Produits | fichiers/API | `loaders/load_openfoodfacts.py` vers MongoDB | Open Food Facts (241 produits réels) |
| Magasins, coordonnées | API | `loaders/load_stores.py` | API Adresse |

---

## 4. Couche 2 : ingestion et temps réel (Volet 4)

### 4.1 Kafka
- Kafka 3.9 en mode KRaft (sans ZooKeeper), 4 topics à 3 partitions.
- `orders.events` : clé = référence de commande, producteur idempotent, `acks=all`.
- `stock.events` : clé = `warehouse_id` (ordre par entrepôt, conforme au sujet).
- Interface d'inspection : Kafka UI (:8080).

### 4.2 Spark Structured Streaming (une application, 4 requêtes)

```mermaid
flowchart LR
  K1[orders.events] --> Q1["Q1 KPIs par minute<br/>fenêtre 1 min, watermark 2 min"]
  K2[clicks.events] --> Q2["Q2 trafic"]
  K2 --> Q3["Q3 paniers abandonnés<br/>fenêtre de session"]
  K3[stock.events] --> Q4["Q4 remplissage des sites<br/>alerte > 90 %"]
  Q1 & Q2 & Q3 & Q4 --> FB["foreachBatch<br/>upsert idempotent"]
  FB --> AN[("PG analytics<br/>kpi, alertes, retard pipeline")]
  CP[("Checkpoint<br/>volume spark-checkpoints")] --- Q1
```

Garantie de traitement : lecture Kafka avec checkpoint (offsets), écriture par `foreachBatch` avec upsert sur clé naturelle. L'effet observable est **exactly-once** (at-least-once à la lecture, idempotent à l'écriture). Mesure : reprise en 9 s après arrêt volontaire, alerte levée en 2 à 5 s. **[Construit]**

### 4.3 Alertes
Rupture de stock proche, échec de paiement, pic de commandes, panier abandonné, entrepôt > 90 %. Elles sont écrites dans `analytics` et lues par le service Dashboard, donc l'écran n'affiche aucun chiffre saisi à la main.

### 4.4 Monitoring du flux
Messages par seconde, lag de lecture et erreurs sont écrits par le job (`bench_lag.py` pour la mesure) et exposés à Grafana.

### 4.5 Adéquation temps réel par rôle

| Rôle | Adéquation | Choix retenu |
|---|---|---|
| service_account (paiement) | Très forte | événement par événement, idempotence |
| admin (exploitation) | Forte | métriques 5 s, alerte sur lag |
| logistics | Forte | fenêtre glissante 1 min, partition par entrepôt, démo principale |
| analyst | Moyenne | micro-batch 30 s à 1 min, session 30 min |
| catalog_manager | Faible | API classique, pas de streaming (arbitrage assumé) |

---

## 5. Couche 3 : stockage

### 5.1 PostgreSQL 16 (ADR-001) : OLTP

Un serveur, **un schéma et un rôle SQL par service**. Aucune clé étrangère entre services.

| Schéma | Rôle SQL | Propriétaire | Contenu |
|---|---|---|---|
| `auth` | `auth_svc` | Auth | users, roles, user_roles |
| `orders` | `orders_svc` | Orders | customers, orders (partitionnée par mois), order_lines, clés d'idempotence |
| `inventory` | `inventory_svc` | Stock | warehouses/sites géolocalisés, stock, lots (FEFO), réservations |
| `payments` | `payments_svc` | Payment | paiements |
| `analytics` | écriture : job Spark ; lecture : Dashboard | Streaming | kpi, alertes, retard pipeline |
| (lecture seule) | `lake_reader` | Lakehouse | accès sans `auth` |

Mécanismes : clés étrangères internes, contraintes `CHECK` sur quantités et montants, transactions, index (démo `make explain`, pgbench 68 vers 13 894 transactions/s avec pool et index), partitionnement par mois, `pg_dump` + `restore_test.sh`, réplica en hot standby (≈ 200 ms de retard), bascule manuelle en 0,3 s sans perte. **[Limite]** : pas de bascule automatique (Patroni absent).

### 5.2 MongoDB 7 (ADR-002) : catalogue
- Base `market_catalog`, un document par produit, validation `$jsonSchema` sur `product_id`, `name`, `category`, `price_cents`, `status`.
- Bloc `attributes` libre (31 formes différentes dans les produits réels), index texte.
- Lien avec PostgreSQL par `product_id`, vérifié par le code (pas de clé étrangère).

### 5.3 Lakehouse MinIO + Delta Lake 3.2 (ADR-005) : analytique

```mermaid
flowchart LR
  S1[PostgreSQL via lake_reader] --> RAW
  S2[API Catalog] --> RAW
  S3[Kafka] --> RAW
  S4[Fichiers Instacart] --> RAW
  RAW["raw<br/>brut, immuable"] -->|typage, dédoublonnage,<br/>pseudonymisation email| STG["staging"]
  STG -->|règles qualité OK| CUR["curated<br/>propre, Delta"]
  STG -->|règles KO| Q["quarantine"]
  CUR -->|agrégats, jointures| CON["consumption<br/>prêt BI"]
```

| Zone | Règle d'entrée | Format |
|---|---|---|
| raw | copie fidèle de la source | Delta / fichiers |
| staging | typage, pseudonymisation de l'email (hash avec clé secrète) | Delta |
| curated | qualité : non nul, pas de doublon, valeurs plausibles | Delta |
| consumption | agrégats et modèles pour BI | Delta |
| quarantine | lignes rejetées avec la raison | Delta |

Gouvernance : catalogue (`docs/lake/data_catalog.md`: origine, responsable, mise à jour), rapport qualité, retour arrière par version (`timetravel.py`), compaction des petits fichiers (`optimize.py`, mesuré dans `performance.md`). Les e-mails ne quittent pas PostgreSQL ; Kafka et le lac n'ont qu'un pseudonyme.

CAP/BASE : le lac est cohérent à terme (retard de quelques minutes), acceptable pour l'analyse.

---

## 6. Couche 4 : plateforme de services et API (Volet 3)

### 6.1 Microservices

| Service | Style | Données | Appelle | Particularités |
|---|---|---|---|---|
| Auth | REST | PG `auth` | aucun | bcrypt, JWT 15 min + refresh, inscription client, `/verify` pour le gateway |
| Catalog | GraphQL (Strawberry) | MongoDB | aucun | remises, offres anti-gaspillage, disponibilité par magasin |
| Orders | REST | PG `orders` | Catalog, Stock, Payment | saga, idempotence, publication Kafka, architecture en couches |
| Stock | REST | PG `inventory` | aucun | lots, FEFO, sites géolocalisés, don et transfert |
| Payment | REST (interne) | PG `payments` | aucun | refus au-dessus de 200 €, non exposé au gateway |
| Dashboard | REST | PG `analytics` | aucun | chiffres de la vue d'ensemble |
| Tracking | REST (public) | aucun | Kafka | événements du site vers `clicks.events` |

### 6.2 Saga de création de commande (orchestrée par Orders)

```mermaid
sequenceDiagram
  participant C as Client
  participant G as Gateway
  participant O as Orders
  participant K as Catalog
  participant S as Stock
  participant P as Payment
  participant Q as Kafka
  C->>G: POST /v1/orders (Idempotency-Key)
  G->>G: vérifie JWT (401 sinon)
  G->>O: requête
  O->>O: rôle OK ? (403 sinon) · clé déjà vue ?
  O->>K: prix et existence des produits
  O->>S: réserver (lots FEFO)
  alt stock insuffisant
    S-->>O: refus
    O-->>C: 409
  else réservé
    O->>P: encaisser
    alt paiement refusé
      P-->>O: refus
      O->>S: annuler la réservation (compensation)
      O->>Q: orders.events (paiement refusé)
    else payé
      O->>Q: orders.events (payée)
    end
  end
  O-->>C: 201 + statut
```

### 6.3 Résilience (`services/common/resilience.py`, `orders/app/clients/resilient.py`)
Timeout, 2 nouvelles tentatives, circuit breaker (démontrable en coupant un service), bulkhead avec attente courte, idempotence par clé, compensation de saga. Services sans état : `make scale-demo` lance 3 copies d'Orders derrière le gateway.

### 6.4 Gateway NGINX (ADR-003)
Point d'entrée unique `:8000`. `auth_request` vers `auth:/v1/auth/verify` (401). Limites : 20 req/s par IP, 30 req/min sur login et register. Routes publiques : login, register, refresh, lecture du catalogue, événements du site. Payment, `/metrics` et `/health` internes non exposés. DNS Docker dynamique pour démarrer même si un service est absent.

### 6.5 Sécurité et RBAC
Authentification au gateway, autorisation dans chaque service (décorateur de rôle). Six rôles : `admin`, `catalog_manager`, `analyst`, `logistics`, `service_account`, `customer` (accès à ses seules commandes). Mots de passe bcrypt, secrets dans `.env` (hors dépôt), JWT sans donnée sensible, refus 401/403 journalisés. Matrice complète : `docs/security.md`.

### 6.6 Contrats contract-first (`contracts/`)
OpenAPI 3.1 pour auth, orders, stock, payment, dashboard, tracking ; `catalog.graphql` ; `asyncapi/events.yaml` pour les topics Kafka. Versionnement `/v1`. Vérification statique en CI et vérification en direct sur la plateforme (`tests/contract`).

---

## 7. Couche 5 : consommateurs et observabilité

### 7.1 Interface web (`/app/`)
Boutique publique, compte client, 7 onglets équipe (vue d'ensemble, commandes, catalogue, logistique, observabilité, etc.), carte des sites (Leaflet). Servie par le gateway, appelle les mêmes API que tous les clients. 31 vérifications navigateur.

### 7.2 Observabilité

```mermaid
flowchart LR
  SV["Services FastAPI<br/>/metrics, logs, spans OTel"] -->|scrape 5 s| PR[Prometheus<br/>règles d'alerte]
  SV -->|OTLP HTTP| JG[Jaeger]
  SPK2[Job Spark] -->|retard, débit| PGA[(PG analytics)]
  PR --> GR[Grafana<br/>market-overview.json]
  PGA --> GR
  PR -->|service dégradé| AL[Alertes]
```

Une commande produit une trace unique à travers Orders, Catalog, Stock, Payment et la base (instrumentation FastAPI, httpx, psycopg).

---

## 8. Déploiement et exécution

| Élément | Choix |
|---|---|
| Orchestration | Docker Compose (`docker-compose.yml`, surcharge dev `docker-compose.dev.yml` qui publie les ports 8101 à 8107) |
| Démarrage | `make all` (`scripts/bootstrap.sh`, ≈ 15 min la première fois, vérifications finales automatiques, relançable sans doublon) |
| Images services | `services/Dockerfile` paramétré par `SERVICE`, `services/orders/Dockerfile` à part |
| Images Spark | `python:3.12-slim` + JRE 21 + `pyspark 3.5.3` + `delta-spark 3.2.1` |
| Données persistantes | volumes `pgdata`, `pgreplica`, `mongodata`, `minio-data`, `spark-checkpoints`, `spark-ivy` |
| Sauvegarde | `backup.sh` et `restore_test.sh` (dumps Postgres et archive Mongo dans `backups/`) |
| CI | `.github/workflows/ci.yml` (tests unitaires, contrats) |
| Secrets | `.env` hors dépôt, `.env.example` versionné |

Ports : gateway 8000, Postgres 5432, réplica 5433, MongoDB 27017, Kafka 9092, Kafka UI 8080, Mongo Express 8081, MinIO 9000/9001, Jaeger 16686, Prometheus 9090, Grafana 3000.

---

## 9. Stack technique

### 9.1 Vue par couche

| Couche | Technologie | Version | Rôle | Raison du choix |
|---|---|---|---|---|
| Langage services | Python | 3.12 | tous les services et jobs | un seul langage pour l'équipe, écosystème data |
| API REST | FastAPI + Uvicorn | 0.115.0 / 0.30.6 | Auth, Orders, Stock, Payment, Dashboard, Tracking | OpenAPI natif, validation Pydantic |
| Validation | Pydantic | 2.9.2 | schémas d'entrée/sortie | contrats typés |
| API GraphQL | Strawberry + graphql-core | 0.246.1 / 3.2.5 | Catalog | champs demandés à la carte, intégration FastAPI |
| Client HTTP | httpx | 0.27.2 | appels entre services | async, timeouts |
| Sécurité | PyJWT, bcrypt | 2.9.0 / 4.2.0 | JWT, hachage | standards du sujet |
| Gateway | NGINX | 1.27-alpine | entrée unique, JWT, rate limit | léger, `auth_request` natif |
| OLTP | PostgreSQL | 16 | commandes, stock, paiement, auth, analytics | ACID, partitionnement, réplication |
| Pilote PG | psycopg (binary) | 3.2.3 | accès SQL, pool | support async et pool |
| NoSQL | MongoDB + pymongo | 7 / 4.9.1 | catalogue | schéma souple |
| Bus d'événements | Apache Kafka (KRaft) + confluent-kafka | 3.9.0 / 2.5.3 | flux métier | durabilité, partitions, rejeu |
| Streaming | Spark Structured Streaming | 3.5.3 | fenêtres, état, alertes | exigence du sujet, checkpoint |
| Lakehouse | Delta Lake (delta-spark) | 3.2.1 | tables ACID, time travel | historique, écritures atomiques |
| Stockage objet | MinIO | image Bitnami (legacy) | zones du lac | compatible S3 |
| Métriques | Prometheus + prometheus-client | latest / 0.21.0 | collecte et règles | standard |
| Dashboards | Grafana | latest | tableau de santé | provisionné par fichiers |
| Traces | OpenTelemetry SDK + Jaeger | 1.27.0 / 1.62.0 | traces distribuées | standard ouvert |
| Front | HTML/JS/CSS, Leaflet | n/a | interface | sans build, servie par le gateway |
| Tests | pytest, script e2e, test UI | 8.x | unitaires, contrats, e2e, concurrence | CI automatique |
| Conteneurs | Docker, Compose | n/a | exécution locale | une commande |
| Outillage | Make, bash | n/a | automatisation | reproductibilité |
| Admin | Kafka UI, Mongo Express | n/a | inspection | démonstration |

### 9.2 Alternatives écartées

| Besoin | Retenu | Écarté | Pourquoi |
|---|---|---|---|
| OLTP | PostgreSQL | MongoDB, Cassandra | transactions multi-lignes, cohérence forte |
| Catalogue | MongoDB | PostgreSQL JSONB | attributs hétérogènes, validation par document |
| Format lac | Delta | Iceberg | intégration Spark directe, time travel simple |
| Streaming | Spark SS | Flink | même moteur que le batch, un seul savoir-faire |
| Gateway | NGINX | Kong, Traefik | suffisant (JWT par `auth_request`), moins de pièces |
| API catalogue | GraphQL | REST | demande du sujet, champs variables par produit |

---

## 10. Décisions d'architecture (ADR)

| ADR | Décision | Compromis CAP/BASE |
|---|---|---|
| 001 | PostgreSQL, un schéma et un rôle par service | cohérence avant disponibilité |
| 002 | MongoDB pour le catalogue | souplesse, pas de FK, intégrité dans le code |
| 003 | REST pour le transactionnel, GraphQL pour le catalogue, gateway NGINX, résilience | disponibilité dégradée plutôt que cascade |
| 004 | Kafka + Spark SS, fenêtre 1 min, watermark 2 min, producteur idempotent | exactly-once effectif par upsert |
| 005 | Delta sur MinIO, 4 zones + quarantaine | BASE, cohérence à terme |
| 006 | Anti-gaspillage : lots, FEFO, géolocalisation, rôle client | règle métier dans Stock |

---

## 11. Mapping avec le sujet

| Exigence | Preuve |
|---|---|
| Vue d'ensemble : chiffres, graphique horaire, alertes | Spark Q1 à Q4, `analytics`, Dashboard |
| Commandes : transaction, saga | Orders, `order_service.py`, 28 tests |
| Catalogue : MongoDB + GraphQL | Catalog, `catalog.graphql` |
| Logistique : Kafka, zones raw/curated, alerte 90 % | `stock.events`, Q4, lake |
| Observabilité : Prometheus, Grafana, OTel, alerte | `observability/`, Jaeger |
| 4 zones, Delta, retour arrière, qualité, catalogue, pseudonymisation | `lakehouse/`, `docs/lake/` |
| Gateway, JWT, rate limit, versionnement | `nginx.conf`, `/v1` |
| Circuit breaker visible, test de panne | `resilience.py`, `failover_demo.sh` |
| Checkpoint + panne volontaire | reprise 9 s |
| README, une commande, CI | `make all`, `ci.yml` |

---

## 12. Écarts, risques et évolutions

### 12.1 Limites connues **[Limite]**
- Bascule PostgreSQL manuelle (réplica présente, pas de Patroni).
- Six services en un fichier `main.py` (auth, catalog, stock, payment, dashboard, tracking) ; seul Orders suit le découpage en couches.
- Tests unitaires limités à Orders, règles de Stock et calcul des prix ; le reste passe par l'e2e.
- Images `latest` (Grafana, Prometheus, Kafka UI) et MinIO d'un dépôt Bitnami « legacy » : à épingler.
- Docker Compose sur un seul hôte : pas de haute disponibilité réelle de Kafka (un broker).
- Photos produits dépendantes du serveur Open Food Facts.

### 12.2 Trajectoire vers la production **[Cible]**

| Sujet | Évolution | Bénéfice |
|---|---|---|
| Orchestration | Kubernetes, HPA sur CPU et lag Kafka | élasticité aux pics |
| PostgreSQL | Patroni + PgBouncer, ou service managé | bascule automatique |
| Kafka | 3 brokers, réplication 3, Schema Registry (Avro/Protobuf) | tolérance aux pannes, contrats d'événements |
| Lac | S3 réel, catalogue Unity/Glue, Spark sur cluster | gouvernance et échelle |
| Orchestration data | Airflow ou Dagster pour le batch | planification, reprise, lineage |
| Qualité | Great Expectations ou Soda en CI | règles versionnées |
| Gateway | Kong ou Envoy avec JWKS (RS256) | rotation de clés, quotas par client |
| Secrets | Vault ou gestionnaire cloud | fin du `.env` |
| Cohérence événementielle | Outbox pattern (Orders vers Kafka) | supprime le risque d'écriture double |
| Observabilité | Loki (logs), Alertmanager, OTel Collector | corrélation logs-traces-métriques |

---

## 13. Où lire ensuite

`docs/ARCHITECTURE.md` (version courte), `docs/schemas/data-model.md`, `docs/security.md`, `docs/contracts.md`, `docs/performance.md`, `docs/lake/*`, `docs/dossier/dossier-technique.md`, `docs/adr/*`.
