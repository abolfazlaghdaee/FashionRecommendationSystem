// Build script for the static frontend of the Nova web app.
//
// The FastAPI backend of this project is written in Python and cannot run on
// Prisma Compute (which runs services with Bun). The frontend, however, is a
// plain static site. This script assembles it into `dist/` keeping the URL
// layout the Python server uses, so every path in `static/index.html` keeps
// working:
//
//   /                  -> dist/index.html
//   /static/*.css|js   -> dist/static/
//   /catalog/<image>   -> dist/catalog/   (extracted from women-fashion.zip)
//
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { inflateRawSync } from "node:zlib";

const root = path.resolve(import.meta.dirname, "..");
const outDir = path.join(root, "dist");
const staticDir = path.join(root, "static");
const archivePath = path.join(root, "women-fashion.zip");

const IMAGE_EXTENSIONS = new Set([".jpg", ".jpeg", ".png", ".webp"]);
const CATALOG_DIR_IN_ARCHIVE = "women fashion";

function findEndOfCentralDirectory(buffer) {
  for (let i = buffer.length - 22; i >= 0; i--) {
    if (buffer.readUInt32LE(i) === 0x06054b50) return i;
  }
  throw new Error("Not a zip archive (no end-of-central-directory record).");
}

function readZipEntries(buffer) {
  const eocd = findEndOfCentralDirectory(buffer);
  const entryCount = buffer.readUInt16LE(eocd + 10);
  let offset = buffer.readUInt32LE(eocd + 16);
  const entries = [];
  for (let i = 0; i < entryCount; i += 1) {
    if (buffer.readUInt32LE(offset) !== 0x02014b50) break;
    const method = buffer.readUInt16LE(offset + 10);
    const compressedSize = buffer.readUInt32LE(offset + 20);
    const nameLength = buffer.readUInt16LE(offset + 28);
    const extraLength = buffer.readUInt16LE(offset + 30);
    const commentLength = buffer.readUInt16LE(offset + 32);
    const localHeaderOffset = buffer.readUInt32LE(offset + 42);
    const name = buffer.toString("utf8", offset + 46, offset + 46 + nameLength);
    entries.push({ name, method, compressedSize, localHeaderOffset });
    offset += 46 + nameLength + extraLength + commentLength;
  }
  return entries;
}

function extractEntry(buffer, entry) {
  const { name, method, compressedSize, localHeaderOffset } = entry;
  const nameLength = buffer.readUInt16LE(localHeaderOffset + 26);
  const extraLength = buffer.readUInt16LE(localHeaderOffset + 28);
  const dataStart = localHeaderOffset + 30 + nameLength + extraLength;
  const raw = buffer.subarray(dataStart, dataStart + compressedSize);
  if (method === 0) return raw;
  if (method !== 8) throw new Error(`Unsupported compression for ${name}`);
  return inflateRawSync(raw);
}

function extractCatalogImages() {
  const catalogDir = path.join(outDir, "catalog");
  mkdirSync(catalogDir, { recursive: true });

  const buffer = readFileSync(archivePath);
  const entries = readZipEntries(buffer);
  let count = 0;
  for (const entry of entries) {
    const parts = entry.name.split("/");
    if (parts.length !== 2 || parts[0] !== CATALOG_DIR_IN_ARCHIVE) continue;
    const filename = parts[1];
    if (filename.startsWith("._")) continue;
    if (!IMAGE_EXTENSIONS.has(path.extname(filename).toLowerCase())) continue;
    writeFileSync(path.join(catalogDir, filename), extractEntry(buffer, entry));
    count += 1;
  }
  if (count === 0) throw new Error(`No catalog images found in ${archivePath}`);
  return count;
}

rmSync(outDir, { recursive: true, force: true });
mkdirSync(outDir, { recursive: true });

// /static/... keeps working, and / serves the landing page.
cpSync(staticDir, path.join(outDir, "static"), { recursive: true });
cpSync(path.join(staticDir, "index.html"), path.join(outDir, "index.html"));

const images = extractCatalogImages();

console.log(`Built static site in dist/ with ${images} catalog images.`);
