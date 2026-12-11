FROM node:24-alpine AS frontend

WORKDIR /build

COPY package.json package-lock.json ./
RUN npm ci

COPY vite.config.mjs ./
COPY frontend ./frontend
COPY static/scss ./static/scss
COPY static/js/cart.js ./static/js/cart.js
RUN npm run build

FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=config.settings.prod

WORKDIR /app

RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /app --no-create-home app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
COPY --from=frontend /build/static/css/main.css /app/static/css/main.css
COPY --from=frontend /build/static/js/catalog-app.js /app/static/js/catalog-app.js

RUN mkdir -p /app/media \
    && chown app:app /app/media \
    && DJANGO_SETTINGS_MODULE=config.settings.prod \
    DJANGO_SECRET_KEY=static-collection-build-only-secret-not-for-runtime-0123456789 \
    DJANGO_ALLOWED_HOSTS=localhost \
    DEFAULT_FROM_EMAIL=build@example.invalid \
    SUPPORT_EMAIL=support@example.invalid \
    EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend \
    python manage.py collectstatic --noinput

USER app:app

EXPOSE 8000

CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--access-logfile", "-", "--error-logfile", "-"]
