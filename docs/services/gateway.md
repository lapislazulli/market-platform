# Service Gateway (API Gateway)

**Rôle :** point d'entrée unique de la plateforme. Il vérifie l'identité de l'appelant, limite le débit et
route chaque requête vers le bon service.

| | |
|---|---|
| Techno | NGINX 1.27 (image `nginx:1.27-alpine`) |
| Port hôte | **8000** (seul port applicatif publié) |
| Configuration | `infra/gateway/nginx.conf` |
| Données | aucune |
| Décision associée | [ADR-003](../adr/ADR-003-api-gateway-resilience.md) |

## Ce qu'il fait

1. **Authentification** : pour chaque requête protégée, NGINX appelle le service Auth (`auth_request`,
   route interne `/v1/auth/verify`). Jeton absent, invalide ou expiré → **401** `{"detail":"Missing or invalid token"}`.
2. **Limitation de débit** : 20 requêtes/s par IP (rafale de 40) ; 30 connexions ou inscriptions par minute ; 30 envois d'événements par seconde ;
   300 requêtes/s pour les fichiers de l'application web → **429** au-delà.
3. **Routage** par préfixe :

| Chemin | Service | Protégé par JWT |
|---|---|---|
| `/v1/auth/login`, `/v1/auth/register`, `/v1/auth/refresh` | Auth | non (c'est ainsi qu'on obtient un jeton) |
| `/v1/auth/*`, `/v1/admin/*` | Auth | oui |
| `/v1/orders*` | Orders | oui |
| `/v1/inventory*`, `/v1/warehouses` | Stock | oui |
| `/v1/graphql` | Catalog | non : le catalogue se lit sans compte ; un jeton envoyé est vérifié, et les mutations exigent un rôle |
| `/v1/dashboard*` | Dashboard | oui |
| `/v1/events` | Tracking | non (événements du site) ; un jeton envoyé est vérifié |
| `/`, `/app/*` | application web (fichiers statiques) | non |
| `/health` | gateway | non |
| `/v1/auth/verify` | — | **404** (route interne, non exposée) |
| `/v1/payments*`, `/metrics` | — | **404** (services internes non publiés) |

Les routes marquées **404** répondent 404 avec un jeton valide (et 401 sans jeton : l'identité est vérifiée en premier).

Le gateway ne vérifie que l'**identité** (401). Les **droits par rôle** (403) sont contrôlés dans chaque service.

## Points techniques

* Résolveur DNS Docker (`127.0.0.11`) et noms de services dans des variables : NGINX démarre même si un service est arrêté.
* Journal d'accès sur la sortie standard avec l'utilisateur authentifié (`X-User`).

## Vérifier

```bash
curl -i http://localhost:8000/health                   # 200
curl -i http://localhost:8000/v1/orders                # 401 (pas de jeton)
curl -i http://localhost:8000/v1/payments/48291        # 404 (non exposé)
```

## Limites

* Pas de TLS (démonstration locale). CORS limité aux origines `localhost`.
* NGINX offre moins de plugins que Kong ; plan B décrit dans l'ADR-003.
