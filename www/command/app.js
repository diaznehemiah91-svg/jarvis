/* LA CENTRAL SRT command center: start-up, search, voice, keyboard. */

// ── Search and commands ─────────────────────────────────────────────────────
const COMMANDS = [
  ['Central', 'The globe, news and Discord', () => go('central')],
  ['Overview', 'Regime, strongest ideas, alerts', () => go('overview')],
  ['Sectors', 'Heat map by sector', () => go('sectors')],
  ['Ideas', 'Long and short', () => go('ideas')],
  ['Options', 'Both directions', () => go('options')],
  ['Flow', 'Unusual volume, sweeps, insiders', () => go('flow')],
  ['News', 'Every headline the agent read', () => go('news')],
  ['Webull', 'Your positions', () => go('portfolio')],
  ['Brief me', 'Read the market aloud', () => brief()],
  ['Read the news again', 'Run the agent now', () => runPass()],
  ['Refresh everything', 'Prices, sentiment and flow', () => sync()],
  ['Open the widget', 'Small window beside your charts', () => $('widgetBtn').click()],
  ['Keys', 'Connect accounts and feeds', () => openKeys()],
  ['Classic assistant', 'The original voice assistant page', () => { location.href = '/index.html'; }],
];
let found = [], pick = 0, askedFor = '';

function openPalette() {
  if ($('palette').open) return;
  $('palette').showModal();
  $('paletteInput').value = '';
  search();
}

function knownTickers() {
  const out = new Map();
  (State.watch?.quotes || []).forEach((q) => out.set(q.symbol, q.name || 'Your watchlist'));
  (State.heatmap?.sectors || []).forEach((s) => s.tiles.forEach((t) => { if (!out.get(t.ticker)) out.set(t.ticker, s.name); }));
  (State.central?.tickers || []).forEach((t) => { if (!out.has(t.ticker)) out.set(t.ticker, 'In the news'); });
  return out;
}

function search() {
  const q = $('paletteInput').value.trim().toLowerCase();
  const cmds = COMMANDS.filter(([t, s]) => !q || `${t} ${s}`.toLowerCase().includes(q)).map(([title, sub, run]) => ({ title, sub, run }));
  const tick = [...knownTickers()].filter(([t, n]) => !q || t.toLowerCase().startsWith(q) || n.toLowerCase().includes(q))
    .slice(0, q ? 12 : 8).map(([t, n]) => ({ title: t, sub: n, run: () => openDrawer(t) }));
  found = q ? [...tick, ...cmds] : [...cmds, ...tick];
  pick = 0;
  drawFound();
  // Ask the engine for symbols this page does not know yet.
  if (q.length > 0) {
    askedFor = q;
    call('searchTicker', q, 8).then((rows) => {
      if (askedFor !== q || !Array.isArray(rows)) return;
      const have = new Set(found.map((f) => f.title));
      const extra = rows.filter((r) => !have.has(r.symbol)).map((r) => ({ title: r.symbol, sub: r.name || r.sector, run: () => openDrawer(r.symbol) }));
      if (extra.length) { found = [...found.slice(0, tick.length), ...extra, ...found.slice(tick.length)]; drawFound(); }
    });
  }
}

function drawFound() {
  $('paletteList')._html = null;
  paint($('paletteList'), found.map((f, i) => `<li role="option" id="opt${i}" data-i="${i}" aria-selected="${i === pick}"><b>${esc(f.title)}</b><span>${esc(f.sub || '')}</span></li>`).join('')
    || '<li class="none">Nothing matches. Try a ticker symbol.</li>');
  $('paletteInput').setAttribute('aria-activedescendant', found.length ? 'opt' + pick : '');
  $('paletteList').querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' });
}

function choose(i) {
  const f = found[i];
  if (!f) return;
  $('palette').close();
  f.run();
}

