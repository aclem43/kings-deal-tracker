import { fileURLToPath, URL } from "node:url";
import fs from "node:fs";
import path from "node:path";
import { defineConfig, type Plugin } from "vite";
import vue from "@vitejs/plugin-vue";
import tailwindcss from "@tailwindcss/vite";

// In dev, serve the data that scraper/build.py wrote to ../_site.
const SITE_FILE = /^(data\.json|history\.json|feed\.xml|feed\/[\w.-]+\.xml|sitemap\.xml|robots\.txt|p\/([\w-]+\/)?(index\.html|page\.css)?)$/;
const TYPES: Record<string, string> = {
  json: "application/json", xml: "application/rss+xml", html: "text/html", css: "text/css", txt: "text/plain",
};
function siteData(): Plugin {
  const site = fileURLToPath(new URL("../_site", import.meta.url));
  return {
    name: "site-data",
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const name = (req.url || "").split("?")[0].replace(/^\//, "");
        if (!SITE_FILE.test(name)) return next();
        const file = path.join(site, name.endsWith("/") ? name + "index.html" : name);
        if (!fs.existsSync(file)) {
          res.statusCode = 404;
          return res.end("Run python3 scraper/build.py first");
        }
        res.setHeader("Content-Type", TYPES[path.extname(file).slice(1)] ?? "application/octet-stream");
        fs.createReadStream(file).pipe(res);
      });
    },
  };
}

export default defineConfig({
  base: "./",
  plugins: [vue(), tailwindcss(), siteData()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
});
