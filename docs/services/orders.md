# Service Orders

**Rôle :** créer et lire les commandes, et **orchestrer la saga** entre Catalog, Stock et Payment.

| | |
|---|---|
| Techno | Python 3.12, FastAPI, psycopg 3 |
| Code | `services/orders/app/` (voir « Organisation du code ») |
| Données | PostgreSQL, schéma `orders`, rôle SQL `orders_svc` |
| Appelle | **Catalog** (prix), **Stock** (réserver / rendre), **Payment** (encaisser) |
| Décision associée | [ADR-003](../adr/ADR-003-api-gateway-resilience.md) |

## Organisation du code

Le service suit l'organisation d'un service Python du cours (équivalents Java entre parenthèses) :

```
services/orders/
  requirements.txt · requirements-dev.txt · Dockerfile · .env.example · pytest.ini
  app/
    main.py            crée l'application FastAPI et assemble les composants
    routers/           endpoints REST /v1/orders                    (controller)
    schemas/           entrées et sorties de l'API, en Pydantic     (dto)
    services/          logique métier : saga, idempotence           (service)
    clients/           appels Catalog, Stock, Payment + résilience  (client)
    repositories/      accès PostgreSQL, schéma orders              (repository)
    models/            les tables, en objets Python                 (entity)
    security/          vérifie le JWT et le rôle : 401 ou 403
    core/              configuration lue depuis .env, base, logs, métriques
    exceptions/        erreurs métier et format d'erreur commun {"detail", "code"}
  tests/               pytest : saga (service), endpoints
```

Les dépendances (repository, clients) sont **injectées** dans le service : la saga se teste sans réseau ni base
(`tests/fakes.py`). 19 tests, lancés avec `pytest` (voir « Vérifier »).

## Données (schéma `orders`)

| Table | Contenu |
|---|---|
| `customers` | clients du site (email unique, nom) |
| `orders` | référence (`#48291`), client, statut, total en centimes ; **partitionnée par mois** |
| `order_lines` | produits d'une commande (`product_id` sans clé étrangère, quantité, prix unitaire) |
| `idempotency_keys` | clé de la demande → commande créée |

Statuts : `pending`, `paid`, `payment_failed`, `cancelled`, `preparing`, `shipped`, `delivered`.

## Endpoints

| Méthode et route | Rôles | Description |
|---|---|---|
| `POST /v1/orders` | `admin`, `service_account`, `customer` | crée une commande (en-tête `Idempotency-Key` **obligatoire**) ; un client commande pour lui-même |
| `GET /v1/orders?limit=` | `admin`, `analyst`, `logistics`, `service_account`, `customer` | commandes récentes ; un client ne voit que les siennes |
| `GET /v1/orders/{ref}` | idem | une commande avec ses lignes ; la commande d'un autre client donne 403 |
| `POST /v1/orders/{ref}/status` | `admin`, `logistics`, `service_account` | étape de livraison suivante : `paid → preparing → shipped → delivered`, une à la fois (sinon 409 `delivery_step_refused`), publiée dans `deliveries.events` |
| `GET /v1/orders/by-product/{id}` | `admin`, `service_account` | ce produit a-t-il déjà été commandé ? (utilisé par Catalog) |

Corps de `POST /v1/orders` :

```json
{ "customer": { "email": "lea@example.test", "full_name": "Léa T." },
  "lines": [ { "product_id": 3, "qty": 1 } ] }
```

## La saga (création d'une commande)

1. **Catalog** : lecture du prix et du statut de chaque produit. Le client n'envoie jamais de prix. Produit inconnu ou archivé → 422.
2. **PostgreSQL** : client, commande, lignes et clé d'idempotence écrits dans **une seule transaction** (tout ou rien).
3. **Stock** : réservation de chaque ligne.
4. **Payment** : encaissement du total.
5. **Résultat** : `paid`. Sinon **compensation** : les réservations sont rendues.

| Cas | Statut final | Réponse HTTP |
|---|---|---|
| Tout réussit | `paid` | 201 |
| Paiement refusé (> 200 €) | `payment_failed`, stock rendu | 201 |
| Stock insuffisant | `cancelled`, réservations précédentes rendues | 409 |
| Stock, Payment ou Catalog indisponible | `cancelled`, stock rendu | 503 |

## Idempotence

Même `Idempotency-Key` envoyée deux fois : la première commande est renvoyée avec `"idempotent_replay": true`,
sans nouvelle réservation ni nouveau débit. Les clés envoyées à Stock et Payment sont dérivées de la référence
(`#48300:6:reserve`, `#48300:6:release`, `#48300:payment`).

## Résilience

Appels sortants : timeout 2 s, 2 nouvelles tentatives avec backoff, **circuit breaker** (3 échecs → ouvert 15 s),
bulkhead (10 appels simultanés par service). Métrique `circuit_breaker_state{target="stock"}` (0 fermé, 1 semi-ouvert, 2 ouvert).

## Configuration

`DB_*` (rôle `orders_svc`), `CATALOG_URL`, `STOCK_URL`, `PAYMENT_URL`, `JWT_SECRET`.

## Vérifier

```bash
docker run --rm -v "$PWD/services/orders":/srv -w /srv python:3.12-slim sh -c \
  "pip install -q -r requirements.txt -r requirements-dev.txt && python -m pytest -q"   # 19 passed
```

```bash
curl -s -X POST http://localhost:8000/v1/orders -H "Authorization: Bearer $ADMIN" \
  -H 'Content-Type: application/json' -H "Idempotency-Key: demo-$RANDOM" \
  -d '{"customer":{"email":"lea@example.test","full_name":"Léa T."},"lines":[{"product_id":6,"qty":3}]}'
# → payment_failed, puis GET /v1/inventory/6 : reserved = 0 (stock rendu)
```

## Limites

* Pas de SQLAlchemy ni d'Alembic : le SQL est écrit à la main dans `repositories/`, et le schéma est créé par les scripts de `volet1-storage/postgres/init/`.
* Orchestration centralisée : point de couplage, assumé (voir ADR-003).
* Une commande annulée reste enregistrée avec sa clé d'idempotence (rejouer la clé renvoie cette commande annulée).
* Connexions PostgreSQL ouvertes par requête, sans pool.

## Mises à jour
* **Rôle customer** : peut créer une commande seulement pour son e-mail (403 sinon), lister et lire uniquement ses commandes (403 sur celle d'un autre, code `not_your_order`).
* **Prix** : le service lit `effectivePriceCents` dans le catalogue (remise comprise).
* **Kafka** : l'issue finale de chaque commande est publiée sur `orders.events` (e-mail remplacé par un pseudonyme). Variable `KAFKA_BOOTSTRAP`.
* **Pool de connexions** (`psycopg_pool`) : débit x2,5 et latence p95 de 94 à 35 ms (voir `docs/performance.md`).
* **Bulkhead** : attend jusqu'à 2 s un créneau libre au lieu de refuser tout de suite (29 erreurs 503 → 0 dans le test de course au stock).
* 23 tests pytest.
