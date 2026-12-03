// Loads the page's data and route search for the Node checks: every map that has a
// data/nav-<map>.js, built into one graph the way the page does it.
import { createRequire } from 'node:module';
import { readFileSync, existsSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const here = path.dirname(fileURLToPath(import.meta.url)), root = path.join(here, '..', '..');
const require = createRequire(import.meta.url);
globalThis.window = globalThis.window || {};
new Function('window', readFileSync(path.join(root, 'data', 'data.js'), 'utf8'))(window);
export const D = window.ER_DATA;
export const core = require(path.join(root, 'route-core.js'));
export const MAPS = D.maps.map(m => m[0]).filter(id => existsSync(path.join(root, 'data', `nav-${id}.js`)));
for (const id of MAPS) new Function('window', readFileSync(path.join(root, 'data', `nav-${id}.js`), 'utf8'))(window);
// NAV_LIVE=1 takes the links from the json files beside this script instead of the copies
// exported into the nav files, to try a change without exporting again.
const live = id => ['connectors', 'lifts', 'ladders', 'teleports', 'springs', 'falls', 'descents'].flatMap(f => (existsSync(path.join(here, f + '.json')) && JSON.parse(readFileSync(path.join(here, f + '.json'), 'utf8'))[id]) || []);
export const g = core.build(MAPS.map(id => {
  const { meta, gz } = window.ER_NAV[id], raw = gunzipSync(Buffer.from(gz, 'base64'));
  if (process.env.NAV_LIVE) meta.connectors = live(id);
  return { id, meta, buf: raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.length) };
}));
export const graces = Object.fromEntries(MAPS.map(id => [id, D.poi[id].graces]));

// A place named in a test: [x, y] or [x, y, h] on map `id`, a grace or item name on that
// map (or on any other map when it has none of that name), or "M01:Name".
export function place(p, id) {
  if (Array.isArray(p)) return [p[0], p[1], p[2], p[3] || id];
  const m = /^(M\d\d):(.*)$/.exec(p);
  if (m) { id = m[1]; p = m[2]; }
  for (const mid of [id, ...MAPS.filter(x => x !== id)]) {
    const gr = D.poi[mid].graces.find(x => x[2] === p);
    if (gr) return [gr[0], gr[1], gr[gr.length - 1], mid];
    const ii = D.items.findIndex(x => x[0] === p);
    const pin = ii >= 0 && D.markers[mid].find(q => q[4].some(e => e[0] === ii));
    if (pin) return [pin[0], pin[1], pin[8], mid];
    if (m) break;
  }
  throw new Error(`"${p}" is not a grace or item with a pin`);
}
