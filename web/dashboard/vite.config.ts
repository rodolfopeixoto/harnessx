/// <reference types="vitest" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test-setup.ts"],
    // Playwright specs (playwright/, audit/) run under `npm run test:e2e`;
    // `tsc -b` leaves ignored .js twins next to the sources.
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
