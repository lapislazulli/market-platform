# Sécurité : rôles et matrice des droits

## Deux contrôles

1. **Gateway (401).** NGINX demande `GET /v1/auth/verify` au service Auth pour chaque requête (`auth_request`). Sans jeton valide, la réponse est 401 et le service n'est pas appelé. Quelques routes sont publiques : connexion, inscription, refresh, lecture du catalogue (`/v1/graphql`) et événements du site (`/v1/events`).
2. **Service (403).** Chaque service relit le jeton et vérifie le rôle de l'action (`require_roles(...)` en REST, `authorize(...)` dans les resolvers GraphQL). Un refus est journalisé avec l'id du compte, ses rôles et l'action.

Le JWT ne contient que `sub` (id du compte) et `roles`, sans e-mail. Accès 15 min, refresh 7 jours.

## Rôles

| Rôle | Qui | Pour quoi |
|---|---|---|
| `admin` | équipe plateforme | tout, y compris les comptes |
| `catalog_manager` | équipe catalogue | produits, prix, remises anti-gaspillage |
| `analyst` | équipe data | lecture des commandes, du stock et du tableau de bord |
| `logistics` | entrepôts et magasins | lots, transferts, dons, étapes de livraison |
| `customer` | client du site (inscription libre) | passer commande, lire ses propres commandes |
| `service_account` | appels entre services (Orders → Stock, Payment...) | endpoints internes de la saga |
| *visiteur* | sans compte | lire le catalogue, envoyer ses événements de navigation |

## Matrice

✅ autorisé · 🔒 401 au gateway · ⛔ 403 dans le service · 👤 limité à ses propres données

| Endpoint | visiteur | customer | analyst | logistics | catalog_manager | admin | service_account |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| `POST /v1/auth/login`, `register`, `refresh` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `GET /v1/auth/me` | 🔒 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `GET /v1/auth/accounts/{id}` (interne) | 🔒 | ⛔ | ⛔ | ⛔ | ⛔ | ✅ | ✅ |
| `GET/POST /v1/admin/users`, `POST /v1/admin/roles` | 🔒 | ⛔ | ⛔ | ⛔ | ⛔ | ✅ | ⛔ |
| GraphQL : `products`, `product`, `availability`, `antiWasteOffers` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| GraphQL : créer, modifier, archiver, supprimer, remises | ⛔ | ⛔ | ⛔ | ⛔ | ✅ | ✅ | ⛔ |
| `POST /v1/orders` | 🔒 | 👤 | ⛔ | ⛔ | ⛔ | ✅ | ✅ |
| `GET /v1/orders`, `GET /v1/orders/{ref}` | 🔒 | 👤 | ✅ | ✅ | ⛔ | ✅ | ✅ |
| `POST /v1/orders/{ref}/status` (livraison) | 🔒 | ⛔ | ⛔ | ✅ | ⛔ | ✅ | ✅ |
| `GET /v1/orders/by-product/{id}` (interne) | 🔒 | ⛔ | ⛔ | ⛔ | ⛔ | ✅ | ✅ |
| `GET /v1/warehouses` | 🔒 | ⛔ | ✅ | ✅ | ⛔ | ✅ | ⛔ |
| `POST /v1/warehouses` | 🔒 | ⛔ | ⛔ | ✅ | ⛔ | ✅ | ⛔ |
| `GET /v1/inventory...` (niveaux, lots, à risque, pertes, localisation) | 🔒 | ⛔ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `POST /v1/inventory/lots`, `lots/expire`, `lots/{id}/action`, `PUT /v1/inventory/{id}` | 🔒 | ⛔ | ⛔ | ✅ | ⛔ | ✅ | ✅ |
| `POST/DELETE /v1/inventory`, `reserve`, `release` (saga) | 🔒 | ⛔ | ⛔ | ⛔ | ⛔ | ✅ | ✅ |
| `POST /v1/payments`, `GET /v1/payments/{ref}` | non exposé au gateway | | | | | ✅ | ✅ |
| `GET /v1/dashboard/summary` | 🔒 | ⛔ | ✅ | ✅ | ✅ | ✅ | ⛔ |
| `POST /v1/events` (navigation) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |

Notes :
- **customer** (note de l'enseignant) : il lit le catalogue sans se connecter et se connecte pour commander. `GET /v1/orders` ne renvoie que ses commandes, et `GET /v1/orders/{ref}` sur la commande d'un autre renvoie 403 (`not_your_order`).
- Sur `/v1/graphql` et `/v1/events`, un jeton envoyé est quand même vérifié : un jeton faux donne 401, même sur une route publique.
- Payment n'a pas de route au gateway : seul Orders l'appelle, sur le réseau interne.

## Où c'est testé

- `services/orders/tests/test_endpoints.py` : rôles par endpoint, données du client limitées à lui.
- `tests/e2e/smoke.py` : 401 sans jeton, 403 par rôle, le client ne voit que ses commandes.
- `tests/e2e/events.py` : événements publics, jeton faux refusé, un client ne peut pas changer une livraison (403).
- `tests/contract/test_runtime.py` : les réponses 401, 403 et 404 ont la forme déclarée dans `contracts/`.
