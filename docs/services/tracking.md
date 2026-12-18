# Service Tracking

**Rôle :** recevoir le parcours des visiteurs sur le site et l'envoyer dans Kafka (topic `clicks.events`, clé = session).

| | |
|---|---|
| Techno | Python 3.12, FastAPI, confluent-kafka |
| Code | `services/tracking/main.py` |
| Contrat | `contracts/openapi/tracking.yaml` |
| Données | aucune base : Kafka seulement |
| Rôles | public, comme la boutique. Un jeton envoyé est vérifié (faux jeton = 401) et seul l'id du compte est ajouté |
| Gateway | `POST /v1/events`, 30 requêtes par seconde et par IP |

## Endpoint

`POST /v1/events` avec `{"events": [...]}`, 1 à 50 événements, réponse 202 `{"accepted": n}`.

| Champ | Contrainte |
|---|---|
| `type` | `page_view`, `product_view`, `search`, `add_to_cart`, `remove_from_cart`, `checkout` |
| `session_id` | 8 à 64 caractères, tiré au hasard par le navigateur (localStorage), aucune donnée personnelle |
| `product_id`, `qty` | produit concerné, quantité de 1 à 100 |
| `page`, `query` | onglet (40 caractères au plus), texte recherché (80 au plus) |
| `ts` | heure du navigateur, gardée dans `client_ts` |

L'heure de l'événement (`ts`) est l'heure de réception par le service. Une horloge de navigateur fausse, ou forgée, ne peut donc pas avancer le watermark de Spark
et fermer les visites des autres. Si Kafka ne répond pas, la réponse est 503 et le site continue de fonctionner (les envois partent en arrière-plan).

## Qui envoie

- La web app (`web/app.js`) : file d'attente envoyée toutes les 3 secondes, à 20 événements ou à la validation du panier.
- Le rejeu Instacart (`make replay`) : une visite par commande, et une visite sur 4 qui remplit un panier sans commander.

## Vérifier

```bash
curl -s -X POST http://localhost:8000/v1/events -H 'Content-Type: application/json' \
  -d '{"events":[{"type":"page_view","session_id":"demo-session-1","page":"shop"}]}'
python3 tests/e2e/events.py      # clics -> Spark -> tableau de bord, paniers abandonnés, alertes (environ 5 min)
```
