# Architecture microservices — Market

Ce document décrit les microservices du Volet 3 : ce qui a été utilisé, pourquoi, et comment cela a été
vérifié. Les décisions détaillées sont dans [ADR-003](adr/ADR-003-api-gateway-resilience.md).

## Fiches détaillées par service

[Gateway](services/gateway.md) · [Auth](services/auth.md) · [Catalog](services/catalog.md) ·
[Orders](services/orders.md) · [Stock](services/stock.md) · [Payment](services/payment.md) · [Dashboard](services/dashboard.md) · [Tracking](services/tracking.md) · rôles et droits : [security.md](security.md)

## 1. Les services

| Service | Rôle | Style d'API | Données |
|---|---|---|---|
| **Gateway** | point d'entrée unique | proxy HTTP (NGINX) | aucune |
| **Auth** | connexion, JWT, gestion des utilisateurs et des rôles | REST `/v1/auth`, `/v1/admin` | PostgreSQL, schéma `auth` |
| **Catalog** | produits, prix, caractéristiques, remises (lecture publique) | **GraphQL** `/v1/graphql` | MongoDB, collection `catalog` |
| **Orders** | création et lecture des commandes, saga, étapes de livraison | REST `/v1/orders` | PostgreSQL, schéma `orders` |
| **Stock** | quantités, réservations, entrepôts | REST `/v1/inventory`, `/v1/warehouses` | PostgreSQL, schéma `inventory` |
| **Payment** | encaissement, refus au-delà de 200 € | REST (interne, non exposé) | PostgreSQL, schéma `payments` |
| **Dashboard** | chiffres de la vue d'ensemble (résultats de Spark, stock) | REST `/v1/dashboard` | PostgreSQL, schéma `analytics` |
| **Tracking** | parcours des visiteurs sur le site, envoyé à Kafka | REST `/v1/events` (public) | aucune (topic `clicks.events`) |

Chaque service possède ses données : il se connecte avec **son propre rôle SQL** (ou utilisateur MongoDB)
et ne peut pas lire les tables d'un autre. Pour obtenir une donnée d'un autre service, il appelle son **API**.

## 2. Technologies

| Besoin | Choix |
|---|---|
| Langage et framework | Python 3.12, **FastAPI**, Uvicorn |
| GraphQL | **Strawberry** |
| Bases de données | **PostgreSQL 16** (psycopg 3), **MongoDB 7** (PyMongo) |
| Passerelle | **NGINX** (`auth_request`, limitation de débit) |
| Authentification | **JWT** (PyJWT, HS256, 15 min) + jeton de renouvellement |
| Mots de passe | **bcrypt** |
| Appels entre services | httpx + couche de résilience maison (`common/resilience.py`) |
| Observabilité | **Prometheus** (`/metrics`), endpoint `/health` sur chaque service |
| Conteneurisation | **Docker**, un seul `docker-compose.yml` |
| Secrets | fichier `.env` (non versionné) |

## 3. Schéma des appels

```
Client ──▶ Gateway (JWT valide ? sinon 401, débit limité)
              ├─▶ Auth      ──▶ PostgreSQL (auth)
              ├─▶ Catalog   ──▶ MongoDB
              ├─▶ Orders    ──▶ PostgreSQL (orders)
              │     ├─▶ Catalog   (prix et statut du produit, via GraphQL)
              │     ├─▶ Stock     (réserver / rendre)
              │     └─▶ Payment   (encaisser)
              ├─▶ Stock     ──▶ PostgreSQL (inventory)
              ├─▶ Dashboard ──▶ PostgreSQL (analytics), Stock
              └─▶ Tracking  ──▶ Kafka (clicks.events)
Orders ──▶ Kafka (orders.events, deliveries.events) · Stock ──▶ Kafka (stock.events)

Catalog ──▶ Stock   (créer / supprimer la ligne de stock, champ `available`)
Catalog ──▶ Orders  (« ce produit a-t-il déjà été commandé ? » avant suppression)
```

## 4. Patterns mis en œuvre

* **Une base par service** : isolation vérifiée (`orders_svc` ne peut pas lire `payments`, erreur *permission denied*).
* **Saga avec compensation** : Orders écrit la commande (une transaction, tout ou rien), réserve le stock puis
  encaisse. Si le paiement est refusé ou si un service est indisponible, le stock réservé est rendu.
* **Idempotence** : chaque écriture porte une clé `Idempotency-Key`. La même demande envoyée deux fois n'a
  qu'un seul effet (une commande, une réservation, un débit).
* **Résilience** : timeout 2 s, 2 nouvelles tentatives avec backoff, **circuit breaker** (ouvert après 3 échecs,
  nouvel essai après 15 s) et **bulkhead** (10 appels simultanés maximum par service appelé).
* **Authentification et autorisation séparées** : la passerelle répond **401** (jeton absent, invalide ou expiré),
  chaque service répond **403** (rôle insuffisant). Chaque refus est écrit dans les logs.
* **RBAC** : 6 rôles (`admin`, `catalog_manager`, `analyst`, `logistics`, `service_account`, `customer`), contrôle réutilisable
  `require_roles(...)`. Les appels entre services utilisent un jeton court du rôle limité `service_account`.
* **Versionnement** : toutes les routes commencent par `/v1`.
* **Règles métier entre services** : un produit déjà commandé est **archivé, jamais supprimé** ; créer un produit
  crée aussi sa ligne de stock (avec compensation si cela échoue).

## 5. Pourquoi ces choix

* **REST pour les services transactionnels, GraphQL pour le catalogue** : GraphQL permet à l'écran de demander
  exactement les champs voulus. Le champ `available` n'appelle le service Stock que s'il est demandé.
* **NGINX plutôt que Kong ou Traefik** : configuration courte et lisible, suffisante ici. Contrepartie : moins de plugins.
* **FastAPI** : productif, validation des entrées intégrée, documentation OpenAPI générée automatiquement.
* **Saga orchestrée plutôt que chorégraphiée par événements** : plus simple à raisonner et à démontrer. Les événements
  Kafka du Volet 4 la complètent, sans la remplacer.

## 6. Ce qui a été vérifié

| Scénario | Résultat observé |
|---|---|
| Appel sans jeton | 401 |
| Jeton invalide | 401 |
| `analyst` lit les commandes | 200 |
| `analyst` crée une commande | 403 |
| `catalog_manager` lit les commandes | 403 |
| Payment appelé via la passerelle | 404 (non exposé) |
| Création d'un produit | produit **et** ligne de stock créés |
| Catégorie invalide | refusée |
| Suppression d'un produit déjà commandé | refusée (archiver à la place) |
| Commande valide | statut `paid` |
| Commande de 447 € (au-delà de 200 €) | `payment_failed`, **stock rendu** (réservé : 3 puis 0) |
| Même `Idempotency-Key` envoyée deux fois | même commande, stock inchangé |
| Stock arrêté, 4 commandes | 3 échecs (~0,7 s) puis rejet en 0,05 s (*circuit breaker open*) |
| Redémarrage de Stock | reprise automatique après 15 s |

## 7. Limites connues

* Connexions PostgreSQL ouvertes par requête, sans pool, sauf dans Orders (pool `psycopg_pool`, débit x2,5) : suffisant pour les autres services.
* Contrats : écrits après les premiers services, puis réécrits à la main et devenus la référence (`contracts/`, vérifiés en CI, voir `docs/contracts.md`).
* JWT signé avec un secret partagé (HS256) ; en production, RS256 avec clé publique.
* Un rôle retiré à un utilisateur ne prend effet qu'au prochain renouvellement du jeton (15 min).
