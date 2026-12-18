# Schéma des données

Une base PostgreSQL avec un schéma par service (chaque service a son propre rôle et ne voit que son schéma), une collection MongoDB pour le catalogue, et le lac Delta sur MinIO.

Les traits pleins sont des clés étrangères réelles. Les traits pointillés sont des liens **entre services** : il n'y a pas de clé étrangère, parce que deux services ne partagent pas de tables. Le lien passe par un appel d'API ou par un événement Kafka.

## PostgreSQL (OLTP)

```mermaid
erDiagram
    %% ---------------- auth
    AUTH_USERS {
        bigint id PK
        text email "unique"
        text password_hash "bcrypt"
        boolean is_active
        timestamptz created_at
    }
    AUTH_ROLES {
        bigint id PK
        text name "unique"
        text description
    }
    AUTH_USER_ROLES {
        bigint user_id PK, FK
        bigint role_id PK, FK
    }
    AUTH_ACCESS_LOG {
        bigint id PK
        timestamptz at
        text email
        text action
        smallint outcome
    }
    AUTH_USERS ||--o{ AUTH_USER_ROLES : "a"
    AUTH_ROLES ||--o{ AUTH_USER_ROLES : "donne"

    %% ---------------- orders (partitionnée par mois sur created_at)
    ORDERS_CUSTOMERS {
        bigint id PK
        text email "lu seulement par Orders ; pseudonyme dans Kafka et le lac"
        text full_name
        timestamptz created_at
    }
    ORDERS_ORDERS {
        bigint id PK
        timestamptz created_at PK "clé de partition"
        text reference "#48291"
        bigint customer_id FK
        text status "pending, paid, preparing, shipped, delivered, payment_failed, cancelled"
        int total_cents
    }
    ORDERS_ORDER_LINES {
        bigint id PK
        bigint order_id FK
        timestamptz order_created_at FK
        int product_id "produit du catalogue"
        int qty
        int unit_cents "prix au moment de la commande"
    }
    ORDERS_IDEMPOTENCY_KEYS {
        text key PK
        text order_ref
        timestamptz created_at
    }
    ORDERS_CUSTOMERS ||--o{ ORDERS_ORDERS : "passe"
    ORDERS_ORDERS ||--|{ ORDERS_ORDER_LINES : "contient"

    %% ---------------- inventory
    INV_WAREHOUSES {
        bigint id PK
        text name
        text kind "warehouse, store"
        text city
        float lat
        float lon
        int capacity
        int used
    }
    INV_STOCK {
        int product_id PK
        bigint warehouse_id FK "site principal"
        int on_hand
        int reserved
        timestamptz updated_at
    }
    INV_STOCK_LOTS {
        bigint id PK
        int product_id FK
        bigint warehouse_id FK
        int qty
        int reserved
        date received_on
        date expires_on "DLC, sortie FEFO"
    }
    INV_STOCK_MOVES {
        bigint id PK
        int product_id
        text order_ref
        text kind "reserve, release, ship"
        int qty
        text idempotency_key "unique"
        timestamptz created_at
    }
    INV_STOCK_MOVE_LOTS {
        bigint move_id PK, FK
        bigint lot_id PK, FK
        int qty
    }
    INV_WASTE_EVENTS {
        bigint id PK
        int product_id
        bigint warehouse_id
        bigint lot_id
        int qty
        text reason "expired, donated, transferred"
        timestamptz at
    }
    INV_WAREHOUSES ||--o{ INV_STOCK : "héberge"
    INV_WAREHOUSES ||--o{ INV_STOCK_LOTS : "stocke"
    INV_STOCK ||--o{ INV_STOCK_LOTS : "détaillé en"
    INV_STOCK_MOVES ||--|{ INV_STOCK_MOVE_LOTS : "prend dans"
    INV_STOCK_LOTS ||--o{ INV_STOCK_MOVE_LOTS : "fournit"

    %% ---------------- payments
    PAY_PAYMENTS {
        bigint id PK
        text order_ref
        int amount_cents
        text status "pending, authorized, captured, failed, refunded"
        text failure_reason
        text idempotency_key "unique"
        timestamptz created_at
    }

    %% ---------------- analytics (écrit par Spark)
    AN_KPI_MINUTE {
        timestamptz window_start PK
        int orders
        int paid
        int payment_failed
        int cancelled
        bigint revenue_cents
    }
    AN_CLICKS_MINUTE {
        timestamptz window_start PK
        int page_views
        int product_views
        int add_to_cart
        int checkouts
        int sessions
    }
    AN_CART_SESSIONS {
        text session_id PK
        timestamptz session_start PK
        timestamptz session_end
        int items_added
        boolean checked_out
    }
    AN_WAREHOUSE_FILL_LIVE {
        bigint warehouse_id PK
        int used
        int capacity
        numeric fill_pct
        timestamptz updated_at
    }
    AN_ALERTS {
        bigint id PK
        text kind
        timestamptz window_start
        text severity
        text message
    }
    AN_PIPELINE_PROGRESS {
        text query_name PK
        bigint batch_id PK
        int input_rows
        int batch_ms
        bigint lag_messages
    }

    %% ---------------- liens entre services (pas de clé étrangère)
    AUTH_USERS |o..o{ ORDERS_ORDERS : "sub du JWT (compte client)"
    ORDERS_ORDERS ||..o{ PAY_PAYMENTS : "order_ref, appel REST de la saga"
    ORDERS_ORDERS ||..o{ INV_STOCK_MOVES : "order_ref, reserve / release"
    INV_WAREHOUSES ||..o| AN_WAREHOUSE_FILL_LIVE : "stock.events"
    ORDERS_ORDERS ||..o{ AN_KPI_MINUTE : "orders.events"
```

