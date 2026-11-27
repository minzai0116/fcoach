import type { NextConfig } from "next";

const localApiPort = process.env.NODE_ENV === "development" ? process.env.FCOACH_LOCAL_API_PORT : undefined;

const nextConfig: NextConfig = {
  ...(localApiPort ? { experimental: { proxyTimeout: 120_000 } } : {}),
  async rewrites() {
    if (!localApiPort || !/^\d{1,5}$/.test(localApiPort) || Number(localApiPort) < 1 || Number(localApiPort) > 65535) return [];
    return [{ source: "/api/local/:path*", destination: `http://127.0.0.1:${localApiPort}/:path*` }];
  },
  reactStrictMode: true,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Frame-Options", value: "DENY" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
        ],
      },
    ];
  },
};

export default nextConfig;
