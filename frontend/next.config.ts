import type { NextConfig } from "next";

/**
 * Production: the browser talks to the API on the SAME ORIGIN. A reverse proxy in front of
 * `web` and `api` routes `/api/*` (including the WebSocket `/api/teams/{teamId}/ws`) to FastAPI.
 * Next.js rewrites do not reliably proxy WebSocket upgrades (HANDOFF trap 2), so production
 * never relies on them.
 *
 * Local `next dev` convenience only: when API_PROXY_TARGET is set (e.g. http://localhost:8000),
 * plain HTTP `/api/*` requests are rewritten to it. The real-time socket still needs the proxy.
 */
const apiProxyTarget = process.env.API_PROXY_TARGET?.replace(/\/+$/, "");

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  reactStrictMode: true,
  ...(apiProxyTarget
    ? {
        async rewrites() {
          return [{ source: "/api/:path*", destination: `${apiProxyTarget}/api/:path*` }];
        },
      }
    : {}),
};

export default nextConfig;
