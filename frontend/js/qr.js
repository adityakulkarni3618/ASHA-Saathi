// Pure-JS ISO 18004 QR Code Version 2-M (25x25, up to 26 ASCII bytes) generator.
// Zero external dependencies; renders offline scannable QR SVGs for ASHA Saathi cards.
const SIZE = 25;
const DATA_CW = 28;
const EC_CW = 16;

const EXP = new Uint8Array(512);
const LOG = new Uint8Array(256);
for (let i = 0, x = 1; i < 255; i++) {
  EXP[i] = EXP[i + 255] = x;
  LOG[x] = i;
  x = x & 0x80 ? (x << 1) ^ 0x11d : x << 1;
}

function gfMul(a, b) {
  return a && b ? EXP[LOG[a] + LOG[b]] : 0;
}

function rsGen(deg) {
  let g = [1];
  for (let i = 0; i < deg; i++) {
    const next = new Array(g.length + 1).fill(0);
    for (let j = 0; j < g.length; j++) {
      next[j] ^= g[j];
      next[j + 1] ^= gfMul(g[j], EXP[i]);
    }
    g = next;
  }
  return g;
}

function rsEc(data, deg) {
  const gen = rsGen(deg);
  const res = new Uint8Array(data.length + deg);
  res.set(data);
  for (let i = 0; i < data.length; i++) {
    const coef = res[i];
    if (coef !== 0) {
      for (let j = 0; j < gen.length; j++) res[i + j] ^= gfMul(gen[j], coef);
    }
  }
  return res.slice(data.length);
}

function makeBytes(text) {
  const bytes = new TextEncoder().encode(String(text).slice(0, 26));
  const bits = [];
  const push = (val, n) => { for (let i = n - 1; i >= 0; i--) bits.push((val >> i) & 1); };
  push(0b0100, 4); // byte mode
  push(bytes.length, 8);
  for (const b of bytes) push(b, 8);
  push(0, Math.min(4, DATA_CW * 8 - bits.length));
  while (bits.length % 8) bits.push(0);
  const cw = new Uint8Array(DATA_CW);
  for (let i = 0; i < bits.length; i += 8) {
    let v = 0;
    for (let b = 0; b < 8; b++) v = (v << 1) | bits[i + b];
    cw[i >> 3] = v;
  }
  for (let i = bits.length >> 3, k = 0; i < DATA_CW; i++, k++) cw[i] = k % 2 === 0 ? 0xec : 0x11;
  return cw;
}

function formatBits(mask) {
  const data = mask & 7; // EC level M = 00
  let d = data << 10;
  for (let i = 4; i >= 0; i--) if (d & (1 << (i + 10))) d ^= 0x537 << i;
  return ((data << 10) | d) ^ 0x5412;
}

