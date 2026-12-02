// Which Sites of Grace can route to each other, over all maps together.
//   node scripts/nav/world_report.mjs [--list]
// Graces are grouped by two-way reachability; the share of ordered pairs with a route is
// the figure for "from anywhere to anywhere".
import { core, g, D, MAPS } from './world.mjs';
const rows = [];
for (const id of MAPS) for (const gr of D.poi[id].graces) {
  const h = gr[gr.length - 1];
  const c = typeof h === 'number' ? core.graceNode(g, [gr[0], gr[1], h, id]) : null;
  rows.push({ name: gr[2], region: gr[3], map: id, node: c ? c.node : -1, x: gr[0], y: gr[1], h });
}
const on = rows.filter(r => r.node >= 0), groups = new Map();
for (const r of on) { const k = g.scc[r.node]; if (!groups.has(k)) groups.set(k, []); groups.get(k).push(r); }
let pairs = 0;
const sorted = [...groups.entries()].sort((a, b) => b[1].length - a[1].length);
const reach = new Map();
for (const [k, list] of sorted) { const ok = core.reachable(g, list[0].node); let n = 0; const from = []; for (const [k2, l2] of sorted) if (ok[k2]) { n += l2.length; if (k2 !== k) from.push(k2); } pairs += list.length * (n - 1); reach.set(k, n - list.length); }
console.log(`${rows.length} graces, ${on.length} on the graph, ${sorted.length} two-way groups, largest ${sorted[0][1].length}; ordered pairs with a route: ${(100 * pairs / (on.length * (on.length - 1))).toFixed(1)}% (of all graces: ${(100 * pairs / (rows.length * (rows.length - 1))).toFixed(1)}%)`);
console.log(`links placed: ${g.connectors.filter(c => c.placed).length} of ${g.connectors.length}; between maps: ${g.connectors.filter(c => c.placed && c.am !== c.bm).length}`);
if (process.argv.includes('--list')) {
  for (const [k, list] of sorted) {
    const regions = {};
    for (const r of list) (regions[r.region || '?'] = regions[r.region || '?'] || []).push(r.name);
    const text = list.length >= 4 ? Object.entries(regions).sort((a, b) => b[1].length - a[1].length).map(([n, v]) => `${n} (${v.length})`).join('; ') : list.map(r => `${r.name} [${r.region}]`).join(', ');
    console.log(`  group of ${list.length}, reached from ${reach.get(k)} other graces: ${text}`);
  }
  const off = rows.filter(r => r.node < 0);
  if (off.length) console.log('  no ground at its position: ' + off.map(r => `${r.name} [${r.region}] (${r.x}, ${r.y}, ${r.h})`).join(', '));
  if (process.argv.includes('--links')) for (const c of g.connectors) if (!c.placed) console.log('  not placed:', c.name, c.note, JSON.stringify(c.a), JSON.stringify(c.b));
}
