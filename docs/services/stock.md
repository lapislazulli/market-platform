# Service Stock

**Rôle :** gérer les quantités par produit, les réservations et les entrepôts (taux de remplissage).

| | |
|---|---|
| Techno | Python 3.12, FastAPI, psycopg 3 |
| Code | `services/stock/main.py` |
| Données | PostgreSQL, schéma `inventory`, rôle SQL `inventory_svc` |
| Appelé par | Orders (saga), Catalog (création / suppression de la ligne de stock) |
| Appelle | aucun service |

## Données (schéma `inventory`)

| Table | Contenu |
|---|---|
| `warehouses` | nom, `capacity`, `used` (contrainte `used <= capacity`) |
| `stock` | un enregistrement par `product_id` : `on_hand`, `reserved` (contrainte `reserved <= on_hand`), entrepôt |
| `stock_moves` | journal des réservations / libérations avec `idempotency_key` **unique** |

`product_id` désigne un produit du catalogue MongoDB : **aucune clé étrangère**, le lien est vérifié par le code.
Quantité disponible = `on_hand - reserved`.

## Endpoints

| Méthode et route | Rôles | Description |
|---|---|---|
| `GET /v1/warehouses` | `admin`, `analyst`, `logistics` | entrepôts, `fill_pct`, statut `saturation_proche` au-dessus de **90 %** |
| `GET /v1/inventory` | `admin`, `analyst`, `logistics`, `catalog_manager`, `service_account` | stock de tous les produits, du plus bas au plus haut |
| `GET /v1/inventory/{product_id}` | idem | un produit |
| `PUT /v1/inventory/{product_id}` | `admin`, `logistics`, `service_account` | fixer `on_hand` (met à jour `used` de l'entrepôt) |
| `POST /v1/inventory` | `admin`, `service_account` | créer une ligne de stock (entrepôt le moins rempli par défaut) |
| `DELETE /v1/inventory/{product_id}` | `admin`, `service_account` | supprimer (refusé si du stock est réservé) |
| `POST /v1/inventory/reserve` | `admin`, `service_account` | réserver (saga) |
| `POST /v1/inventory/release` | `admin`, `service_account` | rendre une réservation (compensation) |

## Réservation atomique et idempotente

```
INSERT stock_moves (… idempotency_key)  ON CONFLICT DO NOTHING   → déjà traité : on ne refait rien
UPDATE stock SET reserved = reserved + qty
  WHERE product_id = … AND on_hand - reserved >= qty             → 0 ligne : 409 « Insufficient stock »
```

* La condition `on_hand - reserved >= qty` est évaluée **dans l'UPDATE** : deux commandes simultanées ne peuvent
  pas réserver le même dernier exemplaire.
* En cas d'échec, la transaction est annulée (la ligne de `stock_moves` aussi) : une nouvelle tentative est réévaluée.
* `release` exige qu'une réservation existe pour cette commande et ce produit.

## Codes de réponse utiles

`404` produit sans ligne de stock · `409` stock insuffisant, capacité d'entrepôt dépassée, `on_hand` sous le réservé,
ligne déjà existante · `403` rôle insuffisant.

## Configuration

`DB_*` (rôle `inventory_svc`), `JWT_SECRET`.

## Vérifier

```bash
curl -s -H "Authorization: Bearer $ADMIN" http://localhost:8000/v1/inventory/6
curl -s -H "Authorization: Bearer $ADMIN" http://localhost:8000/v1/warehouses   # Paris Nord : 91 % → saturation_proche
```

SQL (preuve de la saga) : `SELECT kind, qty FROM inventory.stock_moves WHERE order_ref = '#48300' ORDER BY id;`

## Limites

* `used` est mis à jour par le service à chaque changement de `on_hand` ; il n'est pas recalculé depuis les produits.
* Les entrepôts sont une table de référence ; un produit appartient à un seul entrepôt.
