# Architecture — Plateforme data Market

Ce document décrit l'architecture de la plateforme : les couches, les composants, les données, les flux
principaux et la sécurité. Chaque élément est marqué **✅ construit et vérifié** ou **⬜ prévu**.
Les décisions détaillées sont dans les ADR (`docs/adr/`).

## 1. Vue d'ensemble

Cinq couches empilées, comme dans le sujet :

```
┌──────────────────────────────────────────────────────────────────────────────────┐
│ 5. CONSOMMATEURS      Interface Market (5 onglets) ⬜ branchement à faire · BI ⬜ │
├──────────────────────────────────────────────────────────────────────────────────┤
│ 4. SERVICES & API     Gateway NGINX ✅                                           │
│                       Auth ✅ · Catalog (GraphQL) ✅ · Orders ✅ · Stock ✅ · Payment ✅ │
├──────────────────────────────────────────────────────────────────────────────────┤
│ 3. STOCKAGE           OLTP : PostgreSQL ✅ (4 schémas) · MongoDB ✅ (catalogue)  │
│                       Analytique : Lakehouse MinIO + Delta/Iceberg ⬜ (Volet 2)  │
├──────────────────────────────────────────────────────────────────────────────────┤
│ 2. INGESTION & STREAMING   Kafka ⬜ · Spark Structured Streaming ⬜ (Volet 4)    │
├──────────────────────────────────────────────────────────────────────────────────┤
│ 1. SOURCES            Événements (clics, commandes, paiements) · transactions    │
└──────────────────────────────────────────────────────────────────────────────────┘
  Transverse : Prometheus ✅ (métriques) · Grafana ⬜ · OpenTelemetry ⬜ · Docker Compose ✅
```

## 2. Schéma des composants et des flux (état actuel + cible)

```
                          Client (UI / curl)
                                  │  HTTP + JWT
                                  ▼
                    ┌───────────────────────────┐
                    │ Gateway NGINX  :8000      │  JWT invalide → 401 · débit > 20 req/s → 429
                    └───────────────────────────┘
        ┌──────────┬──────────┬──────────┴─┬──────────────┐
        ▼          ▼          ▼            ▼              │
   ┌────────┐ ┌─────────┐ ┌────────┐  ┌─────────┐         │ (Payment non exposé)
   │  Auth  │ │ Catalog │ │ Orders │  │  Stock  │         │
   │  REST  │ │ GraphQL │ │  REST  │  │  REST   │         │
   └───┬────┘ └────┬────┘ └───┬────┘  └────┬────┘         │
       │           │          │  ▲         │         ┌────┴────┐
       │           │          │  │ appelle │         │ Payment │
       │           │          └──┼─────────┼────────▶│  REST   │
       │           │◀────────────┘ (prix)  │◀────────┘ (réserver/rendre)
       ▼           ▼          ▼                 ▼         ▼
  ┌─────────────────────────────────────┐   ┌─────────┐
  │ PostgreSQL (1 serveur, 4 schémas)   │   │ MongoDB │
  │ auth · orders · inventory · payments│   │ catalog │
  └─────────────────────────────────────┘   └─────────┘

  ⬜ Cible Volet 4 / 2 :
  événements ──▶ Kafka ──▶ Spark Streaming ──▶ KPIs + alertes ──▶ API dashboard ──▶ UI
                   └──────────────▶ Lakehouse MinIO : raw → staging → curated → consumption
```

## 3. Les composants

| Composant | Rôle | Techno | Port (hôte) | État |
|---|---|---|---|---|
| Gateway | entrée unique, JWT, limitation de débit | NGINX 1.27 | **8000** | ✅ |
| Auth | login, JWT 15 min, refresh, utilisateurs et rôles | FastAPI, bcrypt, PyJWT | interne | ✅ |
| Catalog | CRUD produits, recherche texte | FastAPI + Strawberry (GraphQL) | interne | ✅ |
| Orders | commandes, orchestration de la saga | FastAPI | interne | ✅ |
| Stock | quantités, réservations, entrepôts | FastAPI | interne | ✅ |
| Payment | encaissement, refus > 200 € | FastAPI | interne | ✅ |
| PostgreSQL | données transactionnelles | PostgreSQL 16 | 5432 | ✅ |
| MongoDB | catalogue produits | MongoDB 7 | 27017 | ✅ |
| Mongo Express | interface MongoDB (développement) | mongo-express | 8081 | ✅ |
| Prometheus | collecte des métriques (toutes les 5 s) | Prometheus | 9090 | ✅ configuré, non démarré |
| Grafana | tableaux de bord | Grafana | 3000 | ⬜ |
| Kafka | flux d'événements | Kafka 3.9 (KRaft) | 9092 | ⬜ défini, non démarré |
| Kafka UI | interface Kafka | provectuslabs/kafka-ui | 8080 | ⬜ |
| MinIO | stockage objet du lakehouse | MinIO | 9000 / 9001 | ⬜ défini, non démarré |
| Spark | traitement streaming et batch | Spark 3.5 + Delta/Iceberg | — | ⬜ |

Les services applicatifs n'exposent **aucun port sur l'hôte** : seule la passerelle est joignable.

## 4. Les données

### PostgreSQL : un serveur, quatre schémas, un rôle SQL par service

