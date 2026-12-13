import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // `ia up` builds and serves from .next-prod so it never collides with `npm run dev` (.next).
  distDir: process.env.IA_NEXT_DIST ?? ".next",
  /* config options here */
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
