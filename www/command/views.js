/* Overview, Sectors, Ideas, Options, Flow, News and Webull screens. */

const REGIME = {
  risk_on: ['Risk on', 'Momentum favors growth and high-beta names.'],
  defensive: ['Defensive', 'Money is rotating toward steadier sectors.'],
  risk_off: ['Risk off', 'Protect capital first.'],
};
const DIRECTION = { bullish: 'bull', bearish: 'bear' };
const actionTone = (a) => (/BUY|ACCUMULATE|DCA/.test(a) ? 'bull' : /SELL|TRIM|AVOID/.test(a) ? 'bear' : 'flat');
const words = (s) => { const t = String(s || '').toLowerCase().replace(/_/g, ' '); return t.charAt(0).toUpperCase() + t.slice(1); };
const exact = (v) => (has(v) ? (v < 0 ? '\u2212' : '') + '$' + Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : '\u2013');
const bigMoney = (v) => (!has(v) || !v ? '\u2013' : v >= 1e9 ? `$${(v / 1e9).toFixed(1)}B` : v >= 1e6 ? `$${(v / 1e6).toFixed(1)}M` : `$${Math.round(v / 1e3)}K`);

// A signed value on a track with zero in the middle.
function lean(v, max = 1) {
  if (!has(v)) return '<span class="lean"></span>';
  const w = Math.min(1, Math.abs(v) / max) * 50;
  return `<span class="lean"><i class="${tone(v, 0.02)}" style="left:${v >= 0 ? 50 : 50 - w}%;width:${w}%"></i></span>`;
}
const meter = (n, cls) => `<span class="meter"><i class="${cls}" style="width:${Math.max(0, Math.min(100, n || 0))}%"></i></span>`;

// ── Overview ────────────────────────────────────────────────────────────────
function renderOverview() {
  renderRegime();
  const buys = State.ideas?.buys || [];
  paint($('ovIdeas'), State.ideas ? ideaTable(buys.slice(0, 8), true) : empty('Scoring tickers', 'The first scan takes a moment.'));
  renderAlerts();
  const opts = State.options?.ideas || [];
  const mix = [];
  const bull = opts.filter((o) => o.direction === 'bullish'), bear = opts.filter((o) => o.direction === 'bearish');
  for (let i = 0; i < 4; i++) { if (bull[i]) mix.push(bull[i]); if (bear[i]) mix.push(bear[i]); }
  paint($('ovOptions'), mix.length ? optionTable(mix, true) : empty('No options ideas', 'They appear once the engine finds a clear direction.'));
  const dca = Array.isArray(State.dca) ? State.dca : [];
  paint($('ovDca'), dca.length ? `<ul class="ledger">${dca.map((d) => `
    <li><button type="button" data-ticker="${esc(d.ticker)}"><b>${esc(d.ticker)}</b><span>${esc(d.rationale)}</span>
      <em class="${tone(d.sentiment)}">${d.sentiment_label === 'No data' ? 'No news score' : esc(d.sentiment_label)}</em></button></li>`).join('')}</ul>`
    : empty('Nothing here yet', 'The list fills in after the first scan.'));
  const rot = State.rotation;
  $('rotation').hidden = !rot?.rotation_signal;
  if (rot?.rotation_signal) $('rotation').textContent = rot.narrative + '.';
}

function renderRegime() {
  const r = State.regime;
  if (!r) return void paint($('regime'), empty('Working it out', 'Trend, news and volatility are being scored.'));
  const [name, line] = REGIME[r.regime] || [words(r.regime), ''];
  const parts = [['Trend', r.components?.tech_bias], ['News', r.components?.news_sentiment], ['Reddit', r.components?.reddit_momentum]]
    .filter(([, v]) => has(v));
  const counts = [[State.ideas?.buys?.length, 'long ideas'], [State.ideas?.sells?.length, 'short ideas'], [flowAlerts().length, 'flow alerts']];
  paint($('regime'), `
    <p class="regime-name">${name}</p>
    <p class="regime-line">${line} Score ${score(r.regime_score)}${has(r.vix_level) ? `, VIX ${Number(r.vix_level).toFixed(1)}` : ''}.</p>
    <dl class="factors">${parts.map(([k, v]) => `<div><dt>${k}</dt><dd>${lean(v)}</dd><dd class="figure ${tone(v)}">${score(v)}</dd></div>`).join('')}</dl>
    <ul class="plan">${(r.actions || []).slice(0, 4).map((a) => `<li>${esc(a)}</li>`).join('')}</ul>
    <p class="counts">${counts.filter(([n]) => has(n)).map(([n, l]) => `<span><b>${n}</b> ${l}</span>`).join('')}</p>`);
}

