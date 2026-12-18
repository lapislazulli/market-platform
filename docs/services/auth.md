# Service Auth

**Rôle :** authentifier les utilisateurs de l'équipe Market, délivrer les jetons JWT et administrer les
utilisateurs et les rôles (RBAC).

| | |
|---|---|
| Techno | Python 3.12, FastAPI, bcrypt, PyJWT |
| Code | `services/auth/main.py` |
| Données | PostgreSQL, schéma `auth`, rôle SQL `auth_svc` |
| Accès externe | via le gateway (`/v1/auth/*`, `/v1/admin/*`) |
| Appelle | aucun service |

## Données (schéma `auth`)

| Table | Contenu |
|---|---|
| `users` | email, `password_hash` (bcrypt), `is_active` |
| `roles` | les 6 rôles |
| `user_roles` | association utilisateur ↔ rôle (un utilisateur peut avoir plusieurs rôles) |
| `access_log` | tentatives de connexion (200 / 401) |

Les « utilisateurs » (équipe Market) n'ont **aucun lien** avec les « clients » du site (`orders.customers`).

## Endpoints

| Méthode et route | Rôle requis | Description |
|---|---|---|
| `POST /v1/auth/login` | public | email + mot de passe → jeton d'accès (15 min) + jeton de renouvellement |
| `POST /v1/auth/register` | public (30 par minute et par IP) | inscription client : donne seulement le rôle `customer` |
| `POST /v1/auth/refresh` | public (jeton de renouvellement) | nouveau jeton d'accès ; les rôles sont relus en base |
| `GET /v1/auth/me` | tout jeton valide | identité et rôles de l'appelant |
| `GET /v1/auth/verify` | — (interne) | utilisé par le gateway ; renvoie 200 ou 401 |
| `GET /v1/auth/accounts/{account_id}` | `admin`, `service_account` (interne) | e-mail d'un compte, pour Orders (le jeton n'en contient pas) |
| `GET /v1/admin/users` | `admin` | liste des utilisateurs et de leurs rôles |
| `POST /v1/admin/users` | `admin` | créer un utilisateur (mot de passe ≥ 8 caractères) |
| `POST /v1/admin/roles` | `admin` | attribuer un rôle à un utilisateur |

## Les 6 rôles

`admin` · `catalog_manager` · `analyst` · `logistics` · `service_account` (jeton court entre services, sans connexion à l'écran) · `customer` (client du site, inscription libre). Matrice complète : [docs/security.md](../security.md).

## Le jeton JWT

Contient `sub` (identifiant du compte, **pas l'e-mail**), `roles`, `typ` (`access` ou `refresh`), `iat`, `exp`. Signé en HS256 avec `JWT_SECRET`.
Il est signé mais **lisible** : on n'y met aucune donnée sensible. Orders retrouve l'e-mail d'un client par `GET /v1/auth/accounts/{account_id}` (mis en cache 5 minutes).

## Initialisation (au démarrage)

Le service crée les 6 rôles et 5 comptes de démonstration (`admin@`, `catalog@`, `analyst@`, `logistics@`, `customer@market.test`)
avec le mot de passe `DEMO_PASSWORD` du `.env`, haché en bcrypt. Aucun mot de passe ni hash n'est dans le dépôt.

## Configuration (variables d'environnement)

`DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER=auth_svc`, `DB_PASSWORD`, `JWT_SECRET`, `JWT_ACCESS_TTL_MINUTES`,
`JWT_REFRESH_TTL_DAYS`, `DEMO_PASSWORD`.

## Vérifier

```bash
make token EMAIL=analyst@market.test                       # affiche un JWT
curl -s -X POST http://localhost:8000/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"admin@market.test","password":"mauvais"}'    # 401
curl -s -H "Authorization: Bearer $ADMIN" http://localhost:8000/v1/admin/users   # 200 (admin)
```

## Limites

* Un rôle retiré n'est pris en compte qu'au prochain renouvellement du jeton (15 min).
* HS256 avec secret partagé ; RS256 recommandé en production.

## Mises à jour : rôle customer
* Sixième rôle `customer`. `POST /v1/auth/register` (public, 30 requêtes par minute et par IP) crée un compte client, et seulement ce rôle.
* Compte de démonstration : `customer@market.test`. L'e-mail de connexion est insensible à la casse.
* Droits du client : lire le catalogue, créer une commande pour son propre e-mail, lire uniquement ses commandes. Voir ADR-006.
