// Where exactly is a route broken? Searches from A to B allowing, at a high cost, a move
// between any two nodes up to RAD cells and MAXDH metres apart that no link joins, and
// prints the moves of that kind the cheapest path needs: the places to look at.
//   node scripts/nav/breaks.mjs "<from>" "<to>" [more pairs...]      RAD=2 MAXDH=15 by default
import { core, g, place } from './world.mjs';
const RAD = +process.env.RAD || 2, MAXDH = (+process.env.MAXDH || 15) * 10, PEN = 400;
const args = process.argv.slice(2).map(a => a[0] === '[' ? JSON.parse(a) : a);   // a place may also be [x, y, height]
for (let k = 0; k + 1 < args.length; k += 2) {
  const s = core.snap(g, place(args[k], 'M00'))[0].node, t = core.snap(g, place(args[k + 1], 'M00'))[0].node;
  const dist = new Float64Array(g.n).fill(Infinity), prev = new Int32Array(g.n).fill(-1), virt = new Uint8Array(g.n), done = new Uint8Array(g.n);
  // binary heap
  let hn = new Int32Array(1 << 20), hf = new Float64Array(1 << 20), size = 0;
  const push = (n, f) => { if (size === hn.length) { const a = new Int32Array(size * 2), b = new Float64Array(size * 2); a.set(hn); b.set(hf); hn = a; hf = b; } let i = size++; while (i > 0) { const p = (i - 1) >> 1; if (hf[p] <= f) break; hn[i] = hn[p]; hf[i] = hf[p]; i = p; } hn[i] = n; hf[i] = f; };
  const pop = () => { const top = hn[0], n = hn[--size], f = hf[size]; let i = 0; for (;;) { let c = 2 * i + 1; if (c >= size) break; if (c + 1 < size && hf[c + 1] < hf[c]) c++; if (hf[c] >= f) break; hn[i] = hn[c]; hf[i] = hf[c]; i = c; } hn[i] = n; hf[i] = f; return top; };
  dist[s] = 0; push(s, 0);
  while (size) {
    const i = pop();
    if (done[i]) continue; done[i] = 1;
    if (i === t) break;
    const di = dist[i];
    core.links(g, i, (j, cost) => { if (di + cost < dist[j]) { dist[j] = di + cost; prev[j] = i; virt[j] = 0; push(j, dist[j]); } });
    const c = g.cellOf[i];
    for (let dy = -RAD; dy <= RAD; dy++) for (let dx = -RAD; dx <= RAD; dx++) {
      const cc = c + dx + dy * g.w; if (cc < 0 || cc >= g.cnt.length) continue;
      for (let j = g.first[cc]; j < g.first[cc] + g.cnt[cc]; j++) {
        const dh = Math.abs(g.hgt[j] - g.hgt[i]); if (j === i || dh > MAXDH) continue;
        const cost = PEN + Math.hypot(dx, dy) * g.cell * 10 + dh * 2;
        if (di + cost < dist[j]) { dist[j] = di + cost; prev[j] = i; virt[j] = 1; push(j, dist[j]); }
      }
    }
  }
  if (dist[t] === Infinity) { console.log(`${args[k]} -> ${args[k + 1]}: not joined even with moves of ${RAD} cells and ${MAXDH / 10} m`); continue; }
  const br = [];
  for (let i = t; prev[i] >= 0; i = prev[i]) if (virt[i]) br.push([prev[i], i]);
  br.reverse();
  console.log(`${args[k]} -> ${args[k + 1]}: ${br.length} missing link(s)`);
  for (const [a, b] of br) { const p = core.nodeXY(g, a), q = core.nodeXY(g, b); console.log(`   (${p[0]}, ${p[1]}, ${g.hgt[a] / 10}) -> (${q[0]}, ${q[1]}, ${g.hgt[b] / 10}) ${core.nodeMap(g, a)}: apart ${Math.hypot(p[0] - q[0], p[1] - q[1]).toFixed(0)} m, height ${((g.hgt[b] - g.hgt[a]) / 10).toFixed(1)} m`); }
}
