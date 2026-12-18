// Numeric helpers shared by scrapers and the analysis engine.

function parseNum(v) {
  if (v === null || v === undefined) return null;
  if (typeof v === 'number') return Number.isFinite(v) ? v : null;
  const s = String(v).replace(/[₹,%\s]|Cr\.?/g, '').replace(/&nbsp;/g, '').trim();
  if (s === '' || s === '-' || s === '--') return null;
  const n = parseFloat(s);
  return Number.isFinite(n) ? n : null;
}

const clean = (s) => String(s || '').replace(/ /g, ' ').replace(/\s+/g, ' ').trim();

const last = (arr, k = 1) => (Array.isArray(arr) && arr.length >= k ? arr[arr.length - k] : null);

const valid = (arr) => (arr || []).filter((x) => x !== null && x !== undefined && Number.isFinite(x));

const avg = (arr) => {
  const v = valid(arr);
  return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
};

const stdev = (arr) => {
  const v = valid(arr);
  if (v.length < 2) return null;
  const m = avg(v);
  return Math.sqrt(v.reduce((a, b) => a + (b - m) ** 2, 0) / (v.length - 1));
};

// Compound annual growth between first and last of `years` periods back.
function cagr(series, years) {
  const v = series || [];
  if (v.length < years + 1) return null;
  const end = v[v.length - 1];
  const start = v[v.length - 1 - years];
  if (start === null || end === null || start <= 0 || end <= 0) return null;
  return (end / start) ** (1 / years) - 1;
}

const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));

const round = (x, d = 2) => (x === null || x === undefined || !Number.isFinite(x) ? null : Math.round(x * 10 ** d) / 10 ** d);

const pct = (x, d = 1) => (x === null || x === undefined ? null : round(x * 100, d));

// Map a value linearly onto 0..100 between `bad` and `good` (works with bad > good too).
function scale(x, bad, good) {
  if (x === null || x === undefined || !Number.isFinite(x)) return null;
  const t = (x - bad) / (good - bad);
  return clamp(t * 100, 0, 100);
}

module.exports = { parseNum, clean, last, valid, avg, stdev, cagr, clamp, round, pct, scale };
