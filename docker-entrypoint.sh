#!/bin/sh
set -e

mkdir -p /app/storage/uploads /app/storage/generated /app/storage/watched /app/reports

python scripts/init_db.py
python scripts/seed_demo_invoices.py

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
