# Market Day

A single-vendor e-commerce portfolio project built incrementally with Django. Project foundation, customer accounts, shipping addresses, product discovery, a session-based cart, checkout/order management, wishlist, moderated reviews, a staff operations dashboard, order emails, low-stock alerts, a support form, cash-on-delivery payments, hosted SSLCommerz checkout, full online refunds, and a React-powered catalog backed by Django REST Framework are implemented.

## Technology

- Python and Django
- PostgreSQL (Docker Compose) or SQLite (local development)
- Django templates, Bootstrap, Sass, and JavaScript as features require them
- Django REST Framework and React for the public catalog API and interactive catalog

## Local setup

1. Create and activate a virtual environment.
2. Install dependencies with `pip install -r requirements-dev.txt`.
3. Optionally set `DJANGO_SECRET_KEY` in your shell for local development; Django does not automatically load `.env` files.
4. Install frontend dependencies with `npm ci`, then build storefront assets with `npm run build`.
5. Run `python manage.py migrate` and `python manage.py runserver`.
6. Visit `http://127.0.0.1:8000/`.

The local development settings use SQLite and a development-only key by default. Compose reads `.env` automatically; copy `.env.example` to `.env` and replace its placeholder values before using Docker.

## Customer accounts

- Register at `/accounts/register/` and sign in with email at `/accounts/login/`.
- Manage your name and email at `/accounts/`; profile access requires authentication.
- Add, update, and remove private shipping addresses at `/accounts/addresses/`. The first address becomes the default, and one default address is maintained per customer.
- Password change and reset are available from the account/sign-in pages. In development, reset emails are printed to the console.
- Create an administrator with `python manage.py createsuperuser`. Public registration cannot grant staff permissions; use Django's staff and permission controls for administration.
- Staff with order and product view permissions can open `/staff/dashboard/` for sales totals, pending and recent orders, customer/product counts, and out-of-stock products.

## Product catalog

- Browse active products at `/catalog/`; search, filter by category, availability, and price, sort results, and paginate.
- The catalog enhances progressively with React and the read-only, paginated `/api/catalog/products/` and `/api/catalog/categories/` endpoints. The server-rendered catalog remains available when JavaScript or the API is unavailable.
- View product details at `/catalog/<slug>/`.
- Staff manage categories, products, stock, visibility, and optional product images in Django admin.
- Active staff receive separate emails when checkout or an admin stock edit reduces an active product in an active category from above five units to five or fewer. Restocking above the threshold allows a later alert.
- Product images accept JPEG, PNG, or WebP files up to 5 MB. Django verifies the image content; uploads are stored under generated filenames.

## Shopping cart

- Add available products from the catalog or product detail page; view the session-persistent cart at `/cart/`.
- Change quantities or remove items. The server validates quantities against current stock on every add/update.
- Add, update, and remove actions use Fetch API for in-place updates when JavaScript is available; standard POST redirects remain as the fallback.
- Cart state stores only product IDs and quantities. Prices and totals are recalculated from the database, and adding items does not reserve inventory.

## Checkout and orders

- Signed-in customers place orders using a saved shipping address; checkout revalidates current stock and prices.
- Order creation locks inventory rows and atomically creates the order and item snapshots while decrementing stock.
- A confirmation email is queued after the order transaction commits. Development prints email to the console; production uses SMTP settings from environment variables.
- Customers receive an order-status email when staff changes an order's status or when an order is cancelled.
- SMTP failures are logged and do not undo a successfully committed order.
- Customers can view only their own order history and details. Pending orders can be cancelled, which restores stock once.
- Address, product name/SKU, and unit price are snapshotted on the order so later catalog or address edits do not rewrite history.
- Duplicate checkout submissions use an idempotency token.
- Checkout supports Cash on Delivery and SSLCommerz hosted checkout. SSLCommerz orders must total BDT 10.00–500,000.00; payment attempts have unique transaction IDs, and retries create separate attempts.
- Set `SSLCOMMERZ_STORE_ID`, `SSLCOMMERZ_STORE_PASSWD`, and `PUBLIC_SITE_URL` to enable online payments. `PUBLIC_SITE_URL` must be the public HTTPS origin with no path; the provider must be able to reach its return and `/payments/sslcommerz/ipn/` callback URLs. `SSLCOMMERZ_SANDBOX` defaults to `True`; live mode requires production settings with `DEBUG=False`.
- Card details are entered on SSLCommerz's hosted page, not stored by this app. Return/IPN data is not trusted by itself: the app verifies the transaction server-to-server and checks its merchant transaction ID, amount, currency, and risk level before updating an order. High-risk transactions remain under review until staff approve them in Django admin.
- Each new order stores a BDT payment record; staff can mark pending COD payments as collected from the Payments section in Django admin. Customers can view the payment method, amount, and status in order details. Cancelling a pending order cancels its pending payment record when no online attempt is active.
- Staff can request a confirmed full SSLCommerz refund from Django admin and refresh its status against the provider. The payment is marked Refunded only after provider confirmation; partial and COD refunds are not supported. Gateway requests are mocked in automated tests; no live transaction or credentials are required.

## Wishlist and reviews

- Signed-in customers can save and remove products from `/wishlist/`.
- Only customers with a delivered order containing a product can submit or update a review for it.
- Each customer may review a product once. Reviews require staff approval before appearing publicly; editing a review returns it to moderation.
- Product pages show approved reviews and their average rating.

## Contact support

