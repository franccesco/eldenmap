// Why is a pin not reached? For every item pin, boss and NPC of a map that no grace's
// route reaches:  "no ground"  no node within NEAR metres of it (height included);
//                 "cut off"    there is ground at the pin, but no grace can walk to it.
//   node scripts/nav/pin_why.mjs <mapId> [--list] [--placeholders]     (the last adds the pins of placeholder enemies)
// Counts per map file (or region), and with --list the pins themselves.
import { core, g, D, graces } from './world.mjs';
const id = process.argv[2] || 'M00', NEAR = 12;
const gf = core.graceField(g, graces);
const region = (x, y) => { let best = '?', bd = Infinity; for (const gr of D.poi[id].graces) { const d = Math.hypot(gr[0] - x, gr[1] - y); if (d < bd) { bd = d; best = gr[3]; } } return best; };
const rows = new Map();
const lists = [...D.markers[id].filter(m => m[5] !== 1 && (m[5] !== 3 || process.argv.includes('--placeholders'))).map(m => [m[0], m[1], m[8], m[3] + (m[5] === 3 ? ' [placeholder enemy]' : ''), m[2] === 2 ? 'drop' : '']), ...D.poi[id].bosses.map(b => [b[0], b[1], b[b.length - 1], 'boss ' + b[2]]), ...D.poi[id].npcs.map(n => [n[0], n[1], n[n.length - 1], 'npc ' + n[2]])];
for (const [x, y, h, name, drop] of lists) {
  const p = [x, y, h, id, drop], r = core.fromGrace(g, graces, p);
  if (r && !r.endGap) continue;
  // nearest node in space
  let best = null;
  const near = core.snap(g, p), level = typeof h === 'number' && !near.noHeight;   // a recorded height that matches no ground there is ignored, as the page does
  for (const c of near) { const [nx, ny] = core.nodeXY(g, c.node), d = Math.hypot(nx - x, ny - y, level ? g.hgt[c.node] / 10 - h : 0); if (!best || d < best.d) best = { d, node: c.node }; }
  const kind = !best || best.d > NEAR ? 'no ground' : 'cut off';
  const k = /^\d\d_\d\d_\d\d_\d\d\./.test(name) && !/^6[01]_/.test(name) ? 'm' + name.slice(0, 8) : region(x, y);
  if (!rows.has(k)) rows.set(k, { 'no ground': [], 'cut off': [] });
  rows.get(k)[kind].push(`${name} (${Math.round(x)}, ${Math.round(y)}, ${h})${best ? ` nearest ground ${best.d.toFixed(0)} m` : ''}${r ? `, route ends ${r.endGap} m short` : ''}`);
}
let a = 0, b = 0;
for (const [k, v] of [...rows].sort((p, q) => q[1]['no ground'].length + q[1]['cut off'].length - p[1]['no ground'].length - p[1]['cut off'].length)) {
  a += v['no ground'].length; b += v['cut off'].length;
  console.log(`${k.padEnd(28)} no ground ${String(v['no ground'].length).padStart(4)} | cut off ${String(v['cut off'].length).padStart(4)}`);
  if (process.argv.includes('--list')) for (const kind of ['no ground', 'cut off']) for (const s of v[kind]) console.log(`      ${kind}: ${s}`);
}
console.log(`${id}: not reached ${a + b} | no ground within ${NEAR} m ${a} | ground there but cut off ${b}`);
