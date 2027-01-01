// Bundle the three entry points and copy only used static files next to them.
import { build, context } from "esbuild";
import { cp, mkdir, readdir, readFile, rm, stat, writeFile } from "node:fs/promises";
import path from "node:path";

const watch = process.argv.includes("--watch");
const outdir = "dist";

const EXT_FONTS = [
  "plus-jakarta-sans-latin.woff2",
  "plus-jakarta-sans-latin-ext.woff2",
  "geist-mono-latin.woff2",
  "geist-mono-latin-ext.woff2",
];
const EXT_FONT_LICENSES = [
  ["PlusJakartaSans-OFL.txt", "PlusJakartaSans-OFL.txt"],
  ["GeistMono-OFL.txt", "GeistMono-OFL.txt"],
];
const MAX_DIST_BYTES = 1_500_000;

await rm(outdir, { recursive: true, force: true });
await mkdir(outdir, { recursive: true });

const options = {
  entryPoints: ["src/background.ts", "src/popup.ts", "src/options.ts"],
  outdir,
  bundle: true,
  format: "esm",
  target: "chrome110",
  sourcemap: watch ? "inline" : false,
  minify: !watch,
  logLevel: "info",
};

for (const f of ["popup.html", "popup.css", "options.html"]) {
  await cp(`src/${f}`, `${outdir}/${f}`);
}

// CJK uses the platform font stack in popup.css; bundling a 7.4 MB CJK woff2
// plus unused faces previously inflated the release zip to 8.89 MB.
const srcFonts = "../frontend/src/assets/fonts";
await mkdir(`${outdir}/fonts`, { recursive: true });
for (const name of EXT_FONTS) {
  await cp(path.join(srcFonts, name), `${outdir}/fonts/${name}`);
}
await mkdir(`${outdir}/licenses`, { recursive: true });
for (const [from, to] of EXT_FONT_LICENSES) {
  await cp(`../frontend/public/licenses/${from}`, `${outdir}/licenses/${to}`);
}

const pkg = JSON.parse(await readFile("package.json", "utf8"));
const { manifest_version, name, ...rest } = JSON.parse(
  await readFile("src/manifest.json", "utf8"),
);
if (!pkg.version) throw new Error("package.json has no version to stamp");
await writeFile(
  `${outdir}/manifest.json`,
  JSON.stringify({ manifest_version, name, version: pkg.version, ...rest }, null, 2) + "\n",
);
await cp("src/icons", `${outdir}/icons`, { recursive: true });

async function directorySize(dir) {
  let total = 0;
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) total += await directorySize(full);
    else if (entry.isFile()) total += (await stat(full)).size;
  }
  return total;
}

if (watch) {
  const ctx = await context(options);
  await ctx.watch();
  console.log("watching...");
} else {
  await build(options);
  const fontFiles = (await readdir(`${outdir}/fonts`)).sort();
  if (JSON.stringify(fontFiles) !== JSON.stringify([...EXT_FONTS].sort())) {
    throw new Error(`unexpected font files in dist: ${fontFiles.join(", ")}`);
  }
  const bytes = await directorySize(outdir);
  if (bytes > MAX_DIST_BYTES) {
    throw new Error(`extension dist exceeds size budget: ${bytes} > ${MAX_DIST_BYTES} bytes`);
  }
  console.log(`built -> ${outdir}/ (${bytes} bytes uncompressed)`);
}
