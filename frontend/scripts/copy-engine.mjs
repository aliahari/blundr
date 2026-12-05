// Updates the Stockfish build committed in public/engine/ (served at /engine/,
// specs/features/analysis-board/design.md). The files are committed rather
// than installed on every build: the `stockfish` npm package is ~200 MB.
//
// To move to another release (and then update ENGINE_VERSION in
// src/utils/engine.ts, which names the files and links to their source):
//   npm install --no-save --ignore-scripts stockfish@<version>
//   node scripts/copy-engine.mjs
//
// Stockfish is GPL-3: its licence goes with the files, and the analysis
// board links to the matching upstream source.
import { copyFileSync, mkdirSync, readFileSync, readdirSync, rmSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const pkg = join(root, 'node_modules', 'stockfish');
const { version } = JSON.parse(readFileSync(join(pkg, 'package.json'), 'utf8'));
const major = version.split('.')[0];
const out = join(root, 'public', 'engine');

mkdirSync(out, { recursive: true });
for (const old of readdirSync(out)) rmSync(join(out, old));
for (const ext of ['js', 'wasm']) {
  const name = `stockfish-${major}-lite-single.${ext}`;
  copyFileSync(join(pkg, 'bin', name), join(out, name));
}
copyFileSync(join(pkg, 'Copying.txt'), join(out, 'COPYING.txt'));
console.log(`copy-engine: stockfish ${version} -> public/engine/ (set ENGINE_VERSION = '${version}')`);
