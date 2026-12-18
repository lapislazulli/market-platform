# Service Catalog

**Rôle :** gérer les produits (nom, catégorie, prix, caractéristiques) et les exposer en **GraphQL**.

| | |
|---|---|
| Techno | Python 3.12, FastAPI, Strawberry (GraphQL), PyMongo |
| Code | `services/catalog/main.py` |
| Données | MongoDB, base `market_catalog`, collection `catalog`, utilisateur `catalog_svc` |
| Endpoint | `POST /v1/graphql` (via le gateway) |
| Appelle | **Stock** (créer / supprimer la ligne de stock, champ `available`) et **Orders** (produit déjà commandé ?) |
| Décision associée | [ADR-002](../adr/ADR-002-mongodb-catalog.md) |

## Modèle de données

Un document par produit. Champs fixes validés par `$jsonSchema` ; `attributes` est **libre** (c'est l'intérêt du NoSQL).

```json
{ "product_id": 1, "name": "Casque audio Aria X", "category": "Audio", "price_cents": 8999,
  "status": "active", "attributes": { "autonomie_h": 30, "reduction_bruit": true, "bluetooth": "5.3" } }
```

* Catégories autorisées : `Audio`, `Chaussures`, `Accessoires`, `Bagagerie`, `Wearable`.
* `status` : `active` ou `inactive` (produit archivé).
* `product_id` : entier attribué par l'application via un compteur atomique (collection `counters`).
* Index : `product_id` unique, `category`, `status`, texte français sur `name` et `description`.

## API GraphQL

| Opération | Rôles | Description |
|---|---|---|
| `products(search, category, includeArchived, limit)` | tous | liste ; `search` utilise l'index texte |
| `product(productId)` | tous | un produit |
| `createProduct(input)` | `admin`, `catalog_manager` | crée le produit **et** sa ligne de stock |
| `updateProduct(productId, patch)` | `admin`, `catalog_manager` | modifie nom, catégorie, prix, description, attributs |
| `archiveProduct(productId)` / `restoreProduct(productId)` | `admin`, `catalog_manager` | passe en `inactive` / `active` |
| `deleteProduct(productId)` | `admin`, `catalog_manager` | suppression, **refusée si le produit a déjà été commandé** |

Le champ `available` d'un produit appelle le service Stock **uniquement si la requête le demande**.

## Règles métier

* **Saga à la création** : le produit est inséré, puis la ligne de stock est créée chez Stock. Si Stock échoue,
  le produit est supprimé (compensation) et l'erreur `SAGA_ABORTED` est renvoyée.
* **Suppression** : Orders est interrogé (`/v1/orders/by-product/{id}`). Produit déjà commandé → `ALREADY_ORDERED`
  (« archivez-le »). Si la vérification est impossible, la suppression est **refusée** (échec fermé).
* **Dégradation gracieuse** : si Stock est indisponible, `available` vaut `null` et le catalogue reste lisible.

## Sécurité

Jeton absent ou invalide → **401** (HTTP). Rôle insuffisant → erreur GraphQL `FORBIDDEN` (`status: 403`),
contrôlée **sur chaque requête et mutation**.

## Configuration

`MONGO_HOST`, `MONGO_DB`, `CATALOG_DB_USER`, `CATALOG_DB_PASSWORD`, `STOCK_URL`, `ORDERS_URL`, `JWT_SECRET`.

## Vérifier

```bash
curl -s -X POST http://localhost:8000/v1/graphql -H "Authorization: Bearer $ANALYST" \
  -H 'Content-Type: application/json' \
  -d '{"query":"{ products(search:\"casque\") { productId name priceCents available } }"}'
```

Contrat : `contracts/catalog.graphql` (vérifié par `make contract-test`).

## Limites

* Le contrat GraphQL (`contracts/catalog.graphql`) a d'abord été généré depuis le code ; il a été réécrit à la main et la CI vérifie que le code le respecte.
* Les opérations bloquantes (MongoDB, appels HTTP) sont exécutées dans un pool de threads.

## Mises à jour : lecture publique, remises, offres anti-gaspillage
* Lecture du catalogue **sans jeton** (visiteur). Un jeton envoyé doit être valide. Toute mutation sans jeton répond `UNAUTHENTICATED`. Un produit archivé n'est visible que de `admin` et `catalog_manager`.
* Catégories alimentaires ajoutées : Produits laitiers, Boulangerie, Charcuterie, Plats préparés, Surgelés, Boissons, Fruits et légumes.
* Champs `discountPercent`, `discountUntil`, `effectivePriceCents` (prix à payer, remise comprise). Commandes facturées au prix effectif.
* Mutations : `applyMarkdown(productId, percent, days)` (5 à 70 %), `clearMarkdown`, `applySuggestedMarkdowns(daysAhead, productIds)` (applique les remises suggérées par Stock).
* Requêtes publiques : `availability(productId, lat, lon)` (où trouver le produit) et `antiWasteOffers(lat, lon, radiusKm, daysAhead, limit)`.
* Calcul des prix : `services/catalog/pricing.py`, arrondi à la demi-unité supérieure en entiers (6 tests).
