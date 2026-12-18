# Mesures de performance (avant / après)

Toutes les valeurs ci-dessous ont été mesurées sur la plateforme qui tourne en local (MacBook, Docker Desktop). Chaque ligne
indique la commande pour refaire la mesure. Les chiffres varient d'une machine à l'autre, le rapport avant/après est ce qui compte.

## 1. Base relationnelle (PostgreSQL)

| Mesure | Avant | Après | Changement |
|---|---:|---:|---|
| Recherche des commandes d'un client, 1 000 000 de lignes, 16 clients en parallèle, 10 s (pgbench) | 68 transactions/s, 236 ms | 13 894 transactions/s, 1,15 ms | index sur `customer_id`, débit x205 |
| Même requête sur 300 000 lignes (`make explain`) | 14,05 ms (Seq Scan) | 0,17 ms (Bitmap Index Scan) | index |
| Requête sur un mois (table partitionnée par mois) | lit les 4 partitions | lit 1 partition | partition pruning visible dans `EXPLAIN` |

Intégrité sous charge : la contrainte `CHECK (total_cents >= 0)` refuse toujours une ligne invalide pendant et après le test.
Sauvegarde et restauration : `make backup` puis `make restore-test` restaure dans une base jetable et compare les comptages (11 tables PostgreSQL et 2 collections MongoDB identiques).

## 2. API des commandes (service Orders)

Outil : `python3 loaders/loadtest.py --port 8102 --path "/v1/orders?limit=20" --threads 16 --seconds 15` (ports de développement, sans limite du gateway).

| | Sans pool de connexions | Avec pool de connexions | Changement |
|---|---:|---:|---|
| Débit | 248 req/s | 618 req/s | x2,5 |
| Latence p50 | 62,2 ms | 25,6 ms | |
| Latence p95 | 94,2 ms | 35,1 ms | |
| Latence p99 | 119,2 ms | 45,1 ms | |

Cause : avant, chaque requête ouvrait une nouvelle connexion PostgreSQL. Le pool (`psycopg_pool`, 2 à 20 connexions) les réutilise.

## 3. Course au stock (intégrité en concurrence)

`python3 tests/e2e/concurrency.py` : 80 acheteurs en parallèle (16 threads) pour 30 unités d'un produit.

| | Premier essai | Après correction |
|---|---|---|
| Commandes payées | 30 | 30 |
| Refus propres « stock insuffisant » (409) | 21 | 50 |
| Erreurs 503 | **29** | 0 |
| Surventes | 0 | 0 |

Le premier essai a montré que le bulkhead (10 appels simultanés vers Stock) refusait immédiatement le 11e appel. Il attend maintenant jusqu'à
2 s un créneau libre. Le stock n'a jamais été survendu dans les deux cas : la réservation est atomique en base.

## 4. Streaming (Kafka, Spark Structured Streaming)

Rejeu d'une journée réelle Instacart (`make replay`, 428 commandes en 6 minutes) avec un pic de 8 paiements refusés.

