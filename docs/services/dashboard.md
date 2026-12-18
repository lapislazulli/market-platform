# Service Dashboard

**Rôle :** fournir les chiffres de l'onglet « Vue d'ensemble » (`GET /v1/dashboard/summary`).

| | |
|---|---|
| Techno | Python 3.12, FastAPI |
| Code | `services/dashboard/main.py` |
| Données | PostgreSQL, schéma `analytics` (rôle `analytics_svc`), écrit par le job Spark |
| Appelle | Stock (niveaux de stock, lots à risque, bilan du gaspillage) |
| Rôles | `admin`, `catalog_manager`, `analyst`, `logistics` (un client reçoit 403) |

## Contenu de la réponse
Commandes et chiffre d'affaires du jour, panier moyen, paiements refusés, commandes annulées, taux de rupture, produits en tension, commandes par minute,
alertes récentes, lots à risque dans les 3 jours, bilan du gaspillage sur 30 jours,
trafic du site (`traffic` : pages vues, produits vus, ajouts au panier, validations, taux de conversion, paniers abandonnés, depuis `clicks.events`),
remplissage de chaque site en direct (`warehouses_live`, depuis `stock.events`), état du pipeline de la requête `orders` (retard, durée du dernier batch) et fraîcheur des données.

Aucune valeur n'est écrite à la main : les chiffres viennent de `kafka → spark → analytics` (`kpi_minute`, `clicks_minute`, `cart_sessions`, `warehouse_fill_live`) et de l'API Stock. Si Stock est arrêté, les indicateurs
Spark restent disponibles et les champs de stock valent `null`.

## Vérifier
```bash
curl -s -H "Authorization: Bearer $ANALYST" http://localhost:8000/v1/dashboard/summary
```
