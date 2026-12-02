// Runs the page's own route search (route-core.js) against data/nav-<map>.js.
//   node scripts/nav/check_routes.mjs [mapId]
// Fails (exit 1) when a case in route-cases.json is not met, or when any step of any route
// returned, alternatives included, breaks the link limits in limits.py.
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { gunzipSync } from 'node:zlib';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url)), root = path.join(here, '..', '..');
const require = createRequire(import.meta.url);
const id = process.argv[2] || 'M00';
const limits = Object.fromEntries([...readFileSync(path.join(here, 'limits.py'), 'utf8').matchAll(/^([A-Z_]+) = ([\d.]+)/gm)].map(m => [m[1], +m[2]]));

globalThis.window = {};
new Function('window', readFileSync(path.join(root, 'data', 'data.js'), 'utf8'))(window);
new Function('window', readFileSync(path.join(root, 'data', `nav-${id}.js`), 'utf8'))(window);
const core = require(path.join(root, 'route-core.js'));
const D = window.ER_DATA, { meta, gz } = window.ER_NAV[id];
const raw = gunzipSync(Buffer.from(gz, 'base64'));
const g = core.build(meta, raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.length));

function place(p) {
  if (Array.isArray(p)) return p;
  const gr = D.poi[id].graces.find(x => x[2] === p);
  if (gr) return [gr[0], gr[1], gr[gr.length - 1]];
  const ii = D.items.findIndex(x => x[0] === p);
  const pin = ii >= 0 && D.markers[id].find(m => m[4].some(e => e[0] === ii));
  if (pin) return [pin[0], pin[1], pin[8]];
  throw new Error(`"${p}" is not a grace or item with a pin on ${id}`);
}

// every step of a route must be a link a player can follow
function stepProblems(r) {
  const out = [];
  for (let k = 1; k < r.nodes.length; k++) {
    const a = r.nodes[k - 1], b = r.nodes[k];
    if (g.conn.has(a) && g.conn.get(a).some(e => e.to === b && r.via.includes(e.c))) continue;
    const [ax, ay] = core.nodeXY(g, a), [bx, by] = core.nodeXY(g, b);
    const flat = Math.hypot(bx - ax, by - ay), dz = (g.hgt[b] - g.hgt[a]) / 10;
    let ledge = false;
    for (let q = g.xs[a]; q < g.xs[a + 1]; q++) if ((g.xt[q] & 0x3fffffff) === b && (g.xt[q] & 0x40000000)) ledge = true;
    const bad = ledge ? dz > limits.LEDGE_MAX_RISE + 0.05 || dz < -limits.LEDGE_MAX_FALL - 0.05 || flat > limits.LEDGE_MAX_GAP + 0.05
      : flat > g.cell * limits.EXTRA_MAX_CELLS + 0.05 || Math.abs(dz) > Math.max(limits.WALK_MAX_SLOPE * flat, limits.SAME_CELL_DH) + 0.05;
    if (bad) out.push(`${ledge ? 'ledge' : 'walking'} step at map (${ax}, ${ay}) changes height by ${dz.toFixed(1)} m over ${flat.toFixed(1)} m`);
  }
  return out;
}

let failed = 0;
for (const c of JSON.parse(readFileSync(path.join(here, 'route-cases.json'), 'utf8'))[id] || []) {
  const problems = [], e = c.expect;
  const res = core.findRoutes(g, place(c.from), place(c.to));
  const routes = res.routes || [];
  if (e.routes !== undefined && e.routes !== routes.length > 0) problems.push(e.routes ? `no route: ${res.error}` : `expected no route, found one of ${Math.round(routes[0].len)} m`);
  if (routes.length) {
    const len = routes[0].len;
    if (e.minLen && len < e.minLen) problems.push(`shortest route is ${Math.round(len)} m, expected at least ${e.minLen}`);
    if (e.maxLen && len > e.maxLen) problems.push(`shortest route is ${Math.round(len)} m, expected at most ${e.maxLen}`);
    for (const name of e.via || []) if (!routes[0].via.some(v => v.name === name)) problems.push(`shortest route does not use ${name}`);
  }
  routes.forEach((r, k) => {
    const label = k ? `alternative ${k}` : 'shortest route';
    // avoid: [x, y, radius] or [x, y, radius, lowest height, highest height]
    for (const [x, y, rad, h0 = -1e9, h1 = 1e9] of e.avoid || []) {
      if (r.nodes.some(i => { const p = core.nodeXY(g, i), h = g.hgt[i] / 10; return Math.hypot(p[0] - x, p[1] - y) < rad && h >= h0 && h <= h1; })) problems.push(`${label} passes within ${rad} m of (${x}, ${y})`);
    }
    for (const name of e.notVia || []) if (r.via.some(v => v.name === name)) problems.push(`${label} uses ${name}`);
    const sp = stepProblems(r);
    if (sp.length) problems.push(`${label}: ${sp.length} impossible steps, first: ${sp[0]}`);
  });
  // passNear: [x, y, radius, height, height tolerance]; some route must go through each
  for (const [x, y, rad, hz, dh] of e.passNear || []) {
    if (!routes.some(r => r.nodes.some(i => { const p = core.nodeXY(g, i); return Math.hypot(p[0] - x, p[1] - y) < rad && Math.abs(g.hgt[i] / 10 - hz) <= dh; }))) problems.push(`no route passes within ${rad} m of (${x}, ${y}) at about ${hz} m`);
  }
  const summary = routes.map(r => `${Math.round(r.len)} m${r.via.length ? ' via ' + r.via.map(v => v.name).join(', ') : ''}`).join(' | ') || 'no route';
  console.log(`${problems.length ? 'FAIL' : 'ok  '} ${c.name}  [${summary}]`);
  for (const p of problems) console.log('       ' + p);
  failed += problems.length ? 1 : 0;
}
console.log(failed ? `route check: ${failed} case(s) FAILED` : 'route check: passed');
process.exit(failed ? 1 : 0);
