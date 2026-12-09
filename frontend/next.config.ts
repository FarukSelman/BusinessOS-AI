import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: false,
  turbopack: {},

  // Keep `next dev` from rewriting AGENTS.md: the file is maintained by hand.
  agentRules: false,
  experimental: {
    agentUpgrade: false,
  },

  webpack: (config, { dev }) => {
    if (dev) {
      config.devtool = 'eval-source-map';
      config.watchOptions = {
        ...config.watchOptions,
        ignored: ['**/node_modules/**', '**/.git/**'],
      };
    }
    return config;
  },
};

export default nextConfig;
