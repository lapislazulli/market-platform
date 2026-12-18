# ADR-005 : Data lake en 4 zones, Delta Lake sur MinIO

**Statut :** acceptée · **Volet :** 2

## Contexte
Il faut réunir des sources différentes (PostgreSQL, catalogue MongoDB, événements Kafka, fichiers Instacart), garder l'historique,
contrôler la qualité et protéger les données personnelles.

## Options
| Option | Points forts | Points faibles |
|---|---|---|
| **Delta Lake** | retour arrière (`RESTORE`), `OPTIMIZE`, écritures atomiques, simple avec Spark | écosystème plus lié à Spark |
| Apache Iceberg | format ouvert, très bien supporté par plusieurs moteurs | plus de configuration (catalogue) pour le même résultat ici |
| Parquet seul | simple | pas d'historique ni d'écriture atomique |

## Décision
* **CAP/BASE** : le lac est un système BASE, cohérent « à terme ». Il est en retard de quelques minutes sur les bases (snapshot batch, Kafka incrémental),
  ce qui convient à l'analyse ; les décisions qui doivent être exactes (stock, paiement) restent dans PostgreSQL (ACID). Delta garantit seulement
  qu'un lecteur ne voit jamais une écriture à moitié faite (transactions par table).
* Stockage objet **MinIO** (compatible S3), bucket `market-lake`. L'image officielle n'est plus publiée sur Docker Hub : on utilise la
  version Bitnami (`bitnamilegacy/minio`), qui ne reçoit plus de mises à jour.
* **Zones** : `raw` (tel que reçu), `staging` (typé, dédoublonné, données personnelles remplacées), `curated` (lignes qui respectent les règles de qualité),
  `quarantine` (lignes refusées avec la liste des règles non respectées), `consumption` (tables prêtes pour l'analyse).
* **Ingestion** : batch JDBC depuis PostgreSQL ; catalogue MongoDB lu par son API GraphQL (comme tout autre client) ; Kafka avec le mode
  streaming `availableNow` et un checkpoint (lit seulement les nouveaux messages) ; fichiers CSV Instacart.
* **Données personnelles** : l'e-mail devient un pseudonyme (hash SHA-256 avec une clé secrète, 12 caractères) dès `staging`, le nom est supprimé.
  Le même pseudonyme est calculé par le service Orders dans les événements Kafka : les deux sources se joignent sans jamais montrer l'e-mail.
* **Sécurité** : le lake lit PostgreSQL avec un rôle `lake_reader` en lecture seule, sans accès au schéma `auth`.
* **Qualité** : règles en code (valeurs nulles, doublons, quantités positives, calories entre 0 et 900, Nutri-Score de A à E, etc.). Rapport par règle
  dans `consumption/quality_report` et `docs/lake/quality_report.md`.
* **Catalogue de données** : table `consumption/data_catalog` et `docs/lake/data_catalog.md` (source, responsable, données personnelles, lignes, version, dernière mise à jour).

## Conséquences
* (+) Retour arrière démontré (476 → 74 → 476 lignes), compaction mesurée (80 fichiers → 1, requête x2,1).
* (+) Les données réelles passent les règles, sauf 443 anciens événements de commande publiés avant le pseudonyme à clé (SHA-256 simple de l'e-mail) :
  la règle `pseudonym_matches_orders` les met en quarantaine au lieu de les servir. `pipeline.py quality-demo` injecte 5 lignes fausses pour montrer le mécanisme.
* (−) Image MinIO ancienne et sans mise à jour : à remplacer par un service S3 maintenu en production.
* (−) Catalogue et qualité sont du code maison, pas un outil dédié (DataHub, Great Expectations).
* (−) Le jeu de données Instacart est un échantillon de 2 988 clients (50 053 commandes), pas les 3,4 millions de commandes, pour tenir sur un portable.
