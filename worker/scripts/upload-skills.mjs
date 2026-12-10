#!/usr/bin/env node
/**
 * Unggah aturan kerja agent ke KV: skill:orchestrator, skill:analis,
 * skill:penulis, skill:render.
 *
 * Pakai:
 *   CLOUDFLARE_API_TOKEN=... CLOUDFLARE_ACCOUNT_ID=... node worker/scripts/upload-skills.mjs
 *
 * Deploy worker tetap satu perintah (`wrangler deploy`). Skrip ini hanya
 * memperbarui isi KV; worker membacanya saat menjawab.
 */
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..", "..");
const wranglerToml = readFileSync(join(root, "worker", "wrangler.toml"), "utf8");
const ns = wranglerToml.match(/id\s*=\s*"([a-f0-9]{32})"/i);
if (!ns) {
  console.error("Tidak menemukan id KV di worker/wrangler.toml");
  process.exit(1);
}
const namespaceId = ns[1];

if (!process.env.CLOUDFLARE_API_TOKEN) {
  console.error("CLOUDFLARE_API_TOKEN kosong. Isi token deploy dulu.");
  process.exit(1);
}

const agent = [
  ["orchestrator", "skills/orchestrator.md"],
  ["analis", "skills/analis.md"],
  ["penulis", "skills/penulis.md"],
  ["render", "skills/render.md"],
];

for (const [nama, rel] of agent) {
  const path = join(root, rel);
  readFileSync(path, "utf8"); // pastikan file ada
  execFileSync(
    "npx",
    [
      "--yes",
      "wrangler@4.172.1",
      "kv",
      "key",
      "put",
      `skill:${nama}`,
      "--path",
      path,
      "--namespace-id",
      namespaceId,
      "--remote",
    ],
    { cwd: join(root, "worker"), stdio: "inherit", shell: process.platform === "win32" },
  );
  console.log(`Terunggah: skill:${nama}`);
}