function renderAlerts() {
  const list = State.briefing?.alerts || [];
  paint($('ovAlerts'), list.length ? `<ul class="alerts">${list.map((a) => {
    const t = a.data?.ticker;
    return `<li>${t ? tickerButton(t) : ''}<div><b>${esc(alertTitle(a))}</b><p>${esc(a.body)}</p></div></li>`;
  }).join('')}</ul>` : empty('Quiet', 'Nothing has crossed an alert level.'));
}

function alertTitle(a) {
  const d = a.data || {}, side = d.direction === 'bearish' ? 'bearish' : 'bullish';
  switch (a.type) {
    case 'REGIME': return `Regime: ${(REGIME[d.regime] || ['unknown'])[0].toLowerCase()}`;
    case 'WHALE_BLOCK': return `Unusual volume, ${side}, ${bigMoney(d.size_usd)}`;
    case 'OPTIONS_SWEEP': return `${d.details?.strike ? 'Options sweep' : 'Possible options sweep'}, ${side}, ${bigMoney(d.size_usd)}`;
    case 'INSIDER_FLOW': return `Insiders net ${d.direction === 'bearish' ? 'selling' : 'buying'}, ${bigMoney(d.size_usd)}`;
    case 'SENTIMENT_SPIKE': return `Mentions up ${Math.round(d.pct_change || 0)}% in 3 hours`;
    case 'ROTATION': return 'Money rotating to infrastructure';
    default: return words(a.type);
  }
}

// ── Ideas ───────────────────────────────────────────────────────────────────
function ideaTable(list, brief = false) {
  if (!list.length) return empty('No ideas on this side', 'The engine found nothing with a clear enough signal.');
  return `<div class="table-wrap"><table class="grid">
    <thead><tr><th>Ticker</th><th>Signal</th><th class="n">Price</th>${brief ? '' : '<th class="n">Target</th><th class="n">Stop</th><th class="n">Reward to risk</th>'}<th>Conviction</th>${brief ? '' : '<th>Why</th>'}</tr></thead>
    <tbody>${list.map((o) => { const t = actionTone(o.action); return `
      <tr data-ticker="${esc(o.ticker)}" tabindex="0">
        <td><b>${esc(o.ticker)}</b><small>${esc(o.sector || '')}</small></td>
        <td class="${t}">${esc(words(o.action))}</td>
        <td class="n">${money(o.price)}</td>
        ${brief ? '' : `<td class="n">${money(o.target)}</td><td class="n">${money(o.stop)}</td><td class="n">${has(o.risk_reward) ? Number(o.risk_reward).toFixed(1) + ' to 1' : '\u2013'}</td>`}
        <td class="conv">${meter(o.conviction, t)}<span>${o.conviction}%</span></td>
        ${brief ? '' : `<td class="why">${esc((o.signals || []).join('. '))}</td>`}
      </tr>`; }).join('')}</tbody></table></div>`;
}

function renderIdeas() {
  paint($('ideas'), State.ideas ? ideaTable(State.ideas[State.side] || []) : empty('Scoring tickers', 'The first scan takes a moment.'));
}

// ── Options ─────────────────────────────────────────────────────────────────
function contractText(o) {
  const k = (v) => '$' + Number(v).toLocaleString('en-US');
  const when = new Date(o.expiry + 'T12:00:00Z').toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' });
  const side = o.type === 'PUT' ? 'put' : 'call';
  return `${k(o.strike)}${has(o.short_strike) ? ` and ${k(o.short_strike)} ${side}s` : ` ${side}`}, ${when}`;
}

