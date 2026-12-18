# ADR-003 — API : REST + GraphQL, passerelle NGINX, JWT/RBAC et résilience

**Statut :** acceptée · **Volet :** 3 (Plateforme scalable & API)

## Contexte
Cinq services (Orders, Stock, Payment, Catalog, Auth) doivent s'appeler sans partager leurs bases. Il faut
une entrée unique, une identification des appelants, des droits par rôle, et un comportement correct quand
un service est lent ou arrêté.

## Options

| Sujet | Options étudiées | Retenu |
|---|---|---|
| Style d'API | REST partout (simple, mais l'écran catalogue reçoit trop ou trop peu de champs) · GraphQL partout (souple, mais plus dur à cacher et à limiter pour les écritures transactionnelles) · REST + GraphQL | REST + GraphQL |
| Gateway | Kong (beaucoup de plugins, une base de données en plus) · Traefik (découverte automatique, configuration moins lisible pour `auth_request`) · NGINX (court, une image) | NGINX |
| Cohérence d'une commande | transaction distribuée 2PC (bloquante, non supportée entre services HTTP) · chorégraphie par événements (découplée, difficile à suivre) · saga orchestrée | saga orchestrée |

**CAP/BASE.** Pour la commande, le stock et le paiement, on choisit la cohérence (C) : un service indisponible fait échouer la commande proprement
(503, stock rendu) plutôt que de vendre un produit absent. Pour les lectures non critiques, on choisit la disponibilité (A) : le catalogue et le
tableau de bord répondent même si Stock est arrêté (champs `null`), et le circuit breaker évite d'attendre un service en panne.

## Décisions

### 1. REST pour les services transactionnels, GraphQL pour le catalogue
* **REST** (Orders, Stock, Payment, Auth) : opérations simples, bien cachables et testables, contrats OpenAPI.
* **GraphQL** (Catalog) : l'écran demande **exactement** les champs voulus. Exemple vérifié : le champ
  `available` n'appelle l'API Stock **que s'il est demandé** dans la requête.
* Toutes les routes sont versionnées (`/v1/...`, `/v1/graphql`).

### 2. Passerelle NGINX (plutôt que Kong ou Traefik)
* Porte d'entrée unique : vérifie le JWT via `auth_request` (401 sinon), limite le débit (20 req/s, 429).
* Ne publie **pas** Payment (service interne) ni `/metrics`.
* Pourquoi NGINX : configuration courte et lisible, une seule image, suffisant pour ce besoin.
  Limite : moins de plugins que Kong. Plan B : migrer vers Kong/Traefik sans changer les services.

### 3. Authentification et autorisation séparées
* **401** (jeton absent, invalide, expiré) : à la passerelle. **403** (rôle insuffisant) : dans chaque service.
* JWT HS256 de 15 min + jeton de renouvellement ; mots de passe hachés en bcrypt ; secrets dans `.env`.
* Contrôle réutilisable `require_roles(...)` : pas de `if role == ...` recopié dans les handlers.
* Appels entre services : jeton court du rôle limité `service_account`.
* Chaque refus est journalisé (date, utilisateur, action).

### 4. Cohérence : saga orchestrée + idempotence
Orders orchestre : lecture du prix (Catalog) → écriture commande + lignes en **une transaction** →
réservation du stock → paiement. Si le paiement est refusé ou si un service tombe, **le stock réservé est rendu**.
Chaque étape porte une clé d'idempotence : rejouer la même demande ne produit qu'un seul effet.

### 5. Résilience des appels sortants
Timeout 2 s · 2 retries avec backoff · **circuit breaker** (ouvert après 3 échecs, essai après 15 s) ·
**bulkhead** (10 appels simultanés max par service). Vérifié : Stock arrêté → 3 échecs puis rejet en 0,05 s ;
reprise automatique après redémarrage. État exposé en métrique (`circuit_breaker_state`).

## Conséquences
* (+) Isolation forte, comportements de panne démontrables au jury.
* (−) Le jeton HS256 partage un secret entre services (acceptable ici) ; en production : RS256 avec clé publique.
* (−) Les révocations de rôle ne s'appliquent qu'au prochain renouvellement (jeton de 15 min).
* (−) Orchestration centralisée dans Orders : plus simple à raisonner qu'une chorégraphie par événements, mais point
  de couplage. Les événements Kafka (Volet 4) compléteront le dispositif sans le remplacer.
* Contrats : `contracts/` (OpenAPI 3.1 et GraphQL) est la référence, le code est vérifié contre eux en CI (`docs/contracts.md`). Les premiers services avaient été écrits avant leurs contrats ; c'est corrigé.
* Limite connue : connexions PostgreSQL sans pool dans les services autres qu'Orders.
