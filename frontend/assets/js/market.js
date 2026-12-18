// Company page: "Peers & Policy" and "News & Trading" tabs. Both load live data when the tab is first opened.
(() => {
  const { esc, link, ok, num, pct, $ } = UI;
  const cache = new Map();                       // run id + section -> data already loaded on this page
  const PATH = { peers: 'peers', activity: 'activity' };
  const WAIT = {
    peers: ['Loading peers and policy news…', 'The first time takes about 10 seconds.'],
    activity: ['Reading filings, deals, insider trades and delivery volumes from NSE…', 'The first time takes about 20 seconds.'],
  };

  const day = (d) => {
    const t = new Date(`${String(d || '').slice(0, 10)}T00:00:00`);
    return Number.isNaN(t.getTime()) ? '–' : t.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  };
  const move = (x) => `<b class="${!ok(x) ? '' : x >= 0 ? 'pos' : 'neg'}">${pct(x, 1, true)}</b>`;
  const cr = (v, d = 1) => `₹${num(v, d)} cr`;
  const shares = (n) => (!ok(n) ? '–' : n >= 1e7 ? `${num(n / 1e7, 2)} cr` : n >= 1e5 ? `${num(n / 1e5, 2)} lakh` : num(n));
  // exchange files are in capitals: make names readable, keep short words such as BNP, LLP, II
  const name = (s) => String(s || '').replace(/\S+/g, (w) => (w === w.toUpperCase() && w.length > 3 && !/\d|[.&/]/.test(w)
    ? w[0] + w.slice(1).toLowerCase() : /^(AND|THE|OF|FOR)$/.test(w) ? w.toLowerCase() : w)).replace(/^the/, 'The');
  const ordinal = (n) => `${n}${n % 100 >= 11 && n % 100 <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] || 'th'}`;

  // ---------------------------------------------------------------- loading
  async function load(kind, run, el, { refresh = false, quiet = false } = {}) {
    const key = `${run._id}:${kind}`;
    const hit = cache.get(key);
    if (hit && !refresh && !quiet) { paint(kind, run, el, hit); return; }
    if (!quiet) el.innerHTML = `<div class="card"><p><span class="spinner dark"></span> ${WAIT[kind][0]} <span class="small muted">${WAIT[kind][1]}</span></p></div>`;
    el.dataset.want = key;
    try {
      const data = await API.get(`/stocks/${encodeURIComponent(run.company_id)}/${PATH[kind]}${refresh ? '?refresh=true' : ''}`);
      cache.set(key, data);
      if (el.dataset.want === key) paint(kind, run, el, data);      // another company may have been opened meanwhile
    } catch (err) {
      if (quiet || el.dataset.want !== key) return;
      el.innerHTML = `<div class="alert bad">Could not load this section: ${esc(err.message)} <button class="btn btn-outline btn-sm" data-again>Try again</button></div>`;
      $('[data-again]', el).addEventListener('click', () => load(kind, run, el, { refresh }));
    }
  }

  function paint(kind, run, el, d) {
    if (!d.available) { el.innerHTML = `<div class="alert info">${esc(d.reason || 'Not available for this company.')}</div>`; return; }
    const failed = Object.keys(d.errors || {});
    const when = new Date(d.as_of).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
    el.innerHTML = `${failed.length ? `<div class="alert warn">Could not load: ${esc(failed.join(', '))}. The source may be busy, so try again in a minute.</div>` : ''}
      <div class="live-bar"><span class="small muted">Updated ${esc(when)}</span><button class="btn btn-outline btn-sm" data-again>Update now</button></div>
      ${kind === 'peers' ? peersHtml(run, d.peers) + policyHtml(d.policy) : activityHtml(d)}`;
    $('[data-again]', el).addEventListener('click', () => load(kind, run, el, { refresh: true }));
    if (kind === 'activity' && d.delivery.available) Charts.delivery($('[data-delivery]', el), d.delivery.series);
  }

  // ---------------------------------------------------------------- peers
  const COLS = [['market_cap', 'Market cap (₹ cr)', 0], ['pe', 'P/E', 1], ['roce', 'ROCE', 0, '%'], ['sales_growth', 'Sales growth', 0, '%'],
    ['profit_growth', 'Profit growth', 0, '%'], ['margin', 'Net margin', 1, '%'], ['div_yield', 'Dividend yield', 2, '%']];
  const cell = (v, d, unit = '') => (ok(v) ? `${num(v, d)}${unit}` : '–');

  function peersHtml(run, p) {
    if (!p.available) return `<div class="card"><h3>Peer comparison</h3><p class="muted">${esc(p.reason)}</p></div>`;
    const by = Object.fromEntries(p.comparison.map((c) => [c.key, c]));
    const cols = COLS.filter(([k]) => by[k]);
    const tone = { better: 'pos', cheaper: 'pos', worse: 'neg', dearer: 'neg' };
    const mine = cols.map(([k, , d, u]) => {
      const c = by[k];
      return `<td><b class="${tone[c.verdict] || ''}">${cell(c.company, d, u)}</b>${c.rank ? `<small>${ordinal(c.rank)} of ${c.n}</small>` : ''}</td>`;
    }).join('');
    const score = (x) => (ok(x.app_score) ? `<b class="${UI.scoreCls(x.app_score)}">${num(x.app_score)}</b>` : '–');
    const row = (x) => `<tr><td>${x.company_id ? `<a href="/pages/company.html?id=${encodeURIComponent(x.company_id)}">${esc(x.name)}</a>` : esc(x.name)}</td>
      ${cols.map(([k, , d, u]) => `<td>${cell(x[k], d, u)}</td>`).join('')}<td>${score(x)}</td></tr>`;
    return `<div class="card"><h3>Peer comparison: ${esc(p.industry)}</h3>
      <p>${esc(p.summary)}</p>
      <div class="table-wrap stmt"><table class="peers"><thead><tr><th>Company</th>${cols.map(([, l]) => `<th>${l}</th>`).join('')}<th>Our score</th></tr></thead>
        <tbody><tr class="own"><td><b>${esc(run.name)}</b></td>${mine}<td>${score(p.company)}</td></tr>
          <tr class="median"><td>Peer median</td>${cols.map(([k, , d, u]) => `<td>${cell(by[k].median, d, u)}</td>`).join('')}<td></td></tr>
          ${p.peers.map(row).join('')}</tbody></table></div>
      <p class="small muted note">Growth and margin are for the latest reported quarter, with growth against the same quarter a year ago. Green and red show better or worse than the peer median, not a rise or fall; for P/E, green only means cheaper.
        "Our score" appears for companies you have analysed here; open a peer to analyse it. ${esc((p.caveats || []).join(' '))}
        Source: ${link(p.provenance.url, 'Screener industry page')}.</p></div>`;
  }

  // ---------------------------------------------------------------- policy
  const EFFECT = { tailwind: ['Tailwind', 'ok'], headwind: ['Headwind', 'bad'], mixed: ['Both ways', 'mid'], watch: ['Unclear', 'grey'] };
  const effect = (e) => `<span class="oc ${EFFECT[e][1]}">${EFFECT[e][0]}</span>`;
  const VIEW = { concern: ['Concern', 'bad'], positive: ['Positive', 'ok'], outlook: ['Outlook', 'grey'], update: ['Update', 'grey'] };

  function policyHtml(g) {
    if (!g.available) return `<div class="card"><h3>Government policy</h3><p class="muted">${esc(g.reason)}</p></div>`;
    const item = (p) => `<div class="pol"><b>${esc(p.title)}</b><span class="small muted">${esc(p.status)}</span><p>${esc(p.why)}</p><span class="small">${link(p.url, p.source)}</span></div>`;
    const list = (e) => g.policies.filter((p) => p.effect === e);
    const col = (e, title, empty) => `<div class="card pol-col ${e}"><h3>${title} <span class="oc ${EFFECT[e][1]}">${list(e).length}</span></h3>
      ${list(e).map(item).join('') || `<p class="muted">${empty}</p>`}</div>`;
    const quotes = g.management || [];
    return `<h2 class="sec">Government policy for ${esc((g.industry || 'this industry').toLowerCase())}</h2>
      ${g.stale ? `<div class="alert warn">This policy list was last checked on ${day(g.checked)}, so newer changes may be missing. The headlines below are current.</div>` : ''}
      ${g.policies.length ? `<div class="grid g2">${col('tailwind', 'Tailwinds', 'None on our list for this industry.')}${col('headwind', 'Headwinds', 'None on our list for this industry.')}</div>
        ${list('mixed').length ? col('mixed', 'Cuts both ways', '') : ''}
        <p class="small muted">Each item was checked against its source on ${day(g.checked)}. The list covers major measures for the industry, not every rule, and the effect on this company depends on its own business.</p>`
    : '<div class="card"><p class="muted">Our checked list has no major policy for this industry yet. Headlines and management comments appear below when there are any.</p></div>'}
      <div class="card"><h3>Recent policy news</h3>
        ${g.headlines.map((h) => `<div class="news-row"><span class="small muted">${day(h.date)}</span><div>${link(h.url, h.title)} <span class="small muted">${esc(h.source)}</span></div>${effect(h.effect)}</div>`).join('')
    || '<p class="muted">No recent policy headlines mention this industry.</p>'}
        ${g.headlines.length ? '<p class="small muted">The labels are automatic readings of each headline for Indian producers in the industry. Read the article before relying on them.</p>' : ''}</div>
      ${quotes.length ? `<div class="card"><h3>What management said about policy</h3>
        ${quotes.map((q) => `<div class="news-row"><span class="small muted">${esc(q.quarter || '')}</span><div>“${esc(q.quote)}” ${q.url ? `<span class="small">${link(q.url, 'transcript')}</span>` : ''}</div><span class="oc ${VIEW[q.view][1]}">${VIEW[q.view][0]}</span></div>`).join('')}</div>` : ''}`;
  }

  // ---------------------------------------------------------------- news and trading
  // a title such as "General Updates" says nothing, so the filing's own summary is shown instead
  const headline = (i) => link(i.url, i.vague && i.summary ? i.summary : i.title);
  const under = (i) => (!i.vague && i.summary && i.source === 'NSE filing' ? `<div class="small muted">${esc(i.summary)}</div>` : '');

  function newsHtml(n, adjusted) {
    const groups = [];
    for (const i of n.items) {
      const k = i.session || `after ${i.date}`;
      const g = groups.find((x) => x.k === k) || groups[groups.push({ k, items: [], i }) - 1];
      g.items.push(i);
    }
    // results first, then items with a telling title, so the likeliest reason for the day is on top
    groups.forEach((g) => g.items.sort((a, b) => (b.kind === 'Results') - (a.kind === 'Results') || a.vague - b.vague));
    const block = (g, hidden) => `<div class="day${hidden ? ' hidden' : ''}"><div class="day-move">${g.i.session
      ? `<span class="small muted">${day(g.i.session)}</span>${move(g.i.excess)}${g.i.sharp ? '<span class="oc mid">Sharp move</span>' : ''}`
      : `<span class="small muted">${day(g.i.date)}</span><span class="small muted">Not traded yet</span>`}</div>
      <div>${g.items.slice(0, 5).map((i) => `<div class="day-item">${headline(i)} <span class="small muted">${esc(i.source)}${i.time ? `, ${esc(i.time)}` : ''}${i.kind !== 'Other' ? `, ${esc(i.kind.toLowerCase())}` : ''}</span>${under(i)}</div>`).join('')}
      ${g.items.length > 5 ? `<div class="small muted">and ${g.items.length - 5} more that day</div>` : ''}</div></div>`;
    const quiet = n.sharp_days.filter((s) => !s.items.some((i) => !i.routine));
    return `<div class="card"><h3>News and the share price</h3>
      <p>The percentage is how far the share moved on the first trading day after the news${adjusted ? ', after taking out the Nifty 500’s move that day' : ''}.
        ${ok(n.threshold) ? `A normal day for this stock is about ${pct(n.typical_move)} either way, so moves above ${pct(n.threshold)} are marked as sharp.` : ''}</p>
      ${groups.map((g, i) => block(g, i >= 8)).join('') || '<p class="muted">No company news found in the last six months.</p>'}
      ${groups.length > 8 ? '<button class="btn btn-outline btn-sm" data-more-news>Show older news</button>' : ''}
      ${quiet.length ? `<h4 class="note">Sharp moves with no company news found</h4><p class="chips">${quiet.map((s) => `<span class="move-chip">${day(s.date)} ${move(s.excess)}</span>`).join('')}</p>` : ''}
      <p class="small muted">Timing is not proof of cause: several things can happen on one day. ${n.routine_hidden ? `${n.routine_hidden} routine items, such as investor-meet notices and stock-tip lists, are left out.` : ''} Headlines go back only as far as this app has seen them; filings cover six months.</p></div>`;
  }

  function dealsHtml(d) {
    if (!d) return '';
    const side = (r) => (r.same_day ? '<span class="oc grey">Same-day round trip</span>' : r.transfer ? `<span class="oc grey">Transfer ${r.side === 'BUY' ? 'in' : 'out'}</span>`
      : `<span class="oc ${r.side === 'BUY' ? 'ok' : 'bad'}">${r.side === 'BUY' ? 'Bought' : 'Sold'}</span>`);
    const who = (rows, title) => (rows.length ? `<div><h4>${title}</h4>${rows.map((r) => `<div class="rank-row"><span>${esc(name(r.client))}</span><b>${cr(Math.abs(r.value_cr), 0)}</b></div>`).join('')}</div>` : '');
    return `<div class="card"><h3>Bulk and block deals</h3><p>${esc(d.summary)}</p>
      ${d.buyers.length || d.sellers.length ? `<div class="grid g2">${who(d.buyers, 'Largest net buyers')}${who(d.sellers, 'Largest net sellers')}</div>` : ''}
      ${d.rows.length ? `<div class="table-wrap short"><table><thead><tr><th>Date</th><th class="wrap">Client</th><th>Action</th><th>Deal</th><th>Shares</th><th>Price</th><th>Value</th></tr></thead><tbody>
        ${d.rows.map((r) => `<tr><td>${day(r.date)}</td><td class="wrap">${esc(name(r.client))}</td><td>${side(r)}</td><td>${esc(r.type)}</td><td>${shares(r.qty)}</td><td>₹${num(r.price, 2)}</td><td>${cr(r.value_cr)}</td></tr>`).join('')}</tbody></table></div>` : ''}
      <p class="small muted">A bulk deal is one client trading more than 0.5% of the company’s shares in a day. A block deal is a large trade agreed in a separate window. NSE only; BSE deals are not included.</p></div>`;
  }

  function insidersHtml(x, holders) {
    if (!x) return '';
    const act = (t) => { const b = t.type.toLowerCase(); return `<span class="oc ${!t.market ? 'grey' : b === 'buy' ? 'ok' : 'bad'}">${esc(t.type || 'Other')}</span>`; };
    return `<div class="card"><h3>Insider trades</h3><p>${esc(x.summary)}</p>
      ${x.rows.length ? `<div class="table-wrap short"><table><thead><tr><th>Trade date</th><th class="wrap">Person</th><th class="wrap">Role</th><th>Action</th><th class="wrap">How</th><th>Shares</th><th>Value</th><th>Held after</th><th></th></tr></thead><tbody>
        ${x.rows.map((t) => `<tr><td>${day(t.to || t.filed)}</td><td class="wrap">${esc(name(t.person))}</td><td class="wrap">${esc(t.category)}</td><td>${act(t)}</td><td class="wrap">${esc(t.mode)}</td>
          <td>${shares(t.qty)}</td><td>${t.value_cr ? cr(t.value_cr, 2) : '–'}</td><td>${ok(t.holding_after_pct) ? `${num(t.holding_after_pct, 2)}%` : '–'}</td><td>${t.url ? link(t.url, 'filing') : ''}</td></tr>`).join('')}</tbody></table></div>` : ''}
      <p class="small muted">Insiders are promoters, directors and senior staff, who must report trades to the exchange. Green and red mark open-market trades, the only ones counted in the totals. Grey ones are gifts, stock options, pledges and transfers.
        ${esc((x.notes || []).join('. '))}</p>
      ${holders.length ? `<h4 class="note">Stake changes by large holders</h4><div class="table-wrap short"><table><thead><tr><th>Filed</th><th class="wrap">Holder</th><th>Action</th><th>Change in stake</th><th>Stake after</th><th></th></tr></thead><tbody>
        ${holders.map((h) => `<tr><td>${day(h.filed)}</td><td class="wrap">${esc(name(h.holder))}${h.promoter ? ' <span class="tag">promoter</span>' : ''}</td><td><span class="oc ${h.side === 'BUY' ? 'ok' : 'bad'}">${h.side === 'BUY' ? 'Raised' : 'Cut'}</span></td>
          <td>${num(h.change_pct, 2)}%</td><td>${ok(h.after_pct) ? `${num(h.after_pct, 2)}%` : '–'}</td><td>${h.url ? link(h.url, 'filing') : ''}</td></tr>`).join('')}</tbody></table></div>` : ''}</div>`;
  }

  function deliveryHtml(v) {
    if (!v.available) return `<div class="card"><h3>Delivery volumes</h3><p class="muted">${esc(v.summary)}</p></div>`;
    const tone = { Accumulation: 'ok', Distribution: 'bad', 'Weak rally': 'mid' }[v.signal] || 'grey';
    return `<div class="card"><h3>Delivery volumes <span class="oc ${tone}">${esc(v.signal)}</span></h3><p>${esc(v.summary)}</p>
      <div class="kpis"><div class="kpi"><span>Delivered on ${day(v.latest.date)}</span><b>${num(v.latest.deliv_pct, 0)}%</b><em>${shares(v.latest.deliv_qty)} of ${shares(v.latest.volume)} shares</em></div>
        <div class="kpi"><span>Typical day, last 20 sessions</span><b>${num(v.pct_20d, 0)}%</b><em>${num(v.pct_before, 0)}% before that</em></div>
        <div class="kpi"><span>Delivered shares per day</span><b>${pct(v.qty_vs_before, 0, true)}</b><em>last 20 sessions against before</em></div></div>
      <h4 class="note">Delivered shares per day, last three months</h4>
      <div style="height:260px"><canvas data-delivery></canvas></div>
      ${v.spikes.length ? `<h4 class="note">Unusually heavy delivery</h4><p class="chips">${v.spikes.map((s) => `<span class="move-chip">${day(s.date)} <b>${num(s.times, 1)}×</b> usual, price ${move(s.ret)}</span>`).join('')}</p>` : ''}
      <p class="small muted">Delivered shares are bought and held rather than sold again the same day. Heavy delivery on rising days often means longer-term buyers, but index changes and block deals can also cause it. Source: NSE.</p></div>`;
  }

  const activityHtml = (d) => newsHtml(d.news, d.market_adjusted) + dealsHtml(d.deals) + insidersHtml(d.insiders, d.large_holders || []) + deliveryHtml(d.delivery);

  document.addEventListener('click', (e) => {
    const b = e.target.closest('[data-more-news]');
    if (!b) return;
    b.parentElement.querySelectorAll('.day.hidden').forEach((x) => x.classList.remove('hidden'));
    b.remove();
  });

  window.Market = {
    peers: (run, el) => load('peers', run, el),
    activity: (run, el) => load('activity', run, el),
    // earnings calls finish loading in the background: pick up their policy quotes without showing the spinner again
    callsReady: (run, el) => { if (el && cache.has(`${run._id}:peers`)) load('peers', run, el, { quiet: true }); },
  };
})();