function optionTable(list, brief = false) {
  if (!list.length) return empty('No ideas in this direction', 'Try the other side.');
  return `<div class="table-wrap"><table class="grid">
    <thead><tr><th>Ticker</th><th>Strategy</th><th>Contract</th><th class="n">Breakeven</th>${brief ? '' : '<th class="n">Stock price</th><th>Conviction</th><th>Why</th>'}</tr></thead>
    <tbody>${list.map((o) => { const t = DIRECTION[o.direction] || 'flat'; return `
      <tr data-ticker="${esc(o.ticker)}" tabindex="0">
        <td><b>${esc(o.ticker)}</b><small class="${t}">${words(o.direction)}</small></td>
        <td>${esc(o.strategy)}</td><td>${esc(contractText(o))}</td><td class="n">${has(o.breakeven) ? money(o.breakeven) : '\u2013'}</td>
        ${brief ? '' : `<td class="n">${money(o.underlying_price)}</td><td class="conv">${meter(o.conviction, t)}<span>${o.conviction}%</span></td><td class="why">${esc(o.rationale)}</td>`}
      </tr>`; }).join('')}</tbody></table></div>`;
}

function renderOptions() {
  const all = State.options?.ideas || [];
  const list = State.dir === 'all' ? all : all.filter((o) => o.direction === State.dir);
  $('optLede').textContent = State.options?.expiry
    ? 'Built from the ideas list. Breakevens are rough estimates, so check the live chain before you trade.' : '';
  paint($('options'), State.options ? optionTable(list) : empty('Building ideas', 'They follow from the ideas list.'));
}

// ── Flow ────────────────────────────────────────────────────────────────────
const flowAlerts = () => (State.briefing?.alerts || []).filter((a) => ['WHALE_BLOCK', 'OPTIONS_SWEEP', 'INSIDER_FLOW', 'SENTIMENT_SPIKE'].includes(a.type));

function renderFlow() {
  const all = flowAlerts();
  const list = State.flow === 'all' ? all : all.filter((a) => a.type === State.flow);
  const sum = (d) => all.filter((a) => a.data?.direction === d).reduce((s, a) => s + (a.data.size_usd || 0), 0);
  const up = sum('bullish'), dn = sum('bearish'), share = up + dn ? Math.round((up / (up + dn)) * 100) : 0;
  paint($('flowSummary'), up + dn ? `
    <div class="balance"><p><b class="bull">${bigMoney(up)}</b> bullish</p>
      <span class="balance-bar" role="img" aria-label="${share}% bullish by size"><i class="bull" style="width:${share}%"></i><i class="bear" style="width:${100 - share}%"></i></span>
      <p class="end"><b class="bear">${bigMoney(dn)}</b> bearish</p></div>` : '');
  paint($('flow'), list.length ? `<ul class="flow">${list.map(flowRow).join('')}</ul>`
    : empty('No flow to show', isLive() ? 'Insider filings, unusual volume and sweeps appear here when they are found.' : 'Connect a price feed to scan for unusual volume and insider filings.'));
}

function flowRow(a) {
  const d = a.data || {}, x = d.details || {}, t = DIRECTION[d.direction] || 'flat';
  const facts = [
    has(x.price_change_pct) && `Price moved ${Number(x.price_change_pct).toFixed(2)}%`,
    x.strike && `$${x.strike} strike`, x.expiry && `expires ${x.expiry}`, has(x.open_interest) && `${Number(x.open_interest).toLocaleString()} open interest`,
    has(x.net_shares) && `${Number(x.net_shares).toLocaleString()} shares net`, x.transactions && `${x.transactions} filings`, x.trade_date && `on ${x.trade_date}`,
  ].filter(Boolean);
  const near = (d.ripple?.ripple_effects || []).slice(0, 3).map((r) => r.sector_name);
  return `<li>${d.ticker ? tickerButton(d.ticker) : ''}
    <div><b class="${t}">${esc(alertTitle(a))}</b><p>${esc(a.body)}</p>
      ${facts.length ? `<p class="faint">${esc(facts.join(', '))}</p>` : ''}
      ${near.length ? `<p class="faint">Related: ${esc(near.join(', '))}</p>` : ''}</div>
    <time>${d.alerted_at ? ago(Date.parse(d.alerted_at) / 1000) : ''}</time></li>`;
}

