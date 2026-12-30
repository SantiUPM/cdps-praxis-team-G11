# Imagen de partida: Python ya instalado
FROM python:3.12-slim

# Que los mensajes salgan al momento en los logs
ENV PYTHONUNBUFFERED=1

# Carpeta de trabajo dentro del contenedor
WORKDIR /app

# Primero las librerías: si solo cambia el código, no se reinstalan
COPY app/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Usuario sin permisos de administrador
RUN useradd --uid 1000 --create-home appuser
COPY --chown=appuser:appuser app/ .
RUN chown appuser:appuser /app
USER appuser

# Reunir los CSS y JavaScript. La clave es de relleno, solo para este paso
RUN DJANGO_SECRET_KEY=solo-para-construir-la-imagen python manage.py collectstatic --noinput

EXPOSE 8000
ENTRYPOINT ["./entrypoint.sh"]