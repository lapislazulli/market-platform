# Market platform — convenience targets.
# Usage: make up | down | logs | psql | mongosh | seed | explain | clean

-include .env
export

.PHONY: all help up down restart logs ps psql mongosh seed build token explain backup restore-test docs-up migrate load-data topics streaming replay lake lake-demo scale-demo replica failover-demo contract-test contract-test-live bench-lag clean

all: ## Everything, from a fresh clone: config, containers, seed, streaming, replica, real data, data lake
	./scripts/bootstrap.sh

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
	  awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

up: ## Start the whole stack (detached)
	docker compose up -d

down: ## Stop the stack (keep data volumes)
	docker compose down

restart: ## Restart the stack
	docker compose down && docker compose up -d

logs: ## Tail logs for all services
	docker compose logs -f

ps: ## Show container status
	docker compose ps

psql: ## Open a psql shell as the superuser
	docker exec -it market-postgres psql -U $(POSTGRES_SUPERUSER) -d $(POSTGRES_DB)

mongosh: ## Open a mongosh shell on the catalog database
	docker exec -it market-mongodb mongosh -u $(MONGO_INITDB_ROOT_USERNAME) -p $(MONGO_INITDB_ROOT_PASSWORD) --authenticationDatabase admin $(MONGO_DB)

seed: ## Re-apply Volet 1 seed data (idempotent)
	docker exec -i market-postgres psql -U $(POSTGRES_SUPERUSER) -d $(POSTGRES_DB) < volet1-storage/postgres/scripts/seed.sql
	docker exec -i market-mongodb mongosh -u $(MONGO_INITDB_ROOT_USERNAME) -p $(MONGO_INITDB_ROOT_PASSWORD) --authenticationDatabase admin $(MONGO_DB) < volet1-storage/mongodb/scripts/seed.js

build: ## Rebuild and start the microservices + gateway
	docker compose up -d --build auth stock payment catalog orders dashboard tracking gateway

token: ## Print a JWT: make token EMAIL=admin@market.test
	@curl -s -X POST http://localhost:8000/v1/auth/login -H 'Content-Type: application/json' \
	  -d '{"email":"$(or $(EMAIL),admin@market.test)","password":"$(DEMO_PASSWORD)"}' | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])"

explain: ## Run the EXPLAIN before/after-index demo
	docker exec -i market-postgres psql -U $(POSTGRES_SUPERUSER) -d $(POSTGRES_DB) < volet1-storage/postgres/scripts/explain_demo.sql

docs-up: ## Rebuild + publish service ports (dev) and open the interactive API docs in the browser
	docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build auth stock payment catalog orders dashboard tracking gateway
	@sleep 8
	@open http://localhost:8101/docs http://localhost:8102/docs http://localhost:8103/docs http://localhost:8104/docs http://localhost:8105/v1/graphql http://localhost:8106/docs http://localhost:8107/docs

migrate: ## Apply the anti-waste / geolocation / customer-role migrations to an EXISTING database
	docker exec -i market-postgres psql -v ON_ERROR_STOP=1 -U $(POSTGRES_SUPERUSER) -d $(POSTGRES_DB) < volet1-storage/postgres/init/21_stock_lots.sql
	docker exec -i market-postgres psql -v ON_ERROR_STOP=1 -U $(POSTGRES_SUPERUSER) -d $(POSTGRES_DB) < volet1-storage/postgres/init/41_auth_customer_role.sql
	docker exec -i market-mongodb mongosh -u $(MONGO_INITDB_ROOT_USERNAME) -p $(MONGO_INITDB_ROOT_PASSWORD) --authenticationDatabase admin $(MONGO_DB) < volet1-storage/mongodb/scripts/migrate_food_categories.js

load-data: ## Load real products (Open Food Facts) and store locations, with stock lots + best-before dates
	python3 loaders/load_stores.py
	python3 loaders/load_openfoodfacts.py

topics: ## Create the kafka topics (3 partitions each)
	for t in orders.events clicks.events stock.events deliveries.events; do \
	  docker exec market-kafka /opt/kafka/bin/kafka-topics.sh --create --if-not-exists --topic $$t --bootstrap-server localhost:9092 --partitions 3 --replication-factor 1; done

streaming: ## Start kafka and the spark streaming job
	docker compose up -d kafka
	@sleep 8
	$(MAKE) topics
	docker compose --profile streaming up -d --build streaming

replay: ## Replay one day of real Instacart orders (6 min) with a payment failure spike
	python3 loaders/replay_instacart.py --minutes 6 --spike 8

bench-lag: ## Lag benchmark: kafka partitions and spark shuffle partitions (separate bench.* topics, about 5 min)
	for p in 1 3 6; do \
	  docker exec market-kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --delete --if-exists --topic bench.p$$p >/dev/null; done
	@sleep 3
	for p in 1 3 6; do \
	  docker exec market-kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --create --topic bench.p$$p --partitions $$p --replication-factor 1 >/dev/null; done
	docker compose --profile streaming run --build --rm -T streaming python bench_lag.py 2>&1 | grep -v WARN

lake: ## Run the data lake pipeline (raw, staging, curated, consumption) and write the catalog and quality report
	docker compose up -d minio
	docker compose --profile lake run --build --rm -T lake python pipeline.py all

lake-demo: ## Quarantine demo, time-travel rollback and compaction measurement
	docker compose --profile lake run --rm -T lake python pipeline.py quality-demo
	docker compose --profile lake run --rm -T lake python timetravel.py
	docker compose --profile lake run --rm -T lake python optimize.py

scale-demo: ## Run 3 copies of the orders service behind the gateway, then kill one
	./scripts/scale_demo.sh

replica: ## Start the read-only postgres replica (streaming replication)
	docker compose --profile ha up -d postgres-replica

failover-demo: ## Kill a throwaway primary and promote its replica
	./scripts/failover_demo.sh

contract-test: ## The code must match the contracts in contracts/ (no stack needed)
	./tests/contract/run_static.sh

contract-test-live: ## Real responses of the running platform must match the contracts
	./tests/contract/run_live.sh

backup: ## Dump PostgreSQL + MongoDB into backups/<timestamp>/
	./volet1-storage/scripts/backup.sh

restore-test: ## Restore the latest backup into throwaway DBs and compare row counts
	./volet1-storage/scripts/restore_test.sh

clean: ## Stop and DELETE all data volumes (destructive)
	docker compose down -v
