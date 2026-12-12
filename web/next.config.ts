import type { NextConfig } from "next";

// In development the FastAPI server runs on :8000 (uvicorn api.index:app).
// In production SPENDGUARD_API_URL points at the Python API deployment.
const apiOrigin =
  process.env.SPENDGUARD_API_URL ??
  (process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000" : "");

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async rewrites() {
    if (!apiOrigin) return [];
    return [{ source: "/api/py/:path*", destination: `${apiOrigin.replace(/\/$/, "")}/api/py/:path*` }];
  },
};

export default nextConfig;
