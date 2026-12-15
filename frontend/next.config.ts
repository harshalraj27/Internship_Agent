import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // `ia up` builds and serves from .next-prod so it never collides with `npm run dev` (.next).
  distDir: process.env.IA_NEXT_DIST ?? ".next",
  // The dev badge sits bottom-right so it does not cover the sidebar's Health link.
  devIndicators: { position: "bottom-right" },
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
};

export default nextConfig;
