# Market Day

Market Day is a single-vendor e-commerce portfolio application. Customers can browse products, manage a cart, and place and track orders; staff can manage the store and review sales and inventory. The app combines Django-rendered pages with a read-only catalog API and a React catalog that progressively enhances the server-rendered storefront.

The repository includes deployment configuration, but there is no hosted public demo or project screenshots at this time.

## Features

### Accounts and catalog

- Customer registration, email-based sign-in, password change and reset, profile, and shipping-address management.
- Product search, category, stock and price filters, sorting, and pagination.
- Staff product and category management, with product image validation.
- React-powered catalog with a server-rendered fallback.

### Cart, checkout, and orders

- Session-based carts for guests and signed-in customers, with asynchronous Fetch API updates and regular form fallbacks.
- Server-side price, availability, and stock checks. Cart contents do not reserve inventory.
- Signed-in checkout with saved shipping addresses; order creation rechecks stock and uses database prices.
- Order-time snapshots of product names, SKUs, prices, and shipping details.
- Customer order history and owner-scoped order details. Eligible pending orders can be cancelled, restoring stock.
- Order confirmation and status update emails.

### Customer features and store operations

- Private customer wishlists with duplicate prevention.
- Verified-purchase reviews, limited to one per customer and product. Reviews require staff approval; customer edits return them to moderation.
- Staff dashboard with sales, order, customer, product, and inventory summaries.
- Django Admin workflows for products, orders, payments, and review moderation.
- Low-stock email alerts when an active product's stock falls from above five to five or fewer.
- Validated support form with email delivery and request throttling.

### Payments

- Cash on Delivery (COD) and hosted SSLCommerz checkout; sandbox mode is enabled by default.
- Server-to-server verification of payment callbacks, with staff review for higher-risk results.
- Staff-confirmed full SSLCommerz refunds with provider status reconciliation. Partial and COD refunds are not supported.
- Card details are entered on the provider-hosted page and are not stored by the application. No live payment or refund has been attempted during development.

## Technology

- **Backend:** Python 3.14, Django 6.1, Django REST Framework
- **Frontend:** Django templates, React 19, Fetch API, Bootstrap 5, Sass, Vite
- **Database:** SQLite for local development; PostgreSQL for Docker Compose and production
- **Email and payments:** Django email backends/SMTP and SSLCommerz
- **Production:** Docker Compose, Gunicorn, WhiteNoise
- **Quality:** Django tests, Ruff, pre-commit, GitHub Actions

## Architecture

```mermaid
flowchart LR
    Browser[Customer browser]
    Staff[Staff]
    Django[Django views and services]
    React[React catalog]
    API[Read-only catalog API]
    DB[(SQLite locally / PostgreSQL in Compose)]
    Gateway[SSLCommerz hosted checkout]
    Email[Console email or SMTP]

    Browser --> Django
    Browser --> React
    React --> API
    API --> DB
    Django --> DB
    Django --> Gateway
    Django --> Email
    Staff --> Django
```

The Django project is organized by domain: accounts manage customers and addresses; catalog manages products and categories; cart handles session cart state; orders and payments manage checkout and transaction records; wishlist and reviews store customer product interactions; core contains the home page, support form, health endpoint, and staff dashboard.

## Project structure

| Path | Responsibility |
|---|---|
| `accounts/` | Customer model, authentication, profiles, and shipping addresses |
| `catalog/` | Product and category models, storefront, filters, API, staff tools, and low-stock alerts |
| `cart/` | Session cart and cart operations |
| `orders/` | Checkout, order records, cancellation, and order email notifications |
| `payments/` | COD and SSLCommerz records, callbacks, payment review, and refunds |
| `wishlist/` | Customer wishlists |
| `reviews/` | Verified-purchase reviews and moderation |
| `core/` | Home page, support form, staff dashboard, and health endpoint |
| `config/settings/` | Shared, development, and production settings |
| `frontend/` | React catalog source |
| `templates/`, `static/` | Shared templates, Sass source, and compiled assets |
| `.github/workflows/` | CI workflow |
| `Dockerfile`, `compose*.yaml` | Container build and development/production Compose configurations |
| `docs/` | Curriculum coverage notes |

Important data relationships are enforced by the database: an order belongs to a customer and contains order items; each order has one payment record, which may have multiple payment attempts and at most one refund record. Order items snapshot product names, SKUs, and prices, while the order snapshots shipping details. Database constraints prevent duplicate wishlist entries and duplicate reviews by the same customer for a product.

## Requirements

- Python 3.14 (used by the Docker image and CI workflow).
- Node.js `^20.19.0` or `>=22.12.0` and npm (CI uses Node.js 24).
- Docker and Docker Compose for the containerized PostgreSQL or production setup.

## Run locally