function initPalette() {
  $('searchBtn').addEventListener('click', openPalette);
  $('paletteInput').addEventListener('input', search);
  $('paletteInput').addEventListener('keydown', (e) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (step) { e.preventDefault(); pick = (pick + step + found.length) % (found.length || 1); drawFound(); }
    if (e.key === 'Enter') { e.preventDefault(); choose(pick); }
  });
  $('paletteList').addEventListener('click', (e) => { const li = e.target.closest('[data-i]'); if (li) choose(Number(li.dataset.i)); });
  $('palette').addEventListener('click', (e) => { if (e.target === $('palette')) $('palette').close(); });
}

// ── Voice ───────────────────────────────────────────────────────────────────
function moodLine() {
  const s = State.central;
  if (!has(s?.news?.score)) return '';
  const lean = (v) => ({ bull: 'leans bullish', bear: 'leans bearish', flat: 'is mixed' }[tone(v)]);
  return `The news ${lean(s.news.score)}.` + (has(s.room?.score) ? ` Your Discord ${lean(s.room.score)}.` : '');
}

function sessionLine() {
  const c = State.clock;
  if (!c) return '';
  const next = { pre: 'opens', open: 'closes' }[c.session];
  return `${c.label}.` + (next && c.next_at ? ` It ${next} in ${until(c.next_at).replace('h', ' hours').replace('m', ' minutes')}.` : '');
}

function brief() {
  if (!window.Voice) return;
  const r = State.regime, top = State.ideas?.buys?.[0], bottom = State.ideas?.sells?.[0], s = State.central;
  const lines = ['La Central.', sessionLine(), s?.read?.text || moodLine()];
  if (isLive()) {
    if (r) lines.push(`Market regime is ${(REGIME[r.regime] || ['unclear'])[0].toLowerCase()}.`);
    if (top) lines.push(`Strongest long idea: ${top.ticker}, ${top.conviction} percent conviction.`);
    if (bottom) lines.push(`Strongest short idea: ${bottom.ticker}, ${bottom.conviction} percent.`);
  } else {
    lines.push('No live prices are connected, so I am leaving out trade ideas.');
  }
  Voice.speak(lines.filter(Boolean).join(' '), { force: true });
}

let lastAlert = 0;
function announceNews(before, after) {
  const seen = new Set(before.map((h) => h.id)), now = Date.now() / 1000;
  const big = after.find((h) => !seen.has(h.id) && Math.abs(h.score) >= 0.5 && h.weight >= 0.7 && now - h.ts < 1200);
  if (!big || now - lastAlert < 120) return;
  lastAlert = now;
  window.Voice?.alert?.(big.headline, tone(big.score));
}

function renderSound() {
  document.body.classList.toggle('muted', !!window.Voice?.muted);
}

function initVoice() {
  if (!window.Voice) { $('briefBtn').disabled = $('talkBtn').disabled = true; return; }
  const bars = [...$('voiceBars').children];
  let hide = 0;
  Voice.on((v) => {
    const busy = ['loading', 'speaking', 'listening', 'blocked', 'error'].includes(v.state);
    clearTimeout(hide);
    if (busy) $('voice').hidden = false;
    else hide = setTimeout(() => { $('voice').hidden = true; }, 700);
    $('voice').dataset.state = v.state;
    $('talkBtn').setAttribute('aria-pressed', String(v.state === 'listening'));
    if (v.state === 'blocked') { $('voiceText').textContent = 'Click anywhere to turn on sound.'; hide = setTimeout(() => { $('voice').hidden = true; }, 5000); }
    else if (v.state === 'error') { $('voiceText').textContent = v.message || 'The voice stopped.'; hide = setTimeout(() => { $('voice').hidden = true; }, 4000); }
    else if (v.state === 'listening') $('voiceText').textContent = v.text || 'Listening';
    else if (v.text) $('voiceText').textContent = v.text;
    if (has(v.level)) bars.forEach((b, i) => { b.style.setProperty('--l', Math.max(0.12, v.level * (1 - Math.abs(i - 3) * 0.18)).toFixed(2)); });
  });
  $('briefBtn').addEventListener('click', brief);
  $('talkBtn').addEventListener('click', () => Voice.listen(command));
  $('voiceStop').addEventListener('click', () => { Voice.stop(); Voice.stopListening?.(); $('voice').hidden = true; });
  renderSound();
}