| Schéma | Rôle SQL | Tables principales |
|---|---|---|
| `orders` | `orders_svc` | `customers`, `orders` (partitionnée par mois), `order_lines`, `idempotency_keys` |
| `inventory` | `inventory_svc` | `warehouses`, `stock`, `stock_moves` |
| `payments` | `payments_svc` | `payments` |
| `auth` | `auth_svc` | `users`, `roles`, `user_roles`, `access_log` |

* Clés étrangères **à l'intérieur** d'un schéma uniquement.
* **Aucune clé étrangère entre services** : `product_id` et `order_ref` sont des liens vérifiés par le code via les API.
* Contraintes `CHECK` sur les quantités, montants et statuts ; prix en **centimes**.
* « Clients » (`orders.customers`) et « utilisateurs » (`auth.users`, l'équipe Market) n'ont aucun lien.

### MongoDB : collection `catalog`

Un document par produit : champs fixes validés (`product_id`, `name`, `category`, `price_cents`, `status`) et un bloc
`attributes` **libre** selon la catégorie. Index : `product_id` unique, `category`, `status`, texte français.
`status = inactive` signifie produit archivé.

### Lien entre les deux moteurs

`product_id` (entier attribué par l'application) relie MongoDB et PostgreSQL. Aucune base ne le vérifie :
c'est le **code** qui contrôle, en appelant l'API du service concerné.

## 5. Flux principal : créer une commande (saga)

```
Client ─▶ Gateway ─▶ Orders
  1. Orders ─▶ Catalog (GraphQL) : prix et statut du produit   (le client n'envoie jamais de prix)
  2. Orders ─▶ PostgreSQL        : commande + lignes, UNE transaction (tout ou rien), statut « pending »
  3. Orders ─▶ Stock             : réserver chaque ligne            (clé d'idempotence par ligne)
  4. Orders ─▶ Payment           : encaisser le total               (clé d'idempotence)
  5. Succès  → statut « paid »
     Échec   → COMPENSATION : Orders ─▶ Stock : rendre les réservations
               → statut « payment_failed » (paiement refusé) ou « cancelled » (stock insuffisant / service en panne)
```

Chaque appel sortant passe par : **timeout 2 s → 2 nouvelles tentatives (backoff) → circuit breaker → bulkhead**.

## 6. Sécurité

| Question | Où | Réponse |
|---|---|---|
| Qui es-tu ? (authentification) | Gateway | JWT absent / invalide / expiré → **401** |
| Que peux-tu faire ? (autorisation) | Chaque service | rôle insuffisant → **403** |

* JWT (`sub`, `roles`, `exp`), HS256, 15 minutes ; jeton de renouvellement de 7 jours.
* Mots de passe hachés en **bcrypt** ; secrets dans `.env`, jamais dans le dépôt.
* **5 rôles** : `admin`, `catalog_manager`, `analyst`, `logistics`, `service_account` (jeton court entre services,
  pas de connexion à l'écran).
* Contrôle réutilisable `require_roles(...)` ; en GraphQL, contrôle **par requête et par mutation**.
* Chaque refus (401 / 403) est écrit dans les logs : date, utilisateur, action.
* **Isolation des données** : un service ne peut lire que son propre schéma (vérifié : `orders_svc` → `payments`,
  *permission denied*).

## 7. Observabilité

* Chaque service expose `/metrics` (requêtes, latence, état des circuit breakers, appels sortants) et `/health`.
* `/health` renvoie **503 « degraded »** si une dépendance (PostgreSQL, MongoDB) est inaccessible.
* Prometheus collecte toutes les 5 s (configuré dans `observability/prometheus/prometheus.yml`).
* ⬜ À faire : tableau de bord Grafana (latence, erreurs, débit Kafka), alerte « service dégradé », traces OpenTelemetry.

## 8. Choix d'architecture clés (résumé)

| Choix | Raison | ADR |
|---|---|---|
| PostgreSQL pour commandes / stock / paiement | exactitude, transactions, contraintes | ADR-001 |
| MongoDB pour le catalogue | attributs variables par catégorie | ADR-002 |
| REST + GraphQL, NGINX, JWT/RBAC, résilience, saga | isolation, pannes maîtrisées | ADR-003 |
| Kafka + Spark Structured Streaming | temps réel, reprise après panne | ADR-004 ⬜ |
| MinIO + Delta/Iceberg, 4 zones | historique, qualité, time-travel | ADR-005 ⬜ |

## 9. Démarrage

```bash
cp .env.example .env     # puis éditer les mots de passe
make up                  # ou : docker compose up -d
make seed                # données de démonstration PostgreSQL + MongoDB
make token EMAIL=admin@market.test   # obtenir un JWT (mot de passe : DEMO_PASSWORD du .env)
```

Passerelle : `http://localhost:8000`. Comptes de démonstration : `admin@`, `catalog@`, `analyst@`, `logistics@market.test`.

## 10. Limites connues

* Connexions PostgreSQL ouvertes par requête (pas de pool).
* Contrats OpenAPI / GraphQL générés depuis le code (`docs/api/`), non écrits avant.
* JWT en HS256 avec secret partagé ; RS256 recommandé en production.
* Volets 2 (lakehouse) et 4 (streaming), Grafana, OpenTelemetry, tests automatisés et CI : non réalisés.
* L'interface (maquette) n'est pas encore branchée à la passerelle (CORS et appels `fetch` à ajouter).
