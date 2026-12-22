/* Ticker detail. */

let drawerTicker = null, drawerRange = '1W', orderSim = null, drawerReturn = null;

async function openDrawer(ticker) {
  const t = String(ticker || '').toUpperCase();
  if (!t) return;
  if ($('drawer').hidden) drawerReturn = document.activeElement;
  drawerTicker = t;
  stopOrderSim();
  $('drawer').hidden = false;
  document.body.classList.add('has-drawer');
  $('drawerBody')._html = null;
  paint($('drawerBody'), `<h2 class="dw-name" id="drawerTitle">${esc(t)}</h2><p class="faint">Loading</p>`);
  $('drawerClose').focus({ preventScroll: true });
  if (State.view === 'central') { globe?.select(t); globe?.flyTo(t); }

  const [a, ripple, news] = await Promise.all([
    call('getTickerAssessment', t), call('getFlowRipple', t), call('getCompanyNews', t, 8),
  ]);
  if (drawerTicker !== t) return;
  paint($('drawerBody'), drawerHtml(t, a || {}, ripple || {}, news?.items || []));
  mountChart(t);
  const sim = $('drawerBody').querySelector('details.sim');
  sim?.addEventListener('toggle', () => (sim.open ? startOrderSim(a?.net_score || 0) : stopOrderSim()));
  if (isLive() && a?.action === 'STRONG BUY') window.Voice?.alert?.(`${t}. Strong buy signal at ${a.conviction} percent conviction.`, 'bull');
}

function closeDrawer() {
  if ($('drawer').hidden) return;
  $('drawer').hidden = true;
  document.body.classList.remove('has-drawer');
  stopOrderSim();
  drawerTicker = null;
  $('drawerBody')._html = null;
  $('drawerBody').replaceChildren();
  globe?.select(null);
  drawerReturn?.focus?.({ preventScroll: true });
}

function drawerHtml(t, a, ripple, news) {
  const q = (State.watch?.quotes || []).find((x) => x.symbol === t) || {};
  const price = has(q.price) ? q.price : a.price, chg = has(q.chg_pct) ? q.chg_pct : a.change_pct;
  const c = (State.central?.tickers || []).find((x) => x.ticker === t);
  const side = actionTone(a.action || '');
  const drivers = [['Trend', a.components?.technical], ['Sentiment', a.components?.sentiment], ['Flow', a.components?.flow], ['Regime fit', a.components?.regime_fit]]
    .filter(([, v]) => has(v));
  const near = (ripple.ripple_effects || []).filter((r) => r.tickers?.length);
  const made = isSimulated();
  return `
    <header class="dw-head">
      <h2 class="dw-name" id="drawerTitle">${esc(t)}</h2>
      <p class="dw-sector">${esc(q.name || a.sector || '')}</p>
      <p class="dw-price">${money(price)} <span class="${tone(chg, 0.005)}">${has(chg) ? pct(chg) : ''}</span>${made ? ' <em class="made">Simulated</em>' : ''}</p>
      ${q.ext ? `<p class="faint">${money(q.ext.price)} (${pct(q.ext.chg_pct)}) ${q.ext.session === 'overnight' ? 'overnight' : 'outside regular hours'}</p>` : ''}
    </header>

    <section class="block">
      <h3 class="rule">News and Discord</h3>
      ${c ? `<div${c.state === 'not_enough' ? ' class="unsure"' : ''}>${split({ news: c.news, room: c.room })}</div>
        <p>News ${signed(c.news)} from ${plural(c.news_n, 'headline')}. Discord ${signed(c.room)} from ${plural(c.room_n, 'opinion')}${c.authors ? ` by ${plural(c.authors, 'person', 'people')}` : ''}.${c.state === 'not_enough' ? ' Not enough on both sides to compare yet.' : ''}</p>`
      : `<p class="dim">Neither the headlines nor your Discord mention ${esc(t)} in the last day.</p>`}
    </section>

    <section class="block">
      <h3 class="rule">Chart
        <span class="seg">${['1D', '1W', '1M'].map((r) => `<button class="chip" type="button" data-range="${r}" aria-pressed="${r === drawerRange}">${r}</button>`).join('')}</span></h3>
      <div class="chart" id="tvChart"></div>
      <p class="faint">Chart by TradingView.</p>
    </section>

    ${a.action ? `<section class="block">
      <h3 class="rule">Engine signal${made ? ', simulated' : ''}</h3>
      <p class="signal ${side}">${esc(words(a.action))}</p>
      <p class="conv">${meter(a.conviction, side)}<span>${a.conviction}% conviction</span></p>
      <dl class="factors">${drivers.map(([k, v]) => `<div><dt>${k}</dt><dd>${lean(v)}</dd><dd class="figure ${tone(v)}">${score(v)}</dd></div>`).join('')}</dl>
      ${has(a.target) ? `<dl class="totals small"><div><dt>Entry</dt><dd>${money(a.entry)}</dd></div><div><dt>Target</dt><dd>${money(a.target)}</dd></div>
        <div><dt>Stop</dt><dd>${money(a.stop)}</dd></div><div><dt>Reward to risk</dt><dd>${has(a.risk_reward) ? a.risk_reward + ' to 1' : '\u2013'}</dd></div></dl>` : ''}
      <p class="dim">${esc((a.signals || []).join('. '))}${a.signals?.length ? '.' : ''} Research, not advice.</p>
    </section>` : ''}

    <section class="block">
      <h3 class="rule">Headlines</h3>
      ${news.length ? storiesHtml(news, null, 8) : `<p class="dim">No recent headlines for ${esc(t)}.</p>`}
    </section>

    ${near.length ? `<section class="block"><h3 class="rule">Related sectors</h3>
      ${near.map((r) => `<p class="near"><span>${esc(r.sector_name)}</span>${r.tickers.map(tickerButton).join('')}</p>`).join('')}</section>` : ''}

    <details class="sim"><summary>Order flow illustration</summary>
      <p class="dim">Drawn from the signal score above. This is not real order data.</p>
      <canvas id="cvdChart" class="cvd"></canvas>
      <div class="balance"><p id="obiBidText">50% bid</p><span class="balance-bar"><i class="bull" id="obiBid" style="width:50%"></i><i class="bear" id="obiAsk" style="width:50%"></i></span><p class="end" id="obiAskText">50% ask</p></div>
    </details>`;
}