Les commandes sont partitionnées par mois (`orders_2025_10`, `orders_2025_11`, `orders_default`). La clé primaire contient donc `created_at`, et `order_lines` y fait référence par `(order_id, order_created_at)`.

## MongoDB : collection `catalog`

```mermaid
erDiagram
    CATALOG {
        int product_id "index unique, même id que product_id côté PostgreSQL"
        string name "minLength 3, index texte"
        string description
        string category "index"
        int price_cents "minimum 0"
        string status "active, inactive (index)"
        object attributes "libre : brand, nutriscore, kcal_100g, storage, shelf_life_days, image_url, source"
        int discount_percent "5 à 70, remise anti-gaspillage"
        string discount_until
        date created_at
        date updated_at
    }
    CATALOG ||..o{ ORDERS_ORDER_LINES : "product_id (lu via GraphQL)"
    CATALOG ||..o| INV_STOCK : "product_id (ligne créée via l'API Stock)"
```

Forme d'un document (les valeurs ici sont illustratives) :

```json
{
  "product_id": 112,
  "name": "Yaourt nature",
  "category": "Produits laitiers",
  "price_cents": 189,
  "status": "active",
  "attributes": { "brand": "…", "nutriscore": "A", "kcal_100g": 47, "storage": "frais", "shelf_life_days": 21, "source": "openfoodfacts" },
  "discount_percent": 30,
  "discount_until": "2026-12-20"
}
```

Le validateur `$jsonSchema` impose les champs obligatoires et les bornes. `attributes` reste libre : c'est la raison du choix de MongoDB (ADR-002).

## Kafka : topics

| Topic | Clé | Producteur | Consommateurs |
|---|---|---|---|
| `orders.events` | référence de commande | Orders (issue de la saga) | Spark (`orders`), lac |
| `clicks.events` | session | Tracking (web app, replay) | Spark (`clicks`, `carts`), lac |
| `stock.events` | site | Stock (après commit) | Spark (`stock`), lac |
| `deliveries.events` | référence de commande | Orders (étapes de livraison) | lac |

3 partitions chacun. La clé garde l'ordre des événements d'une même commande, session ou site.

## Lac de données (Delta sur MinIO)

```mermaid
flowchart LR
    subgraph sources
        PG[(PostgreSQL)]
        MG[(MongoDB<br>via GraphQL)]
        KF{{Kafka : 4 topics}}
        IC[/Instacart CSV/]
    end
    subgraph raw["raw : tel que reçu"]
        R1[pg_* : 7 tables]
        R2[mongo_catalog]
        R3[kafka_order / click / stock / delivery_events<br>incrémental, availableNow]
        R4[instacart_*]
    end
    subgraph staging["staging : typé, dédupliqué, pseudonymisé"]
        S1[orders, order_lines, payments, customers<br>e-mail remplacé par un pseudonyme]
        S2[catalog : attributs extraits]
        S3[events, click_events, stock_events, delivery_events]
    end
    subgraph curated["curated : règles qualité passées"]
        C1[tables propres]
    end
    Q[quarantine<br>lignes rejetées + règles cassées]
    subgraph consumption["consumption"]
        K1[fact_orders, kpi_daily_sales]
        K2[warehouse_fill, warehouse_fill_hourly, stock_moves_by_type]
        K3[site_funnel_daily, product_interest]
        K4[delivery_times, waste_exposure, events_per_minute]
        K5[data_catalog, quality_report, pipeline_metrics]
    end
    PG --> R1
    MG --> R2
    KF --> R3
    IC --> R4
    raw --> staging --> curated --> consumption
    staging --> Q
```
