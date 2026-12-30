#!/bin/sh
# 1. Si algo falla, parar aquí y no seguir
set -e

if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
    # 2. Preparar las tablas de la base de datos
    python manage.py migrate --noinput

    # 3. Poner el título del sitio
    python manage.py init_cdps_site
fi

# 4. Arrancar el servidor web
exec gunicorn cdps_cms.wsgi:application --bind 0.0.0.0:8000 --workers 1 --threads 8 --keep-alive 0 --graceful-timeout 20 --access-logfile -