// ── TradingView's free chart, loaded the first time a ticker opens ──────────
let tvReady = null;
function loadTradingView() {
  tvReady ??= new Promise((ok, fail) => {
    const s = document.createElement('script');
    s.src = 'https://s3.tradingview.com/tv.js';
    s.onload = ok;
    s.onerror = () => { tvReady = null; fail(new Error('blocked')); };
    document.head.appendChild(s);
  });
  return tvReady;
}

const RANGES = { '1D': '15', '1W': '60', '1M': 'D' };

function mountChart(t) {
  const host = $('tvChart');
  if (!host) return;
  host.replaceChildren();
  const range = drawerRange;
  loadTradingView().then(() => {
    if (drawerTicker !== t || drawerRange !== range || !$('tvChart')) return;
    new TradingView.widget({
      container_id: 'tvChart', autosize: true, symbol: t, interval: RANGES[range], range,
      timezone: 'America/New_York', theme: 'dark', style: '1', locale: 'en', toolbar_bg: '#000000',
      allow_symbol_change: false, hide_side_toolbar: true, studies: ['STD;EMA'],
      studies_overrides: { 'moving average exponential.length': 21 },
      overrides: {
        'paneProperties.background': '#000000', 'paneProperties.backgroundType': 'solid',
        'paneProperties.vertGridProperties.color': 'rgba(255,214,153,0.06)', 'paneProperties.horzGridProperties.color': 'rgba(255,214,153,0.06)',
        'mainSeriesProperties.candleStyle.upColor': '#00E676', 'mainSeriesProperties.candleStyle.downColor': '#FF5252',
      },
    });
  }).catch(() => { if ($('tvChart')) $('tvChart').innerHTML = '<p class="dim">The chart needs an internet connection to TradingView.</p>'; });
}

function setRange(r) {
  drawerRange = r;
  $('drawerBody').querySelectorAll('[data-range]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.range === r)));
  mountChart(drawerTicker);
}

// ── Order flow illustration (simulated, and labelled so) ────────────────────
function startOrderSim(bias) {
  stopOrderSim();
  orderSim = window.MicroSim?.create('cvdChart', {
    bias,
    onImbalance: (v) => {
      const bid = Math.round(v * 100);
      if (!$('obiBid')) return;
      $('obiBid').style.width = bid + '%';
      $('obiAsk').style.width = 100 - bid + '%';
      $('obiBidText').textContent = bid + '% bid';
      $('obiAskText').textContent = 100 - bid + '% ask';
    },
  });
  orderSim?.start();
}
function stopOrderSim() { orderSim?.destroy(); orderSim = null; }
