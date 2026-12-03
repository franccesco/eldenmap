// Builds data/data.js (markers, items, graces, bosses, NPCs, tile index) from the
// elden-ring-compass extractor output in vendor-src/. Run: node scripts/build-data.mjs
import fs from 'node:fs';
import path from 'node:path';
import { loadAll } from './load.mjs';

const ROOT = path.resolve(import.meta.dirname, '..');
const SRC_IMG = path.join(ROOT, 'vendor-src/elden-ring-compass/packages/data/images');
const MASTERS = ['M00', 'M01', 'M10'];

// ---- projection (ported from elden-ring-compass apps/web/src/lib/map-affine.ts) ----
const OFFSET_X = -7168, OFFSET_Y = 16640;
const { WORLD_MAP_LEGACY_CONV } = loadAll('world-map-legacy-conv.ts');
const convByBlock = new Map();
for (const c of WORLD_MAP_LEGACY_CONV) {
  if (!convByBlock.has(c.srcMapId)) convByBlock.set(c.srcMapId, []);
  convByBlock.get(c.srcMapId).push(c);
}
// Maps whose rows do not all describe one placement: the row to use, by its source point.
// The arena of Metyr (m25_00_00) has one row that ties it to the Cathedral of Manus Metyr
// (the one that carries its height) and rows that tie its origin to distant tiles. Keep
// in step with PLACED in scripts/nav/frames.py.
const PLACED = { m25_00_00: [10, -1] };
function project(mapId, x, z) {
  const m = /^m(60|61)_(\d+)_(\d+)_\d(\d)$/.exec(mapId);
  if (m) {
    const tier = Number(m[4]);
    if (tier > 2) return null;
    const size = 256 * 2 ** tier;
    const wx = Number(m[2]) * size + size / 2 + x, wz = Number(m[3]) * size + size / 2 + z;
    return { master: m[1] === '60' ? 'M00' : 'M10', px: wx + OFFSET_X, py: OFFSET_Y - wz };
  }
  const b = /^(m\d\d_\d\d_\d\d)_/.exec(mapId)?.[1];
  const pts = b && convByBlock.get(b);
  if (!pts?.length) return null;
  let best = pts[0], bd = Infinity;
  const fixed = PLACED[b] && pts.find(p => p.srcX === PLACED[b][0] && p.srcZ === PLACED[b][1]);
  if (fixed) best = fixed;
  else for (const p of pts) { const d = (x - p.srcX) ** 2 + (z - p.srcZ) ** 2; if (d < bd) { bd = d; best = p; } }
  return { master: best.master, px: x + best.addX + OFFSET_X, py: OFFSET_Y - (z + best.addZ) };
}
const r1 = n => Math.round(n * 10) / 10;
// Height in the frame of the route graph (data/nav-*.js): overworld heights as they are,
// dungeon heights shifted by the map's offset from scripts/nav/frames.py. null when unknown.
const heightsFile = path.join(ROOT, 'data/nav-heights.json');
const MAP_DY = fs.existsSync(heightsFile) ? JSON.parse(fs.readFileSync(heightsFile, 'utf8')) : {};
function heightOf(mapId, y) {
  if (/^m6[01]_/.test(mapId)) return r1(y);
  const dy = MAP_DY[mapId.slice(0, 9)];
  return dy === undefined ? null : r1(y + dy);
}

// Two facts the datamined source lacks, read from the maps' part lists by
// scripts/nav/pin_facts.py (data/pin-facts.json; without the file nothing changes):
// which enemies are placeholders the game does not load, and the height of the entity an
// event reward belongs to (the source gives every event reward the height 0).
const factsFile = path.join(ROOT, 'data/pin-facts.json');
const FACTS = fs.existsSync(factsFile) ? JSON.parse(fs.readFileSync(factsFile, 'utf8')) : null;
const isPlaceholder = p => !!FACTS && p.source === 'enemy' && (FACTS.placeholder[p.mapId] || []).includes(p.entityId);
// height of a placement in the route graph's frame; null when it is not known
function placementHeight(p) {
  if (p.source !== 'event' || !FACTS) return heightOf(p.mapId, p.y);
  const y = (FACTS.y[p.mapId] || {})[p.entityId];
  return y === undefined ? null : heightOf(p.mapId, y);
}

