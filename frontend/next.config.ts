import type { NextConfig } from "next";

const apiOrigin = process.env.GHOSTSHIP_API_ORIGIN || "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  output: "standalone",
  devIndicators: false,
  async rewrites() {
    // Proxy /api/v1/* through Next.js so HTTP-only session cookies stay same-origin locally.
    return [
      {
        source: "/api/v1/:path*",
        destination: `${apiOrigin}/api/v1/:path*`,
      },
    ];
  },
};

export default nextConfig;

