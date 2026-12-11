import React, { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";

const FILTER_FIELDS = [
  ["query", ""],
  ["category", ""],
  ["availability", "all"],
  ["min_price", ""],
  ["max_price", ""],
  ["sort", "newest"],
];

function readFilters() {
  const search = new URLSearchParams(window.location.search);
  return Object.fromEntries(
    FILTER_FIELDS.map(([key, defaultValue]) => [
      key,
      search.get(key) || defaultValue,
    ]),
  );
}

function apiUrlFromSearch(url, search) {
  const apiUrl = new URL(url, window.location.origin);
  apiUrl.search = search;
  return apiUrl;
}

function getErrorMessage(payload) {
  if (payload?.errors) {
    const messages = Object.values(payload.errors)
      .flat()
      .map((error) => error.message);
    if (messages.length) {
      return messages.join(" ");
    }
  }
  return payload?.detail || "Products could not be loaded. Please try again.";
}

async function fetchJson(url) {
  let response;
  try {
    response = await fetch(url, {
      headers: { Accept: "application/json" },
    });
  } catch {
    throw new Error(
      "Could not reach the catalog service. Check your connection and try again.",
    );
  }
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new Error("Products could not be loaded. Please try again.");
  }
  if (!response.ok) {
    throw new Error(getErrorMessage(payload));
  }
  return payload;
}

function browserUrlForApiPage(apiUrl) {
  const url = new URL(apiUrl, window.location.origin);
  return `${window.location.pathname}${url.search}`;
}

function ProductCard({ product, csrfToken }) {
  return (
    <div className="col-sm-6 col-lg-4 col-xl-3">
      <article className="product-card h-100 rounded-4 overflow-hidden">
        <a className="product-card-link" href={product.detail_url}>
          {product.image ? (
            <img
              className="product-image"
              src={product.image}
              alt={product.name}
              loading="lazy"
            />
          ) : (
            <div className="product-image-placeholder" aria-hidden="true">
              Market Day
            </div>
          )}
          <div className="p-3">
            <p className="eyebrow mb-1">{product.category}</p>
            <h2 className="h5 fw-semibold mb-2">{product.name}</h2>
            <p className="product-price mb-2">৳{product.price}</p>
          </div>
        </a>
        <div className="px-3 pb-3">
          {product.is_in_stock ? (
            <>
              <span className="stock-label">In stock</span>
              <form
                method="post"
                action={product.add_to_cart_url}
                className="cart-add-form mt-3"
              >
                <input
                  type="hidden"
                  name="csrfmiddlewaretoken"
                  value={csrfToken}
                />
                <input type="hidden" name="quantity" value="1" />
                <button
                  className="btn btn-outline-dark btn-sm rounded-pill px-3"
                  type="submit"
                >
                  Add to cart
                </button>
              </form>
            </>
          ) : (
            <span className="stock-label stock-label-muted">Sold out</span>
          )}
        </div>
      </article>
    </div>
  );
}

