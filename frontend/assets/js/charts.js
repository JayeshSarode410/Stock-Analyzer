// Chart helpers around Chart.js and TradingView Lightweight Charts (both served locally from /vendor).
const Charts = (() => {
  // Ember theme: amber is the main series, warm ivory the second; green / red stay for gains and losses
  const GREEN = '#f5a524'; const GREEN_L = 'rgba(245,165,36,.16)'; const NAVY = '#cfc8bf';
  const AMBER = '#e9c46a'; const RED = '#f06a6a'; const BLUE = '#7aa7ff'; const GREY = '#8c857d';
  const UP = '#3fcb7e'; const GRID = 'rgba(255,255,255,.06)';
  const registry = new Map();

  if (window.Chart) {
    Chart.defaults.font.family = 'Manrope, "Segoe UI", system-ui, sans-serif';
    Chart.defaults.color = '#8c857d';
    Chart.defaults.borderColor = GRID;
    Chart.defaults.plugins.legend.labels.usePointStyle = true;
    Object.assign(Chart.defaults.plugins.tooltip, { backgroundColor: '#34302c', titleColor: '#f4f1ec', bodyColor: '#cfc8bf',
      borderColor: 'rgba(255,255,255,.12)', borderWidth: 1, padding: 10, cornerRadius: 10, displayColors: true, boxPadding: 4 });
    Chart.defaults.plugins.legend.labels.boxWidth = 12;
    Chart.defaults.maintainAspectRatio = false;
  }

  function make(canvas, config) {
    if (!window.Chart || !canvas) return null;
    if (registry.has(canvas)) registry.get(canvas).destroy();
    const c = new Chart(canvas, config);
    registry.set(canvas, c);
    return c;
  }

  const fmt = (v) => (Math.abs(v) >= 1000 ? v.toLocaleString('en-IN', { maximumFractionDigits: 0 }) : +v.toFixed(2));

  // bars (left axis) + optional % line (right axis)
  function barLine(canvas, labels, bars, line, { barLabel = '', lineLabel = '', estFrom = null } = {}) {
    const colors = labels.map((_, i) => (estFrom !== null && i >= estFrom ? 'rgba(245,165,36,.4)' : GREEN));
    const datasets = [{ type: 'bar', label: barLabel, data: bars, backgroundColor: colors, borderRadius: 4, yAxisID: 'y' }];
    if (line) datasets.push({ type: 'line', label: lineLabel, data: line.map((v) => (v == null ? null : v * 100)), borderColor: NAVY, backgroundColor: NAVY, tension: .3, yAxisID: 'y1', pointRadius: 3 });
    return make(canvas, { data: { labels, datasets }, options: {
      interaction: { mode: 'index', intersect: false },
      scales: { y: { ticks: { callback: fmt }, grid: { color: GRID } },
        y1: { display: !!line, position: 'right', grid: { display: false }, ticks: { callback: (v) => `${v}%` } }, x: { grid: { display: false } } },
      plugins: { tooltip: { callbacks: { label: (ctx) => `${ctx.dataset.label}: ${ctx.dataset.yAxisID === 'y1' ? `${ctx.parsed.y?.toFixed(1)}%` : fmt(ctx.parsed.y)}` } } } } });
  }

  function lines(canvas, labels, series, { pctAxis = false, band = null } = {}) {
    const palette = [GREEN, NAVY, AMBER, RED, BLUE, GREY];
    const datasets = series.map((s, i) => ({ type: 'line', label: s.label, data: s.data, borderColor: s.color || palette[i % palette.length],
      backgroundColor: s.color || palette[i % palette.length], borderDash: s.dash || [], tension: .25, pointRadius: 2, spanGaps: true, fill: false }));
    if (band) {
      datasets.push({ label: band.label + ' (high)', data: band.high, borderColor: 'transparent', backgroundColor: GREEN_L, pointRadius: 0, fill: '+1' });
      datasets.push({ label: band.label + ' (low)', data: band.low, borderColor: 'transparent', backgroundColor: GREEN_L, pointRadius: 0, fill: false });
    }
    return make(canvas, { type: 'line', data: { labels, datasets }, options: {
      interaction: { mode: 'index', intersect: false },
      plugins: { legend: { labels: { filter: (it) => !/\((high|low)\)/.test(it.text) } } },
      scales: { y: { ticks: { callback: (v) => (pctAxis ? `${(v * 100).toFixed(0)}%` : fmt(v)) }, grid: { color: GRID } }, x: { grid: { display: false } } } } });
  }

  function hbar(canvas, labels, values, { colors = null, ref = null, refLabel = '' } = {}) {
    const ds = [{ label: 'Value', data: values, backgroundColor: colors || GREEN, borderRadius: 4 }];
    return make(canvas, { type: 'bar', data: { labels, datasets: ds }, options: { indexAxis: 'y',
      plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => fmt(c.parsed.x) } } },
      scales: { x: { beginAtZero: true, suggestedMax: ref != null ? ref * 1.08 : undefined, ticks: { callback: fmt }, grid: { color: GRID } }, y: { grid: { display: false } } } },
      plugins: ref != null ? [vLine(ref, refLabel)] : [] });
  }

  function vLine(x, label) {
    return { id: 'vline', afterDatasetsDraw(chart) {
      const xs = chart.scales.x; const { top, bottom } = chart.chartArea; const px = xs.getPixelForValue(x);
      const g = chart.ctx; g.save(); g.strokeStyle = RED; g.setLineDash([5, 4]); g.lineWidth = 2;
      g.beginPath(); g.moveTo(px, top); g.lineTo(px, bottom); g.stroke();
      g.fillStyle = RED; g.font = '600 11px Manrope, sans-serif'; g.fillText(label, Math.min(px + 4, chart.chartArea.right - 70), top + 12); g.restore(); } };
  }

  function histogram(canvas, edges, counts, price) {
    const mids = counts.map((_, i) => (edges[i] + edges[i + 1]) / 2);
    return make(canvas, { type: 'bar', data: { labels: mids.map((m) => fmt(edges[edges.length - 1] > 50 ? Math.round(m) : m)),
      datasets: [{ label: 'Simulations', data: counts, backgroundColor: mids.map((m) => (price && m < price ? 'rgba(240,106,106,.6)' : 'rgba(63,203,126,.7)')), borderRadius: 2, barPercentage: 1, categoryPercentage: 1 }] },
      options: { plugins: { legend: { display: false } }, scales: { x: { ticks: { maxTicksLimit: 8 }, grid: { display: false } }, y: { grid: { color: GRID } } } } });
  }

  function radar(canvas, labels, values) {
    return make(canvas, { type: 'radar', data: { labels, datasets: [{ label: 'Score', data: values, borderColor: GREEN, backgroundColor: GREEN_L, pointBackgroundColor: GREEN }] },
      options: { plugins: { legend: { display: false } }, scales: { r: { min: 0, max: 100, ticks: { stepSize: 25, display: false }, grid: { color: GRID }, angleLines: { color: GRID }, pointLabels: { color: '#cfc8bf' } } } } });
  }

  function stacked(canvas, labels, series) {
    const palette = [GREEN, NAVY, BLUE, AMBER, GREY];
    return make(canvas, { type: 'bar', data: { labels, datasets: series.map((s, i) => ({ label: s.label, data: s.data, backgroundColor: palette[i % palette.length] })) },
      options: { scales: { x: { stacked: true, grid: { display: false } }, y: { stacked: true, max: 100, ticks: { callback: (v) => `${v}%` } } } } });
  }

  function price(container, history) {
    if (!window.LightweightCharts || !container || !history || !history.length) return null;
    container.innerHTML = '';
    const chart = LightweightCharts.createChart(container, { height: 300, layout: { background: { color: 'transparent' }, textColor: '#8c857d', fontFamily: 'Manrope, sans-serif' },
      grid: { vertLines: { color: 'rgba(255,255,255,.04)' }, horzLines: { color: 'rgba(255,255,255,.05)' } }, rightPriceScale: { borderColor: 'rgba(255,255,255,.08)' },
      timeScale: { borderColor: 'rgba(255,255,255,.08)', minBarSpacing: 0.05 }, crosshair: { vertLine: { color: 'rgba(245,165,36,.5)', labelBackgroundColor: '#34302c' }, horzLine: { color: 'rgba(245,165,36,.5)', labelBackgroundColor: '#34302c' } } });
    const s = chart.addAreaSeries({ lineColor: GREEN, topColor: 'rgba(245,165,36,.32)', bottomColor: 'rgba(245,165,36,0)', lineWidth: 2 });
    s.setData(history.map((r) => ({ time: r.date, value: r.adj_close })));
    const data = history.map((r) => r.adj_close);
    const ma = (n) => history.map((r, i) => (i >= n - 1 ? { time: r.date, value: data.slice(i - n + 1, i + 1).reduce((a, b) => a + b, 0) / n } : null)).filter(Boolean);
    chart.addLineSeries({ color: NAVY, lineWidth: 1, priceLineVisible: false, lastValueVisible: false }).setData(ma(200));
    chart.addLineSeries({ color: AMBER, lineWidth: 1, priceLineVisible: false, lastValueVisible: false }).setData(ma(50));
    // show from a date to the last price; the averages are still worked out from the full history
    let from = history[0].date;
    const apply = () => chart.timeScale().setVisibleRange({ from, to: history[history.length - 1].date });
    const showFrom = (date) => { from = (history.find((r) => r.date >= date) || history[0]).date; apply(); };
    new ResizeObserver(() => { chart.applyOptions({ width: container.clientWidth, height: container.clientHeight }); apply(); }).observe(container);
    return { showFrom };
  }

  // delivered shares per day, coloured by the day's price direction, with their 20-day average on the same axis
  function delivery(canvas, rows) {
    const qty = rows.map((r) => r.deliv_qty);
    const avg = qty.map((_, i) => (i < 19 ? null : qty.slice(i - 19, i + 1).reduce((a, b) => a + b, 0) / 20));
    const up = rows.map((r, i) => i === 0 || r.close >= rows[i - 1].close);
    const short = (v) => (v >= 1e7 ? `${+(v / 1e7).toFixed(2)} cr` : v >= 1e5 ? `${+(v / 1e5).toFixed(1)} lakh` : fmt(v));
    const label = (d) => new Date(`${d}T00:00:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
    return make(canvas, { data: { labels: rows.map((r) => label(r.date)), datasets: [
      { type: 'line', label: '20-day average', data: avg, borderColor: GREEN, backgroundColor: GREEN, borderWidth: 2, pointRadius: 0, tension: .2 },
      { type: 'bar', label: 'Price up', data: qty.map((v, i) => (up[i] ? v : null)), backgroundColor: UP, borderRadius: 2, stack: 'd' },
      { type: 'bar', label: 'Price down', data: qty.map((v, i) => (up[i] ? null : v)), backgroundColor: RED, borderRadius: 2, stack: 'd' }] },
    options: { interaction: { mode: 'index', intersect: false },
      plugins: { tooltip: { filter: (c) => c.parsed.y != null, callbacks: {
        label: (c) => `${c.datasetIndex ? 'Delivered' : c.dataset.label}: ${short(c.parsed.y)}`,
        afterBody: (c) => { const r = rows[c[0].dataIndex]; return [`${r.deliv_pct.toFixed(0)}% of traded shares`, `Close ₹${fmt(r.close)}`]; } } } },
      scales: { x: { stacked: true, grid: { display: false }, ticks: { maxTicksLimit: 10, maxRotation: 0 } },
        y: { beginAtZero: true, grid: { color: GRID }, ticks: { callback: short } } } } });
  }

  return { delivery, barLine, lines, hbar, histogram, radar, stacked, price, colors: { GREEN, NAVY, AMBER, RED, BLUE, GREY, UP, ACCENT: GREEN } };
})();