// ---- categories ----
const CATS = [
  ['upgrades', 'Flask & blessing upgrades', '#ffd75e'],
  ['weapon', 'Weapons', '#ff6b5e'],
  ['shield', 'Shields', '#c98f6b'],
  ['armor', 'Armor', '#8fb0d9'],
  ['talisman', 'Talismans', '#5fd3c4'],
  ['ash', 'Ashes of War', '#b9a1ff'],
  ['sorcery', 'Sorceries', '#58a6ff'],
  ['incant', 'Incantations', '#f2b84b'],
  ['spirit', 'Spirit Ashes', '#d6e4f0'],
  ['key', 'Key items', '#ff9de0'],
  ['tear', 'Crystal Tears', '#7ee8ff'],
  ['remembrance', 'Remembrances & Great Runes', '#ffa94d'],
  ['book', 'Notes, maps & crafting tools', '#c9b38a'],
  ['smithing', 'Upgrade materials', '#9aa7b8'],
  ['consumable', 'Consumables', '#8fd17a'],
  ['ammo', 'Arrows & bolts', '#b6b6a0'],
  ['material', 'Crafting materials', '#6f9e5c'],
];
const catIdx = Object.fromEntries(CATS.map((c, i) => [c[0], i]));
const UPGRADE_NAMES = new Set(['Golden Seed', 'Sacred Tear', 'Scadutree Fragment', 'Revered Spirit Ash', 'Memory Stone', 'Talisman Pouch']);
const GOODS_CAT = {
  'Consumable': 'consumable', 'Key Item': 'key', 'Crafting Material': 'material', 'Upgrade Material': 'smithing',
  'Spirit Ash': 'spirit', 'Incantation': 'incant', 'Sorcery': 'sorcery', 'Crystal Tear': 'tear',
  'Wondrous Physick': 'key', 'Remembrance': 'remembrance', 'Great Rune': 'remembrance',
  'Info Item': 'book', 'Crafting Tool': 'book', 'Gesture': 'key',
};
function weaponCat(c) {
  if (/shield/i.test(c)) return 'shield';
  if (/^(Arrow|Bolt|Greatarrow|Greatbolt)$/.test(c)) return 'ammo';
  return 'weapon';
}

const by = a => new Map(a.map(x => [x.id, x]));
const TABLES = {
  goods: by(loadAll('goods.ts').GOODS), weapon: by(loadAll('weapons.ts').WEAPONS), armor: by(loadAll('armor.ts').ARMOR),
  talisman: by(loadAll('talismans.ts').TALISMANS), 'ash-of-war': by(loadAll('ashes-of-war.ts').ASHES_OF_WAR),
};
const iconDir = path.join(SRC_IMG, 'icons/items-thumb');
const haveIcon = new Set(fs.readdirSync(iconDir).map(f => parseInt(f, 10)));
const usedIcons = new Set();

const items = [];            // [name, cat, icon, dlc, sub, summary, description]
const itemIndex = new Map(); // `${type}:${id}` -> idx
function itemFor(type, id) {
  const k = type + ':' + id;
  if (itemIndex.has(k)) return itemIndex.get(k);
  const it = TABLES[type]?.get(id);
  let idx = -1;
  if (it && it.name && !/^\[ERROR\]|dummy/i.test(it.name)) {
    let cat, sub;
    if (type === 'goods') { cat = UPGRADE_NAMES.has(it.name) ? 'upgrades' : GOODS_CAT[it.category] ?? 'consumable'; sub = it.category; }
    else if (type === 'weapon') { cat = weaponCat(it.category); sub = it.category; }
    else if (type === 'armor') { cat = 'armor'; sub = { Head: 'Helm', Body: 'Chest armor', Arms: 'Gauntlets', Legs: 'Leg armor' }[it.category] ?? 'Armor'; }
    else if (type === 'talisman') { cat = 'talisman'; sub = 'Talisman'; }
    else { cat = 'ash'; sub = 'Ash of War'; }
    const icon = haveIcon.has(it.icon) ? it.icon : 0;
    if (icon) usedIcons.add(icon);
    // one entry per display name+category so search does not list duplicates
    const nk = 'n:' + cat + ':' + it.name;
    if (itemIndex.has(nk)) idx = itemIndex.get(nk);
    else {
      idx = items.length;
      items.push([it.name, catIdx[cat], icon, it.isDlc ? 1 : 0, sub, (it.summary || '').trim(), (it.description || []).join('\n').trim()]);
      itemIndex.set(nk, idx);
    }
  }
  itemIndex.set(k, idx);
  return idx;
}

