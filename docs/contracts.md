# Contrats d'API

Les contrats sont la référence des API. Le code doit les respecter, et c'est vérifié automatiquement.

| Service | Contrat |
|---|---|
| Auth (REST) | `contracts/openapi/auth.yaml` |
| Orders (REST) | `contracts/openapi/orders.yaml` |
| Stock (REST) | `contracts/openapi/stock.yaml` |
| Payment (REST, interne) | `contracts/openapi/payment.yaml` |
| Dashboard (REST) | `contracts/openapi/dashboard.yaml` |
| Tracking (REST, public) | `contracts/openapi/tracking.yaml` |
| Catalog (GraphQL) | `contracts/catalog.graphql` |
| Événements Kafka (4 topics) | `contracts/asyncapi/events.yaml` (AsyncAPI 3.0) |

Chaque contrat OpenAPI 3.1 déclare la sécurité (`bearerAuth`, opérations publiques avec `security: []`), les paramètres et leurs limites,
les corps de requête, les codes de réponse (dont 401, 403, 404, 409, 422, 429, 503) et le schéma de chaque réponse.
Le contrat GraphQL décrit les requêtes, les mutations, les droits et les codes d'erreur. Le contrat AsyncAPI décrit chaque topic (clé, producteur) et le schéma de ses messages.

## Vérifications

| Commande | Ce qui est vérifié | Quand |
|---|---|---|
| `make contract-test` | Le code et le contrat ont les mêmes routes, paramètres (type, obligatoire, limites, valeur par défaut), champs de requête, codes de succès, sécurité. Le schéma GraphQL du code n'a aucun changement cassant ou risqué par rapport au contrat, dans les deux sens. | à chaque commit (CI), sans base de données |
| `make contract-test-live` | 44 vérifications sur la plateforme : appels réels (succès et erreurs, plusieurs rôles) dont chaque réponse respecte le schéma du contrat pour son code ; requêtes GraphQL de l'application web et du service Orders valides selon le contrat ; vrais messages lus dans les quatre topics Kafka, valides selon le contrat AsyncAPI. | plateforme démarrée |

Les tests ont été vérifiés en introduisant volontairement des écarts : champ supprimé, limite modifiée, code de succès changé, route publique devenue protégée,
route absente, champ GraphQL supprimé, argument GraphQL ajouté, champ de réponse exigé par le contrat mais absent. Chaque écart fait échouer le test avec un message précis.

## Comment on fait évoluer une API

1. On modifie d'abord le contrat (par exemple un nouveau champ), on le relit en équipe.
2. `make contract-test` échoue : le code ne respecte plus le contrat.
3. On modifie le code jusqu'à ce que le test passe, puis `make contract-test-live` sur la plateforme.

## Historique, à dire franchement

Les premiers services ont été écrits avant leurs contrats : les fichiers OpenAPI étaient alors générés depuis le code. L'écart avec la démarche « contract-first »
demandée par le sujet a été corrigé : les contrats ont été réécrits à la main (descriptions, sécurité, erreurs, schémas de réponse, absents des fichiers générés)
et sont devenus la référence, imposée par la CI. Les fichiers générés (`docs/api/`) ont été retirés pour ne garder qu'une seule source.
