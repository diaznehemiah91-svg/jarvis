/* LA CENTRAL SRT command center: state, data loading, header, navigation. */
const { call, esc, url, has, pct, money, score, tone, ago, until, icon, split, pref } = window.Central;
const $ = (id) => document.getElementById(id);

const State = {
  view: 'central',
  clock: null, data: null, connections: [],
  watch: null, central: null, room: null,
  regime: null, ideas: null, options: null, heatmap: null, briefing: null, dca: [], rotation: null,
  news: {}, portfolio: null,
  layer: 'all', side: 'buys', dir: 'all', flow: 'all', newsTab: 'central',
};

const isLive = () => State.data?.mode === 'LIVE';
const isSimulated = () => State.data?.mode === 'SIM';

// ── Small DOM helpers ───────────────────────────────────────────────────────
function fillIcons(root = document) {
  root.querySelectorAll('[data-ico]').forEach((el) => { el.innerHTML = icon(el.dataset.ico); el.removeAttribute('data-ico'); });
}

// Write only when the markup changed, so scroll position, focus and hover survive a refresh.
function paint(el, html) {
  if (!el || el._html === html) return false;
  el._html = html;
  el.innerHTML = html;
  return true;
}

function empty(title, text, button = '') {
  return `<div class="empty"><strong>${esc(title)}</strong>${esc(text)}${button ? `<br>${button}` : ''}</div>`;
}
const keysButton = (id, label) => `<button class="btn" type="button" data-keys="${id}">${esc(label)}</button>`;
const tickerButton = (t) => `<button class="tick" type="button" data-ticker="${esc(t)}">${esc(t)}</button>`;
const signed = (v) => `<span class="figure ${tone(v)}">${score(v)}</span>`;

let toastTimer = 0;
function toast(text, kind = '') {
  const el = document.createElement('p');
  el.className = 'toast ' + kind;
  el.textContent = text;
  $('toasts').replaceChildren(el);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.remove(), 5000);
}

// Pressed state for a row of chips.
function press(groupId, attr, value) {
  $(groupId)?.querySelectorAll('.chip').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset[attr] === value)));
}
function onChips(groupId, attr, fn) {
  $(groupId)?.addEventListener('click', (e) => {
    const b = e.target.closest('.chip');
    if (!b) return;
    press(groupId, attr, b.dataset[attr]);
    fn(b.dataset[attr]);
  });
}

// ── Loading ─────────────────────────────────────────────────────────────────
// One request at a time per job, slower while the window is hidden.
function every(seconds, job) {
  let busy = false;
  const run = async () => {
    if (busy) return;
    busy = true;
    try { await job(); } catch (e) { console.error(e); } finally { busy = false; }
  };
  let ticks = 0;
  setInterval(() => { ticks += 1; if (!document.hidden || ticks % 6 === 0) run(); }, seconds * 1000);
  return run;
}

async function loadWatch() {
  const w = await call('getWatchQuotes');
  if (!w) return engineDown(true);
  engineDown(false);
  const before = State.watch;
  State.watch = w;
  State.clock = w.clock || State.clock;
  renderTape();
  renderSession();
  if (before && isLive()) pulseQuotes(before.quotes, w.quotes);
}

async function loadCentral() {
  const s = await call('getCentralState');
  if (!s) return;
  const before = State.central;
  State.central = s;
  renderCentral(before);
  if (State.view === 'news') renderNews();
}

async function loadRoom() {
  const r = await call('getDiscordFeed', 40);
  if (!r) return;
  const before = State.room;
  State.room = r;
  renderRoom(before);
}

async function loadConnections() {
  const c = await call('getConnections');
  if (!c) return;
  State.connections = c.connections || [];
  State.data = c.data || State.data;
  renderFeedState();
  if (typeof renderKeysList === 'function') renderKeysList();
}

async function loadEngine() {
  const jobs = {
    regime: ['computeRegime'], ideas: ['getOpportunities', 16], options: ['getOptionsIdeas', 24],
    heatmap: ['getSectorHeatmap'], briefing: ['getFullBriefing'], dca: ['getDcaCandidates'], rotation: ['detectRotation'],
  };
  await Promise.all(Object.entries(jobs).map(async ([key, [name, ...args]]) => {
    const v = await call(name, ...args);
    if (v) State[key] = v;
  }));
  feedGlobe();
  renderView();
}

async function loadNews() {
  const [power, market] = await Promise.all([call('getPowerNews', 30), call('getMarketNews', 40)]);
  State.news = { power: power?.items || [], market: market?.items || [] };
  if (State.view === 'news') renderNews();
}

let down = false;
function engineDown(now) {
  if (now === down) return;
  down = now;
  document.body.classList.toggle('offline', now);
  if (now) toast('The engine is not answering. Check that LA CENTRAL is still running on this computer.', 'bad');
}

// ── Header ──────────────────────────────────────────────────────────────────
function startClock() {
  const draw = () => {
    const c = State.clock;
    const offset = c ? Date.parse(c.et + 'Z') / 1000 - c.now : null;
    $('clock').textContent = offset === null ? ''
      : new Date(Date.now() + offset * 1000).toISOString().slice(11, 19) + ' ET';
  };
  draw();
  setInterval(draw, 1000);
}

