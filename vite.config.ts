import { defineConfig } from "vite";
import { cpSync } from "node:fs";
import { join } from "node:path";
export default defineConfig({
  plugins: [{
    name: "pdfjs-local-resources",
    writeBundle({ dir }) {
      for (const name of ["cmaps", "standard_fonts", "wasm", "LICENSE"]) {
        cpSync(join("node_modules/pdfjs-dist", name), join(dir!, "pdfjs", name), { recursive: true });
      }
    },
  }],
  build: {
    assetsInlineLimit: 0,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes("node_modules/katex/")) return "math";
          if (id.includes("node_modules/react-dom/")) return "dom";
        },
      },
    },
  },
});
