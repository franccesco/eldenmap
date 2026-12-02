// Player navmesh for every tile, from the collision geometry written by colworld.py.
//   node recast_tiles.mjs <soup dir> <out dir> [part] [of]     (run `npm install` here first)
// Writes rc_XX_YY.bin: vertex count, triangle count, float32 vertices [x, height, z],
// uint32 triangle indices. `part of` splits the work so several processes can share it.
//
// Agent: 50 degree slopes and 0.8 m steps. Enemies in the game demonstrably cross the small
// seams between terrain and objects, and with steps of 0.6 m or less the result falls
// apart at those seams, so 0.8 m is the lowest setting consistent with the game's own mesh.
import { readFileSync, writeFileSync, readdirSync, existsSync, mkdirSync } from 'node:fs';
import path from 'node:path';
import { init, getNavMeshPositionsAndIndices } from 'recast-navigation';
import { generateTiledNavMesh } from 'recast-navigation/generators';

const [src, out, part = '0', of = '1'] = process.argv.slice(2);
mkdirSync(out, { recursive: true });
await init();
const CS = 0.25, CH = 0.2;
const config = { cs: CS, ch: CH, tileSize: 256, walkableSlopeAngle: 50, walkableHeight: Math.ceil(1.6 / CH), walkableClimb: Math.round(0.8 / CH),
  walkableRadius: 1, maxEdgeLen: 48, maxSimplificationError: 1.1, minRegionArea: 16, mergeRegionArea: 40, maxVertsPerPoly: 6, detailSampleDist: 6, detailSampleMaxError: 1 };
const files = readdirSync(src).filter(f => /^soup_\d+_\d+\.bin$/.test(f)).sort();
let done = 0, failed = 0;
for (let k = +part; k < files.length; k += +of) {
  const target = path.join(out, files[k].replace('soup_', 'rc_'));
  if (existsSync(target)) continue;
  const b = readFileSync(path.join(src, files[k]));
  const nv = b.readUInt32LE(0), nt = b.readUInt32LE(4);
  let P = new Float32Array(0), I = new Uint32Array(0);
  if (nt > 0) {
    const pos = new Float32Array(b.buffer.slice(b.byteOffset + 8, b.byteOffset + 8 + nv * 12));
    const idx = new Uint32Array(b.buffer.slice(b.byteOffset + 8 + nv * 12, b.byteOffset + 8 + nv * 12 + nt * 12));
    // Recast stores a height in 13 bits: 1,638 m at this cell height. A tile with a
    // placeholder plane far below mountain ground spans more, and everything above the limit
    // would be lost, so such a tile is done in bands of BAND metres that overlap by OVERLAP;
    // each band keeps the triangles it produces in its own part of the height range.
    let lo = Infinity, hi = -Infinity;
    for (let v = 1; v < pos.length; v += 3) { if (pos[v] < lo) lo = pos[v]; if (pos[v] > hi) hi = pos[v]; }
    const BAND = 1400, OVERLAP = 100, Ps = [], Is = [];
    let base = 0, ok = true;
    for (let b0 = lo; b0 < hi && ok; b0 += BAND) {
      const whole = hi - lo <= BAND + OVERLAP, top = whole ? Infinity : b0 + BAND, last = whole || top >= hi;
      let sub = idx;
      if (!whole) {
        const keep = [];
        for (let t = 0; t < idx.length; t += 3) {
          const y0 = pos[idx[t] * 3 + 1], y1 = pos[idx[t + 1] * 3 + 1], y2 = pos[idx[t + 2] * 3 + 1];
          if (Math.max(y0, y1, y2) >= b0 - 5 && Math.min(y0, y1, y2) <= top + OVERLAP) keep.push(idx[t], idx[t + 1], idx[t + 2]);
        }
        sub = Uint32Array.from(keep);
      }
      if (sub.length) {
        const r = generateTiledNavMesh(pos, sub, config);
        if (r.success) {
          const [p, i] = getNavMeshPositionsAndIndices(r.navMesh);
          for (let t = 0; t < i.length; t += 3) {
            const yc = (p[i[t] * 3 + 1] + p[i[t + 1] * 3 + 1] + p[i[t + 2] * 3 + 1]) / 3;
            if (whole || ((yc >= b0 || b0 === lo) && (last || yc < top))) Is.push(i[t] + base, i[t + 1] + base, i[t + 2] + base);
          }
          Ps.push(Float32Array.from(p)); base += p.length / 3;
          r.navMesh.destroy();
        } else { ok = false; failed++; console.log('recast failed', files[k], r.error); }
      }
      if (whole) break;
    }
    if (ok && Ps.length) {
      P = new Float32Array(base * 3); let o = 0;
      for (const p of Ps) { P.set(p, o); o += p.length; }
      I = Uint32Array.from(Is);
    }
  }
  const head = Buffer.alloc(8); head.writeUInt32LE(P.length / 3, 0); head.writeUInt32LE(I.length / 3, 4);
  writeFileSync(target, Buffer.concat([head, Buffer.from(P.buffer), Buffer.from(I.buffer)]));
  done++;
}
console.log(`part ${part}/${of}: ${done} tiles written, ${failed} failed`);
