import { defineConfig } from "vite";
import { readFileSync } from "node:fs";
const fileName = "Toyota-DEMO.pdf";
const source = readFileSync(
  new URL("../examples/" + fileName, import.meta.url),
);
export default defineConfig(({ mode }) => ({
  server: {
    host: "127.0.0.1",
    port: mode === "e2e" ? 5174 : 5173,
    strictPort: true,
    fs: { allow: [process.cwd()] },
    proxy: {
      "/api": {
        target:
          mode === "e2e" ? "http://127.0.0.1:8766" : "http://127.0.0.1:8765",
        changeOrigin: true,
        configure(proxy) {
          if (mode === "e2e")
            proxy.on("proxyReq", (req) => {
              req.setHeader("host", "127.0.0.1:8765");
              if (req.getHeader("origin") === "http://127.0.0.1:5174")
                req.setHeader("origin", "http://127.0.0.1:5173");
            });
        },
      },
    },
  },
  plugins: [
    {
      name: "toyota-demo",
      configureServer(server) {
        server.middlewares.use((req, res, next) => {
          if (req.url !== "/" + fileName) return next();
          res.setHeader("Content-Type", "application/pdf");
          res.end(source);
        });
      },
      generateBundle() {
        this.emitFile({ type: "asset", fileName, source });
      },
    },
  ],
}));
