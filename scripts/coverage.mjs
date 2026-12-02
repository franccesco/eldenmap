// Reports how many obtainable base items have at least one pin.
import fs from 'node:fs';
import { loadAll } from './load.mjs';
const s = fs.readFileSync(new URL('../data/data.js', import.meta.url), 'utf8'); const D = JSON.parse(s.slice(s.indexOf('=') + 1, s.lastIndexOf(';')));
const have = new Set(D.items.map(i => i[0]));
const T = { Weapons: loadAll('weapons.ts').WEAPONS.filter(w => w.id % 10000 === 0), Armor: loadAll('armor.ts').ARMOR.filter(a => !/\(Altered\)/.test(a.name)), Talismans: loadAll('talismans.ts').TALISMANS, 'Ashes of War': loadAll('ashes-of-war.ts').ASHES_OF_WAR,
  Sorceries: loadAll('goods.ts').GOODS.filter(g => g.category === 'Sorcery'), Incantations: loadAll('goods.ts').GOODS.filter(g => g.category === 'Incantation'), 'Spirit Ashes': loadAll('goods.ts').GOODS.filter(g => g.category === 'Spirit Ash' && !/\+\s*\d+\s*$/.test(g.name)) };
for (const [k, list] of Object.entries(T)) for (const dlc of [false, true]) {
  const names = [...new Set(list.filter(i => i.name && !/ERROR|dummy|^Unarmed$|No Skill/i.test(i.name) && !!i.isDlc === dlc).map(i => i.name))];
  const miss = names.filter(n => !have.has(n));
  console.log(k.padEnd(13), dlc ? 'DLC ' : 'base', `${names.length - miss.length}/${names.length}`, 'missing e.g.', miss.slice(0, 6).join(', '));
}