// ── News ────────────────────────────────────────────────────────────────────
function renderNews() {
  const tab = State.newsTab, s = State.central;
  const list = tab === 'central' ? s?.headlines || [] : State.news[tab] || [];
  const srcs = (s?.sources || []).filter((x) => x.state === 'ok').map((x) => x.name);
  $('newsLede').textContent = srcs.length ? `From ${srcs.join(', ')}. The number is how bullish or bearish the words are, from \u2212100 to +100.` : '';
  paint($('news'), storiesHtml(list, s, 120));
}

// ── Sectors ─────────────────────────────────────────────────────────────────
function renderSectors() {
  const sectors = (State.heatmap?.sectors || []).filter((s) => State.layer === 'all' || s.layer === State.layer);
  if (!State.heatmap) return void paint($('sectorMap'), empty('Scoring tickers', 'The first scan takes a moment.'));
  paint($('sectorMap'), sectors.map((s) => `
    <section class="sector"><header><h3>${esc(s.name)}</h3><span class="figure ${tone(s.aggregate)}">${score(s.aggregate)}</span></header>
      <div class="tiles">${[...s.tiles].sort((a, b) => b.net_score - a.net_score).map((t) => `
        <button class="tile ${tone(t.net_score, 0.05)}" type="button" data-ticker="${esc(t.ticker)}" style="--k:${Math.min(1, Math.abs(t.net_score) * 1.5).toFixed(2)}">
          <b>${esc(t.ticker)}</b><span>${score(t.net_score)}</span><small>${money(t.price)}</small></button>`).join('')}</div>
    </section>`).join(''));
}

// ── Webull ──────────────────────────────────────────────────────────────────
async function loadPortfolio() {
  const p = await call('getWebullPortfolio');
  if (p) State.portfolio = p;
  renderPortfolio();
}

function renderPortfolio() {
  const p = State.portfolio, el = $('portfolio'), pick = $('pfAccount');
  if (!p) return void paint(el, empty('Loading your account', ''));
  pick.hidden = (p.accounts || []).length < 2;
  paint(pick, (p.accounts || []).map((a) => `<option value="${esc(a.id)}"${a.selected ? ' selected' : ''}>${esc(a.label)}</option>`).join(''));
  if (!p.configured) return void paint(el, empty('Webull is not connected', p.message || '', keysButton('webull', 'Connect Webull')));
  const b = p.balance || {};
  const figures = [['Account value', b.total_asset, ''], ['Invested', b.market_value, ''], ['Cash', b.cash, ''],
                   ['Open profit or loss', b.unrealized_pl, tone(b.unrealized_pl, 0.005)], ['Today', b.day_pl, tone(b.day_pl, 0.005)]].filter(([, v]) => has(v));
  const plus = (v) => (v > 0 ? '+' : '') + exact(v);
  paint(el, `
    ${p.error ? `<p class="hint warn">${esc(p.error)}</p>` : ''}
    <dl class="totals">${figures.map(([k, v, t]) => `<div><dt>${k}</dt><dd class="${t}">${t ? plus(v) : exact(v)}</dd></div>`).join('')}</dl>
    ${p.positions?.length ? `<div class="table-wrap"><table class="grid">
      <thead><tr><th>Position</th><th class="n">Quantity</th><th class="n">Average cost</th><th class="n">Last</th><th class="n">Value</th><th class="n">Profit or loss</th><th class="n">Change</th></tr></thead>
      <tbody>${p.positions.map((r) => { const t = tone(r.upl, 0.005); return `
        <tr data-ticker="${esc(r.symbol)}" tabindex="0"><td><b>${esc(r.symbol)}</b><small>${esc(r.contract || words(r.type))}</small></td>
          <td class="n">${has(r.qty) ? Number(r.qty).toLocaleString('en-US') : '\u2013'}</td><td class="n">${exact(r.avg_cost)}</td><td class="n">${exact(r.last)}</td>
          <td class="n">${exact(r.market_value)}</td><td class="n ${t}">${plus(r.upl)}</td><td class="n ${t}">${has(r.upl_rate) ? pct(r.upl_rate * 100, 1) : '\u2013'}</td></tr>`; }).join('')}</tbody></table></div>`
      : empty('No open positions', `${p.account_label || 'This account'} holds nothing right now.`)}
    <p class="faint">${esc(p.account_label || '')} ${esc(p.account_id_masked || '')}. Read only: LA CENTRAL cannot place orders.</p>`);
}