// ---- community lot names (soulsmods/Paramdex): lotId -> "[where] item name" ----
const readNames = f => new Map(fs.readFileSync(path.join(ROOT, 'vendor-src/paramdex', f + '.txt'), 'utf8').split('\n')
  .map(l => l.match(/^(\d+) (?:\[(.*?)\]\s*)?(.*)$/)).filter(Boolean).map(m => [+m[1], { loc: (m[2] || '').trim(), name: m[3].trim() }]));
const LOT_NAMES = { map: readNames('ItemLotParam_map'), enemy: readNames('ItemLotParam_enemy') };
LOT_NAMES.event = LOT_NAMES.map;
const SHOP_NAMES = readNames('ShopLineupParam');
const byName = new Map();
for (const type of ['weapon', 'armor', 'talisman', 'ash-of-war', 'goods'])
  for (const it of TABLES[type].values()) {
    if (!it.name || (type === 'weapon' && it.id % 10000 !== 0)) continue;
    const k = it.name.toLowerCase().trim();
    if (!byName.has(k)) byName.set(k, [type, it.id]);
  }
const itemByName = n => { const r = byName.get(n.toLowerCase().trim()); return r ? itemFor(r[0], r[1]) : -1; };

// ---- item markers ----
const SRC = { map: 0, event: 1, enemy: 2 };
const { PLACEMENTS } = loadAll('placements.ts');
const groups = new Map();
const facts = new Map(); // item index -> raw location facts, used to brief the description writers
const fact = (ii, f) => { if (!facts.has(ii)) facts.set(ii, []); facts.get(ii).push(f); };
const stats = { unnamed: 0, unplaced: 0, offmap: 0, placed: 0, chained: 0, npcPins: 0, npcItems: 0 };
for (const p of PLACEMENTS) {
  const names = LOT_NAMES[p.source];
  const entries = [];
  const ii = itemFor(p.itemType, p.itemId);
  if (ii >= 0) entries.push([ii, p.quantity, Math.max(1, Math.round(p.chance * 100)), 0, names.get(p.lotId)?.loc ?? '']);
  // The game awards consecutive lot rows together; the extractor only records the first.
  for (let id = p.lotId + 1; names.has(id); id++) {
    const ci = itemByName(names.get(id).name);
    if (ci >= 0) entries.push([ci, 1, p.source === 'enemy' ? 0 : 100, 1, names.get(id).loc]);
  }
  if (!entries.length) { stats.unnamed++; continue; }
  const pos = project(p.mapId, p.x, p.z);
  if (!pos || !MASTERS.includes(pos.master)) { stats.unplaced++; continue; }
  if (pos.px < 0 || pos.py < 0 || pos.px > 10496 || pos.py > 10496) { stats.offmap++; continue; }
  // No coordinates in the game data: the pin sits at the centre of its map tile.
  const approx = p.x === 0 && p.z === 0 && p.y === 0 ? 1 : 0;
  const gk = [pos.master, Math.round(pos.px), Math.round(pos.py), p.source].join('|');
  let g = groups.get(gk);
  if (!g) {
    g = { master: pos.master, x: r1(pos.px), y: r1(pos.py), src: SRC[p.source], key: `${p.mapId.slice(1)}.${p.entityId || 'l' + p.lotId}.${SRC[p.source]}`, approx, items: new Map(), who: '', mapId: p.mapId, labels: new Set(), h: approx ? null : placementHeight(p), real: false };
    groups.set(gk, g);
  }
  if (!isPlaceholder(p)) g.real = true;
  if (p.source === 'enemy' && !g.who) g.who = names.get(p.lotId)?.loc ?? '';
  for (const e of entries) {
    if (e[4]) g.labels.add(e[4]);
    fact(e[0], { m: pos.master, x: pos.px, y: pos.py, s: p.source, l: e[4], pct: p.source === 'enemy' ? e[2] : 0, approx });
    const prev = g.items.get(e[0]);
    if (!prev) { g.items.set(e[0], e.slice(0, 3)); if (e[3]) stats.chained++; }
    else if (e[3]) continue;
    else if (p.source === 'enemy') { prev[2] = Math.min(100, prev[2] + e[2]); prev[1] = Math.max(prev[1], e[1]); }
    else prev[1] += e[1];
  }
  stats.placed++;
}
const markers = Object.fromEntries(MASTERS.map(m => [m, []]));
const seenKeys = new Set();
for (const g of groups.values()) {
  let key = g.key, n = 1;
  while (seenKeys.has(key)) key = g.key + '.' + ++n;
  seenKeys.add(key);
  // the sixth field: 1 no exact position, 2 (NPC pins) several places, 3 every enemy here is a placeholder
  markers[g.master].push([g.x, g.y, g.src, key, [...g.items.values()], g.approx || (g.real ? 0 : 3), g.who, '', g.h]);
  g.finalKey = key;
}

