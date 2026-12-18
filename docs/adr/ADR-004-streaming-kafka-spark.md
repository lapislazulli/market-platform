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
* Trois autres topics, 3 partitions chacun :
  * `clicks.events` (clé = session), publié par le service Tracking à partir du site : pages vues, produits vus, recherches, ajouts et retraits du panier, validation.
    L'heure de l'événement est l'heure de réception, pas celle du navigateur : une horloge fausse ne peut pas avancer le watermark.
  * `stock.events` (clé = site), publié par Stock **après le commit** : réception, réservation, libération, don, transfert, péremption, avec le remplissage du site après le mouvement.
  * `deliveries.events` (clé = commande), publié par Orders à chaque étape de livraison (`paid → preparing → shipped → delivered`, une étape à la fois, sinon 409).
* Le job Spark lance quatre requêtes, chacune avec son checkpoint :
  * `orders` : commandes et chiffre d'affaires par minute, alertes ci-dessous ;
  * `clicks` : trafic par minute (`analytics.clicks_minute`) ;
  * `carts` : une ligne par visite avec une **fenêtre de session** (fin après 2 min d'inactivité, `analytics.cart_sessions`), alerte `abandoned_carts` à partir de 5 paniers abandonnés dans la même minute ;
  * `stock` : dernier taux de remplissage de chaque site (`analytics.warehouse_fill_live`), alerte `warehouse_full_<site>` au-dessus de 90 %. Un événement plus ancien ne remplace pas une valeur plus récente.
* `deliveries.events` n'a pas de requête temps réel : le lac en tire les délais de livraison (`consumption.delivery_times`).
* Indicateurs du flux : table `analytics.pipeline_progress`, une ligne par batch et par requête (lignes lues, débit, durée du batch, retard en messages), affichée dans Grafana.

## Conséquences
* (+) Mesuré : base, Kafka et Spark donnent les mêmes totaux (437 commandes, même revenu) ; rattrapage en 9 s après un arrêt.
* (−) La publication Kafka est « au mieux » : sans table d'envoi transactionnelle (outbox), un événement peut se perdre si Kafka est indisponible
  longtemps. La requête de rapprochement base / Kafka / Spark le montrerait.
* (−) Un événement qui arrive plus de 2 minutes en retard est ignoré.
* (−) Une visite n'est écrite qu'une fois le watermark passé après sa fin (2 min d'inactivité + 2 min de retard admis) : un panier abandonné apparaît environ 4 minutes après le dernier clic.
* Mesuré (`tests/e2e/events.py`, 15/15) : clics visibles dans le tableau de bord en moins de 10 s, 6 paniers abandonnés comptés et alertés, remplissage d'un site mis à jour après une réception de lot, étape de livraison lue dans `deliveries.events`.
* (−) Spark tourne en mode local sur une seule machine. La montée en charge passerait par plus de partitions et un cluster.
* Plan B : remplacer le puits PostgreSQL par une table Delta si le volume de fenêtres devient grand.