function renderSession() {
  const c = State.clock;
  if (!c) return;
  const verb = { pre: 'opens', open: 'closes', overnight: 'pre-market' }[c.session];
  const left = until(c.next_at);
  $('session').className = 'session ' + c.session;
  $('sessionName').textContent = c.label;
  $('sessionNext').textContent = [
    left && (verb ? `${verb} in ${left}` : `${String(c.next_label || '').toLowerCase()} in ${left}`), c.note,
  ].filter(Boolean).join('. ');
}

function renderFeedState() {
  const d = State.data;
  if (!d) return;
  const el = $('feedState');
  const kind = { LIVE: 'live', WAITING: 'waiting', SIM: 'off' }[d.mode] || 'off';
  el.querySelector('.dot').className = 'dot ' + kind;
  $('feedText').textContent = d.mode === 'LIVE' ? `${d.label} prices` : d.mode === 'WAITING' ? 'Waiting for prices' : 'No live prices';
  el.title = d.mode === 'LIVE' ? `Live prices for ${d.live_tickers} of ${d.tracked} tracked tickers` : 'Connect a price feed';
  renderSimNotice();
}

function renderSimNotice() {
  const show = State.data && !isLive() && State.view !== 'central';
  $('simNotice').hidden = !show;
  if (show) {
    $('simText').textContent = isSimulated()
      ? 'Prices, ideas and flow on this screen are made up until you connect a price feed. Do not trade on them.'
      : 'Your key is saved, but no price has arrived yet. Figures here fill in as quotes come through.';
  }
}

// ── Watchlist tape ──────────────────────────────────────────────────────────
let tapeKey = '';
const EXT_WORD = { pre: 'pre-market', post: 'after hours', overnight: 'overnight' };
function renderTape() {
  const el = $('tape'), w = State.watch;
  const quotes = (w?.quotes || []).filter((q) => has(q.price));
  if (!quotes.length) {
    tapeKey = '';
    const text = isSimulated() || !State.data
      ? 'Your watchlist shows up here once a price feed is connected.' : 'Waiting for the first quotes of your watchlist.';
    return void paint(el, `<p class="tape-empty">${text} <button class="link" type="button" data-keys="watchlist">Choose symbols</button></p>`);
  }
  const key = quotes.map((q) => q.symbol).join();
  if (key !== tapeKey) {
    tapeKey = key;
    const item = (q) => `<button class="q" type="button" data-ticker="${esc(q.symbol)}" data-sym="${esc(q.symbol)}">
      <b>${esc(q.symbol)}</b><span class="q-px"></span><span class="q-chg"></span><span class="q-ext"></span></button>`;
    const row = quotes.map(item).join('');
    el._html = null;
    paint(el, `<div class="tape-track" style="--n:${quotes.length}">${row}<span class="tape-copy" aria-hidden="true" inert>${row}</span></div>`);
    tapeFit();
  }
  const by = Object.fromEntries(quotes.map((q) => [q.symbol, q]));
  el.querySelectorAll('.q').forEach((b) => {
    const q = by[b.dataset.sym];
    if (!q) return;
    const px = b.querySelector('.q-px'), chg = b.querySelector('.q-chg'), ext = b.querySelector('.q-ext');
    const was = Number(px.dataset.v), now = q.price;
    if (px.textContent && was !== now) {
      px.classList.remove('up', 'dn');
      void px.offsetWidth;
      px.classList.add(now > was ? 'up' : 'dn');
    }
    px.dataset.v = now;
    px.textContent = money(now);
    chg.textContent = pct(q.chg_pct);
    chg.className = 'q-chg ' + tone(q.chg_pct, 0.005);
    ext.textContent = q.ext ? `${money(q.ext.price)} ${EXT_WORD[q.ext.session] || ''}` : '';
  });
}

// A list shorter than the window stands still instead of repeating itself.
function tapeFit() {
  const track = $('tape').querySelector('.tape-track');
  if (!track) return;
  track.classList.remove('still');
  track.classList.toggle('still', track.scrollWidth / 2 < $('tape').clientWidth);
}
window.addEventListener('resize', tapeFit);

// ── Navigation ──────────────────────────────────────────────────────────────
const VIEWS = ['central', 'overview', 'sectors', 'ideas', 'options', 'flow', 'news', 'portfolio'];
const OLD_LINKS = { worldmap: 'central', heatmap: 'sectors', opportunities: 'ideas' };

function go(view) {
  const v = OLD_LINKS[view] || view;
  State.view = VIEWS.includes(v) ? v : 'central';
  if (location.hash !== '#' + State.view) history.replaceState(null, '', '#' + State.view);
  document.body.dataset.view = State.view;
  document.querySelectorAll('.view').forEach((el) => el.classList.toggle('active', el.id === 'view-' + State.view));
  document.querySelectorAll('.rail [data-view]').forEach((b) => {
    if (b.dataset.view === State.view) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
  });
  $('stage').scrollTop = 0;
  renderSimNotice();
  placeGlobe();
  renderView();
}

function route() {
  const h = location.hash.slice(1);
  if (h.startsWith('keys')) {
    go(State.view);
    openKeys(h.split('/')[1]);
  } else {
    go(h || 'central');
  }
}

function renderView() {
  ({ central: () => renderCentral(), overview: renderOverview, sectors: renderSectors, ideas: renderIdeas, options: renderOptions,
     flow: renderFlow, news: renderNews, portfolio: loadPortfolio })[State.view]?.();
}
