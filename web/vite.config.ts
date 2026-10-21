import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

/** DocSearch 的变量挂在 :root / html[data-theme=dark] 上，Shadow DOM 里匹配不到，改挂到宿主元素。 */
export function docsearchShadowCss(): Plugin {
  return {
    name: "sundocs-docsearch-shadow-css",
    enforce: "pre",
    transform(code, id) {
      if (!/@docsearch[\\/]css[\\/]dist[\\/]style\.css/.test(id)) return null;
      return code.replaceAll(":root{", ":host{").replaceAll("html[data-theme=dark]{", ":host([data-theme=dark]){");
    },
  };
}

export default defineConfig({
  plugins: [docsearchShadowCss(), react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  define: { "process.env.NODE_ENV": JSON.stringify("production") },
  build: {
    outDir: "../sundocs/static/widget",
    emptyOutDir: true,
    reportCompressedSize: true,
    cssCodeSplit: false,
    lib: {
      entry: "src/main.tsx",
      name: "SunDocsWidget",
      formats: ["iife"],
      fileName: () => "sun-widget.js",
      cssFileName: "sun-widget",
    },
  },
});
