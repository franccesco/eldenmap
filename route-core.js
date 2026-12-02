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
  const EXACT_M = 12;          // a route end within this many metres of the spot asked for counts as reaching it


  // Links the meshes do not contain (meta.connectors): the hand-written ones, and the lifts,
  // ladders and teleporters found in the game's files. One marked oneway runs a to b only. Positions are map pixels; the height picks the layer.
  function build(m, buf) {
    const connectors = m.connectors || [];
    const { w, h, n, nw, nj } = m, cells = w * h;
    let o = 0;
    const cnt = new Uint8Array(buf, o, cells); o += cells;
    const hgt = new Int16Array(buf.slice(o, o + n * 2)); o += n * 2;
    const mask = new Uint8Array(buf, o, n); o += n;
    const walk = new Uint32Array(buf.slice(o, o + nw * 8)); o += nw * 8;
    const jump = new Uint32Array(buf.slice(o, o + nj * 8));
    const first = new Int32Array(cells + 1), cellOf = new Int32Array(n);
    for (let c = 0, k = 0; c < cells; c++) { first[c] = k; for (let j = 0; j < cnt[c]; j++) cellOf[k++] = c; first[c + 1] = k; }
    // extra links in CSR form; the top bit of a target marks a drop/jump
    const xs = new Int32Array(n + 1);
    for (let i = 0; i < nw; i++) xs[walk[2 * i] + 1]++;
    for (let i = 0; i < nj; i++) xs[jump[2 * i] + 1]++;
    for (let i = 0; i < n; i++) xs[i + 1] += xs[i];
    const xt = new Int32Array(nw + nj), fill = xs.slice(0, n);
    for (let i = 0; i < nw; i++) xt[fill[walk[2 * i]]++] = walk[2 * i + 1];
    for (let i = 0; i < nj; i++) xt[fill[jump[2 * i]]++] = jump[2 * i + 1] | 0x40000000;
    const g = { ...m, cnt, hgt, mask, first, cellOf, xs, xt,
      dist: new Float64Array(n), prev: new Int32Array(n), heapN: new Int32Array(1 << 16), heapF: new Float64Array(1 << 16) };
    g.conn = new Map();   // node -> [{ to, cost, c }]
    for (const c of connectors) {
      // the node nearest to the stated position: within two cells and 3 m of its height
      const end = p => {
        const cx = Math.floor(p[0] / m.cell) - m.x0, cy = Math.floor(p[1] / m.cell) - m.y0;
        let best = -1, bd = Infinity;
        for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) {
          const X = cx + dx, Y = cy + dy;
          if (X < 0 || Y < 0 || X >= w || Y >= h) continue;
          const cell = Y * w + X;
          for (let t = first[cell]; t < first[cell + 1]; t++) {
            const dh = Math.abs(hgt[t] / 10 - p[2]), d = Math.hypot(dx, dy) * m.cell + dh * 3;
            if (dh <= 3 && d < bd) { bd = d; best = t; }
          }
        }
        return best;
      };
      const a = end(c.a), b = end(c.b);
      if (a < 0 || b < 0 || a === b) continue;   // no ground at one end in this build
      for (const [x, y] of c.oneway ? [[a, b]] : [[a, b], [b, a]]) { if (!g.conn.has(x)) g.conn.set(x, []); g.conn.get(x).push({ to: y, cost: c.cost, c }); }
    }
    // Connectors that cover more ground than they cost (teleporters). The straight-line
    // estimate used by the search is too high near them, so the search allows for them.
    g.far = [];
    for (const [a, list] of g.conn) for (const e of list) {
      const ca = cellOf[a], cb = cellOf[e.to];
      const ax = ca % w, ay = (ca / w) | 0, bx = cb % w, by = (cb / w) | 0;
      if (Math.hypot(ax - bx, ay - by) * m.cell > e.cost) g.far.push({ ax, ay, bx, by, cost: e.cost });
    }
    g.comp = components(g);
    return g;
  }

  // nearest-height node of cell c, seen from node i
  function nodeIn(g, c, i) {
    const lo = g.first[c], hi = g.first[c + 1];
    if (hi - lo === 1) return lo;
    let best = lo, bd = Math.abs(g.hgt[lo] - g.hgt[i]);
    for (let t = lo + 1; t < hi; t++) { const d = Math.abs(g.hgt[t] - g.hgt[i]); if (d < bd) { bd = d; best = t; } }
    return best;
  }

  // groups of nodes joined by any link, ignoring link direction
  function components(g) {
    const p = new Int32Array(g.n);
    for (let i = 0; i < g.n; i++) p[i] = i;
    const find = i => { while (p[i] !== i) { p[i] = p[p[i]]; i = p[i]; } return i; };
    const join = (a, b) => { a = find(a); b = find(b); if (a !== b) p[a] = b; };
    for (let i = 0; i < g.n; i++) {
      const c = g.cellOf[i], mk = g.mask[i];
      for (let d = 0; d < 4; d++) if (mk & (1 << d)) join(i, nodeIn(g, c + DX[d] + DY[d] * g.w, i));
      for (let k = g.xs[i]; k < g.xs[i + 1]; k++) join(i, g.xt[k] & 0x3fffffff);
    }
    for (const [i, list] of g.conn) for (const e of list) join(i, e.to);
    for (let i = 0; i < g.n; i++) p[i] = find(i);
    return p;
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
    const tx = t >= 0 ? cellOf[t] % w : 0, ty = t >= 0 ? (cellOf[t] / w) | 0 : 0;
    const line = (x, y, x2, y2) => Math.sqrt((x - x2) * (x - x2) + (y - y2) * (y - y2)) * cell;
    // least possible cost to the target from the entry of each teleporter, chains included
    const far = t >= 0 ? g.far : [], via = far.map(f => f.cost + line(f.bx, f.by, tx, ty));
    for (let pass = 0, changed = true; changed && pass < far.length; pass++) {
      changed = false;
      for (let a = 0; a < far.length; a++) for (let b = 0; b < far.length; b++) {
        const d = far[a].cost + line(far[a].bx, far[a].by, far[b].ax, far[b].ay) + via[b];
        if (d < via[a] - 1e-9) { via[a] = d; changed = true; }
      }
    }
    const heur = t < 0 ? () => 0 : c => {
      const x = c % w, y = (c / w) | 0;
      let best = line(x, y, tx, ty);
      for (let k = 0; k < far.length; k++) { const d = line(x, y, far[k].ax, far[k].ay) + via[k]; if (d < best) best = d; }
      return best;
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
    for (const gr of graces) {
      const h = gr[gr.length - 1];
      if (typeof h !== 'number') continue;
      const c = candidates(g, gr[0], gr[1], h).find(q => q.d <= 24);   // within 12 m and about 4 m of height
      if (c && !at.has(c.node)) { at.set(c.node, gr); starts.push(c.node); }
    }
    const dist = new Float64Array(g.n), prev = new Int32Array(g.n);
    search(g, starts, -1, null, dist, prev);
    return (g.gf = { at, dist, prev, placed: starts.length, total: graces.length });
  }

  // best route to a position from any grace, or null when no grace can walk there
  function fromGrace(g, graces, to) {
    const gf = graceField(g, graces);
    // nearest node to the spot that some grace can walk to; small cut-off rooms nearby are skipped
    const best = snap(g, to).find(c => gf.dist[c.node] !== Infinity);
    if (!best) return null;
    const route = measure(g, pathTo(gf.prev, best.node));
    route.grace = gf.at.get(route.nodes[0]);
    route.endGap = gap(g, best.node, to);
    return route;
  }

  // real length (without alternative-route penalties), number of drops, climb
  function measure(g, nodes) {
    const { w, cell, hgt, cellOf } = g;
    let len = 0, drops = 0, up = 0, down = 0;
    const via = [];
    for (let k = 1; k < nodes.length; k++) {
      const a = nodes[k - 1], b = nodes[k], ca = cellOf[a], cb = cellOf[b];
      const link = g.conn.has(a) && g.conn.get(a).find(e => e.to === b);
      if (link && !(g.mask[a] && Math.abs(hgt[b] - hgt[a]) < 30 && Math.abs(ca - cb) <= w + 1)) { len += link.cost; via.push(link.c); continue; }
      const dx = (cb % w) - (ca % w), dy = ((cb / w) | 0) - ((ca / w) | 0), dz = (hgt[b] - hgt[a]) / 10;
      const flat = Math.sqrt(dx * dx + dy * dy) * cell;
      len += Math.sqrt(flat * flat + dz * dz);
      if (dz > 0) up += dz; else down -= dz;
      if (dz < -DROP_M) drops++;
    }
    return { nodes, len, drops, up, down, via };
  }

  function nodeXY(g, i) {
    const c = g.cellOf[i];
    return [(g.x0 + (c % g.w) + 0.5) * g.cell, (g.y0 + ((c / g.w) | 0) + 0.5) * g.cell];
  }

  // Nodes near a map position, nearest first. With a height (a pin or grace) the level
  // closest to it wins; without one (a click on the map) the top level of each cell does.
  function candidates(g, x, y, h) {
    const known = typeof h === 'number';
    const cx = Math.floor(x / g.cell) - g.x0, cy = Math.floor(y / g.cell) - g.y0, out = [];
    for (let dy = -SNAP_RADIUS; dy <= SNAP_RADIUS; dy++) for (let dx = -SNAP_RADIUS; dx <= SNAP_RADIUS; dx++) {
      const X = cx + dx, Y = cy + dy;
      if (X < 0 || Y < 0 || X >= g.w || Y >= g.h) continue;
      const c = Y * g.w + X, lo = g.first[c], hi = g.first[c + 1];
      for (let t = hi - 1; t >= lo; t--) out.push({ node: t, d: Math.hypot(dx, dy) * g.cell + (known ? Math.abs(g.hgt[t] / 10 - h) * 3 : (hi - 1 - t) * 6) });
    }
    return out.sort((a, b) => a.d - b.d);
  }

  // Candidates for a point [x, y, height?]. A recorded height that is far from every level
  // at that spot is bad source data, so it is ignored and the top level is used instead.
  function snap(g, p) {
    const c = candidates(g, p[0], p[1], p[2]);
    return typeof p[2] === 'number' && (!c.length || c[0].d > 45) ? candidates(g, p[0], p[1], null) : c;
  }

  // How far a route end is from the spot that was asked for: 0 when it reaches it, else the
  // distance in metres (a height difference counts in full).
  function gap(g, node, p) {
    const [x, y] = nodeXY(g, node);
    const dh = typeof p[2] === 'number' ? Math.abs(g.hgt[node] / 10 - p[2]) : 0;
    const d = Math.hypot(Math.hypot(x - p[0], y - p[1]), dh > 45 ? 0 : dh);
    return d <= EXACT_M ? 0 : Math.round(d);
  }

  function markCorridor(g, pen, nodes) {
    const a = Math.floor(nodes.length * 0.12), b = Math.ceil(nodes.length * 0.88), R = ALT_RADIUS;
    for (let k = a; k < b; k += 4) {
      const c = g.cellOf[nodes[k]], cx = c % g.w, cy = (c / g.w) | 0;
      for (let y = Math.max(0, cy - R); y <= Math.min(g.h - 1, cy + R); y++)
        pen.fill(1, y * g.w + Math.max(0, cx - R), y * g.w + Math.min(g.w - 1, cx + R) + 1);
    }
  }

  // best route plus up to two alternatives that leave its corridor
  function findRoutes(g, from, to) {
    const A = snap(g, from), B = snap(g, to);
    if (!A.length || !B.length) return { error: `No walkable ground near the ${A.length ? 'destination' : 'start'}.` };
    // Closest pairs of nodes that are joined at all. The nearest node to a click can sit on a
    // ledge or roof that only has one-way links, so a few pairs are tried before giving up.
    const pairs = [];
    for (const a of A.slice(0, 150)) for (const b of B.slice(0, 150))
      if (g.comp[a.node] === g.comp[b.node]) pairs.push({ a: a.node, b: b.node, d: a.d + b.d });
    if (!pairs.length) return { error: 'These two points are not connected on foot in the route data. The way between them needs a lift, a portal or a dungeon.' };
    pairs.sort((p, q) => p.d - q.d);
    let pair = null, best = null;
    const triedA = new Set(), triedB = new Set();
    for (const p of pairs) {
      if (triedA.has(p.a) && triedB.has(p.b)) continue;   // both ends already failed in some pair
      if (triedA.size + triedB.size >= 10) break;
      best = astar(g, p.a, p.b, null);
      if (best) { pair = p; break; }
      triedA.add(p.a); triedB.add(p.b);
    }
    if (!best) return { error: 'No route found. The only links between these areas are one-way drops in the other direction.' };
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
    for (const r of routes) { r.startGap = gap(g, pair.a, from); r.endGap = gap(g, pair.b, to); }
    return { routes };
  }

  const core = { build, findRoutes, fromGrace, graceField, snap, nodeXY };
  if (typeof module !== 'undefined' && module.exports) module.exports = core; else window.ER_ROUTE_CORE = core;
})();
