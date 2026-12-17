# ADR-001 — PostgreSQL pour les données transactionnelles (commandes, stock, paiement, auth)

**Statut :** acceptée · **Volet :** 1 (Stockage SQL & NoSQL)

## Contexte
Les commandes, le stock et les paiements doivent toujours être **exacts** : on ne doit pas vendre un
produit qui n'est plus en stock, ni débiter deux fois un client. Une commande doit s'enregistrer
**en entier ou pas du tout**. Le volume est élevé mais structuré (commandes, lignes, montants), avec des
règles d'intégrité claires (quantités > 0, montants ≥ 0, statuts limités).

## Options
| Option | Points forts | Points faibles |
|---|---|---|
| **PostgreSQL** | transactions ACID, clés étrangères, contraintes CHECK, partitionnement, schémas et rôles par service | montée en charge en écriture plus délicate (verticale d'abord) |
| MongoDB | schéma souple, scalabilité horizontale | opérations multi-documents plus lourdes ; l'intégrité est surtout dans le code |
| Cassandra | écriture massive, très disponible | cohérence éventuelle : une donnée peut être lue avec un peu de retard, inacceptable pour le stock |

## Décision
**PostgreSQL**, avec **un serveur, un schéma et un rôle SQL par service** (`orders`, `inventory`,
`payments`, `auth` ; rôles `orders_svc`, `inventory_svc`, `payments_svc`, `auth_svc`). Choix côté CAP :
on privilégie la **cohérence** (C) à la disponibilité pour ces domaines.

Mesures associées (vérifiées) :
* Un service ne lit jamais le schéma d'un autre : `orders_svc` → `payments.payments` donne *permission denied*.
* Clés étrangères **dans** un schéma ; **aucune** entre services (`product_id`, `order_ref` sont des liens
  vérifiés par le code via les API).
* Contraintes : `CHECK (qty > 0)`, `CHECK (total_cents >= 0)`, `CHECK (reserved <= on_hand)`, statuts énumérés.
* `orders` **partitionnée par mois** (clé primaire `(id, created_at)` : la clé de partition doit en faire partie).
* Idempotence : `stock_moves.idempotency_key` et `payments.idempotency_key` uniques.
* Prix en **centimes** (entiers) pour éviter les erreurs d'arrondi.

## Conséquences
* (+) Intégrité forte, saga et idempotence implémentables simplement avec des contraintes d'unicité.
* (−) Pas de jointure entre services : afficher le nom d'un produit dans une commande exige un appel à l'API Catalogue.
* (−) Une seule instance : pour grandir, d'abord un serveur plus puissant, puis des **réplicas en lecture**.
  Plan B : partitionner par date/région, ou isoler un schéma sur son propre serveur (le découpage par schéma le permet).
* À compléter : stratégie de sauvegarde / restauration testée et démonstration `EXPLAIN` avant/après index.
