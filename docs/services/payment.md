# Service Payment

**Rôle :** encaisser une commande. Service **interne** : il n'est pas publié par le gateway et n'est appelé
que par Orders.

| | |
|---|---|
| Techno | Python 3.12, FastAPI, psycopg 3 |
| Code | `services/payment/main.py` |
| Données | PostgreSQL, schéma `payments`, rôle SQL `payments_svc` |
| Appelé par | Orders |
| Appelle | aucun service |

## Règle métier

Les montants **supérieurs à 200 €** (20 000 centimes) sont **refusés** : statut `failed`, raison `amount_above_limit`.
Sinon : statut `captured`. Cette règle vient de l'exemple du sujet.

## Données (schéma `payments`)

| Colonne | Rôle |
|---|---|
| `order_ref` | référence de la commande (lien vérifié par le code, **pas de clé étrangère**) |
| `amount_cents` | montant en centimes (≥ 0) |
| `status` | `pending`, `authorized`, `captured`, `failed`, `refunded` |
| `failure_reason` | motif du refus |
| `idempotency_key` | **unique** : une demande répétée n'encaisse qu'une fois |

## Endpoints

| Méthode et route | Rôles | Description |
|---|---|---|
| `POST /v1/payments` | `admin`, `service_account` | encaisse ; renvoie `captured` ou `failed` |
| `GET /v1/payments/{order_ref}` | `admin`, `service_account` | dernier paiement d'une commande |

Corps de `POST /v1/payments` :

```json
{ "order_ref": "#48300", "amount_cents": 44700, "idempotency_key": "#48300:payment" }
```

Réponse : `{"id": …, "order_ref": "#48300", "amount_cents": 44700, "status": "failed",
"failure_reason": "amount_above_limit", "idempotent_replay": false}`.

## Idempotence

Même `idempotency_key` envoyée deux fois : le premier résultat est renvoyé avec `"idempotent_replay": true`,
**rien n'est encaissé de nouveau**.

## Configuration

`DB_*` (rôle `payments_svc`), `JWT_SECRET`.

## Vérifier

Le service n'est pas joignable depuis l'extérieur (le gateway répond 404). Pour le tester, passer par Orders :

```bash
# commande de 447 € → payment_failed / amount_above_limit
curl -s -X POST http://localhost:8000/v1/orders -H "Authorization: Bearer $ADMIN" \
  -H 'Content-Type: application/json' -H "Idempotency-Key: demo-$RANDOM" \
  -d '{"customer":{"email":"lea@example.test","full_name":"Léa T."},"lines":[{"product_id":6,"qty":3}]}'
```

SQL : `SELECT order_ref, amount_cents, status, failure_reason FROM payments.payments ORDER BY id DESC LIMIT 5;`

## Limites

* Simulation : aucun vrai prestataire de paiement, la règle des 200 € tient lieu de refus bancaire.
* Pas de remboursement implémenté (le statut `refunded` existe dans le schéma).