// ---- graces, bosses, NPCs ----
const { MAP_MARKERS } = loadAll('markers.ts');
const { GRACES } = loadAll('graces.ts');
const { BOSSES } = loadAll('bosses.ts');
const graceByEntity = new Map(GRACES.map(g => [g.bonfireEntityId, g]));
const poi = Object.fromEntries(MASTERS.map(m => [m, { graces: [], bosses: [], npcs: [] }]));
// every row ends with its height (or null)
const put = (kind, mapId, x, y, z, row, dedupe) => {
  const pos = project(mapId, x, z);
  if (!pos || !poi[pos.master] || pos.px < 0 || pos.py < 0 || pos.px > 10496 || pos.py > 10496) return;
  if (dedupe) { const k = kind + pos.master + row[0] + Math.round(pos.px / 24) + '_' + Math.round(pos.py / 24); if (dedupe.has(k)) return; dedupe.add(k); }
  poi[pos.master][kind].push([r1(pos.px), r1(pos.py), ...row, heightOf(mapId, y)]);
};
const dd = new Set();
for (const m of MAP_MARKERS) {
  if (m.category === 'grace') { const g = graceByEntity.get(m.entityId); if (g) put('graces', m.mapId, m.x, m.y, m.z, [g.name, g.region ?? ''], dd); }
  else if (m.category === 'npc' && m.displayName) put('npcs', m.mapId, m.x, m.y, m.z, [m.displayName], dd);
}
for (const b of BOSSES) if (b.name) put('bosses', b.mapId, b.x, b.y, b.z, [b.name, b.runes], dd);

