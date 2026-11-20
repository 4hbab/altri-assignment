import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

export default defineConfig({
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  test: {
    // FE-27 and FE-30 change process.env.TZ at runtime. Node applies that only in a child
    // process, so the pool must be `forks` (not threads/vmThreads). Keep it explicit.
    pool: "forks",
    environment: "node",
    include: ["src/**/__tests__/**/*.test.ts"],
  },
});
