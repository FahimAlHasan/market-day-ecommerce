# Market Day

Market Day is a single-vendor e-commerce application built as a portfolio capstone. It combines Django-rendered pages with a read-only Django REST Framework catalog API and a progressively enhanced React catalog.

## Features

- Customer registration, email-based sign-in, password recovery, profile, and shipping-address management.
- Searchable catalog with category, stock, price, sorting, and pagination filters. The React interface uses the public API; server-rendered pages remain as a fallback.
- Session-based cart with server-side price and inventory validation.
- Checkout with Cash on Delivery or SSLCommerz hosted payment. Callbacks are verified server-to-server; staff can request confirmed full SSLCommerz refunds (partial and COD refunds are not supported).
- Customer order history and pending-order cancellation, wishlist, and moderated verified-purchase reviews.
- Staff tools for catalog and order management, sales and inventory summaries, and low-stock notifications.
- Support form with validated email delivery and rate limiting.

## Technology

- Python 3.14, Django 6.1, Django REST Framework
- PostgreSQL for Docker Compose or SQLite for local development
- React 19, Vite, Bootstrap, Sass, and Fetch API
- Gunicorn and WhiteNoise for the production container

## Run locally

Requirements: Python 3.14+, Node.js 20.19.x or 22.12+, and npm (CI uses Node.js 24).

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
npm ci
npm run build
python manage.py migrate
python manage.py runserver
```

Open `http://127.0.0.1:8000/`. The default settings use a local SQLite database and a development-only secret key; Django does not load `.env` files automatically. Create a staff account with `python manage.py createsuperuser`, then add categories and products in Django admin. The repository does not include sample customer or product data.

To run with PostgreSQL in Docker for local development:

```sh
docker compose up --build
```

The development Compose setup starts PostgreSQL, applies migrations, and runs Django's development server. Its fallback database credentials and secret key are for local use only.

## Catalog API

- `GET /api/catalog/products/` — active products with pagination (12 per page). Supports `query`, `category` (ID), `availability`, `min_price`, `max_price`, `sort`, and `page`.
- `GET /api/catalog/categories/` — active categories for catalog filters.

Both endpoints are public and read-only. Product responses expose only storefront fields; they do not include SKU, description, or exact stock counts.

## Tests and checks

```sh
python manage.py test
python manage.py check
python manage.py makemigrations --check --dry-run
python -m pre_commit run --all-files
npm run build
```

For the production settings check, configure the required production environment variables and run `python manage.py check --deploy --settings=config.settings.prod`.

GitHub Actions runs the test and quality checks, validates production settings and the Compose file, and builds the production container on pushes and pull requests.

## Production deployment

The production Docker image builds frontend assets, collects them into WhiteNoise's compressed manifest storage, and runs Gunicorn as a non-root user. Production Compose uses PostgreSQL, a shared database-backed cache, persistent database and media volumes, a health check at `/healthz/`, and a one-shot migration service.

1. Copy `.env.example` to `.env`. Replace all placeholders; set a unique `DJANGO_SECRET_KEY`, real `DJANGO_ALLOWED_HOSTS`, and SMTP settings. To enable SSLCommerz, configure `SSLCOMMERZ_STORE_ID`, `SSLCOMMERZ_STORE_PASSWD`, and `PUBLIC_SITE_URL` (the public HTTPS origin, with no path); keep `SSLCOMMERZ_SANDBOX=True` until production access is approved. The provider must be able to reach the payment return and `/payments/sslcommerz/ipn/` callback URLs. Never commit `.env` or put production credentials in the image.
2. Provide a TLS-terminating reverse proxy. Production Compose binds Gunicorn to `127.0.0.1:8000` by default; the proxy must overwrite `X-Forwarded-Proto` and `X-Forwarded-Host` with trusted values. Do not expose the unencrypted app port publicly.
3. Set `CSRF_TRUSTED_ORIGINS` to the public HTTPS origin. HSTS is enabled; only enable subdomain or preload HSTS after confirming every affected hostname is HTTPS-only.
4. Start the production stack:

   ```sh
   docker compose -f compose.production.yaml up --build -d
   ```

   Check container status with `docker compose -f compose.production.yaml ps` and logs with `docker compose -f compose.production.yaml logs -f web`.

Back up PostgreSQL and uploaded media to encrypted, access-controlled storage, and routinely test restoration. The Compose setup targets a single host; use managed database and object storage before scaling across hosts. CI builds the image but does not publish or deploy it automatically.

SSLCommerz sandbox mode is enabled by default. Card details stay on the provider's hosted page and are not stored by this application. No live payment or refund has been attempted as part of development.

The repository includes deployment configuration, but no public demo is currently hosted.

## Project structure

| Path | Responsibility |
| --- | --- |
| `accounts/` | Customer authentication, profiles, and shipping addresses |
| `catalog/` | Product and category models, storefront pages, staff catalog tools, and DRF endpoints |
| `cart/` | Session cart, stock/price validation, and cart JSON responses |
| `orders/` | Checkout, inventory updates, order history, and cancellation |
| `payments/` | COD, SSLCommerz checkout/callbacks, payment review, and refunds |
| `wishlist/`, `reviews/` | Customer saved products and moderated verified-purchase reviews |
| `core/` | Home, support form, staff dashboard, and health endpoint |
| `config/settings/` | Shared, development, and production Django settings |
| `frontend/` | React source for the catalog interface |
| `templates/`, `static/` | Shared and app templates; Sass source and compiled assets |
| `.github/workflows/` | CI workflow |
| `Dockerfile`, `compose*.yaml` | Development and production container configurations |
| `docs/` | Project learning and curriculum coverage notes |

## Security notes

Production settings require a secret key, allowed hosts, and email configuration. HTTPS redirects, secure cookies, a restricted proxy-trust option, and HSTS are configured for production. Keep `.env`, local databases, uploaded media, and generated static files out of version control. Review the [curriculum coverage](docs/CURRICULUM_COVERAGE.md) for the concepts demonstrated by the project.