function command(said) {
  const t = said.toLowerCase();
  const say = (text) => Voice.speak(text, { force: true });
  const table = [
    [/brief|summary|report|what.?s (going on|happening)/, brief],
    [/split|discord|room|agree/, () => { go('central'); say(State.central?.compare?.text || 'There is nothing to compare yet.'); }],
    [/globe|map|central|earth|planet/, () => go('central')],
    [/overview|home|dashboard/, () => go('overview')],
    [/sector|heat ?map/, () => go('sectors')],
    [/option/, () => go('options')],
    [/flow|whale|sweep|insider/, () => go('flow')],
    [/news|headline/, () => go('news')],
    [/position|portfolio|account|webull/, () => go('portfolio')],
    [/idea|opportunit|long|short/, () => go('ideas')],
    [/regime/, () => { const r = State.regime; say(r ? `The regime is ${(REGIME[r.regime] || ['unclear'])[0]}.` : 'The regime is not ready yet.'); }],
    [/refresh|sync|update/, sync],
    [/widget|float/, () => $('widgetBtn').click()],
    [/mute|quiet|silence/, () => { Voice.setMuted(true); renderSound(); toast('Muted. Turn sound back on in Keys.'); }],
    [/stop|cancel/, () => Voice.stop()],
  ];
  // A ticker or company name wins over a screen name.
  const hit = [...knownTickers()].find(([sym, name]) => new RegExp(`\\b${sym}\\b`, 'i').test(said) && (sym.length > 2 || new RegExp(`\\b${sym}\\b`).test(said))
    || (name.length > 3 && !/watchlist|news/i.test(name) && t.includes(name.toLowerCase().split(' ')[0])));
  const act = table.find(([re]) => re.test(t));
  if (hit && !act) return openDrawer(hit[0]);
  if (act) return act[1]();
  say('I did not catch that. Try: brief me, show the news, or a ticker symbol.');
}

// ── Actions ─────────────────────────────────────────────────────────────────
async function runPass() {
  const s = await call('runCentralPass');
  if (s) { State.central = s; renderCentral(); toast('Reading the news again.'); setTimeout(loadCentral, 6000); }
}

let syncing = false;
async function sync() {
  if (syncing) return;
  syncing = true;
  $('syncBtn').classList.add('busy');
  await call('triggerBackgroundRefresh');
  await Promise.all([call('runFlowScan'), call('runCentralPass')]);
  await Promise.all([loadEngine(), loadWatch(), loadCentral(), loadRoom(), loadNews(), loadConnections()]);
  $('syncBtn').classList.remove('busy');
  syncing = false;
  toast('Everything is up to date.', 'good');
}

// ── Keyboard ────────────────────────────────────────────────────────────────
let ideaAt = -1;
function stepIdea(d) {
  const list = State.ideas?.[State.side] || [];
  if (!list.length) return;
  ideaAt = Math.max(0, Math.min(list.length - 1, ideaAt + d));
  openDrawer(list[ideaAt].ticker);
}

function initKeyboard() {
  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      $('palette').open ? $('palette').close() : openPalette();
      return;
    }
    const el = document.activeElement, typing = /^(INPUT|TEXTAREA|SELECT)$/.test(el?.tagName);
    if (e.key === 'Escape' && !$('palette').open && !$('keys').open) { closeDrawer(); window.Voice?.stop(); return; }
    if (typing || $('palette').open || $('keys').open || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === 'Enter' && el?.matches('tr[data-ticker]')) return openDrawer(el.dataset.ticker);
    if (el?.closest('.hub, .scroll, .tape')) return;       // these use the arrow keys themselves
    const n = Number(e.key);
    if (n >= 1 && n <= VIEWS.length) return go(VIEWS[n - 1]);
    const act = { '/': openPalette, ArrowDown: () => stepIdea(1), ArrowUp: () => stepIdea(-1), m: () => go('central'), v: () => $('talkBtn').click(), b: brief, r: sync }[e.key];
    if (act) { e.preventDefault(); act(); }
  });
}

