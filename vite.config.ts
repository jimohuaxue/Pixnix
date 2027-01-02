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
      for (const font of ["lxgw-wenkai", "ma-shan-zheng", "noto-sans-sc", "noto-serif-sc"]) {
        cpSync(join("node_modules/@fontsource", font, "LICENSE"), join(dir!, "licenses", font + ".txt"));
      }
      for (const file of ["LICENSE", "THIRD_PARTY_LICENSES.md", "LICENSES/Apache-2.0.txt"]) {
        cpSync(join("node_modules/opencc-js", file), join(dir!, "licenses/opencc-js", file));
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
