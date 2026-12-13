#!/bin/sh
# Fill the empty secret values in .env once. Safe to run many times.
set -e

if [ ! -f .env ]; then
  cp .env.example .env
fi

if grep -q '^SECRET_KEY=$' .env; then
  secret=$(openssl rand -hex 32 2>/dev/null || python3 -c 'import secrets; print(secrets.token_hex(32))')
  tmp=$(mktemp)
  awk -v s="$secret" 'BEGIN{FS=OFS="="} $1=="SECRET_KEY"{print "SECRET_KEY", s; next} {print}' .env > "$tmp"
  mv "$tmp" .env
  echo "wrote a new SECRET_KEY to .env"
fi

if grep -q '^POSTGRES_PASSWORD=$' .env; then
  password=$(openssl rand -hex 16 2>/dev/null || python3 -c 'import secrets; print(secrets.token_hex(16))')
  tmp=$(mktemp)
  awk -v p="$password" 'BEGIN{FS=OFS="="} $1=="POSTGRES_PASSWORD"{print "POSTGRES_PASSWORD", p; next} {print}' .env > "$tmp"
  mv "$tmp" .env
  echo "wrote a new POSTGRES_PASSWORD to .env"
fi