// ── Clicks anywhere on a ticker, a screen link or a keys link ───────────────
function initClicks() {
  document.addEventListener('click', (e) => {
    const t = e.target.closest('[data-ticker], [data-goto], [data-keys], [data-range], [data-venue], #runPass');
    if (!t || e.target.closest('a')) return;
    if (t.id === 'runPass') runPass();
    else if (t.dataset.range) setRange(t.dataset.range);
    else if (t.dataset.venue) { const v = window.CentralGlobe?.EXCHANGES?.find((x) => x.id === t.dataset.venue); if (v) globe?.flyTo([v.lat, v.lon]); }
    else if (t.dataset.ticker) openDrawer(t.dataset.ticker);
    else if (t.dataset.goto) go(t.dataset.goto);
    else openKeys(t.dataset.keys);
  });
  document.querySelector('.rail').addEventListener('click', (e) => { const b = e.target.closest('[data-view]'); if (b) go(b.dataset.view); });
  $('syncBtn').addEventListener('click', sync);
  $('feedState').addEventListener('click', () => openKeys(isLive() ? State.data.provider : 'finnhub'));
  $('drawerClose').addEventListener('click', closeDrawer);
  $('pfAccount').addEventListener('change', async (e) => { const p = await call('setWebullAccount', e.target.value); if (p) { State.portfolio = p; renderPortfolio(); } });
  $('widgetBtn').addEventListener('click', (e) => {
    e.preventDefault();
    window.open('/widget/index.html', 'la-central-widget', 'popup,width=380,height=640');
  });
  onChips('ideaTabs', 'side', (v) => { State.side = v; ideaAt = -1; renderIdeas(); });
  onChips('optTabs', 'dir', (v) => { State.dir = v; renderOptions(); });
  onChips('flowTabs', 'flow', (v) => { State.flow = v; renderFlow(); });
  onChips('newsTabs', 'news', (v) => { State.newsTab = v; renderNews(); });
  onChips('layerFilter', 'layer', (v) => { State.layer = v; renderSectors(); globe?.setFilter(v); });
}

// Keep an always-on display awake.
async function stayAwake() {
  try { await navigator.wakeLock?.request('screen'); } catch { /* battery saver */ }
}

function opening() {
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  try { if (sessionStorage.getItem('central.opened')) return; sessionStorage.setItem('central.opened', '1'); } catch { return; }
  $('opening').hidden = false;
  setTimeout(() => $('opening').remove(), 1700);
}

// ── Start ───────────────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', async () => {
  opening();
  fillIcons();
  initClicks();
  initPalette();
  initKeyboard();
  initKeys();
  initVoice();
  initSay();
  initGlobeTools();
  startClock();
  route();
  window.addEventListener('hashchange', route);
  stayAwake();
  document.addEventListener('visibilitychange', () => { if (!document.hidden) { stayAwake(); loadWatch(); loadCentral(); loadRoom(); } });

  every(10, loadWatch)();
  every(15, loadCentral)();
  every(15, loadRoom)();
  every(30, loadConnections)();
  every(240, loadNews)();
  every(30, renderSession);
  every(60, async () => { feedGlobe(); });
  every(15, async () => { if (State.view === 'portfolio') await loadPortfolio(); });
  await every(60, loadEngine)();

  const hello = ['La Central is online.', sessionLine(), moodLine()].filter(Boolean).join(' ');
  window.Voice?.speak(hello);
});

window.CentralApp = { go, openDrawer, openKeys, sync, toast, State };
