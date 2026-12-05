#!/usr/bin/env bash
# آماده‌سازی و اجرای سامانه در محیط Docker
set -e

echo "در حال بررسی آماده بودن پایگاه داده..."
python - <<'PY'
import os
import sys
import time

import psycopg

attempts = int(os.getenv("DB_WAIT_ATTEMPTS", "30"))
delay = float(os.getenv("DB_WAIT_DELAY", "2"))
dsn = {
    "dbname": os.getenv("DB_NAME", "river_management"),
    "user": os.getenv("DB_USER", "river_user"),
    "password": os.getenv("DB_PASSWORD", ""),
    "host": os.getenv("DB_HOST", "db"),
    "port": os.getenv("DB_PORT", "5432"),
}
for attempt in range(1, attempts + 1):
    try:
        with psycopg.connect(**dsn, connect_timeout=5):
            print("اتصال به پایگاه داده برقرار شد.")
            break
    except Exception as exc:  # noqa: BLE001
        print(f"تلاش {attempt}/{attempts}: پایگاه داده آماده نیست ({exc}).")
        time.sleep(delay)
else:
    sys.exit("پایگاه داده در دسترس نیست؛ اجرای برنامه متوقف شد.")
PY

echo "اجرای Migration ها..."
python manage.py migrate --noinput

echo "جمع‌آوری فایل‌های ایستا..."
python manage.py collectstatic --noinput

if [ -n "${MANAGER_USERNAME:-}" ] && [ -n "${MANAGER_PASSWORD:-}" ]; then
  echo "بررسی حساب مدیر سیستم..."
  python manage.py create_manager \
    --username "$MANAGER_USERNAME" \
    --password "$MANAGER_PASSWORD" \
    --full-name "${MANAGER_FULL_NAME:-مدیر سیستم}" || true
fi

exec "$@"
