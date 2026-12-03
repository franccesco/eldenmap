// What a map still lacks, seen from the place the player enters it.
//   node scripts/nav/map_report.mjs <mapId> "<grace the map is entered at>" [--pins]
// Lists the Sites of Grace on that map that have no walking route from the entry grace,
// and counts the item pins (those of placeholder enemies left out), bosses and NPCs no grace's route reaches, by map file (the
// first part of a pin's name) or, for the overworld, by the nearest grace's region.
import { core, g, D, graces, place } from './world.mjs';
const [id, entry] = process.argv.slice(2);
const start = core.graceNode(g, place(entry, id)).node;
// everything the entry grace can walk to
const seen = new Uint8Array(g.n), q = [start]; seen[start] = 1;
while (q.length) { const i = q.pop(); core.links(g, i, j => { if (!seen[j]) { seen[j] = 1; q.push(j); } }); }
const lost = [];
for (const gr of D.poi[id].graces) {
  const c = core.graceNode(g, [gr[0], gr[1], gr[gr.length - 1], id]);
  if (!c || !seen[c.node]) lost.push(`${gr[2]} [${gr[3]}]${c ? '' : ' (no ground)'}`);
}
console.log(`${id}: ${D.poi[id].graces.length} graces, ${D.poi[id].graces.length - lost.length} have a route from ${entry}`);
if (lost.length) console.log('  no route to: ' + lost.join(', '));
const region = (x, y) => { let best = '?', bd = Infinity; for (const gr of D.poi[id].graces) { const d = Math.hypot(gr[0] - x, gr[1] - y); if (d < bd) { bd = d; best = gr[3]; } } return best; };
const groups = new Map(); let total = 0, missed = 0;
const lists = [...D.markers[id].filter(m => m[5] !== 1 && m[5] !== 3).map(m => [m[0], m[1], m[8], m[3], m[2] === 2 ? 'drop' : '']), ...D.poi[id].bosses.map(b => [b[0], b[1], b[b.length - 1], 'boss ' + b[2]]), ...D.poi[id].npcs.map(n => [n[0], n[1], n[n.length - 1], 'npc ' + n[2]])];
for (const [x, y, h, name, kind] of lists) {
  total++;
  const r = core.fromGrace(g, graces, [x, y, h, id, kind]);
  if (r && !r.endGap) continue;
  missed++;
  const k = /^\d\d_\d\d_\d\d_\d\d\./.test(name) && !/^6[01]_/.test(name) ? 'm' + name.slice(0, 8) : region(x, y);
  if (!groups.has(k)) groups.set(k, []);
  groups.get(k).push(`${name} (${Math.round(x)}, ${Math.round(y)}, ${h})${r ? ' ' + r.endGap + ' m short' : ' cut off'}`);
}
console.log(`  pins, bosses and NPCs: ${total}, not reached: ${missed}`);
for (const [k, v] of [...groups].sort((a, b) => b[1].length - a[1].length)) console.log(`  ${String(v.length).padStart(4)}  ${k}` + (process.argv.includes('--pins') ? '\n        ' + v.join('\n        ') : ''));