function CatalogApp({ root }) {
  const productsUrl = root.dataset.productsUrl;
  const categoriesUrl = root.dataset.categoriesUrl;
  const csrfToken =
    document.querySelector("#catalog-csrf-token input[name=csrfmiddlewaretoken]")
      ?.value || "";
  const [filters, setFilters] = useState(readFilters);
  const [categories, setCategories] = useState([]);
  const [categoriesLoaded, setCategoriesLoaded] = useState(false);
  const [productPage, setProductPage] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const requestId = useRef(0);
  const initialLoadStarted = useRef(false);

  const loadProducts = useCallback(
    async (url) => {
      const currentRequestId = ++requestId.current;
      setLoading(true);
      setError("");
      try {
        const requests = [fetchJson(url)];
        if (!categoriesLoaded) {
          requests.push(fetchJson(categoriesUrl));
        }
        const [page, categoryOptions] = await Promise.all(requests);
        if (currentRequestId !== requestId.current) {
          return;
        }
        setProductPage(page);
        if (categoryOptions) {
          setCategories(categoryOptions);
          setCategoriesLoaded(true);
        }
        setLoading(false);
        root.hidden = false;
        document.getElementById("catalog-fallback").hidden = true;
      } catch (loadError) {
        if (currentRequestId !== requestId.current) {
          return;
        }
        setError(
          loadError instanceof Error
            ? loadError.message
            : "Products could not be loaded. Please try again.",
        );
        setLoading(false);
      }
    },
    [categoriesLoaded, categoriesUrl, root],
  );

  useEffect(() => {
    if (initialLoadStarted.current) {
      return;
    }
    initialLoadStarted.current = true;
    loadProducts(apiUrlFromSearch(productsUrl, window.location.search));
  }, [loadProducts, productsUrl]);

  useEffect(() => {
    const handlePopState = () => {
      setFilters(readFilters());
      loadProducts(apiUrlFromSearch(productsUrl, window.location.search));
    };
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, [loadProducts, productsUrl]);

  function updateFilter(event) {
    const { name, value } = event.target;
    setFilters((current) => ({ ...current, [name]: value }));
  }

  function submitFilters(event) {
    event.preventDefault();
    const params = new URLSearchParams();
    Object.entries(filters).forEach(([key, value]) => {
      if (
        value &&
        !(key === "availability" && value === "all") &&
        !(key === "sort" && value === "newest")
      ) {
        params.set(key, value);
      }
    });
    const search = params.toString();
    window.history.pushState(
      null,
      "",
      `${window.location.pathname}${search ? `?${search}` : ""}`,
    );
    loadProducts(apiUrlFromSearch(productsUrl, search));
  }

  function goToPage(event, url) {
    event.preventDefault();
    window.history.pushState(null, "", browserUrlForApiPage(url));
    loadProducts(url);
  }

  return (
    <div className="catalog-react-app">
      <form
        method="get"
        className="catalog-filters rounded-4 p-3 p-lg-4 mb-4"
        onSubmit={submitFilters}
      >
        <div className="row g-3 align-items-end">
          <div className="col-md-6 col-lg-4">
            <label htmlFor="catalog-query" className="form-label">
              Search
            </label>
            <input
              id="catalog-query"
              className="form-control"
              name="query"
              type="search"
              maxLength="100"
              value={filters.query}
              onChange={updateFilter}
            />
          </div>
          <div className="col-md-6 col-lg-2">
            <label htmlFor="catalog-category" className="form-label">
              Category
            </label>
            <select
              id="catalog-category"
              className="form-select"
              name="category"
              value={filters.category}
              onChange={updateFilter}
            >
              <option value="">All categories</option>
              {categories.map((category) => (
                <option key={category.id} value={category.id}>
                  {category.name}
                </option>
              ))}
            </select>
          </div>
          <div className="col-md-6 col-lg-2">
            <label htmlFor="catalog-availability" className="form-label">
              Availability
            </label>
            <select
              id="catalog-availability"
              className="form-select"
              name="availability"
              value={filters.availability}
              onChange={updateFilter}
            >
              <option value="all">All products</option>
              <option value="in_stock">In stock</option>
              <option value="sold_out">Sold out</option>
            </select>
          </div>
          <div className="col-md-6 col-lg-2">
            <label htmlFor="catalog-min-price" className="form-label">
              Min price
            </label>
            <input
              id="catalog-min-price"
              className="form-control"
              name="min_price"
              type="number"
              min="0"
              step="0.01"
              value={filters.min_price}
              onChange={updateFilter}
            />
          </div>
          <div className="col-md-6 col-lg-2">
            <label htmlFor="catalog-max-price" className="form-label">
              Max price
            </label>
            <input
              id="catalog-max-price"
              className="form-control"
              name="max_price"
              type="number"
              min="0"
              step="0.01"
              value={filters.max_price}
              onChange={updateFilter}
            />
          </div>
          <div className="col-md-6 col-lg-3">
            <label htmlFor="catalog-sort" className="form-label">
              Sort by
            </label>
            <select
              id="catalog-sort"
              className="form-select"
              name="sort"
              value={filters.sort}
              onChange={updateFilter}
            >
              <option value="newest">Newest</option>
              <option value="price_low">Price: low to high</option>
              <option value="price_high">Price: high to low</option>
              <option value="name">Name</option>
            </select>
          </div>
          <div className="col-md-6 col-lg-2">
            <button
              className="btn btn-dark rounded-pill px-4 w-100"
              type="submit"
              disabled={loading}
            >
              Apply filters
            </button>
          </div>
        </div>
      </form>

      {error && (
        <div className="alert alert-danger" role="alert">
          {error}
        </div>
      )}
      {loading && (
        <p role="status" aria-live="polite">
          Loading products...
        </p>
      )}
      {productPage && !loading && (
        <>
          {productPage.results.length ? (
            <div className="row g-4">
              {productPage.results.map((product) => (
                <ProductCard
                  key={product.id}
                  product={product}
                  csrfToken={csrfToken}
                />
              ))}
            </div>
          ) : (
            <div className="catalog-empty rounded-4 p-4 p-lg-5 text-center">
              <h2 className="h4 fw-semibold mb-2">No products found</h2>
              <p className="text-secondary mb-0">
                Try adjusting your search or filters.
              </p>
            </div>
          )}
          {(productPage.previous || productPage.next) && (
            <nav
              className="d-flex justify-content-between align-items-center mt-5"
              aria-label="Product pages"
            >
              {productPage.previous ? (
                <a
                  className="btn btn-outline-dark rounded-pill px-4"
                  href={browserUrlForApiPage(productPage.previous)}
                  onClick={(event) => goToPage(event, productPage.previous)}
                >
                  Previous
                </a>
              ) : (
                <span></span>
              )}
              <span className="text-secondary">
                {productPage.count} product{productPage.count === 1 ? "" : "s"}
              </span>
              {productPage.next ? (
                <a
                  className="btn btn-outline-dark rounded-pill px-4"
                  href={browserUrlForApiPage(productPage.next)}
                  onClick={(event) => goToPage(event, productPage.next)}
                >
                  Next
                </a>
              ) : (
                <span></span>
              )}
            </nav>
          )}
        </>
      )}
    </div>
  );
}

const rootElement = document.getElementById("catalog-react-root");
if (rootElement) {
  createRoot(rootElement).render(<CatalogApp root={rootElement} />);
}