// ---- merchant stock and NPC rewards (source 3), pinned at the NPC ----
const norm = t => t.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
const STOP = new Set(['the', 'of', 'is', 'a']);
const toks = t => norm(t).replace(/'s\b/g, '').split(/[^a-z0-9]+/).filter(w => w && !STOP.has(w)).map(w => w.replace(/s$/, ''));
const npcRows = [];
for (const m of MASTERS) for (const n of poi[m].npcs) npcRows.push({ master: m, x: n[0], y: n[1], name: n[2], h: n[3], t: new Set(toks(n[2])) });
const npcNames = [...new Set(npcRows.map(n => n.name))];
const ALIAS = {
  'Merchant Kale': ['Merchant Kalé'], 'Iron Fist Alexander': ['Alexander, Warrior Jar'], 'Big Boggart': ['Blackguard'], 'Blackguard Big Boggart': ['Blackguard'],
  'White-Faced Varre': ['White Mask Varré'], 'Master Lusat': ['Primeval Sorcerer Lusat'], 'Master Azur': ['Primeval Sorcerer Azur'],
  'Dragon Communion': ['Church of Dragon Communion', 'Cathedral of Dragon Communion'], 'Enia': ['Finger Reader Enia'], 'Tanith': ['Tanith, Volcano Manor Proprietress'], 'Finger Reader Enia': ['Finger Reader Enia'],
};
// Wandering merchants share a display name; pick the one nearest a known spot (master pixel).
const MERCHANT_AT = {
  'Merchant - Coastal Cave': ['M00', 'Nomadic Merchant', 3565, 7395], 'Merchant - North Limgrave': ['M00', 'Nomadic Merchant', 4132, 6555],
  'Merchant - East Limgrave': ['M00', 'Nomadic Merchant', 4558, 7183], 'Merchant - East Weeping Peninsula': ['M00', 'Nomadic Merchant', 4298, 8175],
  'Isolated Merchant - Weeping Peninsula': ['M00', 'Isolated Merchant', 3463, 8220], 'Isolated Merchant - Dragonbarrow': ['M00', 'Isolated Merchant', 5159, 6095],
  'Merchant - Liurnia of the Lakes': ['M00', 'Nomadic Merchant', 2724, 6142], 'Merchant - North Liurnia': ['M00', 'Nomadic Merchant', 2194, 3979],
  'Merchant - Academy of Raya Lucaria': ['M00', 'Isolated Merchant', 2016, 4945], 'Merchant - Altus Plateau': ['M00', 'Nomadic Merchant', 3303, 3075],
  'Merchant - Mt. Gelmir': ['M00', 'Nomadic Merchant', 2451, 2632], 'Hermit Merchant - Leyndell': ['M00', 'Hermit Merchant', 3947, 2943],
  'Merchant - Mountaintops of the Giants': ['M00', 'Hermit Merchant', 5977, 2237], 'Merchant - South Caelid': ['M00', 'Nomadic Merchant', 5427, 7055],
  'Merchant - Caelid (Aeonia Swamp)': ['M00', 'Nomadic Merchant', 5219, 6765], 'Merchant - Siofra River': ['M01', 'Abandoned Merchant', 5103, 6668],
  'Merchant - Ainsel River': ['M01', 'Hermit Merchant', 2361, 4572], 'Imprisoned Merchant - Mohgwyn': ['M01', 'Imprisoned Merchant', 5587, 6890],
};
const SKIP_LABEL = /^(|Alteration|Reversion|Incantation|Sorcery|Info Item|Unknown|LD - .*|Teardrop Scarab.*|Chest - .*|Troll Carriage|Corpse - (Unknown|Merchant))$/;
const labelCache = new Map();
function npcTargets(label) {
  if (labelCache.has(label)) return labelCache.get(label);
  let out = [];
  if (MERCHANT_AT[label]) {
    const [m, name, x, y] = MERCHANT_AT[label];
    const c = npcRows.filter(n => n.master === m && n.name === name).sort((a, b) => (a.x - x) ** 2 + (a.y - y) ** 2 - (b.x - x) ** 2 - (b.y - y) ** 2)[0];
    if (c) out = [c];
  } else if (!SKIP_LABEL.test(label)) {
    let who = label.replace(/^Corpse - /, '').split(/\s+-\s*/)[0].trim();
    if (/^(Remembrance of|Elden Remembrance)/.test(who)) who = 'Enia';
    let names = ALIAS[who];
    if (!names) {
      const lt = toks(who);
      let best = [0, 0, 0]; names = [];
      for (const nm of npcNames) {
        const nt = toks(nm), ns = new Set(nt);
        const hit = lt.filter(w => ns.has(w)).length;
        const sc = [hit / lt.length, nt[0] === lt[0] ? 1 : 0, hit / new Set([...lt, ...nt]).size];
        if (sc[0] < (lt.length === 1 ? 1 : 0.66)) continue;
        const cmp = sc[0] - best[0] || sc[1] - best[1] || sc[2] - best[2];
        if (cmp > 0) { best = sc; names = [nm]; } else if (cmp === 0) names.push(nm);
      }
    }
    out = npcRows.filter(n => names.includes(n.name));
  }
  labelCache.set(label, out);
  return out;
}
const npcPins = new Map();
const unmatched = {};
function addNpcItem(label, itemName, kind) {
  const ii = itemByName(itemName);
  if (ii < 0) return;
  const targets = npcTargets(label);
  if (!targets.length) { if (!SKIP_LABEL.test(label)) unmatched[label] = (unmatched[label] || 0) + 1; return; }
  for (const n of targets) {
    const k = n.master + '|' + n.x + '|' + n.y;
    if (!npcPins.has(k)) npcPins.set(k, { n, items: new Map(), multi: targets.length > 1 });
    const pin = npcPins.get(k);
    if (!pin.items.has(ii)) { pin.items.set(ii, [ii, 1, 100, kind]); stats.npcItems++; fact(ii, { m: n.master, x: n.x, y: n.y, s: kind === 1 ? 'shop' : 'npc', l: label, who: n.name }); }
  }
}
for (const { loc, name } of SHOP_NAMES.values()) addNpcItem(loc, name, 1);
{
  const placedLots = new Set(PLACEMENTS.map(p => p.lotId));
  const M = LOT_NAMES.map;
  for (const [id, { loc, name }] of M) {
    let b = id; while (M.has(b - 1) && !placedLots.has(b)) b--;
    if (!placedLots.has(b) && loc) addNpcItem(loc, name, 2);
  }
}
for (const { n, items, multi } of npcPins.values()) {
  const same = npcRows.filter(r => r.name === n.name).length;
  markers[n.master].push([n.x, n.y, 3, `npc.${norm(n.name).replace(/[^a-z0-9]+/g, '-')}.${Math.round(n.x)}.${Math.round(n.y)}`, [...items.values()], multi || same > 1 ? 2 : 0, n.name, '', n.h]);
  stats.npcPins++;
}
console.log('labels with no NPC match', unmatched);

// ---- location facts for the description writers (work/where/in-N.json, not committed) ----
if (process.argv.includes('--facts')) {
  const MAPNAME = { M00: 'Lands Between', M01: 'Underground', M10: 'Land of Shadow' };
  const SRCNAME = { map: 'world pickup (corpse, chest or lying on the ground)', event: 'scripted reward (boss kill, quest step or event)', enemy: 'enemy drop', shop: 'sold or traded by NPC', npc: 'given or dropped by NPC' };
  const DIRS = ['E', 'NE', 'N', 'NW', 'W', 'SW', 'S', 'SE'];
  const near = (list, f) => { let b = null, bd = Infinity; for (const g of list) { const d = (g[0] - f.x) ** 2 + (g[1] - f.y) ** 2; if (d < bd) { bd = d; b = g; } } return b && [b, Math.sqrt(bd)]; };
  const rows = [];
  for (const [ii, list] of facts) {
    const seen = new Map();
    for (const f of list) {
      const g = near(poi[f.m].graces, f), b = near(poi[f.m].bosses, f);
      const dir = g ? DIRS[Math.round(Math.atan2(g[0][1] - f.y, f.x - g[0][0]) / (Math.PI / 4) + 8) % 8] : '';
      const parts = [SRCNAME[f.s], MAPNAME[f.m]];
      if (f.who) parts.push('NPC: ' + f.who);
      if (f.l) parts.push((f.s === 'enemy' ? 'enemy: ' : 'datamine label: ') + f.l);
      if (f.pct) parts.push(f.pct + '% chance');
      if (f.s !== 'shop' && f.s !== 'npc') {
        if (f.approx) parts.push('exact position unknown');
        else if (g) parts.push(`${Math.round(g[1])} m ${dir} of grace "${g[0][2]}"${g[0][3] ? ' (' + g[0][3] + ')' : ''}`);
        if (f.s === 'event' && b && b[1] < 60) parts.push(`at boss arena: ${b[0][2]}`);
      }
      // collapse repeats that differ only in exact distance
      const k = [f.s, f.m, f.who, f.l, g?.[0][2]].join('|');
      if (!seen.has(k)) seen.set(k, { t: parts.join(' | '), n: 1 }); else seen.get(k).n++;
    }
    const places = [...seen.values()].sort((a, b) => b.n - a.n);
    const it = items[ii];
    rows.push({ i: ii, name: it[0], type: it[4], cat: CATS[it[1]][1], dlc: !!it[3], totalPins: list.length,
      places: places.slice(0, 10).map(p => p.n > 1 ? `${p.t} (x${p.n})` : p.t), morePlaces: Math.max(0, places.length - 10) });
  }
  rows.sort((a, b) => a.cat.localeCompare(b.cat) || a.name.localeCompare(b.name));
  const N = 9, dir = path.join(ROOT, 'work/where');
  fs.rmSync(dir, { recursive: true, force: true }); fs.mkdirSync(dir, { recursive: true });
  const per = Math.ceil(rows.length / N);
  for (let n = 0; n < N; n++) fs.writeFileSync(path.join(dir, `in-${n + 1}.json`), JSON.stringify(rows.slice(n * per, (n + 1) * per), null, 1));
  console.log('facts:', rows.length, 'items in', N, 'files,', per, 'each; items without facts:', items.length - rows.length);
}

// ---- per-pin facts for the pin description writers (work/pins/in-N.json, not committed) ----
if (process.argv.includes('--pin-facts')) {
  const MAPNAME = { M00: 'Lands Between', M01: 'Underground', M10: 'Land of Shadow' };
  const AREA = { m10: 'Stormveil Castle', m11: 'Leyndell or Roundtable Hold', m12: 'underground region (Siofra, Ainsel, Nokron, Deeproot or Mohgwyn)', m13: 'Crumbling Farum Azula',
    m14: 'Academy of Raya Lucaria', m15: "Miquella's Haligtree / Elphael", m16: 'Volcano Manor', m18: 'Stranded Graveyard', m30: "catacombs or hero's grave", m31: 'cave', m32: 'mining tunnel',
    m34: 'divine tower', m35: 'Subterranean Shunning-Grounds area', m39: 'Ruin-Strewn Precipice' };
  const DIRS = ['E', 'NE', 'N', 'NW', 'W', 'SW', 'S', 'SE'];
  const nearest = (list, x, y, k) => list.map(g => [g, Math.hypot(g[0] - x, g[1] - y)]).sort((a, b) => a[1] - b[1]).slice(0, k);
  const where = (g, x, y) => `${Math.round(g[1])} m ${DIRS[Math.round(Math.atan2(g[0][1] - y, x - g[0][0]) / (Math.PI / 4) + 8) % 8]} of grace "${g[0][2]}"${g[0][3] ? ' (' + g[0][3] + ')' : ''}`;
  const rows = [];
  for (const g of groups.values()) {
    if (g.src === 2) continue; // enemy drops get a generated line in the page
    const gs = nearest(poi[g.master].graces, g.x, g.y, 2), b = nearest(poi[g.master].bosses, g.x, g.y, 1)[0];
    const pre = g.mapId.slice(0, 3);
    const row = { key: g.finalKey, map: MAPNAME[g.master], source: g.src === 0 ? 'world pickup (corpse, chest or lying on the ground)' : 'scripted reward (boss kill, quest step or event)',
      items: [...g.items.values()].map(e => items[e[0]][0] + (e[1] > 1 ? ' x' + e[1] : '')),
      setting: /^m6[01]/.test(g.mapId) ? 'open world' : 'interior map' + (AREA[pre] ? ': ' + AREA[pre] : ' (dungeon or legacy area)') };
    if (g.labels.size) row.labels = [...g.labels];
    if (g.approx) row.position = 'exact position unknown; only the surrounding map area is known';
    else { row.nearestGrace = where(gs[0], g.x, g.y); if (gs[1]) row.nextGrace = where(gs[1], g.x, g.y); }
    if (b && b[1] < 60) row.bossArena = b[0][2];
    row._sort = g.master + '|' + (gs[0]?.[0][3] ?? '') + '|' + (gs[0]?.[0][2] ?? '');
    rows.push(row);
  }
  rows.sort((a, b) => a._sort.localeCompare(b._sort)); rows.forEach(r => delete r._sort);
  const dir = path.join(ROOT, 'work/pins');
  fs.rmSync(dir, { recursive: true, force: true }); fs.mkdirSync(dir, { recursive: true });
  const N = 8, per = Math.ceil(rows.length / N);
  for (let n = 0; n < N; n++) fs.writeFileSync(path.join(dir, `in-${n + 1}.json`), JSON.stringify(rows.slice(n * per, (n + 1) * per), null, 1));
  // one row per NPC + item
  const pairs = new Map();
  for (const { n, items: its } of npcPins.values()) for (const e of its.values()) {
    const k = n.name + '|' + items[e[0]][0];
    if (!pairs.has(k)) pairs.set(k, { key: k, npc: n.name, item: items[e[0]][0], type: items[e[0]][4], how: e[3] === 1 ? 'sold or traded' : 'given as a reward or dropped', labels: new Set(), npcSeenNear: new Set() });
    const pr = pairs.get(k), gr = nearest(poi[n.master].graces, n.x, n.y, 1)[0];
    if (gr) pr.npcSeenNear.add(`"${gr[0][2]}"${gr[0][3] ? ' (' + gr[0][3] + ')' : ''}`);
  }
  for (const [ii, list] of facts) for (const f of list) if (f.who && f.l) pairs.get(f.who + '|' + items[ii][0])?.labels.add(f.l);
  const prs = [...pairs.values()].map(p => ({ ...p, labels: [...p.labels], npcSeenNear: [...p.npcSeenNear] }));
  fs.writeFileSync(path.join(dir, 'in-9.json'), JSON.stringify(prs, null, 1));
  console.log('pin facts:', rows.length, 'pins in', N, 'files of', per, '; npc+item pairs:', prs.length);
}

// ---- tiles + icons ----
const tiles = {};
for (const m of MASTERS) {
  const from = path.join(SRC_IMG, 'map-tiles', m, 'base'), to = path.join(ROOT, 'tiles', m);
  fs.rmSync(to, { recursive: true, force: true });
  fs.cpSync(from, to, { recursive: true });
  tiles[m] = [];
  for (const z of fs.readdirSync(to)) for (const y of fs.readdirSync(path.join(to, z))) for (const f of fs.readdirSync(path.join(to, z, y)))
    tiles[m].push(Number(z) * 10000 + Number(y) * 100 + parseInt(f, 10));
}
fs.rmSync(path.join(ROOT, 'icons'), { recursive: true, force: true });
fs.mkdirSync(path.join(ROOT, 'icons'), { recursive: true });
for (const i of usedIcons) fs.copyFileSync(path.join(iconDir, i + '.webp'), path.join(ROOT, 'icons', i + '.webp'));

// "where or how to get it" lines, written per item (see scripts/merge-where.mjs)
const whereFile = path.join(ROOT, 'data/where.json');
const WHERE = fs.existsSync(whereFile) ? JSON.parse(fs.readFileSync(whereFile, 'utf8')) : {};
let withWhere = 0;
for (const it of items) { it[7] = WHERE[CATS[it[1]][1] + '|' + it[0]] ?? ''; if (it[7]) withWhere++; }
console.log('items with a where line:', withWhere, '/', items.length);

// lines for one specific pin, and for one NPC + item (see scripts/merge-where.mjs)
const loadJson = f => fs.existsSync(path.join(ROOT, f)) ? JSON.parse(fs.readFileSync(path.join(ROOT, f), 'utf8')) : {};
const PIN_WHERE = loadJson('data/where-pins.json'), NPC_WHERE = loadJson('data/where-npc.json');
let pinLines = 0, npcLines = 0;
for (const list of Object.values(markers)) for (const m of list) {
  if (m[2] === 3) { for (const e of m[4]) { const t = NPC_WHERE[m[6] + '|' + items[e[0]][0]]; if (t) { e[4] = t; npcLines++; } } }
  else if (m[2] !== 2 && PIN_WHERE[m[3]]) { m[7] = PIN_WHERE[m[3]]; pinLines++; }
}
console.log('pins with their own line:', pinLines, '| NPC item lines:', npcLines);

const data = {
  size: 10496, maxNativeZoom: 6,
  maps: [['M00', 'Lands Between'], ['M01', 'Underground'], ['M10', 'Land of Shadow']],
  cats: CATS.map(c => ({ id: c[0], label: c[1], color: c[2] })),
  items, markers, poi, tiles,
};
fs.mkdirSync(path.join(ROOT, 'data'), { recursive: true });
fs.writeFileSync(path.join(ROOT, 'data/data.js'), 'window.ER_DATA=' + JSON.stringify(data) + ';\n');

console.log(stats, 'items', items.length, 'icons', usedIcons.size);
for (const m of MASTERS) console.log(m, 'pins', markers[m].length, 'by source', [0, 1, 2, 3].map(s => markers[m].filter(x => x[2] === s).length), 'approx', markers[m].filter(x => x[5]).length,
  'graces', poi[m].graces.length, 'bosses', poi[m].bosses.length, 'npcs', poi[m].npcs.length, 'tiles', tiles[m].length);
const cc = {}; for (const it of items) cc[CATS[it[1]][1]] = (cc[CATS[it[1]][1]] || 0) + 1; console.log(cc);
console.log('book items', items.filter(i => i[1] === catIdx.book).slice(0, 8).map(i => i[0] + ' (' + i[4] + ')'));
const unpl = {}; for (const p of PLACEMENTS) if (!project(p.mapId, p.x, p.z)) unpl[p.mapId] = (unpl[p.mapId] || 0) + 1; console.log('unplaced maps', unpl);
console.log('data.js', (fs.statSync(path.join(ROOT, 'data/data.js')).size / 1e6).toFixed(2), 'MB');
