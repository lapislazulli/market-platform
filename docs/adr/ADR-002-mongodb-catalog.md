# ADR-002 — MongoDB pour le catalogue produits

**Statut :** acceptée · **Volet :** 1 (Stockage SQL & NoSQL)

## Contexte
Les produits **n'ont pas les mêmes caractéristiques** : un casque a une autonomie et une version
Bluetooth, une chaussure a une pointure et un genre, un chargeur a une puissance et une liste de ports.
Le catalogue est surtout lu (fiches, recherche), modifié rarement, et son schéma évolue avec les catégories.

## Options
| Option | Points forts | Points faibles |
|---|---|---|
| **MongoDB** | document JSON : `attributes` libre par produit, index texte, schéma validable | pas de clé étrangère ; transactions multi-documents moins naturelles |
| PostgreSQL + colonnes | un seul moteur, contraintes strictes | des dizaines de colonnes presque vides, ou une table clé/valeur peu lisible |
| PostgreSQL + `JSONB` | souple et transactionnel | catalogue mélangé aux données transactionnelles ; moins d'isolation entre services |

## Décision
**MongoDB**, base `market_catalog`, collection `catalog`, **un document par produit**.
* Champs fixes validés par `$jsonSchema` : `product_id`, `name`, `category`, `price_cents`, `status`.
  Le bloc `attributes` reste **libre** : c'est l'intérêt du NoSQL ici (voir les 6 produits de démonstration).
* `status` = `active` | `inactive` : un produit déjà commandé est **archivé, jamais supprimé**.
* Index : `product_id` **unique**, `category`, `status`, et un **index texte français** (nom pondéré 10, description 5).
* `product_id` est attribué par l'application (compteur atomique) ; prix en centimes, comme dans PostgreSQL.
* Utilisateur applicatif `catalog_svc` (`readWrite` sur cette base uniquement), même principe d'isolation que les rôles SQL.
* Choix côté CAP : la cohérence stricte n'est pas critique ici, la disponibilité en lecture prime.

## Conséquences
* (+) Ajouter une catégorie avec de nouveaux attributs ne demande aucune migration.
* (−) **Aucune clé étrangère** entre `product_id` (Mongo) et les tables PostgreSQL : le **code** vérifie le lien.
  Concrètement : Orders lit prix et statut via l'API Catalogue ; Catalogue consulte Orders avant une suppression ;
  la création d'un produit crée aussi sa ligne de stock (saga, avec compensation).
* (−) Cohérence entre deux moteurs assurée par le code, donc à tester (c'est le cas : scénarios saga vérifiés).
* Plan B : si les besoins transactionnels du catalogue augmentent, migrer vers PostgreSQL `JSONB` sans changer l'API GraphQL.

## Mise à jour
Les catégories ont été étendues aux produits alimentaires (Produits laitiers, Boulangerie, Charcuterie, Plats préparés, Surgelés, Boissons, Fruits et légumes) avec 241 produits réels
d'Open Food Facts. Ils présentent 31 combinaisons d'attributs différentes (Nutri-Score, labels, allergènes, nutrition, conservation), ce qui confirme le choix d'un schéma souple.
Champs ajoutés : `discount_percent` et `discount_until` pour les remises anti-gaspillage (ADR-006).
