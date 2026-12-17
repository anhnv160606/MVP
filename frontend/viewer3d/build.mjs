// Build thư viện 3D vào api/static/vendor/thatopen/ (commit kết quả; chạy Workbench không cần Node).
// Chạy: npm ci && npm run build
import { build } from "esbuild";
import { copyFile, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const out = join(here, "../../api/static/vendor/thatopen");
const modules = join(here, "node_modules");

await rm(out, { recursive: true, force: true });
await mkdir(out, { recursive: true });
await build({
  absWorkingDir: here,
  // Đuôi .js: registry Windows có thể gán sai MIME cho .mjs.
  entryPoints: {
    viewer: "src/entry.js",
    "convert.worker": "src/convert.worker.js",
    "fragments.worker": "node_modules/@thatopen/fragments/dist/Worker/worker.mjs",
  },
  outdir: out,
  bundle: true,
  minify: true,
  format: "esm",
  platform: "browser",
  target: "es2022",
  external: ["potree-core"], // đám mây điểm: import động, Workbench không dùng
  legalComments: "none",
  logLevel: "info",
});
await copyFile(join(modules, "web-ifc/web-ifc.wasm"), join(out, "web-ifc.wasm"));

const lock = JSON.parse(await readFile(join(here, "package-lock.json"), "utf8"));
const lines = [
  "Thư viện trong thư mục này được build từ frontend/viewer3d (không sửa tay).",
  "web-ifc theo giấy phép MPL-2.0, mã nguồn: https://github.com/ThatOpen/engine_web-ifc",
  "",
];
const { readdir } = await import("node:fs/promises");
for (const [path, pkg] of Object.entries(lock.packages)) {
  if (!path || pkg.dev || pkg.devOptional) continue;
  const name = path.replace(/^.*node_modules\//, "");
  lines.push("=".repeat(72), `${name} ${pkg.version} (${pkg.license || "?"})`, "");
  const files = await readdir(join(here, path)).catch(() => []);
  const license = files.find((f) => /^licen[cs]e/i.test(f));
  if (license) lines.push((await readFile(join(here, path, license), "utf8")).replace(/\r\n/g, "\n").trim(), "");
}
await writeFile(join(out, "LICENSES.txt"), lines.join("\n") + "\n", "utf8");
