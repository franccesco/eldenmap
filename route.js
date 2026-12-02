// Walking routes between two points, computed on a grid graph derived from the game's
// navigation meshes (data/nav-<map>.js, built by scripts/nav/). See README, "Routes".
(() => {
  const app = window.ER_APP;
  if (!app) return;
  const { map, ll, D } = app;
  const Z = D.maxNativeZoom;
  const { build, findRoutes, fromGrace, nodeXY } = window.ER_ROUTE_CORE;

  const NAV_MAPS = ['M00', 'M01'];   // maps that have a data/nav-<map>.js
  const here = () => app.state.map;
  const hasNav = () => NAV_MAPS.includes(here());
  const navs = {};             // mapId -> graph | 'loading' | 'missing'

  // ---------- loading ----------
  function loadScript(src) {
    return new Promise((res, rej) => {
      const s = document.createElement('script');
      s.src = src; s.onload = res; s.onerror = () => rej(new Error('no data'));
      document.head.appendChild(s);
    });
  }
  async function loadNav(id) {
    if (navs[id] && navs[id] !== 'loading') return navs[id];
    try {
      if (!(window.ER_NAV && window.ER_NAV[id])) await loadScript(`data/nav-${id}.js`);
      const { meta, gz } = window.ER_NAV[id];
      const packed = await (await fetch('data:application/octet-stream;base64,' + gz)).blob();
      const buf = await new Response(packed.stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
      window.ER_NAV[id].gz = null;
      navs[id] = build(meta, buf);
    } catch (e) {
      console.warn('route data', id, e);
      navs[id] = 'missing';
    }
    return navs[id];
  }

  // The route as one or more lines. A teleporter moves the player without crossing the
  // ground between, so the line is cut there instead of being drawn across the map.
  const BREAK_M = 80;
  function toLines(g, nodes) {
    const all = nodes.map(i => nodeXY(g, i)), parts = [[]];
    for (let k = 0; k < all.length; k++) {
      if (k && Math.hypot(all[k][0] - all[k - 1][0], all[k][1] - all[k - 1][1]) > BREAK_M) parts.push([]);
      parts[parts.length - 1].push(all[k]);
    }
    return parts.map(part => {
      let pts = part;
      for (let pass = 0; pass < 2; pass++) {       // smooth the grid staircase
        const q = pts.map(p => p.slice());
        for (let k = 2; k < pts.length - 2; k++) for (let a = 0; a < 2; a++)
          q[k][a] = (pts[k - 2][a] + pts[k - 1][a] + pts[k][a] + pts[k + 1][a] + pts[k + 2][a]) / 5;
        pts = q;
      }
      return pts.map(p => ll(p[0], p[1]));
    });
  }

  // ---------- interface ----------
  const R = { map: app.state.map, from: null, to: null, picking: null, routes: [], sel: 0, note: '' };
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
          <span><b>${r.grace ? 'From the ' + esc(r.grace[2]) + ' grace' : k ? 'Alternative ' + k : 'Shortest'}</b><small>${km(r.len)}${r.drops ? ` · ${r.drops} drop${r.drops > 1 ? 's' : ''}` : ''}${viaText(r.via)}</small></span></button>`).join('') + '</div>';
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
  function nearGrace(p) {
    let best = null, bd = 400;
    for (const gr of D.poi[here()].graces) { const d = Math.hypot(gr[0] - p[0], gr[1] - p[1]); if (d < bd) { bd = d; best = gr[2]; } }
    return best;
  }
  function viaNote(c) {
    if (!c.source) return c.note;
    const a = nearGrace(c.a), b = nearGrace(c.b);
    if (c.oneway) return [a ? 'near ' + a : '', b ? 'to near ' + b : ''].filter(Boolean).join(', ') || 'one-way';
    const what = String(c.note || '').replace(/^m\d\d_\d\d_\d\d(_\d\d)?,\s*/, '');
    return [what, a ? 'near ' + a : ''].filter(Boolean).join(', ');
  }
  ctl.el.onclick = e => {
    // The box is redrawn below, which detaches the clicked button; without this the map
    // would no longer see that the click came from a control and would treat it as a map click.
    e.stopPropagation();
    const b = e.target.closest('button'); if (!b) return;
    if (b.dataset.act === 'clear') { R.from = R.to = R.picking = null; R.routes = []; R.note = ''; draw(); }
    else if (b.dataset.act) { R.picking = R.picking === b.dataset.act ? null : b.dataset.act; if (R.picking) loadNav(here()); }
    else if (b.dataset.sel) { R.sel = +b.dataset.sel; draw(); }
    map.getContainer().style.cursor = R.picking ? 'crosshair' : '';
    renderBox();
  };

  function draw() {
    lineLayer.clearLayers(); markLayer.clearLayers();
    if (!hasNav() || R.map !== here()) return;
    const g = navs[here()];
    if (g && g !== 'missing' && g !== 'loading') {
      const order = R.routes.map((_, k) => k).sort((a, b) => (a === R.sel) - (b === R.sel));
      for (const k of order) {
        const parts = toLines(g, R.routes[k].nodes), sel = k === R.sel;
        lineLayer.addLayer(L.polyline(parts, { renderer, interactive: false, color: '#0b0d10', weight: sel ? 8 : 6, opacity: 0.85 }));
        lineLayer.addLayer(L.polyline(parts, { renderer, interactive: false, color: sel ? '#ffd75e' : '#7fb6ff', weight: sel ? 4.5 : 3, opacity: sel ? 1 : 0.9, dashArray: sel ? null : '8 7' }));
        // a thin dotted line joins the two ends of each teleport
        for (let j = 1; j < parts.length; j++) { const a = parts[j - 1], b = parts[j]; lineLayer.addLayer(L.polyline([a[a.length - 1], b[0]], { renderer, interactive: false, color: sel ? '#ffd75e' : '#7fb6ff', weight: 1.5, opacity: 0.7, dashArray: '2 8' })); }
      }
    }
    // a route that starts at a grace gets a marker there, so it is clear where to warp
    const gr = R.routes[R.sel] && R.routes[R.sel].grace;
    if (gr) markLayer.addLayer(L.marker(ll(gr[0], gr[1]), { interactive: false, zIndexOffset: 900,
      icon: L.divIcon({ className: '', html: '<i class="rb-dot g big">✦</i>', iconSize: [26, 26], iconAnchor: [13, 13] }) }));
    for (const [key, label] of [['from', 'A'], ['to', 'B']]) {
      if (!R[key]) continue;
      const mk = L.marker(ll(R[key][0], R[key][1]), { draggable: true, zIndexOffset: 1000,
        icon: L.divIcon({ className: '', html: `<i class="rb-dot ${label.toLowerCase()} big">${label}</i>`, iconSize: [26, 26], iconAnchor: [13, 13] }) });
      mk.on('dragend', () => { R[key] = xy(mk.getLatLng()); compute(); });
      markLayer.addLayer(mk);
    }
  }

  let runs = 0;   // only the newest request may write its result
  async function compute() {
    const run = ++runs;
    R.routes = []; R.sel = 0; R.note = '';
    if (R.to) {
      R.note = 'Loading route data…'; renderBox();
      const id = here();
      const g = await loadNav(id);
      if (run !== runs || id !== here()) return;
      if (g === 'missing') R.note = `Route data (data/nav-${id}.js) is not available.`;
      else {
        try {
          const res = R.from ? findRoutes(g, R.from, R.to) : {};
          R.routes = res.routes || [];
          R.note = '';
          if (R.routes.length && R.routes[0].nodes.length < 2) R.note = 'The start and the destination are the same spot.';
          else if (R.routes.length) R.note = gapNote(R.routes[0]);
          if (!R.routes.length) {
            // No start, or the start cannot walk there. The player can warp to any grace, so
            // show the way from the nearest grace that can.
            const viaGrace = fromGrace(g, D.poi[id].graces, R.to);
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
  const gapNote = r => [r.startGap ? `The line starts about ${r.startGap} m from the start point.` : '', r.endGap ? `The line ends about ${r.endGap} m from the destination; the last stretch is not in the route data.` : ''].filter(Boolean).join(' ');
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function setPoint(which, x, y, h = null) {
    if (R.map !== here()) { R.from = R.to = null; R.routes = []; R.map = here(); }   // points belong to one map
    R[which] = [x, y, h]; R.picking = null;
    if (which === 'from' && !R.to) R.picking = 'to';
    map.getContainer().style.cursor = R.picking ? 'crosshair' : '';
    compute();
  }
  map.on('click', e => { if (R.picking && hasNav()) setPoint(R.picking, ...xy(e.latlng)); });

  // "Route from here / to here" buttons inside popups
  // h is the pin's height, so the route ends on the pin's own level where levels overlap
  app.routeButtons = (x, y, h) => hasNav()
    ? ['from', 'to'].map(w => `<button data-route="${w}" data-x="${x}" data-y="${y}" data-h="${typeof h === 'number' ? h : ''}">Route ${w} here</button>`).join('').replace(/^/, '<div class="acts">') + '</div>' : '';
  map.getContainer().addEventListener('click', e => {
    const b = e.target.closest('button[data-route]'); if (!b) return;
    map.closePopup(); loadNav(here());
    setPoint(b.dataset.route, +b.dataset.x, +b.dataset.y, b.dataset.h === '' ? null : +b.dataset.h);
  });

  // a route belongs to the map it was made on; switching maps starts over
  app.hooks.push(() => { if (R.map !== here()) { R.from = R.to = R.picking = null; R.routes = []; R.note = ''; R.map = here(); map.getContainer().style.cursor = ''; } draw(); renderBox(); });
  renderBox();
  window.ER_ROUTE = { loadNav, findRoutes, state: R, setPoint };
})();
