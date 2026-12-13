.PHONY: setup up down logs seed evaluate load failure demo test local migrate clean

setup:
	@test -f .env || cp .env.example .env
	@sh scripts/setup_env.sh

up: setup
	docker compose up --build -d
	@echo "CardWatch is on http://localhost:8000"

down:
	docker compose down

logs:
	docker compose logs -f app

seed:
	docker compose exec -T app python -m app.seed

evaluate:
	docker compose exec -T app python scripts/lab.py --seed 42 --base-url http://127.0.0.1:8000

load:
	docker compose exec -T app python scripts/load.py --concurrency 500 --seconds 60 --base-url http://127.0.0.1:8000

failure:
	docker compose exec -T app python scripts/failure_test.py

demo:
	docker compose exec -T app env BASE_URL=http://127.0.0.1:8000 sh scripts/demo.sh

test:
	docker compose run --rm -e APP_ENV=test app pytest -q

migrate:
	docker compose exec -T app alembic upgrade head

# Local fallback when Docker is not available. SQLite replaces Postgres and
# the counters live in this process. Not a substitute for the full lab.
local: setup
	python3 -m venv .venv
	.venv/bin/pip install -q -r requirements.txt
	DATABASE_URL=sqlite:///./cardwatch.db .venv/bin/alembic upgrade head
	DATABASE_URL=sqlite:///./cardwatch.db .venv/bin/python -m app.seed
	DATABASE_URL=sqlite:///./cardwatch.db REDIS_URL=memory:// .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000

clean:
	rm -f cardwatch.db
	rm -rf .pytest_cache letters