const MASKS = [
  (r, c) => (r + c) % 2 === 0,
  (r) => r % 2 === 0,
  (_, c) => c % 3 === 0,
  (r, c) => (r + c) % 3 === 0,
  (r, c) => (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0,
  (r, c) => ((r * c) % 2) + ((r * c) % 3) === 0,
  (r, c) => (((r * c) % 2) + ((r * c) % 3)) % 2 === 0,
  (r, c) => (((r + c) % 2) + ((r * c) % 3)) % 2 === 0,
];

function buildMatrix(codewords, maskIdx) {
  const m = Array.from({ length: SIZE }, () => new Int8Array(SIZE).fill(-1));
  const fixed = Array.from({ length: SIZE }, () => new Uint8Array(SIZE));
  const set = (r, c, v) => { m[r][c] = v ? 1 : 0; fixed[r][c] = 1; };

  const finder = (r0, c0) => {
    for (let dr = -1; dr <= 7; dr++) {
      for (let dc = -1; dc <= 7; dc++) {
        const r = r0 + dr, c = c0 + dc;
        if (r < 0 || r >= SIZE || c < 0 || c >= SIZE) continue;
        const on = dr >= 0 && dr <= 6 && dc >= 0 && dc <= 6 && (dr === 0 || dr === 6 || dc === 0 || dc === 6 || (dr >= 2 && dr <= 4 && dc >= 2 && dc === 4) || (dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4));
        set(r, c, on);
      }
    }
  };
  finder(0, 0); finder(0, SIZE - 7); finder(SIZE - 7, 0);

  for (let dr = -2; dr <= 2; dr++) {
    for (let dc = -2; dc <= 2; dc++) {
      set(18 + dr, 18 + dc, Math.abs(dr) === 2 || Math.abs(dc) === 2 || (dr === 0 && dc === 0));
    }
  }
  for (let i = 8; i < SIZE - 8; i++) {
    if (!fixed[6][i]) set(6, i, i % 2 === 0);
    if (!fixed[i][6]) set(i, 6, i % 2 === 0);
  }
  set(17, 8, 1);

  const fmt = formatBits(maskIdx);
  for (let i = 0; i < 15; i++) {
    const bit = (fmt >> i) & 1;
    if (i < 6) set(8, i, bit);
    else if (i < 8) set(8, i + 1, bit);
    else set(14 - i, 8, bit);
    if (i < 8) set(SIZE - 1 - i, 8, bit);
    else set(8, SIZE - 15 + i, bit);
  }
  set(8, 7, (fmt >> 6) & 1);
  set(8, 8, (fmt >> 7) & 1);
  set(7, 8, (fmt >> 8) & 1);

  const bits = [];
  for (const b of codewords) for (let i = 7; i >= 0; i--) bits.push((b >> i) & 1);
  while (bits.length < 359) bits.push(0);

  let bi = 0, dir = -1;
  for (let col = SIZE - 1; col > 0; col -= 2) {
    if (col === 6) col--;
    for (let k = 0; k < SIZE; k++) {
      const r = dir === -1 ? SIZE - 1 - k : k;
      for (let dc = 0; dc < 2; dc++) {
        const c = col - dc;
        if (!fixed[r][c]) {
          const bit = bits[bi++] || 0;
          m[r][c] = MASKS[maskIdx](r, c) ? bit ^ 1 : bit;
        }
      }
    }
    dir *= -1;
  }
  return m;
}

function penalty(m) {
  let score = 0;
  for (let r = 0; r < SIZE; r++) {
    let run = 1;
    for (let c = 1; c < SIZE; c++) {
      if (m[r][c] === m[r][c - 1]) { run++; if (run === 5) score += 3; else if (run > 5) score++; } else run = 1;
    }
  }
  for (let c = 0; c < SIZE; c++) {
    let run = 1;
    for (let r = 1; r < SIZE; r++) {
      if (m[r][c] === m[r - 1][c]) { run++; if (run === 5) score += 3; else if (run > 5) score++; } else run = 1;
    }
  }
  return score;
}

export function encodeQr(text) {
  const data = makeBytes(text);
  const ec = rsEc(data, EC_CW);
  const all = new Uint8Array(DATA_CW + EC_CW);
  all.set(data); all.set(ec, DATA_CW);
  let best = null, bestScore = Infinity;
  for (let mask = 0; mask < 8; mask++) {
    const m = buildMatrix(all, mask);
    const p = penalty(m);
    if (p < bestScore) { bestScore = p; best = m; }
  }
  return best;
}

export function qrSvg(text, size = 116) {
  const NS = "http://www.w3.org/2000/svg";
  const m = encodeQr(text);
  const margin = 2;
  const total = SIZE + margin * 2;
  const s = document.createElementNS(NS, "svg");
  s.setAttribute("viewBox", `0 0 ${total} ${total}`);
  s.setAttribute("width", String(size));
  s.setAttribute("height", String(size));
  s.setAttribute("role", "img");
  s.setAttribute("aria-label", `QR ${text}`);
  const bg = document.createElementNS(NS, "rect");
  bg.setAttribute("width", String(total)); bg.setAttribute("height", String(total)); bg.setAttribute("fill", "#fff");
  s.append(bg);
  let d = "";
  for (let r = 0; r < SIZE; r++) {
    for (let c = 0; c < SIZE; c++) {
      if (m[r][c] === 1) d += `M${c + margin},${r + margin}h1v1h-1z`;
    }
  }
  const path = document.createElementNS(NS, "path");
  path.setAttribute("d", d);
  path.setAttribute("fill", "#15222b");
  s.append(path);
  return s;
}
