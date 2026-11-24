import type { NextConfig } from "next";
import { PHASE_DEVELOPMENT_SERVER } from "next/constants";

/**
 * Production: the browser talks to the API on the SAME ORIGIN. A reverse proxy in front of
 * `web` and `api` routes `/api/*` (including the WebSocket `/api/teams/{teamId}/ws`) to FastAPI.
 * Next.js rewrites do not reliably proxy WebSocket upgrades (see nginx.conf), so production
 * never relies on them.
 *
 * `next dev` convenience only: when API_PROXY_TARGET is set (e.g. http://localhost:8001), plain
 * HTTP `/api/*` requests are rewritten to it. The rewrite is gated on the dev-server phase, so a
 * stray API_PROXY_TARGET at build time can never bake an HTTP-only proxy into a production build
 * (which would hide a missing reverse proxy: REST would work while real time silently would not).
 */

/** Defence in depth; the reverse proxy sets the same headers for /api responses. */
const securityHeaders = [
  // Clickjacking: nobody may frame the meeting page and trick the facilitator into clicking.
  { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "same-origin" },
];

export default function config(phase: string): NextConfig {
  const apiProxyTarget =
    phase === PHASE_DEVELOPMENT_SERVER ? process.env.API_PROXY_TARGET?.replace(/\/+$/, "") : undefined;

  return {
    output: "standalone",
    poweredByHeader: false,
    reactStrictMode: true,
    async headers() {
      return [{ source: "/:path*", headers: securityHeaders }];
    },
    ...(apiProxyTarget
      ? {
          async rewrites() {
            return [{ source: "/api/:path*", destination: `${apiProxyTarget}/api/:path*` }];
          },
        }
      : {}),
  };
}
