import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { fileURLToPath, URL } from "node:url";
export default defineConfig(({ mode }) => {
  const pages = mode === "pages";
  if (pages) {
    const api = process.env.VITE_API_ORIGIN;
    if (!api || !api.startsWith("https://") || new URL(api).origin !== api)
      throw new Error(
        "Set VITE_API_ORIGIN to the HTTPS API origin without a path.",
      );
  }
  return {
    base: pages ? "/games_webapp/" : "/",
    plugins: [react(), tailwindcss()],
    resolve: {
      alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
    },
    server: { proxy: { "/api": "http://127.0.0.1:8000" } },
  };
});
