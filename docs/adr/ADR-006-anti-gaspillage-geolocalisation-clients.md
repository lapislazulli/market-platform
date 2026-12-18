# ADR-006 : anti-gaspillage, géolocalisation des produits et rôle client

**Statut :** acceptée · **Volets :** 1, 3 (bonus)

## Contexte
Les produits frais périment. La plateforme doit repérer le stock qui risque de rester invendu et proposer une action (remise, transfert, don).
Le client doit voir où trouver un produit près de chez lui. Les clients peuvent consulter le catalogue sans compte mais doivent s'identifier pour commander.

## Options

| Sujet | Options étudiées | Retenu |
|---|---|---|
| Suivi des dates limites | une date par produit (simple, faux dès qu'il y a deux livraisons) · un lot par réception | lots |
| Remise | prix par lot dans Orders (exact, mais la commande devrait choisir le lot avant le paiement) · remise sur le produit dans le catalogue | produit |
| Distance | PostGIS (index spatial, une extension de plus) · index géographique MongoDB (mais les sites sont dans PostgreSQL) · Haversine en SQL sur 12 sites | Haversine |

**CAP/BASE** : la réservation dans les lots reste cohérente (C, transaction PostgreSQL avec verrou de ligne) ; les offres anti-gaspillage affichées
au public peuvent avoir quelques secondes de retard (A), une offre épuisée est refusée au moment de la commande.

## Décisions
* **Lots** : le stock est suivi par lot (quantité reçue dans un lieu avec une date limite). `stock.on_hand` et `stock.reserved` restent le total par produit.
* **FEFO** (premier périmé, premier sorti) : une réservation prend dans les lots qui expirent en premier, jamais dans un lot périmé. Le service garde les lots consommés
  pour que l'annulation (saga) rende les unités aux mêmes lots.
* **Risque** : un lot est à risque si `quantité restante > ventes par jour x jours restants`. Les ventes par jour viennent des réservations des 14 derniers jours.
* **Action suggérée** : don le dernier jour ; transfert (au moins 2 jours restants et un magasin à moins de 50 km presque sans stock) ; sinon remise de 15 %, 30 % ou 50 %
  selon la date. Don, transfert et radiation des lots expirés sont des actions réelles, journalisées dans `waste_events`.
* **Remise au niveau du produit** (catalogue) : plus simple que de gérer un prix par lot dans Orders. Limite : la remise s'applique aussi aux lots plus frais.
* **Géolocalisation** : latitude et longitude sur chaque site, distance de Haversine calculée par le service Stock. Les 12 magasins ont de vraies coordonnées de rues
  françaises (API Adresse), les noms sont fictifs.
* **Rôle `customer`** : inscription publique (`/v1/auth/register`) qui ne donne que ce rôle. Lecture du catalogue sans jeton ; commander avec son propre e-mail ;
  lire uniquement ses commandes (403 pour celles d'un autre). Inscription et connexion limitées à 30 requêtes par minute et par IP.

## Conséquences
* (+) Scénario complet testé automatiquement (`tests/e2e/smoke.py`, 39 vérifications) : FEFO, risque, don, transfert, remise payée, offres publiques.
* (−) La vitesse de vente est une moyenne par produit, pas par magasin ni par heure.
* (−) Les prix, durées de conservation et dates limites sont générés, car aucune source publique ne les fournit. Le dossier doit le dire.
* (−) Le GraphQL public n'a pas de limite de profondeur de requête, seulement la limite de débit du gateway.
