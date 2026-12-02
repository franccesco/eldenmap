// Reads the extractor's generated .ts data files as data (no code execution).
import fs from 'node:fs';
import path from 'node:path';
export const GEN = path.resolve(import.meta.dirname, '../vendor-src/elden-ring-compass/packages/data/src/generated');
export function loadAll(file) {
  const src = fs.readFileSync(path.join(GEN, file), 'utf8');
  const out = {};
  const re = /export const (\w+)[^=\n]*=\s*/g;
  let m;
  while ((m = re.exec(src))) {
    const start = re.lastIndex;
    let val;
    if (src.startsWith('JSON.parse(', start)) {
      const s = start + 'JSON.parse('.length;
      // string literal ends at `");` followed by newline/EOF
      let e = src.indexOf('");\n', s); if (e < 0) e = src.lastIndexOf('")');
      val = JSON.parse(JSON.parse(src.slice(s, e + 1)));
    } else if (src[start] === '[' || src[start] === '{') {
      const close = src[start] === '[' ? '\n];' : '\n};';
      let e = src.indexOf(close, start);
      const raw = src.slice(start, e + 2).replace(/,\s*([\]}])$/, '$1');
      try { val = JSON.parse(raw); } catch (err) { console.warn('skip', file, m[1], err.message.slice(0, 80)); }
    }
    if (val !== undefined) out[m[1]] = val;
  }
  return out;
}
