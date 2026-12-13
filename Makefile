.PHONY: setup up down logs simulate seed evaluate disputes test letter local migrate clean

setup:
	@test -f .env || cp .env.example .env
	@sh scripts/setup_env.sh

up: setup
	docker compose up --build -d
	@echo "CardWatch is on http://localhost:3000"

down:
	docker compose down

logs:
	docker compose logs -f app

seed:
	docker compose exec -T app python -m app.seed

simulate:
	docker compose run --rm simulator

evaluate:
	docker compose run --rm -e APP_ENV=evaluation app python -m app.evaluate

disputes:
	docker compose exec -T app python -m app.clock --check

test:
	docker compose run --rm -e APP_ENV=test app pytest -q

letter:
	docker compose exec -T app python -m app.letter $(REF)

migrate:
	docker compose exec -T app alembic upgrade head

# Local fallback when Docker is not available. Postgres is replaced by SQLite
# and the velocity counters fall back to memory. Good for a quick look, not for a demo of the lab.
local: setup
	python3 -m venv .venv
	.venv/bin/pip install -q -r requirements.txt
	DATABASE_URL=sqlite:///./cardwatch.db .venv/bin/alembic upgrade head
	DATABASE_URL=sqlite:///./cardwatch.db .venv/bin/python -m app.seed
	DATABASE_URL=sqlite:///./cardwatch.db .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 3000

clean:
	rm -f cardwatch.db
	rm -rf .pytest_cache letters