The following commands use PowerShell on Windows:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
npm ci
npm run build
python manage.py migrate
python manage.py runserver
```

Open <http://127.0.0.1:8000/>. Local development uses SQLite and a development-only secret key. Django does not automatically load `.env` files when `manage.py` is run directly. No sample customer or product data is included. Create a staff account with `python manage.py createsuperuser`, then add categories and products in Django Admin.

For local development with PostgreSQL, Docker Compose starts the database, applies migrations, and runs Django's development server:

```sh
docker compose up --build
```

The development Compose file has fallback credentials and a secret key for local use only. Never use those values for a public deployment.

## Catalog API

The public, read-only Django REST Framework endpoints are:

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/catalog/products/` | Paginated active products and catalog filters |
| `GET` | `/api/catalog/categories/` | Active categories for catalog filters |

The product endpoint supports `query`, `category` (category ID), `availability`, `min_price`, `max_price`, `sort`, and `page`. Sorting options are `newest`, `price_low`, `price_high`, and `name`; results are paginated at 12 products per page. Invalid filter values return validation errors. Product responses contain storefront fields and omit SKU, description, and exact stock counts. The API does not provide product or category write operations.

Example:

```http
GET /api/catalog/products/?query=mug&availability=in_stock&sort=price_low&page=1
```

## Configuration

Environment variable names and example values are listed in `.env.example`. For production, provide deployment-specific values through an untracked `.env` file or a managed secret store. Do not commit credentials.

| Variable | Purpose |
|---|---|
| `DJANGO_SECRET_KEY` | Django signing secret; required in production |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated allowed host names; required in production |
| `DB_ENGINE`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | Database connection |
| `DEFAULT_FROM_EMAIL`, `SUPPORT_EMAIL` | Email sender and support recipient |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | Production SMTP configuration |
| `CSRF_TRUSTED_ORIGINS` | Trusted HTTPS origins for CSRF checks |
| `SECURE_PROXY_SSL_HEADER_ENABLED` | Trust forwarded HTTPS/host headers from the configured reverse proxy |
| `PUBLIC_SITE_URL` | Public HTTPS origin used to construct payment callbacks |
| `SSLCOMMERZ_STORE_ID`, `SSLCOMMERZ_STORE_PASSWD`, `SSLCOMMERZ_SANDBOX` | SSLCommerz credentials and sandbox mode |

Production settings require a secret key, allowed hosts, sender email, and support email. They enable HTTPS redirects, secure session and CSRF cookies, HSTS, MIME-sniffing protection, and WhiteNoise static-file storage. HSTS subdomains and preload are opt-in. Enable them only after confirming all affected hostnames are HTTPS-only. A reverse proxy must overwrite forwarded host and protocol headers with trusted values.

## Tests and quality checks

Run the Django tests and project checks with:

```sh
python manage.py test
python manage.py check
python manage.py makemigrations --check --dry-run
python -m pre_commit run --all-files
npm run build
```

For a production settings check, configure the required environment variables and run:

```sh
python manage.py check --deploy --settings=config.settings.prod
```

GitHub Actions runs the frontend build, pre-commit hooks, Django configuration and migration checks, tests, production settings/static-asset checks, Compose validation, and production Docker image build on pushes and pull requests.

## Production deployment

The production image builds frontend assets, collects them with WhiteNoise, and runs Gunicorn as a non-root user. Production Compose uses PostgreSQL, a shared database-backed cache, persistent database and media volumes, a `/healthz/` health check, and a one-shot migration service. No public instance is currently hosted.

Before deploying:

1. Copy `.env.example` to `.env` and replace every placeholder. Use a unique `DJANGO_SECRET_KEY`, real allowed hosts, and production SMTP values.
2. Set `CSRF_TRUSTED_ORIGINS` to the public HTTPS origin. Set `PUBLIC_SITE_URL` to that HTTPS origin without a path.
3. To enable SSLCommerz, configure the store credentials. Keep `SSLCOMMERZ_SANDBOX=True` until live access is intentionally configured. The provider must be able to reach the payment return and `/payments/sslcommerz/ipn/` callback URLs.
4. Provide a TLS-terminating reverse proxy. Production Compose binds Gunicorn to `127.0.0.1:8000` by default. Configure the proxy to overwrite `X-Forwarded-Proto` and `X-Forwarded-Host` with trusted values; do not expose the unencrypted application port publicly.
5. Back up PostgreSQL and uploaded media to encrypted, access-controlled storage, and test restoration.

Start the production stack:

```sh
docker compose -f compose.production.yaml up --build -d
```

Check service status and logs:

```sh
docker compose -f compose.production.yaml ps
docker compose -f compose.production.yaml logs -f web
```

The Compose configuration targets a single host. CI builds the image but does not publish or deploy it automatically. Use managed database and object storage before scaling across hosts.

## Security and reuse notes

- Keep `.env`, local databases, uploaded media, and generated static files out of version control.
- Development Compose credentials and the development secret key are not suitable for public deployments.
- SSLCommerz card details are entered on the provider-hosted page and are not stored by this application.
- No live payment or refund has been attempted during development.
- No license file is included in the repository; clarify reuse terms before distributing or inviting contributions.

See [curriculum coverage](docs/CURRICULUM_COVERAGE.md) for concepts demonstrated by the project.
