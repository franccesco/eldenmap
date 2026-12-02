// Where the ground reachable from A comes closest to the ground that can reach B.
//   node scripts/nav/gapfind.mjs "<from>" "<to>" [more pairs...]     (names as in route-cases.json)
// For each pair with no route: the places where the two sets of ground are nearest, as
// "from (x, y, height) -> to (x, y, height)" with the horizontal and vertical distance.
// DUMP=x,y,radius DUMPFILE=out.json also writes every node in that square (map of A).
import { writeFileSync } from 'node:fs';
import { core, g, place } from './world.mjs';
const fwd = new Array(g.n), rev = new Array(g.n);
for (let i = 0; i < g.n; i++) core.links(g, i, j => { (fwd[i] = fwd[i] || []).push(j); (rev[j] = rev[j] || []).push(i); });
const flood = (s, adj) => { const seen = new Uint8Array(g.n), q = [s]; seen[s] = 1; while (q.length) { const i = q.pop(); for (const j of adj[i] || []) if (!seen[j]) { seen[j] = 1; q.push(j); } } return seen; };
const args = process.argv.slice(2).map(a => a[0] === '[' ? JSON.parse(a) : a);   // a place may also be [x, y, height]
for (let k = 0; k + 1 < args.length; k += 2) {
  const pa = place(args[k], 'M00'), pb = place(args[k + 1], 'M00');
  const a = core.snap(g, pa)[0].node, b = core.snap(g, pb)[0].node;
  const F = flood(a, fwd), B = flood(b, rev);
  if (process.env.DUMP) {
    const [cx, cy, R] = process.env.DUMP.split(',').map(Number), rows = [];
    for (let i = 0; i < g.n; i++) { const p = core.nodeXY(g, i); if (core.nodeMap(g, i) === pa[3] && Math.abs(p[0] - cx) <= R && Math.abs(p[1] - cy) <= R) rows.push([p[0], p[1], g.hgt[i] / 10, F[i], B[i]]); }
    writeFileSync(process.env.DUMPFILE, JSON.stringify({ rows, conn: g.connectors.filter(c => Math.abs(c.a[0] - cx) <= R && Math.abs(c.a[1] - cy) <= R) }));
  }
  if (F[b]) { console.log(args[k], '->', args[k + 1], ': has a route'); continue; }
  let nf = 0, nb = 0; for (let i = 0; i < g.n; i++) { nf += F[i]; nb += B[i]; }
  const RAD = 10, out = [], small = nb < nf ? B : F, big = nb < nf ? F : B;
  for (let i = 0; i < g.n; i++) {
    if (!small[i]) continue;
    const c = g.cellOf[i]; let best = null;
    for (let dy = -RAD; dy <= RAD; dy++) for (let dx = -RAD; dx <= RAD; dx++) {
      const cc = c + dx + dy * g.w; if (cc < 0 || cc >= g.cnt.length) continue;
      for (let t = g.first[cc]; t < g.first[cc] + g.cnt[cc]; t++) if (big[t]) { const d = Math.hypot(dx, dy) * g.cell, dh = (g.hgt[t] - g.hgt[i]) / 10, s = d + Math.abs(dh); if (!best || s < best.s) best = { s, d, dh, i, t }; }
    }
    if (best) out.push(best);
  }
  out.sort((x, y) => x.s - y.s);
  console.log(`${args[k]} -> ${args[k + 1]} | reachable from A: ${nf} nodes | can reach B: ${nb} nodes | closest places (${out.length}):`);
  const shown = [];
  for (const o of out) {
    const f = nb < nf ? o.t : o.i, t = nb < nf ? o.i : o.t, p = core.nodeXY(g, f), q = core.nodeXY(g, t);
    if (shown.some(s => Math.hypot(s[0] - p[0], s[1] - p[1]) < 30)) continue;
    shown.push(p);
    console.log(`   from (${p[0]}, ${p[1]}, ${g.hgt[f] / 10}) ${core.nodeMap(g, f)} -> to (${q[0]}, ${q[1]}, ${g.hgt[t] / 10}) ${core.nodeMap(g, t)} | apart ${o.d.toFixed(0)} m, height ${((g.hgt[t] - g.hgt[f]) / 10).toFixed(1)} m`);
    if (shown.length >= (+process.env.SHOW || 6)) break;
  }
}
