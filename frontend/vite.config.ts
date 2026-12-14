import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "");
  return {
    plugins: [react()],
    server: {
      // Nur für `npm run dev`: Backend-Port der lokalen Entwicklung
      proxy: { "/api": env.VITE_API_TARGET || "http://127.0.0.1:8530" },
    },
  };
});
