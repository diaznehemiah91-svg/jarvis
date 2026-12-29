/* The Central screen: the globe, news against Discord, headlines and the room. */

// ── The one globe, moved to whichever screen shows it ───────────────────────
let globe = null;

function globeSpot() {
  if (State.view === 'central') {
    const wide = window.innerWidth >= 1100;
    const side = wide ? Math.min(400, Math.max(320, window.innerWidth * 0.25)) : 0;
    return { el: $('hub'), hall: true, wheel: wide, inset: { left: side, right: side, top: wide ? 48 : 0, bottom: wide ? 72 : 0 } };
  }
  if (State.view === 'overview') return { el: $('ovGlobe'), hall: false, wheel: false, inset: { left: 0, right: 0, top: 0, bottom: 0 } };
  if (State.view === 'sectors') return { el: $('sectorGlobe'), hall: false, wheel: false, inset: { left: 0, right: 0, top: 0, bottom: 0 } };
  return null;
}

function placeGlobe() {
  const spot = globeSpot();
  if (!spot || !window.CentralGlobe) return;
  const { el, ...opts } = spot;
  if (!globe) {
    globe = CentralGlobe.create(el, {
      ...opts,
      onTicker: (t) => openDrawer(t),
      onExchange: () => renderVenues(),
      onState: onGlobeState,
    });
    const spin = pref.get('spin', '1') === '1';
    globe?.setRotate(spin);
    feedGlobe();
  } else {
    globe.mount(el, opts);
  }
  globe?.setFilter(State.view === 'sectors' ? State.layer : 'all');
}

function onGlobeState(state, info) {
  if (state !== 'view' || !info) return;
  $('gRotate').setAttribute('aria-pressed', String(!!info.rotating));
  $('gSun').setAttribute('aria-pressed', String(!!info.followingSun));
}

function globeTiles() {
  const best = {};
  (State.heatmap?.sectors || []).forEach((s) => s.tiles.forEach((t) => {
    if (!best[t.ticker] || Math.abs(t.net_score) > Math.abs(best[t.ticker].net_score)) {
      best[t.ticker] = { ...t, sector: s.name, layer: s.layer, simulated: isSimulated() };
    }
  }));
  const quotes = Object.fromEntries((State.watch?.quotes || []).map((q) => [q.symbol, q]));
  return Object.values(best).map((t) => ({ ...t, chg_pct: quotes[t.ticker]?.chg_pct ?? t.change_pct ?? null }));
}

function feedGlobe() {
  if (!globe) return;
  globe.setTiles(globeTiles());
  globe.setAlerts(State.briefing?.alerts || []);
  if (State.clock) globe.setClock(State.clock);
  renderVenues();
}

function initGlobeTools() {
  onChips('globeModes', 'mode', (m) => globe?.setMode(m));
  $('gRotate').addEventListener('click', () => {
    const on = !globe?.isRotating();
    globe?.setRotate(on);
    pref.set('spin', on ? '1' : '0');
    $('gRotate').setAttribute('aria-pressed', String(on));
  });
  $('gSun').addEventListener('click', () => globe?.followSun(!globe.isFollowingSun()));
  $('gIn').addEventListener('click', () => globe?.zoomBy(1.3));
  $('gOut').addEventListener('click', () => globe?.zoomBy(1 / 1.3));
  $('gReset').addEventListener('click', () => globe?.reset());
  let t = 0;
  window.addEventListener('resize', () => { clearTimeout(t); t = setTimeout(placeGlobe, 120); });
}

// Light runs down the floor lines only when something really arrived.
function pulseNew(channel, before, after, keyOf, toneOf) {
  if (!globe || !before) return;
  const seen = new Set(before.map(keyOf));
  after.filter((x) => !seen.has(keyOf(x))).slice(0, 5).forEach((x, i) =>
    setTimeout(() => globe.pulse(channel, toneOf(x) || 0), i * 260));
}

function pulseQuotes(before, after) {
  if (!globe || State.view !== 'central') return;
  const was = Object.fromEntries(before.map((q) => [q.symbol, q.price]));
  const moved = after.filter((q) => has(q.price) && has(was[q.symbol]) && was[q.symbol] !== q.price);
  if (!moved.length) return;
  const net = moved.reduce((s, q) => s + Math.sign(q.price - was[q.symbol]), 0) / moved.length;
  globe.pulse('quotes', net);
}

// ── World exchanges ─────────────────────────────────────────────────────────
const MAIN_VENUES = ['NYSE', 'LSE', 'XETRA', 'NSE', 'HKEX', 'TSE', 'ASX'];
function renderVenues() {
  const all = globe?.exchanges?.() || [];
  const rows = MAIN_VENUES.map((id) => all.find((x) => x.id === id)).filter(Boolean);
  paint($('venues'), rows.map((v) => `
    <button class="venue ${v.state}" type="button" data-venue="${esc(v.id)}" title="${esc(v.name)}">
      <i class="lamp"></i><span>${esc(v.city)}</span><time>${esc(v.local)}</time><em>${esc(v.label)}</em>
    </button>`).join(''));
}

