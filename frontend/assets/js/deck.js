// PowerPoint (.pptx) export of the research, built in the browser with PptxGenJS (served from /vendor).
const Deck = (() => {
  // Ember theme: charcoal headings and title slides, amber accent; 'green' is the accent slot, 'pos' marks gains / good scores
  const C = { green: 'D9901A', greenL: 'FDF1DC', navy: '1C1A18', red: 'D9443B', redL: 'FDECEA', amber: 'C9A227', amberL: 'FBF5E1',
    blue: '2F6FDB', grey: '8C857D', ink: '34302C', line: 'E7E2DA', light: 'F7F5F1', white: 'FFFFFF', pos: '2E9E62' };
  const FONT = 'Calibri';
  const ok = (x) => typeof x === 'number' && Number.isFinite(x);
  const n = (x, d = 0) => (ok(x) ? x.toLocaleString('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d }) : '–');
  const p = (x, d = 1, sign = false) => (ok(x) ? `${sign && x > 0 ? '+' : ''}${(x * 100).toFixed(d)}%` : '–');
  const cur = (d) => (d.currency === 'INR' ? '₹' : '$');
  const unit = (d) => (d.currency === 'INR' ? '₹ crore' : '$ million');
  // Full sentences: "Title - detail" becomes "Title: detail.", first letter capitalised, closing full stop added.
  const sentence = (t) => {
    let x = String(t ?? '').replace(/\s+/g, ' ').trim().replace(/\s+-\s+/, ': ');
    if (!x) return x;
    x = x[0].toUpperCase() + x.slice(1);
    return /[.!?"'’]$/.test(x) ? x : `${x}.`;
  };
  // Estimated height (inches) of wrapped text in a box: Calibri averages ~0.5 em per character.
  function textHeight(items, w, pt, bullet = true) {
    const cpl = Math.max(8, Math.floor((w - (bullet ? 0.3 : 0.12)) / (pt * 0.5 / 72)));
    const lines = items.reduce((acc, t) => acc + Math.max(1, Math.ceil(String(t).length / cpl)), 0);
    return lines * pt * 1.22 / 72 + items.length * (bullet ? 5 : 0) / 72 + 0.12;
  }
  function fitPt(items, w, h, maxPt, minPt, bullet = true) {
    for (let pt = maxPt; pt >= minPt; pt -= 0.5) if (textHeight(items, w, pt, bullet) <= h) return pt;
    return null;
  }
  const scoreFill = (s) => (!ok(s) ? C.white : s >= 70 ? C.greenL : s >= 50 ? C.amberL : C.redL);
  const scoreColor = (s) => (!ok(s) ? C.ink : s >= 70 ? C.pos : s >= 50 ? C.amber : C.red);
  const signColor = (x) => (!ok(x) ? C.ink : x >= 0 ? C.pos : C.red);
  const fv = (x) => (typeof x === 'number' ? (Math.abs(x) < 1 ? n(x, 2) : n(x, 1)) : String(x ?? '–'));
  const AX = { titleFontFace: FONT, catAxisLabelFontFace: FONT, valAxisLabelFontFace: FONT, legendFontFace: FONT, dataLabelFontFace: FONT };
  const today = () => new Date().toISOString().slice(0, 10);
  const DISCLAIMER = 'Personal research tool. Figures are model estimates from public data and your inputs — not investment advice or a recommendation to buy or sell.';

  function newDeck(title) {
    if (!window.PptxGenJS) throw new Error('Slide library failed to load — refresh the page and try again.');
    const pptx = new PptxGenJS();
    pptx.layout = 'LAYOUT_WIDE'; // 13.33 x 7.5 in
    pptx.title = title;
    pptx.company = 'Stock Analyzer';
    pptx.theme = { headFontFace: FONT, bodyFontFace: FONT };
    pptx.defineSlideMaster({
      title: 'CONTENT', background: { color: C.white },
      objects: [
        { rect: { x: 0, y: 0, w: 13.333, h: 0.1, fill: { color: C.green } } },
        { line: { x: 0.5, y: 7.0, w: 12.333, h: 0, line: { color: C.line, width: 0.75 } } },
        { text: { text: 'Stock Analyzer · research prioritisation only, not investment advice', options: { x: 0.5, y: 7.05, w: 9, h: 0.3, fontFace: FONT, fontSize: 8, color: C.grey } } },
      ],
      slideNumber: { x: 12.3, y: 7.05, w: 0.6, h: 0.3, fontFace: FONT, fontSize: 8, color: C.grey, align: 'right' },
    });
    return pptx;
  }

  // ---------------------------------------------------------------- primitives
  function heading(s, title, sub) {
    para(s, title, { x: 0.5, y: 0.28, w: 12.3, h: 0.6, fontSize: 24, bold: true, color: C.navy, valign: 'middle' }, 16);
    if (sub) s.addText(sub, { x: 0.5, y: 0.85, w: 12.3, h: 0.35, fontFace: FONT, fontSize: 12, color: C.grey });
  }
  function label(s, text, x, y, w, color = C.green) {
    s.addText(text.toUpperCase(), { x, y, w, h: 0.3, fontFace: FONT, fontSize: 10, bold: true, color, charSpacing: 1 });
  }
  // Complete-sentence bullets sized to fit the box. Items that cannot fit even at minPt are returned (never cut).
  function bullets(s, items, o, minPt = 8.5) {
    const list = (items || []).filter(Boolean).map(sentence);
    const maxPt = o.fontSize || 11;
    if (!list.length) { s.addText('None flagged.', { ...o, fontFace: FONT, fontSize: maxPt, color: C.grey, valign: 'top' }); return []; }
    let keep = list.slice();
    while (keep.length > 1 && fitPt(keep, o.w, o.h, maxPt, minPt) === null) keep = keep.slice(0, -1);
    const pt = fitPt(keep, o.w, o.h, maxPt, minPt) ?? minPt;
    s.addText(keep.map((t) => ({ text: t, options: { bullet: { indent: 12 }, breakLine: true } })),
      { fontFace: FONT, color: C.ink, valign: 'top', paraSpaceAfter: 5, ...o, fontSize: pt });
    return list.slice(keep.length);
  }
  // A paragraph sized to fit its box (full text, no shrink-on-open dependency).
  function para(s, text, o, minPt = 8) {
    const t = String(text ?? '');
    const pt = fitPt([t], o.w, o.h, o.fontSize || 12, minPt, false) ?? minPt;
    s.addText(t, { fontFace: FONT, color: C.ink, valign: 'top', ...o, fontSize: pt });
  }
  // Table rows that fit a height budget, estimated from wrapped cell text; the rest are returned.
  function fitRows(rows, colW, pt, budget) {
    const cpl = colW.map((w) => Math.max(4, Math.floor((w - 0.1) / (pt * 0.5 / 72))));
    const out = []; let used = 0;
    for (const r of rows) {
      const lines = Math.max(...r.map((c, i) => Math.max(1, Math.ceil(String(c.text ?? c).length / cpl[i]))));
      const h = lines * pt * 1.22 / 72 + 0.1;
      if (out.length && used + h > budget) break;
      out.push(r); used += h;
    }
    return out;
  }
  function kpi(s, x, y, w, h, title, value, color = C.navy, sub = '') {
    s.addShape('roundRect', { x, y, w, h, fill: { color: C.light }, line: { color: C.line, width: 0.75 }, rectRadius: 0.08 });
    s.addText(title, { x: x + 0.12, y: y + 0.06, w: w - 0.24, h: 0.28, fontFace: FONT, fontSize: 9, color: C.grey });
    s.addText(String(value), { x: x + 0.12, y: y + 0.3, w: w - 0.24, h: h - (sub ? 0.62 : 0.38), fontFace: FONT, fontSize: 18, bold: true, color, fit: 'shrink', valign: 'middle' });
    if (sub) s.addText(sub, { x: x + 0.12, y: y + h - 0.32, w: w - 0.24, h: 0.26, fontFace: FONT, fontSize: 8, color: C.grey, fit: 'shrink' });
  }
  const th = (t, o = {}) => ({ text: String(t), options: { bold: true, color: C.white, fill: { color: C.navy }, ...o } });
  const td = (t, o = {}) => ({ text: String(t ?? '–'), options: o });
  function table(s, rows, o) {
    s.addTable(rows, { fontFace: FONT, fontSize: 10, color: C.ink, border: { type: 'solid', pt: 0.5, color: C.line }, valign: 'middle',
      margin: 0.05, autoPage: false, ...o });
  }
  const notes = (s, lines) => s.addNotes(lines.filter(Boolean).join('\n'));

  // ---------------------------------------------------------------- per-company slides
  function companySlides(pptx, d) {
    const v = d.valuation; const fc = d.forecast; const f = d.financials; const sm = d.summary; const r = d.ranking || {};
    const sub = [d.company_id, d.sector, r.rank ? `rank #${r.rank}` : '', ok(r.weight) ? `illustrative weight ${p(r.weight, 0)}` : ''].filter(Boolean).join(' · ');
    const src = `Data as of ${String(d.as_of || '').slice(0, 10)} · sources: ${d.sources.join(', ')}`;

    // A. snapshot & verdict
    let s = pptx.addSlide({ masterName: 'CONTENT' });
    heading(s, d.name, sub);
    label(s, 'Committee view', 0.5, 1.35, 7.6);
    para(s, sm.narrative || sm.committee || '', { x: 0.5, y: 1.65, w: 7.6, h: 1.15, fontSize: 12 }, 9);
    label(s, r.reasons?.length ? 'Why it made the shortlist' : 'Key points', 0.5, 2.85, 7.6);
    bullets(s, r.reasons?.length ? r.reasons : d.thesis.bull.slice(0, 3), { x: 0.5, y: 3.15, w: 7.6, h: 1.1, fontSize: 11 });
    label(s, 'Financial health', 0.5, 4.35, 7.6);
    table(s, [
      [th('ROCE 5y'), th('ROE 5y'), th('Op. margin'), th('Debt / equity')],
      [td(p(f.roce_5y, 0)), td(p(f.roe_5y, 0)), td(p(f.opm_latest, 1)), td(n(f.debt_to_equity, 2))],
      [th('CFO / EBITDA 5y'), th('Interest cover'), th('Sales CAGR 5y'), th('Profit CAGR 5y')],
      [td(p(f.cfo_to_ebitda_5y, 0)), td(ok(f.interest_coverage) ? `${n(f.interest_coverage, 1)}×` : '–'), td(p(f.sales_cagr?.['5y'], 1)), td(p(f.profit_cagr?.['5y'], 1))],
    ], { x: 0.5, y: 4.65, w: 7.6, colW: [1.9, 1.9, 1.9, 1.9], fontSize: 10, align: 'center', rowH: 0.3 });
    if (d.hard_warnings.length) para(s, `Hard warnings: ${d.hard_warnings.join('; ')}.`, { x: 0.5, y: 6.0, w: 7.6, h: 0.85, fontSize: 10, color: C.red, bold: true }, 8);
    const kx = 8.45; const kw = 2.15; const kh = 0.95;
    kpi(s, kx, 1.35, kw, kh, 'Price', `${cur(d)}${n(d.market.price, 0)}`, C.navy, `52w ${n(d.market.low_52w, 0)}–${n(d.market.high_52w, 0)}`);
    kpi(s, kx + kw + 0.2, 1.35, kw, kh, `Market cap (${unit(d)})`, n(d.market.market_cap, 0));
    kpi(s, kx, 2.4, kw, kh, 'Overall score', n(sm.overall, 0), scoreColor(sm.overall), `priority ${sm.research_priority || '–'}`);
    kpi(s, kx + kw + 0.2, 2.4, kw, kh, 'Margin of safety', p(v.margin_of_safety, 0, true), signColor(v.margin_of_safety), `base value ${cur(d)}${n(v.base, 0)}`);
    s.addChart(pptx.ChartType.bar, [{ name: 'Score', labels: d.scorecard.map((x) => x.label.replace(' (higher = safer)', '')), values: d.scorecard.map((x) => (ok(x.score) ? Math.round(x.score) : 0)) }], {
      x: kx - 0.1, y: 3.45, w: 4.6, h: 3.45, barDir: 'bar', chartColors: d.scorecard.map((x) => scoreColor(x.score)), valAxisMinVal: 0, valAxisMaxVal: 100,
      valAxisHidden: true, valGridLine: { style: 'none' }, catAxisOrientation: 'maxMin', catAxisLabelFontSize: 10, catAxisLabelFontFace: FONT,
      showValue: true, dataLabelFontSize: 9, dataLabelColor: C.ink, barGapWidthPct: 60, ...AX, showTitle: true, title: 'Factor scores (0–100)', titleFontSize: 11, titleColor: C.navy });
    notes(s, [d.about ? `About: ${d.about}` : '', src]);

    // B. growth outlook
    s = pptx.addSlide({ masterName: 'CONTENT' });
    heading(s, `${d.name} — 5-year growth outlook`, `${unit(d)} · ${d.basis || ''} figures · reported years then base-case forecast`);
    const hy = (fc.history?.years || []).slice(-3); const hs = (fc.history?.sales || []).slice(-3); const fy = fc.years || [];
    const bs = fc.base.sales || [];
    s.addChart(pptx.ChartType.bar, [
      { name: 'Reported', labels: hy.concat(fy), values: hs.map((x) => x || 0).concat(fy.map(() => 0)) },
      { name: 'Base forecast', labels: hy.concat(fy), values: hy.map(() => 0).concat(bs.map((x) => x || 0)) },
    ], { x: 0.4, y: 1.3, w: 6.3, h: 3.3, barDir: 'col', barGrouping: 'stacked', chartColors: [C.navy, C.green], showLegend: true, legendPos: 'b', legendFontSize: 9,
      valAxisLabelFontSize: 9, catAxisLabelFontSize: 9, valGridLine: { color: C.line, size: 0.5 }, valAxisLabelFormatCode: '#,##0',
      ...AX, showTitle: true, title: 'Revenue', titleFontSize: 11, titleColor: C.navy, barGapWidthPct: 40 });
    s.addChart(pptx.ChartType.line, ['bear', 'base', 'bull'].map((k) => ({ name: k[0].toUpperCase() + k.slice(1), labels: fy, values: (fc[k].eps || []).map((x) => x || 0) })),
      { x: 6.9, y: 1.3, w: 6.0, h: 3.3, chartColors: [C.red, C.green, C.pos], lineSize: 2, lineDataSymbolSize: 5, showLegend: true, legendPos: 'b', legendFontSize: 9,
        valAxisLabelFontSize: 9, catAxisLabelFontSize: 9, valGridLine: { color: C.line, size: 0.5 }, valAxisLabelFormatCode: '#,##0',
        ...AX, showTitle: true, title: 'EPS by scenario', titleFontSize: 11, titleColor: C.navy });
    const cg = (k) => ['bear', 'base', 'bull'].map((sc) => td(p(fc[sc].cagr_5y[k], 1), { align: 'center', bold: sc === 'base' }));
    table(s, [[th('5-year CAGR'), th('Bear', { align: 'center' }), th('Base', { align: 'center' }), th('Bull', { align: 'center' })],
      [td('Revenue'), ...cg('sales')], [td('EBITDA'), ...cg('ebitda')], [td('Net profit'), ...cg('pat')], [td('EPS'), ...cg('eps')],
      [td('Avg EBITDA margin'), ...['bear', 'base', 'bull'].map((sc) => td(p(fc[sc].avg_ebitda_margin, 1), { align: 'center' }))]],
    { x: 0.5, y: 4.8, w: 6.1, colW: [2.2, 1.3, 1.3, 1.3], rowH: 0.3 });
    const fRow = (name, arr, fmt) => [td(name), ...fy.map((_, i) => td(fmt((arr || [])[i]), { align: 'center' }))];
    table(s, [[th('Base case'), ...fy.map((y) => th(y, { align: 'center' }))],
      fRow('Revenue', fc.base.sales, (x) => n(x, 0)), fRow('EBITDA margin', fc.base.ebitda_margin, (x) => p(x, 1)),
      fRow('Net profit', fc.base.pat, (x) => n(x, 0)), fRow('EPS', fc.base.eps, (x) => n(x, 1)), fRow('ROCE', fc.base.roce, (x) => p(x, 0))],
    { x: 6.9, y: 4.8, w: 5.95, colW: [1.45, ...fy.map(() => 4.5 / Math.max(1, fy.length))], rowH: 0.3, fontSize: 9 });
    notes(s, ['Forecast assumptions:', ...fc.assumptions.map((a) => `- ${a.name.replace(/_/g, ' ')}: ${typeof a.value === 'number' && Math.abs(a.value) < 1.5 ? p(a.value, 1) : a.value} (${a.source}; ${a.detail || ''})`),
      ok(fc.tijori_forward_eps_cagr) ? `Third-party check: Tijori-implied forward EPS CAGR ${p(fc.tijori_forward_eps_cagr, 1)}` : '', src]);

    // C. valuation
    s = pptx.addSlide({ masterName: 'CONTENT' });
    heading(s, `${d.name} — Valuation`, v.method || '');
    s.addChart(pptx.ChartType.bar, [{ name: `Value per share (${cur(d)})`, labels: ['Bear value', 'Base value', 'Bull value', 'Current price'], values: [v.bear, v.base, v.bull, v.price].map((x) => (ok(x) ? Math.round(x) : 0)) }], {
      x: 0.4, y: 1.3, w: 6.3, h: 3.6, barDir: 'col', chartColors: [C.red, C.navy, C.green, C.grey], showValue: true, dataLabelFormatCode: '#,##0', dataLabelFontSize: 10,
      valAxisHidden: true, valGridLine: { style: 'none' }, catAxisLabelFontSize: 10, barGapWidthPct: 50, ...AX, showTitle: true, title: `Intrinsic value per share vs price (${cur(d)})`, titleFontSize: 11, titleColor: C.navy });
    const vx = 6.95; const vw = 1.9; const vh = 0.95;
    kpi(s, vx, 1.3, vw, vh, 'Margin of safety', p(v.margin_of_safety, 0, true), signColor(v.margin_of_safety), 'base vs price');
    kpi(s, vx + vw + 0.1, 1.3, vw, vh, 'WACC / Ke', p(v.wacc, 1), C.navy, `terminal g ${p(v.terminal_growth, 1)}`);
    kpi(s, vx + 2 * (vw + 0.1), 1.3, vw, vh, 'P(value > price)', p(v.mc_prob_above_price, 0), C.navy, 'Monte Carlo');
    kpi(s, vx, 2.35, vw, vh, 'Growth priced in', p(v.implied_growth_5y, 1), C.navy, `model base ${p(fc.base.cagr_5y.sales, 1)}`);
    kpi(s, vx + vw + 0.1, 2.35, vw, vh, 'Exp. return / yr', p(r.expected_return_3y, 0, true), signColor(r.expected_return_3y), '3y, model');
    kpi(s, vx + 2 * (vw + 0.1), 2.35, vw, vh, 'Bear downside', p(v.upside_bear, 0, true), signColor(v.upside_bear), 'bear value vs price');
    const m = d.multiples;
    table(s, [[th('P/E TTM'), th('P/E fwd'), th('PEG'), th('EV/EBITDA')],
      [td(n(m.pe_ttm, 1)), td(n(m.pe_forward, 1)), td(n(m.peg, 2)), td(n(m.ev_ebitda, 1))],
      [th('P/B'), th('P/S'), th('FCF yield'), th('Div. yield')],
      [td(n(m.price_to_book, 1)), td(n(m.price_to_sales, 1)), td(p(m.fcf_yield, 1)), td(p(m.dividend_yield, 1))]],
    { x: vx, y: 3.5, w: 5.9, colW: [1.475, 1.475, 1.475, 1.475], align: 'center', rowH: 0.3 });
    label(s, 'What the price implies', 0.5, 5.1, 12.3);
    para(s, v.reverse_dcf || '–', { x: 0.5, y: 5.4, w: 12.3, h: 0.7, fontSize: 12 }, 9);
    const pc = v.mc_percentiles || {};
    s.addText(`Monte Carlo value range: p10 ${cur(d)}${n(pc.p10, 0)} · p50 ${cur(d)}${n(pc.p50, 0)} · p90 ${cur(d)}${n(pc.p90, 0)}${ok(m.peg_third_party) ? ` · Tijori PEG ${n(m.peg_third_party, 2)}` : ''}`,
      { x: 0.5, y: 6.15, w: 12.3, h: 0.35, fontFace: FONT, fontSize: 10, color: C.grey });
    notes(s, [...(v.warnings || []).map((w) => `Warning: ${w}`), src]);

    // D. lenses & quality
    s = pptx.addSlide({ masterName: 'CONTENT' });
    heading(s, `${d.name} — Philosophy lenses & quality`, `Average lens score ${n(sm.philosophy_average, 0)} · confidence ${sm.confidence || '–'}`);
    d.lenses.forEach((l, i) => {
      const x = 0.5 + i * 3.1; const w = 2.95;
      s.addShape('roundRect', { x, y: 1.3, w, h: 2.75, fill: { color: C.light }, line: { color: scoreColor(l.score), width: 1.5 }, rectRadius: 0.08 });
      s.addText(l.name, { x: x + 0.15, y: 1.38, w: w - 0.3, h: 0.32, fontFace: FONT, fontSize: 12, bold: true, color: C.navy });
      s.addText([{ text: n(l.score, 0), options: { fontSize: 26, bold: true, color: scoreColor(l.score) } }, { text: `  ${l.verdict || ''}`, options: { fontSize: 11, color: C.ink } }],
        { x: x + 0.15, y: 1.7, w: w - 0.3, h: 0.5, fontFace: FONT, valign: 'middle' });
      para(s, sentence(l.conclusion), { x: x + 0.15, y: 2.2, w: w - 0.3, h: 1.0, fontSize: 9.5 }, 7.5);
      let top = l.criteria.filter((c) => ok(c.score)).slice(0, 4).map((c) => ({ name: c.criterion.replace(/^\d+(-\d+)?\.\s*/, ''), score: c.score }));
      const lineOf = (c) => `${c.name}  ${n(c.score, 0)}`;
      while (top.length > 2 && fitPt(top.map(lineOf), w - 0.3, 0.82, 8.5, 7, false) === null) top = top.slice(0, -1);
      const cpt = fitPt(top.map(lineOf), w - 0.3, 0.82, 8.5, 7, false) ?? 7;
      s.addText(top.flatMap((c) => [{ text: `${c.name}  `, options: { color: C.ink } }, { text: n(c.score, 0), options: { bold: true, color: scoreColor(c.score), breakLine: true } }]),
        { x: x + 0.15, y: 3.2, w: w - 0.3, h: 0.82, fontFace: FONT, fontSize: cpt, valign: 'top', paraSpaceAfter: 1 });
    });
    const qTable = (q, x, title) => {
      label(s, `${title}: ${q.rating || '–'} (${n(q.score, 0)})`, x, 4.2, 6.1, scoreColor(q.score));
      const crit = [...q.criteria].filter((c) => ok(c.score)).sort((a, b) => (b.weight || 0) - (a.weight || 0)).slice(0, 6)
        .map((c) => [td(c.criterion), td(fv(c.value)), td(n(c.score, 0), { align: 'center', fill: { color: scoreFill(c.score) } })]);
      table(s, [[th('Criterion'), th('Value'), th('Score', { align: 'center' })], ...fitRows(crit, [3.5, 1.7, 0.9], 9, 2.05)],
        { x, y: 4.5, w: 6.1, colW: [3.5, 1.7, 0.9], fontSize: 9, rowH: 0.28 });
    };
    qTable(d.business_quality, 0.5, 'Business quality');
    qTable(d.management_quality, 6.75, 'Management quality');
    notes(s, d.lenses.map((l) => `${l.name} (${n(l.score, 0)}, ${l.verdict}): ${l.conclusion}\n${l.criteria.map((c) => `  - ${c.criterion}: ${fv(c.value)} → ${ok(c.score) ? n(c.score, 0) : 'not scored'} (${c.evidence || ''})`).join('\n')}`));

    // D2. earnings calls: what management said vs what it did
    const cm = d.commentary;
    if (cm && cm.available) {
      const ex = cm.execution || {}; const cnt = ex.counts || {}; const lt = cm.latest || {};
      const toneW = (x) => (!ok(x) ? 'unclear' : x >= 60 ? 'very positive' : x >= 25 ? 'positive' : x >= -10 ? 'balanced' : 'cautious');
      s = pptx.addSlide({ masterName: 'CONTENT' });
      heading(s, `${d.name} — Earnings calls: promises vs results`, `Last ${(cm.quarters || []).length} earnings calls · guidance checked against reported results, commitments against later calls`);
      kpi(s, 0.5, 1.3, 1.95, 0.95, 'Execution score', ok(ex.score) ? n(ex.score, 0) : '–', scoreColor(ex.score), ex.rating || '');
      kpi(s, 2.55, 1.3, 1.95, 0.95, 'Delivered · missed', `${(cnt.delivered || 0) + (cnt.on_track || 0)} · ${(cnt.missed || 0) + (cnt.delayed || 0)}`, C.navy, `${cnt.partly || 0} partly · ${cnt.pending || 0} too early`);
      kpi(s, 0.5, 2.35, 4.0, 0.95, `Latest call tone (${lt.label || ''})`, toneW(lt.tone?.score), ok(lt.tone?.score) && lt.tone.score >= 25 ? C.green : ok(lt.tone?.score) && lt.tone.score < -10 ? C.red : C.amber,
        `trend: ${cm.tone_trend?.direction || 'n/a'} · analysts pressed on ${(lt.analyst_focus || []).slice(0, 2).join(', ') || '–'}`);
      label(s, 'Latest call in brief', 0.5, 3.45, 4.0, C.navy);
      const brief = cm.latest_summary?.summary ? [cm.latest_summary.summary, ...(cm.latest_summary.guidance || []).slice(0, 2)] : (lt.highlights || []).slice(0, 4);
      const moreBrief = bullets(s, brief, { x: 0.5, y: 3.75, w: 4.0, h: 3.1, fontSize: 10.5 }, 8);
      const OUTL = { delivered: 'Delivered', partly: 'Partly', missed: 'Missed', delayed: 'Delayed', on_track: 'On track', behind: 'Behind' };
      const OUTF = { delivered: C.greenL, on_track: C.greenL, partly: C.amberL, behind: C.amberL, missed: C.redL, delayed: C.redL };
      const scoredChecks = (ex.checks || []).filter((x) => OUTL[x.outcome]);
      const happened = (x) => (x.metric !== 'qualitative' && ok(x.actual)
        ? `Actual ${n(x.actual, 1)}${x.unit || ''} (${x.checked_against || ''}) vs target ${n(x.low, 1)}${ok(x.high) && x.high !== x.low ? `–${n(x.high, 1)}` : ''}${x.unit || ''}.`
        : x.update ? `${x.update.in}: “${x.update.text}”` : x.reason || '–');
      const ccol = [0.95, 0.85, 3.45, 2.95];
      const rowsAll = scoredChecks.map((x) => [td(OUTL[x.outcome], { bold: true, align: 'center', fill: { color: OUTF[x.outcome] } }), td(x.said_in || ''),
        td(`“${x.quote}”`), td(sentence(happened(x)))]);
      const crow = fitRows(rowsAll, ccol, 8.5, 5.2);
      label(s, 'What management said, and what happened', 4.8, 1.3, 8.05, C.navy);
      if (crow.length) {
        table(s, [[th('Verdict', { align: 'center' }), th('Said in'), th('Management said'), th('What happened')], ...crow],
          { x: 4.8, y: 1.6, w: 8.05, colW: ccol, fontSize: 8.5, rowH: 0.28 });
      } else {
        para(s, 'None of the statements from the recent calls could be checked yet (targets for future years, or segment-level figures).', { x: 4.8, y: 1.65, w: 8.05, h: 0.8, fontSize: 11, color: C.grey });
      }
      notes(s, [cm.summary || '', 'All checks:', ...(ex.checks || []).map((x) => `- [${x.outcome}] ${x.said_in}: "${x.quote}" → ${happened(x)}`),
        rowsAll.length > crow.length ? `${rowsAll.length - crow.length} more checked statements are listed above but not on the slide.` : '',
        moreBrief.length ? `More from the latest call: ${moreBrief.join(' ')}` : '', ...(cm.caveats || [])]);
    }

    // E. bull vs bear case (full sentences)
    s = pptx.addSlide({ masterName: 'CONTENT' });
    heading(s, `${d.name} — Bull case vs bear case`, `Sentiment ${d.sentiment.label || '–'} (${n(d.sentiment.score, 0)}) · risk resilience score ${n(d.risk_score, 0)} (higher = fewer / milder risks)`);
    s.addShape('rect', { x: 0.5, y: 1.35, w: 6.0, h: 0.06, fill: { color: C.green } });
    label(s, 'Bull case — why it could work', 0.5, 1.45, 6.0, C.green);
    const moreBull = bullets(s, d.thesis.bull, { x: 0.5, y: 1.8, w: 6.0, h: 5.05, fontSize: 13 }, 10);
    s.addShape('rect', { x: 6.85, y: 1.35, w: 6.0, h: 0.06, fill: { color: C.red } });
    label(s, 'Bear case — what could go wrong', 6.85, 1.45, 6.0, C.red);
    const moreBear = bullets(s, d.thesis.bear, { x: 6.85, y: 1.8, w: 6.0, h: 5.05, fontSize: 13 }, 10);
    notes(s, [moreBull.length ? `More bull points: ${moreBull.join(' ')}` : '', moreBear.length ? `More bear points: ${moreBear.join(' ')}` : '',
      'Opportunities:', ...d.opportunities.map((o) => `- ${sentence(`${o.opportunity} - ${o.evidence || ''}`)}`), src]);

    // F. risk register, what to watch, open questions
    s = pptx.addSlide({ masterName: 'CONTENT' });
    heading(s, `${d.name} — Risks & what to watch`, 'Severity: high / medium / low · "Watch for" = the signal that the risk is playing out');
    label(s, 'Risk register', 0.5, 1.3, 7.7, C.navy);
    const sevFill = { high: C.redL, medium: C.amberL, low: C.light };
    const rcol = [2.55, 0.8, 2.65, 1.7];
    const riskRows = fitRows(d.risks.map((x) => [td(sentence(x.risk)), td(x.severity, { align: 'center', fill: { color: sevFill[x.severity] || C.white }, bold: true }),
      td(sentence(x.evidence || '–')), td(sentence(x.monitoring_trigger || '–'))]), rcol, 9, 4.95);
    table(s, [[th('Risk'), th('Severity', { align: 'center' }), th('Evidence'), th('Watch for')], ...riskRows],
      { x: 0.5, y: 1.6, w: 7.7, colW: rcol, fontSize: 9, rowH: 0.28 });
    const watch = (d.tijori?.what_to_watch || []).map((w) => `${w.title}${w.window ? ` (${w.window})` : ''} - ${w.detail || ''}`);
    let moreWatch = [];
    if (watch.length) {
      label(s, 'What to watch', 8.55, 1.3, 4.3, C.navy);
      moreWatch = bullets(s, watch, { x: 8.55, y: 1.6, w: 4.3, h: 2.75, fontSize: 10.5 }, 8.5);
    }
    label(s, 'Open questions to verify', 8.55, watch.length ? 4.45 : 1.3, 4.3, C.navy);
    const moreQ = bullets(s, sm.questions, { x: 8.55, y: watch.length ? 4.75 : 1.6, w: 4.3, h: watch.length ? 2.1 : 5.25, fontSize: 10.5 }, 8.5);
    const shownRisks = riskRows.length;
    notes(s, ['Risks:', ...d.risks.map((x, i) => `${i < shownRisks ? '-' : '- (not on slide)'} [${x.severity}] ${sentence(x.risk)} ${sentence(x.evidence || '')} Watch for: ${x.monitoring_trigger || '–'}`),
      ...(d.tijori?.what_to_watch || []).map((w) => `Watch: ${w.title} — ${w.detail}`), moreWatch.length ? `More to watch: ${moreWatch.join(' ')}` : '',
      moreQ.length ? `More questions: ${moreQ.join(' ')}` : '', src]);
  }

  // ---------------------------------------------------------------- deck-level slides
  function titleSlide(pptx, title, subtitle, lines) {
    const s = pptx.addSlide();
    s.background = { color: C.navy };
    s.addShape('rect', { x: 0, y: 0, w: 0.25, h: 7.5, fill: { color: C.green } });
    s.addText('STOCK ANALYZER', { x: 0.9, y: 1.4, w: 11, h: 0.4, fontFace: FONT, fontSize: 13, bold: true, color: C.green, charSpacing: 3 });
    para(s, title, { x: 0.9, y: 1.9, w: 11.5, h: 1.4, fontSize: 40, bold: true, color: C.white, valign: 'middle' }, 26);
    s.addText(subtitle, { x: 0.9, y: 3.3, w: 11.5, h: 0.5, fontFace: FONT, fontSize: 16, color: 'CFC8BF' });
    if (lines?.length) {
      const lpt = fitPt(lines, 11.5, 1.9, 14, 10, false) ?? 10;
      s.addText(lines.map((t) => ({ text: t, options: { breakLine: true } })), { x: 0.9, y: 4.1, w: 11.5, h: 1.9, fontFace: FONT, fontSize: lpt, color: C.white, valign: 'top' });
    }
    s.addText(DISCLAIMER, { x: 0.9, y: 6.6, w: 11.5, h: 0.4, fontFace: FONT, fontSize: 9, color: C.grey });
  }

  function closingSlide(pptx, extraTitle, extra) {
    const s = pptx.addSlide({ masterName: 'CONTENT' });
    heading(s, extraTitle || 'Method, caveats & sources');
    bullets(s, [
      ...(extra || []),
      'Forecasts: ensemble of historical CAGR, mean reversion, damped trend, recent momentum and a pooled LightGBM panel model, weighted by walk-forward backtest error; bear/base/bull driver scenarios.',
      'Valuation: FCFF DCF (residual income for lenders) with CAPM cost of capital, reverse DCF and 4,000-run Monte Carlo. DCF values for high-multiple Indian stocks are often below price — read margin of safety alongside growth priced in.',
      'Lenses are analytical frameworks inspired by each investor\'s published approach — not endorsements or claims about what they would conclude.',
      'Data from public sources that permit automated access (exchange filings, Screener.in, Tijori Finance, ValuePickr, SEC EDGAR); robots.txt honoured and every fetch recorded with provenance.',
      DISCLAIMER,
    ], { x: 0.5, y: 1.35, w: 12.3, h: 5.5, fontSize: 12 });
  }

  async function shortlist(doc, dossiers) {
    const sl = doc.shortlist; const pf = doc.portfolio || {};
    const picks = dossiers.filter((d) => d.ranking?.selected);
    const others = dossiers.filter((d) => !d.ranking?.selected);
    const pptx = newDeck('Concentrated research shortlist');
    titleSlide(pptx, `Top ${picks.length} for concentrated research`, `${doc.universe.length} companies screened · data cutoff ${doc.data_cutoff.slice(0, 10)} · prepared ${today()}`,
      picks.map((d, i) => `${i + 1}.  ${d.name}  —  ${d.sector || ''}`));

    // how it was built
    let s = pptx.addSlide({ masterName: 'CONTENT' });
    heading(s, 'How the shortlist was built', `Weights version ${doc.weights_version} · ${sl.ranked.length} ranked · ${sl.excluded.length} excluded`);
    bullets(s, [
      `Every company analysed with the same data cutoff and rules: financial diagnostics, 5-year forecasts, DCF valuation, sentiment, risk register, business and management quality.`,
      'Four philosophy lenses score each company: Peter Lynch (growth at a reasonable price), Basant Maheshwari (scalable earnings growth), Aswath Damodaran (intrinsic value), Philip Fisher (long-run quality).',
      'Hard warnings (e.g. high leverage, persistently negative operating cash flow for non-lenders, poor data quality) are eligibility gates, never averaged away.',
      'Ranking uses the weighted overall score minus a penalty when the bear-case value implies more than 25% downside.',
      'Diversification: at most 2 picks per sector and pairwise return correlation ≤ 0.8; illustrative weights from a constrained optimiser.',
      doc.trade_off,
    ], { x: 0.5, y: 1.35, w: 7.4, h: 5.5, fontSize: 12 });
    const fw = doc.factor_weights || {};
    const tot = Object.values(fw).reduce((a, b) => a + b, 0) || 1;
    table(s, [[th('Factor'), th('Weight', { align: 'center' })], ...Object.entries(fw).map(([k, w]) => [td(k.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase())), td(p(w / tot, 0), { align: 'center' })])],
      { x: 8.3, y: 1.4, w: 4.5, colW: [3.2, 1.3], fontSize: 11, rowH: 0.36 });

    // at a glance
    s = pptx.addSlide({ masterName: 'CONTENT' });
    heading(s, 'Shortlist at a glance', 'Scores 0–100 · growth = base-case 5-year CAGR · expected return assumes price converges to median simulated value over ~3 years');
    table(s, [[th('#'), th('Company'), th('Sector'), th('Score', { align: 'center' }), th('Risk-adj.', { align: 'center' }), th('Sales CAGR', { align: 'center' }), th('EPS CAGR', { align: 'center' }),
      th('Margin of safety', { align: 'center' }), th('Exp. return/yr', { align: 'center' }), th('Bear case', { align: 'center' }), th('Weight', { align: 'center' })],
    ...picks.map((d, i) => [td(i + 1, { align: 'center' }), td(d.name, { bold: true }), td(d.sector || ''),
      td(n(d.summary.overall, 0), { align: 'center', fill: { color: scoreFill(d.summary.overall) }, bold: true }), td(n(d.ranking.risk_adjusted, 0), { align: 'center' }),
      td(p(d.forecast.base.cagr_5y.sales, 1), { align: 'center' }), td(p(d.forecast.base.cagr_5y.eps, 1), { align: 'center' }),
      td(p(d.valuation.margin_of_safety, 0, true), { align: 'center', color: signColor(d.valuation.margin_of_safety) }),
      td(p(d.ranking.expected_return_3y, 0, true), { align: 'center', color: signColor(d.ranking.expected_return_3y) }),
      td(p(d.ranking.bear_downside, 0, true), { align: 'center', color: signColor(d.ranking.bear_downside) }), td(p(d.ranking.weight, 0), { align: 'center' })])],
    { x: 0.5, y: 1.4, w: 12.3, colW: [0.4, 2.5, 2.0, 0.75, 0.85, 0.95, 0.95, 1.15, 1.1, 0.9, 0.75], fontSize: 10, rowH: 0.45 });
    label(s, 'In one line', 0.5, 4.35, 12.3);
    bullets(s, picks.map((d) => `${d.name}: ${(d.ranking.reasons || [])[0] || ''}${d.risks[0] ? `; main risk — ${d.risks[0].risk}` : ''}`), { x: 0.5, y: 4.65, w: 12.3, h: 1.6, fontSize: 10.5 });
    if (sl.shortfall) s.addText(sl.shortfall, { x: 0.5, y: 6.45, w: 12.3, h: 0.4, fontFace: FONT, fontSize: 11, color: C.amber });

    // heatmap
    s = pptx.addSlide({ masterName: 'CONTENT' });
    heading(s, 'Factor and philosophy scorecard', 'Green ≥ 70 · amber 50–69 · red < 50');
    const fk = picks[0]?.scorecard.map((x) => x.factor) || [];
    const short = { business_quality: 'Business', management_quality: 'Mgmt', future_growth: 'Growth', financial_strength: 'Fin. strength', valuation: 'Valuation', sentiment: 'Sentiment', risk: 'Risk' };
    const hc = (v) => td(n(v, 0), { align: 'center', fill: { color: scoreFill(v) }, color: scoreColor(v), bold: true });
    table(s, [[th('Company'), ...fk.map((k) => th(short[k] || k, { align: 'center' })), ...['Lynch', 'Basant', 'Damodaran', 'Fisher'].map((x) => th(x, { align: 'center', fill: { color: C.green } }))],
      ...picks.map((d) => [td(d.name, { bold: true }), ...fk.map((k) => hc(d.scorecard.find((x) => x.factor === k)?.score)), ...d.lenses.map((l) => hc(l.score))])],
    { x: 0.5, y: 1.4, w: 12.3, colW: [2.7, ...fk.map(() => 0.85), 0.85, 0.85, 1.0, 0.85], fontSize: 11, rowH: 0.5 });

    picks.forEach((d) => companySlides(pptx, d));
    others.forEach((d) => companySlides(pptx, d));

    // portfolio
    if (picks.length) {
      s = pptx.addSlide({ masterName: 'CONTENT' });
      heading(s, 'Illustrative concentration weights & diversification', `${pf.method || ''} · weights ${p(pf.constraints?.min_weight, 0)}–${p(pf.constraints?.max_weight, 0)}`);
      s.addChart(pptx.ChartType.bar, [{ name: 'Weight', labels: picks.map((d) => d.name), values: picks.map((d) => Math.round((d.ranking.weight || 0) * 1000) / 10) }], {
        x: 0.4, y: 1.3, w: 6.2, h: 4.2, ...AX, barDir: 'bar', chartColors: [C.green], catAxisOrientation: 'maxMin', showValue: true, dataLabelFormatCode: '0.0"%"',
        valAxisHidden: true, valGridLine: { style: 'none' }, catAxisLabelFontSize: 10, dataLabelFontSize: 10, barGapWidthPct: 50 });
      const c = sl.correlation || { ids: [], matrix: [] };
      const nm = Object.fromEntries(dossiers.map((d) => [d.company_id, d.name.split(' ')[0]]));
      if (c.ids.length) {
        table(s, [[th('Correlation'), ...c.ids.map((i) => th(nm[i] || i, { align: 'center' }))],
          ...c.matrix.map((row, i) => [td(nm[c.ids[i]] || c.ids[i], { bold: true }), ...row.map((x) => td(ok(x) ? x.toFixed(2) : '–', { align: 'center', fill: { color: ok(x) && x > 0.6 && x < 1 ? C.amberL : C.white } }))])],
        { x: 6.9, y: 1.4, w: 5.9, fontSize: 10, rowH: 0.36 });
      }
      bullets(s, [`Expected return (shrunk) ${p(pf.expected_return_shrunk, 1)} · volatility ${p(pf.volatility, 1)}`, ...(sl.notes || []), pf.disclaimer],
        { x: 0.5, y: 5.6, w: 12.3, h: 1.3, fontSize: 10 });
    }
    if (sl.excluded.length) {
      s = pptx.addSlide({ masterName: 'CONTENT' });
      heading(s, 'Excluded companies', 'Failed an eligibility gate or could not be analysed');
      // Full reasons; continue on further slides rather than cutting text.
      let rest = sl.excluded.map((x) => `${x.name || x.company_id}: ${x.reason}`);
      let first = true;
      while (rest.length) {
        if (!first) { s = pptx.addSlide({ masterName: 'CONTENT' }); heading(s, 'Excluded companies (continued)'); }
        rest = bullets(s, rest, { x: 0.5, y: 1.35, w: 12.3, h: 5.5, fontSize: 11 }, 9);
        first = false;
      }
    }
    closingSlide(pptx);
    await pptx.writeFile({ fileName: `StockAnalyzer_Top${picks.length}_${today()}.pptx` });
  }

  async function company(d) {
    const pptx = newDeck(`${d.name} research`);
    titleSlide(pptx, d.name, `${d.company_id} · ${d.sector || ''} · data as of ${String(d.as_of || '').slice(0, 10)} · prepared ${today()}`,
      [`Overall score ${n(d.summary.overall, 0)} · research priority ${d.summary.research_priority || '–'}`,
        `Base-case 5y: sales ${p(d.forecast.base.cagr_5y.sales, 1)} / EPS ${p(d.forecast.base.cagr_5y.eps, 1)} a year`,
        `Base value ${cur(d)}${n(d.valuation.base, 0)} vs price ${cur(d)}${n(d.valuation.price, 0)} (margin of safety ${p(d.valuation.margin_of_safety, 0, true)})`]);
    companySlides(pptx, d);
    closingSlide(pptx);
    await pptx.writeFile({ fileName: `StockAnalyzer_${d.company_id.replace(/[^A-Za-z0-9]+/g, '_')}_${today()}.pptx` });
  }

  return { shortlist, company };
})();
