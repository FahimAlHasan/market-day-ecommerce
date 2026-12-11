import { defineConfig } from "vite";

export default defineConfig({
  define: {
    "process.env.NODE_ENV": JSON.stringify("production"),
  },
  build: {
    lib: {
      entry: "frontend/catalog.jsx",
      name: "MarketDayCatalog",
      formats: ["iife"],
      fileName: () => "catalog-app.js",
    },
    outDir: "static/js",
    emptyOutDir: false,
  },
});