// ── News against Discord ────────────────────────────────────────────────────
function renderCentral(before) {
  const s = State.central;
  if (!s) return;
  paint($('marketSplit'), marketSplitHtml(s));
  drawHistory($('history'), s.history || []);
  $('tickersTitle').textContent = s.room?.connected ? 'Where they split' : 'Most in the news';
  paint($('tickerSplits'), tickerSplitsHtml(s));
  paint($('centralStories'), storiesHtml(s.headlines || [], s, 40));
  if (before) pulseNew('news', before.headlines || [], s.headlines || [], (h) => h.id, (h) => h.score);
  if (before) announceNews(before.headlines || [], s.headlines || []);
}

const plural = (n, one, many = one + 's') => `${n} ${n === 1 ? one : many}`;

function marketSplitHtml(s) {
  const n = s.news || {}, r = s.room || {};
  const age = s.generated_at ? ago(s.generated_at) : '';
  const status = s.running ? 'Reading now' : s.generated_at
    ? `Read ${age === 'now' ? 'just now' : age + ' ago'}${s.next_at ? `, next in ${until(s.next_at) || '1m'}` : ''}` : 'Starting';
  if (!s.generated_at && s.status !== 'error') {
    return empty('Reading the news', 'The agent is collecting headlines for the first time. This takes a few seconds.');
  }
  const roomNote = r.connected
    ? `${plural(r.n || 0, 'opinion')} from ${plural(r.authors || 0, 'person', 'people')}`
    : 'Not connected';
  return `
    <div class="duel">
      <div><span class="who"><i class="key news"></i>News</span><strong class="big ${tone(n.score)}">${score(n.score)}</strong><small>${plural(n.n || 0, 'headline')}</small></div>
      <div class="end"><span class="who">Discord<i class="key room"></i></span><strong class="big ${tone(r.score)}">${score(r.score)}</strong><small>${esc(roomNote)}</small></div>
    </div>
    <div${s.compare?.state === 'not_enough' ? ' class="unsure"' : ''}>${split({ news: n.score, room: r.score })}</div>
    ${s.compare?.text ? `<p class="verdict">${esc(s.compare.text)}</p>` : ''}
    <figure class="history" id="history" aria-label="News and Discord scores over the last three days"></figure>
    ${s.read?.text && s.read.text !== s.compare?.text ? `<p class="read">${esc(s.read.text)}</p>` : ''}
    ${!r.connected ? `<p class="hint">${esc(r.message || 'Connect Discord to compare your room with the news.')} <button class="link" type="button" data-keys="discord">Connect Discord</button></p>` : ''}
    ${s.message ? `<p class="hint warn">${esc(s.message)}</p>` : ''}
    <p class="agent"><span>${esc(status)}${s.read?.by === 'claude' ? ', written by Claude' : ''}</span>
      <button class="link" type="button" id="runPass"${s.running ? ' disabled' : ''}>Read again</button></p>`;
}

function tickerSplitsHtml(s) {
  const rows = (s.tickers || []).filter((t) => has(t.news) || has(t.room)).slice(0, 14);
  if (!rows.length) return empty('No tickers yet', 'Tickers appear here once headlines or messages mention them.');
  const word = { opposite: 'Opposite', room_hotter: 'Discord more bullish', news_hotter: 'News more bullish', agree: 'Agree' };
  // Rows that can be compared come first. One line then speaks for all the others.
  const first = rows.findIndex((t) => t.state === 'not_enough');
  return `<div class="pairs">${rows.map((t, i) => `${s.room?.connected && i === first ? '<p class="pairs-note">Not enough on both sides to compare yet</p>' : ''}
    <button class="pair${t.state === 'not_enough' ? ' unsure' : ''}" type="button" data-ticker="${esc(t.ticker)}" title="News ${score(t.news)} from ${plural(t.news_n, 'headline')}, Discord ${score(t.room)} from ${plural(t.room_n, 'opinion')}">
      <b>${esc(t.ticker)}</b>${split({ news: t.news, room: t.room, small: true })}
      <span class="pair-px ${tone(t.chg_pct, 0.005)}">${has(t.chg_pct) ? pct(t.chg_pct) : ''}</span>
      <em class="${t.state === 'opposite' ? 'hot' : ''}">${word[t.state] || ''}</em>
    </button>`).join('')}</div>`;
}

