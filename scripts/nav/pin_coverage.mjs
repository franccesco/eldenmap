// How many pins, bosses and NPCs get a walking route from some Site of Grace.
//   node scripts/nav/pin_coverage.mjs [mapId] [--list]
// A route "reaches" a pin when it ends within 12 m of it (height included). Exits 1 if the
// share of item pins reached falls below coverageFloor in route-cases.json.
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url)), root = path.join(here, '..', '..');
const require = createRequire(import.meta.url);
const id = process.argv[2] && !process.argv[2].startsWith('--') ? process.argv[2] : 'M00';
globalThis.window = {};
new Function('window', readFileSync(path.join(root, 'data', 'data.js'), 'utf8'))(window);
new Function('window', readFileSync(path.join(root, 'data', `nav-${id}.js`), 'utf8'))(window);
const core = require(path.join(root, 'route-core.js'));
const D = window.ER_DATA, { meta, gz } = window.ER_NAV[id];
const raw = gunzipSync(Buffer.from(gz, 'base64'));
const g = core.build(meta, raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.length));
const graces = D.poi[id].graces;
const gf = core.graceField(g, graces);

const kinds = {
  'item pins': D.markers[id].filter(m => m[5] !== 1).map(m => ({ x: m[0], y: m[1], h: m[8], name: m[3] })),
  bosses: D.poi[id].bosses.map(b => ({ x: b[0], y: b[1], h: b[b.length - 1], name: b[2] })),
  NPCs: D.poi[id].npcs.map(n => ({ x: n[0], y: n[1], h: n[n.length - 1], name: n[2] })),
};
console.log(`${id}: ${gf.placed} of ${gf.total} graces are on walkable ground`);
const result = {};
for (const [kind, list] of Object.entries(kinds)) {
  let exact = 0, nearby = 0, noGround = 0, cut = 0; const missed = [];
  for (const p of list) {
    if (!core.snap(g, [p.x, p.y, p.h]).length) { noGround++; missed.push(p.name + ' (no ground)'); continue; }
    const r = core.fromGrace(g, graces, [p.x, p.y, p.h]);
    if (!r) { cut++; missed.push(p.name + ' (cut off)'); }
    else if (r.endGap) { nearby++; missed.push(`${p.name} (ends ${r.endGap} m short)`); }
    else exact++;
  }
  const pct = n => (100 * n / Math.max(1, list.length)).toFixed(1) + '%';
  result[kind] = exact / Math.max(1, list.length);
  console.log(`  ${kind}: ${list.length} | route reaches it: ${exact} (${pct(exact)}) | route ends nearby, up to 32 m short: ${nearby} (${pct(nearby)}) | no route: ${cut + noGround} (${pct(cut + noGround)}; ${noGround} with no ground within 32 m)`);
  if (process.argv.includes('--list')) console.log('    ' + missed.slice(0, 80).join(', '));
}
const floor = (JSON.parse(readFileSync(path.join(here, 'route-cases.json'), 'utf8')).coverageFloor || {})[id];
if (floor !== undefined && result['item pins'] < floor) { console.log(`coverage check: FAILED (item pins below ${floor})`); process.exit(1); }
console.log('coverage check: passed');
