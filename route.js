// Walking routes between two points, computed on a grid graph derived from the game's
// navigation meshes (data/nav-<map>.js, built by scripts/nav/). See README, "Routes".
(() => {
  const app = window.ER_APP;
  if (!app) return;
  const { map, ll, D } = app;
  const Z = D.maxNativeZoom;
  const { build, findRoutes, fromGrace, nodeXY, nodeMap } = window.ER_ROUTE_CORE;

  // Maps that have a data/nav-<map>.js, by world. The maps of one world are joined into
  // one graph, because lifts, coffins and teleporters lead from one to the other. The Land
  // of Shadow is a world of its own, entered from Mohgwyn Palace and left only by warping,
  // so a route inside one world loads that world alone, and one that starts in the Lands
  // Between and ends in the Land of Shadow loads all of them.
  const WORLDS = [['M00', 'M01'], ['M10']];
  const NAV_MAPS = WORLDS.flat();
  const here = () => app.state.map;
  const hasNav = () => NAV_MAPS.includes(here());
  const mapName = id => (D.maps.find(m => m[0] === id) || [id, id])[1];
  const graces = Object.fromEntries(NAV_MAPS.map(id => [id, D.poi[id].graces]));
  const worldOf = id => WORLDS.find(w => w.includes(id)) || WORLDS[0];
  const parts = {}, graphs = {};   // promises: unpacked data per map, built graph per set of maps

  // ---------- loading ----------
  function loadScript(src) {
    return new Promise((res, rej) => {
      const s = document.createElement('script');
      s.src = src; s.onload = res; s.onerror = () => rej(new Error('no data'));
      document.head.appendChild(s);
    });
  }
  function unpack(id) {
    return parts[id] || (parts[id] = (async () => {
      if (!(window.ER_NAV && window.ER_NAV[id])) await loadScript(`data/nav-${id}.js`);
      const { meta, gz } = window.ER_NAV[id];
      const packed = await (await fetch('data:application/octet-stream;base64,' + gz)).blob();
      const buf = await new Response(packed.stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
      window.ER_NAV[id].gz = null;
      return { id, meta, buf };
    })());
  }
  // The graph for a route between the given points ([x, y, h, mapId], or null): the world of
  // each, joined. With no point, the world of the map in view.
  function loadNav(...points) {
    const ids = new Set(points.filter(Boolean).map(p => p[3]));
    if (!ids.size) ids.add(here());
    const maps = NAV_MAPS.filter(id => [...ids].some(p => worldOf(p).includes(id)));
    const key = maps.join();
    return graphs[key] || (graphs[key] = Promise.all(maps.map(unpack)).then(build).catch(e => { console.warn('route data', e); return 'missing'; }));
  }

  // The route as lines on one map. A teleporter moves the player without crossing the
  // ground between, so the line is cut there instead of being drawn across the map; it is
  // also cut where the route passes to another map. Returns the parts on map `id` and, for
  // each cut between two of them that lies on this map, the two points to join with dots.
  const BREAK_M = 80;
  function toLines(g, nodes, id) {
    const runs = [];
    let last = null, lastMap = null;
    for (const i of nodes) {
      const p = nodeXY(g, i), m = nodeMap(g, i);
      if (!runs.length || m !== lastMap || Math.hypot(p[0] - last[0], p[1] - last[1]) > BREAK_M) runs.push({ map: m, pts: [] });
      runs[runs.length - 1].pts.push(p); last = p; lastMap = m;
    }
    const parts = [], joins = [];
    runs.forEach((run, k) => {
      if (run.map !== id) return;
      let pts = run.pts;
      for (let pass = 0; pass < 2; pass++) {       // smooth the grid staircase
        const q = pts.map(p => p.slice());
        for (let k = 2; k < pts.length - 2; k++) for (let a = 0; a < 2; a++)
          q[k][a] = (pts[k - 2][a] + pts[k - 1][a] + pts[k][a] + pts[k + 1][a] + pts[k + 2][a]) / 5;
        pts = q;
      }
      const line = pts.map(p => ll(p[0], p[1]));
      if (k && runs[k - 1].map === id && parts.length) joins.push([parts[parts.length - 1][parts[parts.length - 1].length - 1], line[0]]);
      parts.push(line);
    });
    return { parts, joins };
  }
  // the maps a route passes through, in order
  function mapsOf(g, r) {
    if (!r.maps) { r.maps = []; for (const i of r.nodes) { const m = nodeMap(g, i); if (r.maps[r.maps.length - 1] !== m) r.maps.push(m); } }
    return r.maps;
  }

  // ---------- interface ----------
  const R = { from: null, to: null, picking: null, routes: [], sel: 0, note: '', g: null };
  map.createPane('route').style.zIndex = 390;
  map.getPane('route').style.pointerEvents = 'none';
  const lineLayer = L.layerGroup().addTo(map), markLayer = L.layerGroup().addTo(map);
  const renderer = L.canvas({ pane: 'route', padding: 0.3 });
  const xy = latlng => { const p = map.project(latlng, Z); return [p.x, p.y]; };
  const km = m => (m >= 1000 ? (m / 1000).toFixed(1) + ' km' : Math.round(m / 10) * 10 + ' m');

  const Ctl = L.Control.extend({
    options: { position: 'topright' },
    onAdd() {
      const el = L.DomUtil.create('div', 'routebox');
      L.DomEvent.disableClickPropagation(el); L.DomEvent.disableScrollPropagation(el);
      this.el = el; return el;
    },
  });
  const ctl = new Ctl().addTo(map);

  function renderBox() {
    const el = ctl.el, on = hasNav();
    const has = R.from || R.to;
    let html = `<div class="rb-head"><b>Route</b>${has ? '<button data-act="clear">Clear</button>' : ''}</div>`;
    if (!on) html += `<p class="rb-note">Routes are not available on this map yet.</p>`;
    else {
      html += `<div class="rb-pick">
        <button data-act="from" aria-pressed="${R.picking === 'from'}"><i class="rb-dot a">A</i>${R.from ? 'Move start' : 'Set start'}</button>
        <button data-act="to" aria-pressed="${R.picking === 'to'}"><i class="rb-dot b">B</i>${R.to ? 'Move destination' : 'Set destination'}</button></div>`;
      if (R.picking) html += `<p class="rb-note">Click the map to place the ${R.picking === 'from' ? 'start' : 'destination'}.</p>`;
      if (R.note) html += `<p class="rb-note">${R.note}</p>`;
      if (R.routes.length) html += '<div class="rb-list">' + R.routes.map((r, k) =>
        `<button data-sel="${k}" aria-pressed="${k === R.sel}"><span class="rb-sw ${k ? 'alt' : ''}"></span>
          <span><b>${r.grace ? (r.warp ? 'Warp to the ' : 'From the ') + esc(r.grace[2]) + ' grace' : k ? 'Alternative ' + k : 'Shortest'}</b><small>${km(r.len)}${r.drops ? ` · ${r.drops} drop${r.drops > 1 ? 's' : ''}` : ''}${viaText(r.via)}</small></span></button>`).join('') + '</div>';
      // a route that passes through another map: say so, and offer to show that part
      const sel = R.routes[R.sel], maps = sel && R.g ? mapsOf(R.g, sel) : [];
      if (maps.length > 1 || (maps.length === 1 && maps[0] !== here())) html += `<p class="rb-note">This route runs through: ${maps.map(esc).map((id, k) => `${k ? ' → ' : ''}${id === here() ? '<b>' + esc(mapName(id)) + '</b>' : `<button class="rb-map" data-map="${id}">${esc(mapName(id))}</button>`}`).join('')}. The line shows the part on this map.</p>`;
    }
    el.innerHTML = html;
  }
  // ladders are counted; lifts, teleporters and hand-written links are named one per line
  function viaText(via) {
    const ladders = via.filter(c => c.name === 'Ladder').length;
    const named = [...new Set(via.filter(c => c.name !== 'Ladder'))];
    return (ladders ? ` · ${ladders} ladder${ladders > 1 ? 's' : ''}` : '') + named.map(c => `<br>via ${esc(c.name)} (${esc(viaNote(c))})`).join('');
  }
  // Links found in the game's files carry a map code as their note; say where they are by
  // the nearest Site of Grace instead.
  // (height counts: a coffin at the top of a waterfall is near the grace beside it, not
  // the one 300 m below)
  function nearGrace(p, id) {
    let best = null, bd = 400;
    for (const gr of (D.poi[id] || D.poi[here()]).graces) {
      const h = gr[gr.length - 1], d = Math.hypot(gr[0] - p[0], gr[1] - p[1], typeof h === 'number' && typeof p[2] === 'number' ? h - p[2] : 0);
      if (d < bd) { bd = d; best = gr[2]; }
    }
    return best;
  }
  function viaNote(c) {
    if (!c.source) return c.note;
    const a = nearGrace(c.a, c.am), b = nearGrace(c.b, c.bm);
    // a teleporter's note names two map files; say where it starts and where it leads instead
    if (c.source === 'event script') return [a ? 'near ' + a : '', b ? 'to near ' + b : ''].filter(Boolean).join(', ') || 'one-way';
    const what = String(c.note || '').replace(/^m\d\d_\d\d_\d\d(_\d\d)?,\s*/, '');
    return [what, a ? 'near ' + a : ''].filter(Boolean).join(', ');
  }
  // one character for a link's marker on the line: which way it takes the player
  function viaGlyph(c, rise) {
    if (c.source === 'event script' || c.am !== c.bm) return '➜';       // teleporter, coffin, warp
    return Math.abs(rise) < 2.5 ? '↔' : rise > 0 ? '↑' : '↓';
  }
  ctl.el.onclick = e => {
    // The box is redrawn below, which detaches the clicked button; without this the map
    // would no longer see that the click came from a control and would treat it as a map click.
    e.stopPropagation();
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.act === 'clear') { R.from = R.to = R.picking = null; R.routes = []; R.note = ''; draw(); }
    else if (b.dataset.map) { app.setMap(b.dataset.map); return; }
    else if (b.dataset.act) { R.picking = R.picking === b.dataset.act ? null : b.dataset.act; if (R.picking) loadNav(R.from, R.to); }
    else if (b.dataset.sel) { R.sel = +b.dataset.sel; draw(); }
    map.getContainer().style.cursor = R.picking ? 'crosshair' : '';
    renderBox();
  };

  function draw() {
    lineLayer.clearLayers(); markLayer.clearLayers();
    if (!hasNav()) return;
    const g = R.g;
    if (g) {
      const order = R.routes.map((_, k) => k).sort((a, b) => (a === R.sel) - (b === R.sel));
      for (const k of order) {
        const { parts, joins } = toLines(g, R.routes[k].nodes, here()), sel = k === R.sel;
        if (!parts.length) continue;
        lineLayer.addLayer(L.polyline(parts, { renderer, interactive: false, color: '#0b0d10', weight: sel ? 8 : 6, opacity: 0.85 }));
        lineLayer.addLayer(L.polyline(parts, { renderer, interactive: false, color: sel ? '#ffd75e' : '#7fb6ff', weight: sel ? 4.5 : 3, opacity: sel ? 1 : 0.9, dashArray: sel ? null : '8 7' }));
        // a thin dotted line joins the two ends of each teleport
        for (const j of joins) lineLayer.addLayer(L.polyline(j, { renderer, interactive: false, color: sel ? '#ffd75e' : '#7fb6ff', weight: 1.5, opacity: 0.7, dashArray: '2 8' }));
      }
    }
    // where the selected route takes a lift, ladder, spirit spring, fall, coffin or warp
    const cur = R.routes[R.sel];
    for (let k = 0; cur && cur.viaAt && k < cur.viaAt.length; k++) {
      const [x, y, id, rise] = cur.viaAt[k], c = cur.via[k];
      if (id !== here()) continue;
      markLayer.addLayer(L.marker(ll(x, y), { zIndexOffset: 800, title: `${c.name}: ${viaNote(c)}`,
        icon: L.divIcon({ className: '', html: `<i class="rb-via">${viaGlyph(c, rise)}</i>`, iconSize: [18, 18], iconAnchor: [9, 9] }) }));
    }
    // a route that starts at a grace gets a marker there, so it is clear where to warp
    const r = R.routes[R.sel], gr = r && r.grace;
    if (gr && r.graceMap === here()) markLayer.addLayer(L.marker(ll(gr[0], gr[1]), { interactive: false, zIndexOffset: 900,
      icon: L.divIcon({ className: '', html: '<i class="rb-dot g big">✦</i>', iconSize: [26, 26], iconAnchor: [13, 13] }) }));
    for (const [key, label] of [['from', 'A'], ['to', 'B']]) {
      if (!R[key] || R[key][3] !== here()) continue;
      const mk = L.marker(ll(R[key][0], R[key][1]), { draggable: true, zIndexOffset: 1000,
        icon: L.divIcon({ className: '', html: `<i class="rb-dot ${label.toLowerCase()} big">${label}</i>`, iconSize: [26, 26], iconAnchor: [13, 13] }) });
      mk.on('dragend', () => { R[key] = [...xy(mk.getLatLng()), null, here(), '']; compute(); });
      markLayer.addLayer(mk);
    }
  }

  let runs = 0;   // only the newest request may write its result
  const WARP_SHARE = 0.5, WARP_SAVES = 300;   // a warp is offered when it halves the walk and saves this many metres
  async function compute() {
    const run = ++runs;
    R.routes = []; R.sel = 0; R.note = '';
    if (R.to) {
      R.note = 'Loading route data…'; renderBox();
      const g = await loadNav(R.from, R.to);
      if (run !== runs) return;
      if (g === 'missing') R.note = 'Route data (data/nav-*.js) is not available.';
      else {
        R.g = g;
        try {
          const res = R.from ? findRoutes(g, R.from, R.to) : {};
          R.routes = res.routes || [];
          R.note = '';
          if (R.routes.length && R.routes[0].nodes.length < 2) R.note = 'The start and the destination are the same spot.';
          else if (R.routes.length) R.note = gapNote(R.routes[0]);
          // The player can warp to any grace. When that makes the walk much shorter, or
          // there is no way on foot from the start, show the way from the nearest grace
          // that can walk to the destination.
          const viaGrace = fromGrace(g, graces, R.to);
          if (R.routes.length) {
            const best = R.routes[0];
            if (viaGrace && viaGrace.nodes.length > 1 && viaGrace.len < best.len * WARP_SHARE && best.len - viaGrace.len > WARP_SAVES) { viaGrace.warp = true; R.routes.push(viaGrace); }
          } else {
            if (viaGrace) R.routes = [viaGrace];
            const short = viaGrace ? gapNote(viaGrace) : '';
            const why = res.error ? esc(res.error) + ' ' : '';
            R.note = viaGrace ? why + `${R.from ? 'Showing' : 'No start set: showing'} the way from the nearest Site of Grace that can walk there. Warp to it first.` + (short ? ' ' + short : '')
              : why + (res.error && /ground near the destination/.test(res.error) ? '' : 'No Site of Grace can walk to this spot in the route data either.');
          }
        } catch (e) {
          console.error(e);
          R.routes = []; R.note = 'The route search failed. See the browser console.';
        }
      }
    } else if (R.from) R.note = '';
    draw(); renderBox();
  }
  // said when the line cannot reach the exact spot (a ledge, a roof, a room behind a door or lift)
  const gapNote = r => [r.startGap ? `The line starts about ${r.startGap} m from the start point.` : '', r.endGap ? `The line ends about ${r.endGap} m from the destination; the last stretch is not in the route data.` : '',
    r.endLevel && !r.endGap ? 'The height recorded for the destination matches no ground at that spot; the line ends on the ground there, which may be a floor above or below it.' : '',
    r.endUnder && !r.endGap ? `The enemy is recorded about ${r.endUnder} m above the ground the line ends on (perched or in the air); what it drops lies on the ground.` : ''].filter(Boolean).join(' ');
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // kind: 'drop' for the pin of an enemy's drop (see route-core.js)
  function setPoint(which, x, y, h = null, kind = '') {
    R[which] = [x, y, h, here(), kind]; R.picking = null;
    if (which === 'from' && !R.to) R.picking = 'to';
    map.getContainer().style.cursor = R.picking ? 'crosshair' : '';
    compute();
  }
  map.on('click', e => { if (R.picking && hasNav()) setPoint(R.picking, ...xy(e.latlng)); });

  // "Route from here / to here" buttons inside popups
  // h is the pin's height, so the route ends on the pin's own level where levels overlap
  app.routeButtons = (x, y, h, kind = '') => hasNav()
    ? ['from', 'to'].map(w => `<button data-route="${w}" data-x="${x}" data-y="${y}" data-h="${typeof h === 'number' ? h : ''}" data-kind="${kind}">Route ${w} here</button>`).join('').replace(/^/, '<div class="acts">') + '</div>' : '';
  map.getContainer().addEventListener('click', e => {
    const b = e.target.closest('button[data-route]'); if (!b) return;
    map.closePopup();
    setPoint(b.dataset.route, +b.dataset.x, +b.dataset.y, b.dataset.h === '' ? null : +b.dataset.h, b.dataset.kind || '');
  });

  // a route can run over several maps; switching maps shows the part on the new one
  app.hooks.push(() => { draw(); renderBox(); });
  renderBox();
  window.ER_ROUTE = { loadNav, findRoutes, state: R, setPoint };
})();