// Two lines over three days. Named at their ends, values on hover.
function drawHistory(el, rows) {
  if (!el) return;
  const pts = rows.filter((r) => has(r.news) || has(r.room));
  if (pts.length < 3) { el.hidden = true; return; }
  el.hidden = false;
  const key = pts.length + ':' + pts[pts.length - 1].ts;
  if (el._key === key) return;
  el._key = key;
  const W = Math.round(el.clientWidth) || 320, H = 72, R = 6;
  const t0 = pts[0].ts, t1 = pts[pts.length - 1].ts || t0 + 1;
  const top = Math.max(0.2, ...pts.map((p) => Math.max(Math.abs(p.news || 0), Math.abs(p.room || 0))));
  const x = (t) => ((t - t0) / (t1 - t0 || 1)) * (W - R * 2) + R;
  const y = (v) => H / 2 - (v / top) * (H / 2 - R);
  const line = (k) => {
    let d = '', pen = false;
    pts.forEach((p) => { if (has(p[k])) { d += `${pen ? 'L' : 'M'}${x(p.ts).toFixed(1)} ${y(p[k]).toFixed(1)}`; pen = true; } else pen = false; });
    return d;
  };
  const last = (k) => [...pts].reverse().find((p) => has(p[k]));
  const end = (k, cls) => { const p = last(k); return p ? `<circle class="${cls}" cx="${x(p.ts)}" cy="${y(p[k])}" r="4"/>` : ''; };
  const hours = Math.round((t1 - t0) / 3600);
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="News ${score(last('news')?.news)}, Discord ${score(last('room')?.room)} now">
      <line class="zero" x1="0" x2="${W}" y1="${H / 2}" y2="${H / 2}"/>
      <path class="news" d="${line('news')}"/><path class="room" d="${line('room')}"/>${end('news', 'news')}${end('room', 'room')}
      <line class="cross" y1="0" y2="${H}" hidden></line></svg>
    <figcaption><span>${hours >= 48 ? Math.round(hours / 24) + ' days ago' : plural(Math.max(1, hours), 'hour') + ' ago'}</span><span class="hist-tip"></span><span>Now</span></figcaption>`;
  const svg = el.querySelector('svg'), cross = el.querySelector('.cross'), tip = el.querySelector('.hist-tip');
  svg.addEventListener('pointermove', (e) => {
    const b = svg.getBoundingClientRect(), at = t0 + ((e.clientX - b.left) / b.width) * (t1 - t0);
    const p = pts.reduce((a, c) => (Math.abs(c.ts - at) < Math.abs(a.ts - at) ? c : a));
    cross.removeAttribute('hidden');
    cross.setAttribute('x1', x(p.ts)); cross.setAttribute('x2', x(p.ts));
    tip.textContent = `${ago(p.ts)} ago: news ${score(p.news)}, Discord ${score(p.room)}`;
  });
  svg.addEventListener('pointerleave', () => { cross.setAttribute('hidden', ''); tip.textContent = ''; });
}

// ── Headlines ───────────────────────────────────────────────────────────────
function storiesHtml(list, s, max = 60) {
  if (!list.length) {
    if (s && !s.generated_at) return empty('Reading the news', 'Headlines appear here in about a minute.');
    return empty('No headlines', s?.message || 'No news source answered yet. The agent keeps trying.');
  }
  return `<ul class="stories">${list.slice(0, max).map((h) => {
    const link = url(h.url), v = has(h.score) ? h.score : h.sentiment;
    const title = esc(h.headline);
    const tickers = (h.tickers || (h.ticker ? [h.ticker] : [])).slice(0, 4);
    return `<li>
      <span class="story-score ${tone(v)}" title="${h.why ? 'Because of: ' + esc(h.why) : 'No strong words either way'}">${score(v)}</span>
      <div>${link ? `<a href="${link}" target="_blank" rel="noopener noreferrer">${title}</a>` : `<span class="story-title">${title}</span>`}
        <p class="story-meta"><time>${ago(h.ts)}</time> ${esc(h.source)} ${tickers.map(tickerButton).join('')}</p></div>
    </li>`;
  }).join('')}</ul>`;
}

// ── The room ────────────────────────────────────────────────────────────────
function renderRoom(before) {
  const r = State.room, el = $('centralRoom');
  if (!r || !el) return;
  $('sayForm').hidden = !r.connected && !State.connections.find((c) => c.id === 'discord' && c.state !== 'off');
  if (!r.messages?.length) {
    paint(el, r.connected
      ? empty('Nothing yet', 'New messages from the channels you chose appear here.')
      : empty('Discord is not connected', r.message || 'Add your bot to follow your room from here.', keysButton('discord', 'Connect Discord')));
    return;
  }
  paint(el, `<ul class="msgs">${r.messages.map((m) => `
    <li><p class="msg-head"><b>${esc(m.author)}</b>${m.bot ? '<span class="faint">bot</span>' : ''}<time>${ago(m.ts)}</time>${has(m.score) ? signed(m.score) : ''}</p>
      <p>${esc(m.content)}</p></li>`).join('')}</ul>`);
  if (before) pulseNew('room', before.messages || [], r.messages, (m) => m.id, (m) => m.score);
}

function initSay() {
  $('sayForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const input = $('sayInput'), note = $('sayNote'), text = input.value.trim();
    if (!text) return;
    note.textContent = 'Sending';
    const r = await call('postToDiscord', text);
    if (r?.ok) {
      input.value = '';
      note.textContent = r.queued ? 'Handed to the bot. It posts within a few seconds.' : 'Sent to Discord.';
      setTimeout(loadRoom, 3000);
    } else {
      note.textContent = r?.error || 'Not sent. The engine did not answer.';
    }
  });
}