| Indicateur | Valeur |
|---|---|
| Événements : base de données / Kafka / Spark | 437 / 437 / 437 (identiques, revenu identique au centime) |
| Retard de lecture (lag) à la fin | 0 message |
| Durée moyenne d'un micro-batch | 738 ms (max 877 ms) |
| Débit de traitement maximal observé | 60 lignes/s |
| Reprise après arrêt de Spark (6 commandes passées pendant l'arrêt) | rattrapage en 9 s, comptages et revenu identiques, aucun doublon |
| Alertes déclenchées | `payment_failures` (critique) et `order_spike` (avertissement) dans la bonne minute |

## 5. Supervision

| Mesure | Avant | Après |
|---|---:|---:|
| Délai entre l'arrêt d'un service et l'alerte `ServiceDown` | 18 s | 2,3 à 5,1 s (3 essais) |

Réglage : évaluation des règles toutes les 2 s et `for: 0s` sur l'alerte de disponibilité. L'objectif du sujet est inférieur à 10 s.

## 6. Data lake (Delta Lake)

`make lake-demo` : même agrégation sur 486 860 lignes (Instacart), médiane de 5 essais.

| | Avant `OPTIMIZE` | Après |
|---|---:|---:|
| Fichiers | 80 | 1 |
| Temps de requête | 0,59 s | 0,28 s (x2,1) |
| Taille | 4,2 Mo | 3,4 Mo |

Retour arrière (time-travel) : suppression des commandes payées par erreur (476 → 74 lignes), lecture de la version précédente, puis
`RESTORE` : 476 lignes de nouveau.

## 7. Résilience et mise à l'échelle

`make scale-demo` : 3 copies du service Orders derrière le gateway.

| Test | Résultat |
|---|---|
| 150 requêtes réparties | 59 / 55 / 36 par instance, 0 échec |
| Arrêt d'une instance pendant 200 requêtes | 200 réussies, 0 échec |
| Stock arrêté, 4 commandes | 3 échecs en ~0,7 s puis rejet en 0,04 s (circuit breaker ouvert), reprise automatique |

## 8. Anti-gaspillage

Lots à risque (DLC dans 5 jours ou moins) : 362 avant les ventes, 222 après le rejeu de 437 commandes, car la vitesse de vente
(14 derniers jours) alimente le calcul.

## 9. Haute disponibilité de la base

| Mesure | Valeur |
|---|---|
| Écriture sur le primaire visible sur la réplica (5 essais) | 189 à 216 ms |
| Retard de rejeu annoncé par le primaire | 1 ms |
| Écriture sur la réplica | refusée (`read-only transaction`) |
| Bascule (`make failover-demo`, copie jetable) | réplica promue et en écriture 0,3 s après l'arrêt du primaire, 1 234 commandes sur 1 234 conservées |

## 10. Traces

Une commande (`POST /v1/orders`) donne une seule trace dans Jaeger : 35 spans, 4 services (orders, catalog, stock, payment), 16 requêtes SQL, 82 ms de bout en bout.

## 11. Indicateurs par rôle (tableau « Streaming et rôles » du sujet)

Mesuré sur la plateforme en marche par `python3 tests/perf/role_targets.py` (passe par le gateway comme un client, lit Prometheus et le schéma `analytics`).
Le script arrête lui-même Spark et le service Tracking pour mesurer la reprise et le délai d'alerte, puis les redémarre.

| Rôle | Indicateur | Cible du sujet | Mesuré | Atteint | Comment |
|---|---|---|---|---|---|
| service_account | commande complète (saga + paiement), p99 | < 2 s | 1155 ms | oui | 20 commandes via le gateway ; avec 20 mesures, le max borne le p99 |
| service_account | reprise après arrêt du job Spark (5 commandes pendant l'arrêt) | < 30 s | 14 s | oui | docker stop / start, jusqu'au comptage complet (démarrage JVM compris) |
| service_account | écart de comptage base / Spark (commandes du jour) | 0 | 0 (base 150, Spark 150) | oui | count(*) dans orders.orders contre analytics.kpi_minute |
| admin | taux d'erreur 5xx (30 dernières minutes) | < 1 % | 0.00 % | oui | Prometheus |
| admin | lag du consommateur Spark (dernier batch, orders) | < 1 000 | 0 | oui | analytics.pipeline_progress |
| admin | délai entre panne d'un service et alerte ServiceDown | < 10 s | 3.1 s | oui | docker stop market-tracking, lecture de ALERTS dans Prometheus |
| logistics | réception de lot → remplissage à l'écran, p95 | < 5 s | 2.9 s | oui | 5 réceptions, lecture de /v1/dashboard/summary toutes les 0,3 s |
| logistics | alertes de rupture proche levées | > 0 avant rupture | 3 | oui | alerte à 15 unités restantes, avant 0 (tests/e2e/events.py) |
| analyst | fraîcheur : commande → chiffre du jour | < 60 s | 2.4 s | oui | une commande, lecture du tableau de bord |
| analyst | temps de réponse de /v1/dashboard/summary, p95 | < 500 ms | 98 ms | oui | 30 appels via le gateway |
| catalog_manager | prix modifié → visible dans la boutique | < 1 min | 6 ms | oui | mutation puis lecture publique |
| catalog_manager | erreurs 5xx du catalogue (par seconde, 30 min) | ≈ 0 | 0.000 | oui | Prometheus |

Les mêmes indicateurs sont dans Grafana, une ligne par rôle (tableau `Market - platform health`).

## 12. Une optimisation qui fait bouger les indicateurs

### Partitions Spark et Kafka contre le retard (`make bench-lag`)

Même traitement que la requête `orders` (fenêtre d'une minute, watermark de 2 minutes, dédoublonnage), sur des topics séparés `bench.*` pour ne rien
mélanger aux vrais chiffres. Un arriéré de 300 000 événements est lu par lots de 30 000 au plus. Chaque lot écrit son retard dans
`analytics.pipeline_progress` (requêtes `bench_*`) : les courbes apparaissent dans le panneau « Pipeline lag per Spark query » de Grafana. Machine : 8 cœurs.

| Configuration | Partitions Kafka | Partitions de shuffle Spark | Durée moyenne d'un lot | Arriéré de 300 000 événements résorbé en |
|---|---:|---:|---:|---:|
| Réglage par défaut de Spark | 1 | 200 | 8 067 ms | 69 s |
| Moins de partitions de shuffle | 1 | 3 | 896 ms | 8 s |
| Plus de partitions Kafka | 3 | 3 | 698 ms | 9 s |
| Encore plus | 6 | 6 | 864 ms | 10 s |

Lecture :
- Le gain principal vient de `spark.sql.shuffle.partitions` : 200 petites tâches par lot coûtent plus cher que le calcul lui-même sur une seule machine.
  Le job de production est réglé à 3 (une par partition Kafka).
- Passer de 1 à 3 partitions Kafka réduit encore la durée d'un lot de 22 % : la lecture se fait en parallèle. Le temps total ne baisse plus, car un lot
  dure déjà moins que l'intervalle de déclenchement (1 s) : c'est le plafond de 30 000 par lot qui limite.
- Au-delà de 3, rien ne change sur cette machine : le coût de coordination compense le parallélisme. Sur un cluster, avec plus de cœurs, plus de partitions
  continueraient à faire baisser le retard. Les topics restent donc à 3 partitions.

### Déclenchement de la requête stock : 5 s → 1 s

Le tableau du sujet demande moins de 5 s entre un événement de stock et l'écran logistique. Mesure avant : **6,3 s** (p95, 5 réceptions de lot), cible manquée,
car la requête attendait jusqu'à 5 s avant de lire Kafka. La requête `stock` se déclenche maintenant chaque seconde (`STOCK_TRIGGER`), les autres restent à 5 s
(leur cible est de 60 s). Mesure après : **2,9 s**. Coût : un micro-batch par seconde sur un flux très faible, invisible sur le processeur.

### Correction du suivi du retard

Le suivi lisait seulement le dernier lot de chaque requête. Une requête avec état lance un lot vide juste après chaque lot de données (pour avancer le
watermark) : le suivi voyait presque toujours le lot vide, et le retard affiché ne bougeait plus. Il lit maintenant tous les lots (`recentProgress`).

