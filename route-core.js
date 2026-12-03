// Route search on the grid graph in data/nav-<map>.js. No DOM: the page (route.js) and the
// route tests (scripts/nav/check_routes.mjs) both load this file.
(() => {
  const DX = [1, 1, 0, -1, -1, -1, 0, 1], DY = [0, 1, 1, 1, 0, -1, -1, -1];
  const STEP_PENALTY = 2;      // metres added to every ledge link (a step up or down)
  const DROP_PENALTY = 6;      // extra metres when that link is a drop of more than DROP_M
  const DROP_M = 2.5;
  const ALT_PENALTY = 2.5;     // cost multiplier near routes already found
  const ALT_RADIUS = 20;       // cells (80 m)
  const ALT_MAX_RATIO = 1.8;   // an alternative may be at most this much longer
  const SNAP_RADIUS = 8;       // cells searched around a click
  const SCRAP = 1000;          // added to the distance of a node on a scrap of ground when a link end is placed
  const GRACE_GROUP = 30;      // nodes in the group a grace's node should belong to
  const SEAM_DH = 1.0;         // metres two maps' ground may differ where they meet
  const EXACT_M = 12;          // a route end within this many metres of the spot asked for counts as reaching it
  const DROP_UNDER = 40;       // metres an enemy's pin may lie over the ground its drop is picked up from


  // The graph covers every map it is given, as one set of nodes: a lift, coffin or
  // teleporter can lead from one map to another. parts: [{ id, meta, buf }]. Each map's
  // grid is laid side by side in one cell array (two empty columns between them); a
  // position is [x, y, height, mapId] in that map's own pixels.
  // Maps drawn to one set of coordinates share a frame (meta.frame): the Lands Between and
  // the Underground do, the Land of Shadow is a world of its own. Only maps of one frame
  // have seams, and a straight line between two points means something only inside one.
  // Links the meshes do not contain (meta.connectors): the hand-written ones, and the lifts,
  // ladders and teleporters found in the game's files. One marked oneway runs a to b only.
  function build(parts) {
    const cell = parts[0].meta.cell;
    let w = 0, h = 0, n = 0, nx = 0;
    const maps = parts.map(({ id, meta: m }) => {
      const e = { id, frame: m.frame || 0, off: w, base: n, n: m.n, x0: m.x0, y0: m.y0, w: m.w, h: m.h };
      w += m.w + 2; h = Math.max(h, m.h); n += m.n; nx += m.nw + m.nj;
      return e;
    });
    const cells = w * h;
    const cnt = new Uint8Array(cells), first = new Int32Array(cells), cellOf = new Int32Array(n);
    const hgt = new Int16Array(n), mask = new Uint8Array(n), xs = new Int32Array(n + 1), xt = new Int32Array(nx);
    const colMap = new Uint8Array(w), colX = new Int32Array(w);
    parts.forEach(({ meta: m, buf }, k) => {
      const e = maps[k], mc = m.w * m.h;
      let o = 0;
      const c0 = new Uint8Array(buf, o, mc); o += mc;
      hgt.set(new Int16Array(buf.slice(o, o + m.n * 2)), e.base); o += m.n * 2;
      mask.set(new Uint8Array(buf, o, m.n), e.base); o += m.n;
      e.walk = new Uint32Array(buf.slice(o, o + m.nw * 8)); o += m.nw * 8;
      e.jump = new Uint32Array(buf.slice(o, o + m.nj * 8));
      for (let x = 0; x < m.w; x++) { colMap[e.off + x] = k; colX[e.off + x] = m.x0 + x; }
      for (let y = 0, t = e.base, cl = 0; y < m.h; y++) for (let x = 0; x < m.w; x++, cl++) {
        const c = y * w + e.off + x;
        cnt[c] = c0[cl]; first[c] = t;
        for (let j = 0; j < c0[cl]; j++) cellOf[t++] = c;
      }
      for (let i = 0; i < m.nw; i++) xs[e.base + e.walk[2 * i] + 1]++;
      for (let i = 0; i < m.nj; i++) xs[e.base + e.jump[2 * i] + 1]++;
    });
    // extra links in CSR form; the top bit of a target marks a drop/jump
    for (let i = 0; i < n; i++) xs[i + 1] += xs[i];
    const fill = xs.slice(0, n);
    for (const e of maps) {
      for (let i = 0; i < e.walk.length / 2; i++) xt[fill[e.base + e.walk[2 * i]]++] = e.base + e.walk[2 * i + 1];
      for (let i = 0; i < e.jump.length / 2; i++) xt[fill[e.base + e.jump[2 * i]]++] = (e.base + e.jump[2 * i + 1]) | 0x40000000;
      delete e.walk; delete e.jump;
    }
    const g = { cell, w, h, n, maps, cnt, hgt, mask, first, cellOf, xs, xt, colMap, colX, y0: maps.map(e => e.y0),
      dist: new Float64Array(n), prev: new Int32Array(n), heapN: new Int32Array(1 << 16), heapF: new Float64Array(1 << 16) };
    g.conn = new Map();   // node -> [{ to, cost, c }]
    g.connectors = [];
    // Size of the piece of ground each node belongs to, before any link is placed. A link
    // end goes to ground of some size when there is any in range: a scrap kept for a pin can
    // lie nearer than the floor the lift or ladder serves.
    const par = new Int32Array(n);
    for (let i = 0; i < n; i++) par[i] = i;
    const root = i => { while (par[i] !== i) { par[i] = par[par[i]]; i = par[i]; } return i; };
    for (let i = 0; i < n; i++) {
      for (let d = 0; d < 8; d++) if (mask[i] & (1 << d)) { const a = root(i), b = root(nodeIn(g, cellOf[i] + DX[d] + DY[d] * w, i)); if (a !== b) par[a] = b; }
      for (let k = xs[i]; k < xs[i + 1]; k++) { const a = root(i), b = root(xt[k] & 0x3fffffff); if (a !== b) par[a] = b; }
    }
    const pieceSize = new Int32Array(n);
    for (let i = 0; i < n; i++) pieceSize[root(i)]++;
    const scrapOf = t => (pieceSize[root(t)] >= GRACE_GROUP ? 0 : SCRAP);
    // The node nearest to the stated position: within two cells and 3 m of its height.
    // A lift's platform has no ground of its own and a large one is wider than two cells,
    // so a lift end goes on to the nearest ground on the same level (8 cells, 1.5 m). The
    // object a link marked "hang" starts at can hang over the floor it is used from (a bell
    // on a chain): for that end the ground under the object comes first, the highest that
    // lies more than 3 m and at most HANG metres down (ground at the object's own height
    // is likely the object's own top).
    // A link marked "exact" names the positions of two nodes (descents.py writes such
    // links, often onto a small floor), so its ends are not moved to larger ground.
    const HANG = 30;
    const end = (p, e, wide, hang, exact) => {
      const cx = Math.floor(p[0] / cell) - e.x0, cy = Math.floor(p[1] / cell) - e.y0;
      const scrap = exact ? () => 0 : scrapOf;
      let best = -1, bd = Infinity;
      if (hang) {
        for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) {
          const X = cx + dx, Y = cy + dy;
          if (X < 0 || Y < 0 || X >= e.w || Y >= e.h) continue;
          const c = Y * w + e.off + X;
          for (let t = first[c] + cnt[c] - 1; t >= first[c]; t--) {
            const drop = p[2] - hgt[t] / 10, d = Math.hypot(dx, dy) * cell + drop * 3;
            if (drop > 3 && drop <= HANG && d + scrap(t) < bd) { bd = d + scrap(t); best = t; }
          }
        }
        if (best >= 0) return best;
      }
      for (const [r, maxDh] of wide ? [[2, 3], [8, 1.5]] : [[2, 3]]) {
        for (let dy = -r; dy <= r; dy++) for (let dx = -r; dx <= r; dx++) {
          const X = cx + dx, Y = cy + dy;
          if (X < 0 || Y < 0 || X >= e.w || Y >= e.h) continue;
          const c = Y * w + e.off + X;
          for (let t = first[c] + cnt[c] - 1; t >= first[c]; t--) {   // top first, as a grace or pin is matched
            const dh = Math.abs(hgt[t] / 10 - p[2]), d = Math.hypot(dx, dy) * cell + dh * 3;
            if (dh <= maxDh && d + scrap(t) < bd) { bd = d + scrap(t); best = t; }
          }
        }
        if (best >= 0) break;
      }
      return best;
    };
    parts.forEach(({ meta: m }, k) => {
      for (const c of m.connectors || []) {
        // An end lies on the map the link names for it (am, bm), else on the link's own map.
        // A lift or teleporter with no ground there at one end is looked for on the other
        // maps of the same frame: the well lifts are listed with the map their shaft belongs to.
        const wide = c.name === 'Lift' || c.name === 'Grand lift', roam = wide || !!c.oneway || !!c.cross;
        const find = (p, tag, hang) => {
          const home = tag ? maps.findIndex(e => e.id === tag) : k;
          if (home < 0) return [-1, k];
          let t = end(p, maps[home], wide, hang, !!c.exact);
          if (t >= 0 || tag || !roam) return [t, home];
          for (let j = 0; j < maps.length; j++) if (j !== home && maps[j].frame === maps[home].frame && (t = end(p, maps[j], wide, hang, !!c.exact)) >= 0) return [t, j];
          return [-1, home];
        };
        const [a, ma] = find(c.a, c.am, !!c.hang), [b, mb] = find(c.b, c.bm, false);
        const link = { ...c, am: maps[ma].id, bm: maps[mb].id, placed: a >= 0 && b >= 0 && a !== b };
        g.connectors.push(link);
        if (!link.placed) continue;   // no ground at one end in this build
        for (const [x, y] of c.oneway ? [[a, b]] : [[a, b], [b, a]]) { if (!g.conn.has(x)) g.conn.set(x, []); g.conn.get(x).push({ to: y, cost: c.cost, c: link }); }
      }
    });
    // Seams between maps. The maps share one frame, and a few places are drawn on both
    // (the way down into Nokron, the tunnels under the capital): where two maps have ground
    // in the same or the next cell at the same height, the player walks from one onto the other.
    const seam = { name: 'Map seam', seam: true };
    for (let k = 1; k < maps.length; k++) for (let j = 0; j < k; j++) {
      const A = maps[k], B = maps[j];
      if (A.frame !== B.frame) continue;
      for (let i = A.base; i < A.base + A.n; i++) {
        const c = cellOf[i], X0 = (c % w) - A.off + A.x0 - B.x0, Y0 = ((c / w) | 0) + A.y0 - B.y0;
        for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
          const X = X0 + dx, Y = Y0 + dy;
          if (X < 0 || Y < 0 || X >= B.w || Y >= B.h) continue;
          const cb = Y * w + B.off + X;
          for (let t = first[cb]; t < first[cb] + cnt[cb]; t++) if (Math.abs(hgt[t] - hgt[i]) <= SEAM_DH * 10) {
            for (const [x, y] of [[i, t], [t, i]]) { if (!g.conn.has(x)) g.conn.set(x, []); g.conn.get(x).push({ to: y, cost: cell, c: seam }); }
            g.seams = (g.seams || 0) + 1;
          }
        }
      }
    }
    // Connectors that cover more ground than they cost (teleporters), and those that lead
    // to a map of another frame. The straight-line estimate used by the search is too high
    // near the first kind and means nothing across the second, so the search allows for them.
    g.far = [];
    for (const [a, list] of g.conn) for (const e of list) {
      const [ax, ay] = cellXY(g, cellOf[a]), [bx, by] = cellXY(g, cellOf[e.to]);
      const af = mapOf(g, a).frame, bf = mapOf(g, e.to).frame;
      if (af !== bf || Math.hypot(ax - bx, ay - by) * cell > e.cost) g.far.push({ ax, ay, bx, by, af, bf, cost: e.cost });
    }
    groups(g);
    return g;
  }

  // Cell position in the frame all maps share (the maps are drawn to one set of coordinates).
  function cellXY(g, c) {
    const x = c % g.w;
    return [g.colX[x], ((c / g.w) | 0) + g.y0[g.colMap[x]]];
  }
  const mapOf = (g, i) => g.maps[g.colMap[g.cellOf[i] % g.w]];

  // nearest-height node of cell c, seen from node i
  function nodeIn(g, c, i) {
    const lo = g.first[c], hi = lo + g.cnt[c];
    if (hi - lo === 1) return lo;
    let best = lo, bd = Math.abs(g.hgt[lo] - g.hgt[i]);
    for (let t = lo + 1; t < hi; t++) { const d = Math.abs(g.hgt[t] - g.hgt[i]); if (d < bd) { bd = d; best = t; } }
    return best;
  }

  // The k-th link leaving node i, counting mask directions, then extra links, then
  // connectors. Returns the node it leads to, or -1 when k names no link, or -2 past the end.
  function linkAt(g, i, k) {
    if (k < 8) return g.mask[i] & (1 << k) ? nodeIn(g, g.cellOf[i] + DX[k] + DY[k] * g.w, i) : -1;
    const x = g.xs[i] + k - 8;
    if (x < g.xs[i + 1]) return g.xt[x] & 0x3fffffff;
    const list = g.conn.size ? g.conn.get(i) : null, q = x - g.xs[i + 1];
    return list && q < list.length ? list[q].to : -2;
  }

  // Groups of nodes that can all reach each other (strongly connected components), and
  // which groups lead to which. g.scc[i] is the group of node i. With this a search knows
  // at once whether a route exists, and never walks into ground the target cannot be
  // reached from.
  function groups(g) {
    const n = g.n, idx = new Int32Array(n).fill(-1), low = new Int32Array(n), scc = new Int32Array(n).fill(-1);
    const stack = new Int32Array(n), call = new Int32Array(n), it = new Int32Array(n), on = new Uint8Array(n);
    let counter = 0, count = 0, sp = 0, cp = 0;
    for (let s = 0; s < n; s++) {
      if (idx[s] !== -1) continue;
      idx[s] = low[s] = counter++; stack[sp++] = s; on[s] = 1; call[cp++] = s;
      while (cp) {
        const v = call[cp - 1];
        let j = -1;
        while ((j = linkAt(g, v, it[v]++)) === -1);
        if (j >= 0) {
          if (idx[j] === -1) { idx[j] = low[j] = counter++; stack[sp++] = j; on[j] = 1; call[cp++] = j; }
          else if (on[j] && idx[j] < low[v]) low[v] = idx[j];
        } else {
          cp--;
          if (cp) { const p = call[cp - 1]; if (low[v] < low[p]) low[p] = low[v]; }
          if (low[v] === idx[v]) { let x; do { x = stack[--sp]; on[x] = 0; scc[x] = count; } while (x !== v); count++; }
        }
      }
    }
    // links between groups, as "who leads into this group"
    const seen = new Set(), into = new Map();
    for (let i = 0; i < n; i++) {
      for (let k = 0, j; (j = linkAt(g, i, k)) !== -2; k++) {
        if (j < 0 || scc[j] === scc[i]) continue;
        const key = scc[i] * count + scc[j];
        if (seen.has(key)) continue;
        seen.add(key);
        if (!into.has(scc[j])) into.set(scc[j], []);
        into.get(scc[j]).push(scc[i]);
      }
    }
    const sccSize = new Int32Array(count);
    for (let i = 0; i < n; i++) sccSize[scc[i]]++;
    g.scc = scc; g.sccCount = count; g.sccSize = sccSize; g.into = into; g.reachFor = -1; g.reach = new Uint8Array(count);
  }

  // marks (g.reach) every group that can get to the group of node t
  function reachable(g, t) {
    const target = g.scc[t];
    if (g.reachFor === target) return g.reach;
    const r = g.reach; r.fill(0); r[target] = 1;
    const q = [target];
    while (q.length) for (const p of g.into.get(q.pop()) || []) if (!r[p]) { r[p] = 1; q.push(p); }
    g.reachFor = target;
    return r;
  }

  // ---------- search ----------
  // every link leaving node i: f(to, cost, fixed) where fixed marks a hand-written connector
  function links(g, i, f) {
    const { w, cell, hgt, mask, cellOf, xs, xt } = g;
    const c = cellOf[i], mk = mask[i], hi = hgt[i];
    for (let d = 0; d < 8; d++) {
      if (!(mk & (1 << d))) continue;
      const j = nodeIn(g, c + DX[d] + DY[d] * w, i);
      const dz = (hgt[j] - hi) / 10, flat = d & 1 ? cell * Math.SQRT2 : cell;
      f(j, Math.sqrt(flat * flat + dz * dz), false);
    }
    for (let k = xs[i]; k < xs[i + 1]; k++) {
      const j = xt[k] & 0x3fffffff, c2 = cellOf[j];
      const dx = (c2 % w) - (c % w), dy = ((c2 / w) | 0) - ((c / w) | 0), dz = (hgt[j] - hi) / 10;
      const flat = Math.sqrt(dx * dx + dy * dy) * cell;
      f(j, xt[k] & 0x40000000 ? flat + Math.abs(dz) * 0.5 + STEP_PENALTY + (dz < -DROP_M ? DROP_PENALTY : 0) : Math.sqrt(flat * flat + dz * dz), false);
    }
    if (g.conn.size && g.conn.has(i)) for (const e of g.conn.get(i)) f(e.to, e.cost, true);
  }

  // Shortest paths from the start nodes, written into dist and prev. With a target t the
  // search is A* and stops there (returns true if reached); with t < 0 it covers
  // everything the starts can reach.
  function search(g, starts, t, pen, dist, prev) {
    const { w, cell, cellOf } = g;
    let { heapN, heapF } = g, size = 0;
    dist.fill(Infinity); prev.fill(-1);
    const [tx, ty] = t >= 0 ? cellXY(g, cellOf[t]) : [0, 0], tf = t >= 0 ? mapOf(g, t).frame : 0;
    const { colX, colMap, y0, scc } = g, ok = t >= 0 ? reachable(g, t) : null;
    const frames = g.maps.map(e => e.frame);
    const line = (x, y, x2, y2) => Math.sqrt((x - x2) * (x - x2) + (y - y2) * (y - y2)) * cell;
    // least possible cost to the target from the entry of each teleporter, chains included;
    // a straight line is only taken between two points of one frame
    const far = t >= 0 ? g.far : [], via = far.map(f => (f.bf === tf ? f.cost + line(f.bx, f.by, tx, ty) : Infinity));
    for (let pass = 0, changed = true; changed && pass < far.length; pass++) {
      changed = false;
      for (let a = 0; a < far.length; a++) for (let b = 0; b < far.length; b++) {
        if (far[a].bf !== far[b].af) continue;
        const d = far[a].cost + line(far[a].bx, far[a].by, far[b].ax, far[b].ay) + via[b];
        if (d < via[a] - 1e-9) { via[a] = d; changed = true; }
      }
    }
    const heur = t < 0 ? () => 0 : c => {
      const col = c % w, x = colX[col], y = ((c / w) | 0) + y0[colMap[col]], f = frames[colMap[col]];
      let best = f === tf ? line(x, y, tx, ty) : Infinity;
      for (let k = 0; k < far.length; k++) { if (far[k].af !== f) continue; const d = line(x, y, far[k].ax, far[k].ay) + via[k]; if (d < best) best = d; }
      return best === Infinity ? 0 : best;
    };
    const push = (node, f) => {
      if (size === heapN.length) {
        const a = new Int32Array(size * 2), b = new Float64Array(size * 2);
        a.set(heapN); b.set(heapF); g.heapN = heapN = a; g.heapF = heapF = b;
      }
      let i = size++;
      while (i > 0) { const p = (i - 1) >> 1; if (heapF[p] <= f) break; heapN[i] = heapN[p]; heapF[i] = heapF[p]; i = p; }
      heapN[i] = node; heapF[i] = f;
    };
    let topF = 0;
    const pop = () => {
      const top = heapN[0], n = heapN[--size], f = heapF[size];
      topF = heapF[0];
      let i = 0;
      for (;;) {
        let c = 2 * i + 1; if (c >= size) break;
        if (c + 1 < size && heapF[c + 1] < heapF[c]) c++;
        if (heapF[c] >= f) break;
        heapN[i] = heapN[c]; heapF[i] = heapF[c]; i = c;
      }
      heapN[i] = n; heapF[i] = f;
      return top;
    };
    for (const s of starts) { dist[s] = 0; push(s, heur(cellOf[s])); }
    while (size) {
      const i = pop();
      if (i === t) return true;
      if (topF > dist[i] + heur(cellOf[i]) + 1e-9) continue;   // a shorter way to this node was already expanded
      const di = dist[i];
      links(g, i, (j, cost, fixed) => {
        if (ok && !ok[scc[j]]) return;   // the target cannot be reached from there
        const c2 = cellOf[j];
        if (pen && pen[c2] && !fixed) cost *= ALT_PENALTY;
        const nd = di + cost;
        if (nd < dist[j]) { dist[j] = nd; prev[j] = i; push(j, nd + heur(c2)); }
      });
    }
    return false;
  }

  function pathTo(prev, t) {
    const nodes = [];
    for (let i = t; i !== -1; i = prev[i]) nodes.push(i);
    return nodes.reverse();
  }

  function astar(g, s, t, pen) {
    return search(g, [s], t, pen, g.dist, g.prev) ? measure(g, pathTo(g.prev, t)) : null;
  }

  // ---------- routes from a Site of Grace ----------
  // The player can warp to any grace, so "how do I get there" always has the answer "from
  // the nearest grace that can walk to it". One search from every grace at once gives, for
  // each node, the way back to its nearest grace. graces: rows [x, y, name, ..., height].
  function graceField(g, graces) {
    if (g.gf) return g.gf;
    const at = new Map(), starts = [];
    let total = 0;
    for (const e of g.maps) for (const gr of graces[e.id] || []) {
      const h = gr[gr.length - 1];
      total++;
      if (typeof h !== 'number') continue;
      const c = graceNode(g, [gr[0], gr[1], h, e.id]);
      if (c && !at.has(c.node)) { at.set(c.node, { grace: gr, map: e.id }); starts.push(c.node); }
    }
    const dist = new Float64Array(g.n), prev = new Int32Array(g.n);
    search(g, starts, -1, null, dist, prev);
    return (g.gf = { at, dist, prev, placed: starts.length, total });
  }

  // The node a grace stands on: the nearest within 12 m and about 4 m of height that belongs
  // to a group of some size. A scrap of ground kept for a pin beside the grace is nearer
  // now and then, and a grace is never on a scrap.
  function graceNode(g, p) {
    const e = g.maps.find(m => m.id === p[3]) || g.maps[0];
    const c = candidates(g, p[0], p[1], p[2], e).filter(q => q.d <= 24);
    return c.find(q => g.sccSize[g.scc[q.node]] >= GRACE_GROUP) || c[0];
  }

  // best route to a position from any grace, or null when no grace can walk there.
  // graces: { mapId: rows [x, y, name, ..., height] }
  function fromGrace(g, graces, to) {
    const gf = graceField(g, graces);
    // nearest node to the spot that some grace can walk to; small cut-off rooms nearby are skipped
    const pick = p => { const near = snap(g, p), best = near.find(c => gf.dist[c.node] !== Infinity); return best && { near, best, short: gap(g, best.node, p, near.noHeight) }; };
    // An enemy's pin: its own level first. The ground under it is taken only when no route
    // reaches the enemy's own level (it is perched or in the air).
    let got = pick(plain(to));
    if (to[4] === 'drop' && (!got || got.short)) { const low = pick(to); if (low && (!got || low.short < got.short)) got = low; else to = plain(to); } else to = plain(to);
    if (!got) return null;
    const { near, best } = got;
    const route = measure(g, pathTo(gf.prev, best.node));
    const src = gf.at.get(route.nodes[0]);
    route.grace = src.grace; route.graceMap = src.map;
    route.endGap = gap(g, best.node, to, near.noHeight);
    route.endLevel = !!near.noHeight;   // the height recorded for the spot matches no ground there
    route.endUnder = under(g, best.node, to, near.noHeight);
    return route;
  }

  // real length (without alternative-route penalties), number of drops, climb; via: the
  // links (lifts, ladders, teleporters, ...) the route takes, and viaAt: where it enters
  // each one, as [x, y, mapId, height gained]
  function measure(g, nodes) {
    const { w, cell, hgt, cellOf } = g;
    let len = 0, drops = 0, up = 0, down = 0;
    const via = [], viaAt = [];
    for (let k = 1; k < nodes.length; k++) {
      const a = nodes[k - 1], b = nodes[k], ca = cellOf[a], cb = cellOf[b];
      const link = g.conn.has(a) && g.conn.get(a).find(e => e.to === b);
      // (a link between two nodes of neighbouring cells at one level that a walk joins as well is the walk)
      const near = Math.abs((cb % w) - (ca % w)) <= 1 && Math.abs(((cb / w) | 0) - ((ca / w) | 0)) <= 1;
      if (link && !(g.mask[a] && Math.abs(hgt[b] - hgt[a]) < 30 && near)) {
        len += link.cost;
        if (!link.c.seam) { via.push(link.c); viaAt.push([...nodeXY(g, a), mapOf(g, a).id, (hgt[b] - hgt[a]) / 10]); }
        continue;
      }
      const dx = (cb % w) - (ca % w), dy = ((cb / w) | 0) - ((ca / w) | 0), dz = (hgt[b] - hgt[a]) / 10;
      const flat = Math.sqrt(dx * dx + dy * dy) * cell;
      len += Math.sqrt(flat * flat + dz * dz);
      if (dz > 0) up += dz; else down -= dz;
      if (dz < -DROP_M) drops++;
    }
    return { nodes, len, drops, up, down, via, viaAt };
  }

  // position of a node in its own map's pixels; nodeMap gives the map's id
  function nodeXY(g, i) {
    const c = g.cellOf[i], e = mapOf(g, i);
    return [(e.x0 + (c % g.w) - e.off + 0.5) * g.cell, (e.y0 + ((c / g.w) | 0) + 0.5) * g.cell];
  }
  const nodeMap = (g, i) => mapOf(g, i).id;

  // Nodes near a position on map e, nearest first. With a height (a pin or grace) the level
  // closest to it wins; without one (a click on the map) the top level of each cell does.
  // drop: the position is an enemy's, which can be perched or in the air; what it drops lies
  // on the ground under it, so ground below counts for little.
  function candidates(g, x, y, h, e, drop) {
    const known = typeof h === 'number';
    const cx = Math.floor(x / g.cell) - e.x0, cy = Math.floor(y / g.cell) - e.y0, out = [];
    for (let dy = -SNAP_RADIUS; dy <= SNAP_RADIUS; dy++) for (let dx = -SNAP_RADIUS; dx <= SNAP_RADIUS; dx++) {
      const X = cx + dx, Y = cy + dy;
      if (X < 0 || Y < 0 || X >= e.w || Y >= e.h) continue;
      const c = Y * g.w + e.off + X, lo = g.first[c], hi = lo + g.cnt[c];
      for (let t = hi - 1; t >= lo; t--) {
        const dh = known ? h - g.hgt[t] / 10 : 0;
        out.push({ node: t, d: Math.hypot(dx, dy) * g.cell + (known ? (drop && dh > 0 && dh <= DROP_UNDER ? dh * 0.5 : Math.abs(dh) * 3) : (hi - 1 - t) * 6) });
      }
    }
    return out.sort((a, b) => a.d - b.d);
  }

  // Candidates for a point [x, y, height?, mapId?, kind?] (the first map when none is
  // given; kind 'drop' for an enemy's position). A recorded height that is far from every
  // level at that spot is bad source data, so it is ignored and the top level is used instead.
  function snap(g, p) {
    const e = g.maps.find(m => m.id === p[3]) || g.maps[0];
    const c = candidates(g, p[0], p[1], p[2], e, p[4] === 'drop');
    if (typeof p[2] !== 'number' || (c.length && c[0].d <= 45)) return c;
    const flat = candidates(g, p[0], p[1], null, e);
    flat.noHeight = true;
    return flat;
  }

  // How far a route end is from the spot that was asked for: 0 when it reaches it, else the
  // distance in metres (a height difference counts in full).
  function gap(g, node, p, noHeight) {
    const [x, y] = nodeXY(g, node);
    let dh = typeof p[2] === 'number' && !noHeight ? Math.abs(g.hgt[node] / 10 - p[2]) : 0;
    if (p[4] === 'drop' && p[2] > g.hgt[node] / 10 && dh <= DROP_UNDER) dh = 0;   // the ground under an enemy
    const d = Math.hypot(x - p[0], y - p[1], dh);
    return d <= EXACT_M ? 0 : Math.round(d);
  }

  // metres an enemy's position lies over the ground a route to it ends on (0 when it stands there)
  function under(g, node, p, noHeight) {
    const dh = p[4] === 'drop' && typeof p[2] === 'number' && !noHeight ? p[2] - g.hgt[node] / 10 : 0;
    return dh > 3 && dh <= DROP_UNDER ? Math.round(dh) : 0;
  }

  function markCorridor(g, pen, nodes) {
    const a = Math.floor(nodes.length * 0.12), b = Math.ceil(nodes.length * 0.88), R = ALT_RADIUS;
    for (let k = a; k < b; k += 4) {
      const c = g.cellOf[nodes[k]], cx = c % g.w, cy = (c / g.w) | 0, e = mapOf(g, nodes[k]);
      for (let y = Math.max(0, cy - R); y <= Math.min(g.h - 1, cy + R); y++)
        pen.fill(1, y * g.w + Math.max(e.off, cx - R), y * g.w + Math.min(e.off + e.w - 1, cx + R) + 1);
    }
  }

  // a point without its kind
  const plain = p => (p[4] ? [p[0], p[1], p[2], p[3]] : p);

  // best route plus up to two alternatives that leave its corridor. To an enemy's pin
  // (kind 'drop') the route to the enemy's own level is taken when it reaches it; the ground
  // under the enemy only otherwise.
  function findRoutes(g, from, to) {
    const own = routesTo(g, from, plain(to));
    if (to[4] !== 'drop' || (own.routes && !own.routes[0].endGap)) return own;
    const low = routesTo(g, from, to);
    return low.routes && (!own.routes || low.routes[0].endGap < own.routes[0].endGap) ? low : own;
  }
  function routesTo(g, from, to) {
    const A = snap(g, from), B = snap(g, to);
    if (!A.length || !B.length) return { error: `No walkable ground near the ${A.length ? 'destination' : 'start'}.` };
    // The closest pair of nodes that has a route. The nearest node to a click can sit on a
    // ledge or roof that only has one-way links, so nodes a little further off are
    // considered too. Whether a pair has a route is known from the groups, without a search.
    let pair = null;
    for (const b of B.slice(0, 150)) {
      if (pair && b.d >= pair.d) break;
      const ok = reachable(g, b.node);
      for (const a of A.slice(0, 150)) {
        if (pair && a.d + b.d >= pair.d) break;
        if (ok[g.scc[a.node]]) { pair = { a: a.node, b: b.node, d: a.d + b.d }; break; }
      }
    }
    if (!pair) return { error: 'There is no way on foot between these two points in the route data.' };
    const best = astar(g, pair.a, pair.b, null);
    const routes = [best];
    if (best.nodes.length > 60) {
      const pen = new Uint8Array(g.w * g.h);
      markCorridor(g, pen, best.nodes);
      for (let k = 0; k < 2; k++) {
        const alt = astar(g, pair.a, pair.b, pen);
        if (!alt) break;
        // share of the alternative's length that lies away from the routes already found;
        // a hand-written connector counts as away unless an earlier route used it too
        let away = 0;
        for (let k = 1; k < alt.nodes.length; k++) {
          const a = alt.nodes[k - 1], b = alt.nodes[k];
          const link = g.conn.has(a) && g.conn.get(a).find(e => e.to === b);
          if (link && alt.via.includes(link.c)) { if (!routes.some(r => r.via.includes(link.c))) away += link.cost; }
          else if (!pen[g.cellOf[b]]) away += g.cell;
        }
        const outside = away / alt.len;
        if (alt.len > best.len * ALT_MAX_RATIO || outside < 0.35) break;
        routes.push(alt);
        markCorridor(g, pen, alt.nodes);
      }
    }
    for (const r of routes) { r.startGap = gap(g, pair.a, from, A.noHeight); r.endGap = gap(g, pair.b, to, B.noHeight); r.endLevel = !!B.noHeight; r.endUnder = under(g, pair.b, to, B.noHeight); }
    return { routes };
  }

  const core = { build, findRoutes, fromGrace, graceField, graceNode, snap, nodeXY, nodeMap, links, reachable };
  if (typeof module !== 'undefined' && module.exports) module.exports = core; else window.ER_ROUTE_CORE = core;
})();
