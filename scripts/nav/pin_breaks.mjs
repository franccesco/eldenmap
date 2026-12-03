// Which missing links keep the most pins from being reached?
//   node scripts/nav/pin_breaks.mjs [mapId]        RAD=2 MAXDH=15 by default
// One search from every Site of Grace at once that may also, at a high cost, move between
// any two nodes up to RAD cells and MAXDH metres apart that no link joins. For every item
// pin no grace reaches, the moves of that kind on its cheapest path are the links it lacks.
// Prints those places with the number of pins behind each.
import { core, g, D, graces } from './world.mjs';
const RAD = +process.env.RAD || 2, MAXDH = (+process.env.MAXDH || 15) * 10, PEN = 2000;
const id = process.argv[2] || 'M00';
const gf = core.graceField(g, graces);
const dist = new Float64Array(g.n).fill(Infinity), prev = new Int32Array(g.n).fill(-1), virt = new Uint8Array(g.n), done = new Uint8Array(g.n);
let hn = new Int32Array(1 << 20), hf = new Float64Array(1 << 20), size = 0;
const push = (n, f) => { if (size === hn.length) { const a = new Int32Array(size * 2), b = new Float64Array(size * 2); a.set(hn); b.set(hf); hn = a; hf = b; } let i = size++; while (i > 0) { const p = (i - 1) >> 1; if (hf[p] <= f) break; hn[i] = hn[p]; hf[i] = hf[p]; i = p; } hn[i] = n; hf[i] = f; };
const pop = () => { const top = hn[0], n = hn[--size], f = hf[size]; let i = 0; for (;;) { let c = 2 * i + 1; if (c >= size) break; if (c + 1 < size && hf[c + 1] < hf[c]) c++; if (hf[c] >= f) break; hn[i] = hn[c]; hf[i] = hf[c]; i = c; } hn[i] = n; hf[i] = f; return top; };
// everything a grace reaches starts at cost 0; only the cut-off ground is searched
for (let i = 0; i < g.n; i++) if (gf.dist[i] !== Infinity) { dist[i] = 0; push(i, 0); }
while (size) {
  const i = pop();
  if (done[i]) continue; done[i] = 1;
  const di = dist[i];
  core.links(g, i, (j, cost) => { if (di + cost < dist[j]) { dist[j] = di + cost; prev[j] = i; virt[j] = 0; push(j, dist[j]); } });
  const c = g.cellOf[i];
  for (let dy = -RAD; dy <= RAD; dy++) for (let dx = -RAD; dx <= RAD; dx++) {
    const cc = c + dx + dy * g.w; if (cc < 0 || cc >= g.cnt.length) continue;
    for (let j = g.first[cc]; j < g.first[cc] + g.cnt[cc]; j++) {
      const dh = Math.abs(g.hgt[j] - g.hgt[i]); if (j === i || dh > MAXDH || done[j]) continue;
      const cost = PEN + Math.hypot(dx, dy) * g.cell * 10 + dh * 2;
      if (di + cost < dist[j]) { dist[j] = di + cost; prev[j] = i; virt[j] = 1; push(j, dist[j]); }
    }
  }
}
const at = new Map(); let unreached = 0, unjoined = 0;
for (const m of D.markers[id]) {
  if (m[5] === 1 || m[5] === 3) continue;
  const p = [m[0], m[1], m[8], id, m[2] === 2 ? 'drop' : ''], c = core.snap(g, p);
  const r = c.find(q => gf.dist[q.node] !== Infinity);
  if (r && core.fromGrace(g, graces, p).endGap === 0) continue;
  unreached++;
  const t = c.length && c[0].d <= 24 ? c[0].node : -1;
  if (t < 0 || dist[t] === Infinity) { unjoined++; continue; }
  for (let i = t; prev[i] >= 0; i = prev[i]) if (virt[i]) { const k = prev[i] + '>' + i; at.set(k, (at.get(k) || 0) + 1); }
}
console.log(`${id}: ${unreached} pins not reached; ${unjoined} of them have no ground at the pin or stay cut off even with such moves`);
const rows = [...at].sort((a, b) => b[1] - a[1]).slice(0, +process.env.TOP || 40);
for (const [k, n] of rows) { const [a, b] = k.split('>').map(Number), p = core.nodeXY(g, a), q = core.nodeXY(g, b); console.log(`  ${String(n).padStart(3)} pins | (${p[0]}, ${p[1]}, ${g.hgt[a] / 10}) -> (${q[0]}, ${q[1]}, ${g.hgt[b] / 10}) ${core.nodeMap(g, a)} | apart ${Math.hypot(p[0] - q[0], p[1] - q[1]).toFixed(0)} m, height ${((g.hgt[b] - g.hgt[a]) / 10).toFixed(1)} m`); }
