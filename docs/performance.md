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
