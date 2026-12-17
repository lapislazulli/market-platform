# ADR-004 : Kafka et Spark Structured Streaming pour le temps réel

**Statut :** acceptée · **Volet :** 4

## Contexte
L'onglet « Vue d'ensemble » doit afficher le nombre de commandes, le chiffre d'affaires et des alertes quelques secondes après les faits.
Le traitement doit reprendre après une panne sans perdre ni compter deux fois un événement.

## Options
| Option | Points forts | Points faibles |
|---|---|---|
| **Spark Structured Streaming** | fenêtres, watermark, checkpoint intégrés ; même moteur que le batch du lake | micro-batch (quelques secondes), image lourde (1,2 Go) |
| Flink | vrai traitement événement par événement | autre outil à apprendre et à déployer, pas de réutilisation pour le lake |
| Consommateur Python simple | très léger | fenêtres, état et reprise à écrire soi-même |

## Décision
* Topic `orders.events`, 3 partitions, clé = référence de commande. Le service Orders publie l'issue finale de chaque commande
  (payée, paiement refusé, annulée) avec un producteur idempotent (`acks=all`).
* Spark lit Kafka, regroupe par **fenêtre d'une minute** sur la date de l'événement, avec un **watermark de 2 minutes**.
  `dropDuplicatesWithinWatermark(event_id)` écarte un événement reçu deux fois.
* Le résultat est écrit dans PostgreSQL (`analytics.kpi_minute`) par **upsert sur la fenêtre** : rejouer un batch donne le même tableau.
  Livraison au moins une fois + écriture idempotente = comptage exact une seule fois (« effectively-once »).
* Le **checkpoint** est sur un volume Docker : après un arrêt, Spark repart à l'offset qu'il avait atteint.
* Deux alertes : `payment_failures` (au moins 5 paiements refusés et 10 % des commandes de la minute) et `order_spike` (150 commandes par minute).
* Indicateurs du flux : table `analytics.pipeline_progress` (lignes lues, débit, durée du batch, retard en messages), affichée dans Grafana.

## Conséquences
* (+) Mesuré : base, Kafka et Spark donnent les mêmes totaux (437 commandes, même revenu) ; rattrapage en 9 s après un arrêt.
* (−) La publication Kafka est « au mieux » : sans table d'envoi transactionnelle (outbox), un événement peut se perdre si Kafka est indisponible
  longtemps. La requête de rapprochement base / Kafka / Spark le montrerait.
* (−) Un événement qui arrive plus de 2 minutes en retard est ignoré.
* (−) Spark tourne en mode local sur une seule machine. La montée en charge passerait par plus de partitions et un cluster.
* Plan B : remplacer le puits PostgreSQL par une table Delta si le volume de fenêtres devient grand.
