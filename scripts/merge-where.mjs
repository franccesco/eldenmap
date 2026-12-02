// Merges the description writers' output (work/where/out-N.json) into data/where.json,
// keyed by "category|item name" so it survives rebuilds. Run: node scripts/merge-where.mjs
import fs from 'node:fs';
import path from 'node:path';
const ROOT = path.resolve(import.meta.dirname, '..');
const dir = path.join(ROOT, 'work/where');
const file = path.join(ROOT, 'data/where.json');
const where = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')) : {};
let added = 0, missing = 0, odd = [];
for (const f of fs.readdirSync(dir).filter(f => /^in-\d+\.json$/.test(f))) {
  const input = JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8'));
  const outFile = path.join(dir, f.replace('in-', 'out-'));
  if (!fs.existsSync(outFile)) { console.log('no output for', f); missing += input.length; continue; }
  const out = JSON.parse(fs.readFileSync(outFile, 'utf8'));
  for (const it of input) {
    const t = out[String(it.i)];
    if (typeof t !== 'string' || !t.trim()) { missing++; continue; }
    const words = t.trim().split(/\s+/).length;
    if (words < 6 || words > 60) odd.push(`${it.name}: ${words} words`);
    where[it.cat + '|' + it.name] = t.trim();
    added++;
  }
}
fs.writeFileSync(file, JSON.stringify(where, null, 1) + '\n');
console.log({ added, missing, total: Object.keys(where).length, oddLength: odd.length }, odd.slice(0, 10));