- Guests and signed-in customers can send a support request at `/contact/`.
- The form validates name, email, one-line subject, and message length; the configured support address receives a plain-text email with the sender set as Reply-To.
- A source address can send one successful request per minute. Multi-worker production deployments should use a shared Django cache for consistent throttling.
- Delivery failures are logged and shown on the form so an unsent message is not presented as successful.

## Docker development

With Docker Compose installed, run `docker compose up --build` and visit `http://127.0.0.1:8000/`. Compose starts PostgreSQL and applies Django migrations on web-container startup. Its fallback credentials are for local development only.

Production email requires `EMAIL_HOST`, `DEFAULT_FROM_EMAIL`, and `SUPPORT_EMAIL`; `EMAIL_PORT`, `EMAIL_USE_TLS`, `EMAIL_HOST_USER`, and `EMAIL_HOST_PASSWORD` are also configurable. Use real SMTP and payment credentials only through environment variables; `.env.example` contains placeholders.

## Production deployment and operations

The production image runs Gunicorn as a non-root user, builds the CSS/React assets, collects them into WhiteNoise's compressed manifest storage, and writes logs to stdout/stderr. Production uses a shared database-backed cache for features such as support-form throttling. Uploaded media and PostgreSQL data use separate persistent Compose volumes.

1. Copy `.env.example` to `.env`; replace every placeholder, use a unique long `DJANGO_SECRET_KEY`, set `DJANGO_ALLOWED_HOSTS` to the actual hostnames, and configure production SMTP and payment values. Never commit or bake `.env` into the image.
2. Put a TLS-terminating reverse proxy in front of the web container. The production Compose file binds Gunicorn to `127.0.0.1:${WEB_PORT:-8000}`; the proxy must overwrite `X-Forwarded-Proto` and `X-Forwarded-Host` with trusted values. Do not expose the unencrypted Gunicorn port publicly.
3. Point `PUBLIC_SITE_URL` and `CSRF_TRUSTED_ORIGINS` at the public HTTPS origin. HSTS is enabled by default; enable `SECURE_HSTS_INCLUDE_SUBDOMAINS` or `SECURE_HSTS_PRELOAD` only after every affected hostname is permanently HTTPS.
4. Deploy with `docker compose -f compose.production.yaml up --build -d`. A one-shot migration service applies database migrations and creates the shared cache table before Gunicorn starts.
5. Check readiness with `docker compose -f compose.production.yaml ps` and inspect logs with `docker compose -f compose.production.yaml logs -f web`.

Before schema-changing releases, take an encrypted, access-controlled backup of PostgreSQL and uploaded media; routinely test restoration. The included CI workflow runs tests, static checks, asset builds, production Django checks, Compose validation, and a production image build on pushes and pull requests. It does not publish or deploy images automatically. Single-host Compose storage is not a substitute for managed backups or shared object storage when scaling beyond one host.

## Quality checks

- Tests: `python manage.py test`
- Django configuration: `python manage.py check`
- Production Django checks: `python manage.py check --deploy --settings=config.settings.prod`
- Lint and format: `pre-commit run --all-files`
- Secret scan: included in the pre-commit hooks
- Build CSS and React assets: `npm run build`

## Project structure

- `config/settings/`: shared, development, and production settings
- `accounts/`: custom user model, authentication, profile, and address flows
- `catalog/`: product and category models, customer discovery pages, public DRF endpoints, and staff admin
- `cart/`: session-backed cart operations and price/stock validation
- `orders/`: checkout, atomic order creation, confirmation email, order history, and cancellation
- `payments/`: COD collection, SSLCommerz hosted checkout and refunds, verified callbacks, and staff review of high-risk payments
- `wishlist/`: customer-owned saved products
- `reviews/`: verified-purchase reviews and moderation
- `core/`: storefront pages, contact support, and staff dashboard
- `templates/`: shared template layout
- `static/`: Sass source and compiled assets
- `frontend/`: React source for the progressively enhanced catalog
- `docs/`: curriculum coverage tracking

## Security notes

Production settings require `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, and email sender/SMTP configuration; they disable debug mode and enable secure cookies and HTTPS redirects by default. Online payments additionally require SSLCommerz credentials and the public HTTPS `PUBLIC_SITE_URL`. Only the provider callback views are CSRF-exempt, and callback payloads must pass server-side transaction validation before payment state changes. Never use the development settings or example credentials for a public deployment. Keep `.env`, local databases, uploaded media, and generated static files out of version control.

## Current status

- [x] Project foundation and responsive landing page
- [x] Registration, email login/logout, password management, and customer profile
- [x] Shipping address CRUD with customer ownership and default selection
- [x] Product catalog, image validation, search, filters, sorting, and pagination
- [x] Session-persistent cart with quantity and stock validation
- [x] Checkout, order snapshots, inventory updates, and customer order history
- [x] Customer wishlist and moderated verified-purchase reviews
- [x] Staff dashboard with sales, order, and inventory summaries
- [x] Order confirmation and status update emails
- [x] Asynchronous cart updates with Fetch API and standard form fallback
- [x] Paginated public catalog API and React-powered catalog with server-rendered fallback
- [x] Low-stock alerts on inventory threshold crossings
- [x] Guest support form with validated email delivery
- [x] Cash-on-delivery payment records and staff collection workflow
- [x] SSLCommerz hosted checkout, server-verified callbacks, retries, and high-risk payment review
- [x] Staff-confirmed full SSLCommerz refunds with provider status reconciliation
- [x] CI, production container, deployment Compose configuration, and operations guidance

See [curriculum coverage](docs/CURRICULUM_COVERAGE.md) for concepts demonstrated so far.
