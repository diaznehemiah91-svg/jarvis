/* LA CENTRAL SRT widget: where the news and your Discord room stand, in a small window. */
(function () {
  'use strict';
  const { call, esc, url, has, pct, money, score, tone, ago, until, icon, split, pref } = window.Central;
  const voice = window.Voice && typeof window.Voice.speak === 'function' ? window.Voice : null;

  const root = document.getElementById('widget');
  const away = document.getElementById('away');
  const $ = (id) => root.querySelector('#' + id);

  const TABS = ['splits', 'news', 'watch', 'room'];
  const DAY = 86400;
  const TO_KEYS = 'href="/command/index.html#keys" target="la-central"';
  const POPUP = 'la-central-widget';

  const list = (v) => (Array.isArray(v) ? v : []);
  const num = (v) => (has(v) ? Number(v) : null);
  const now = () => Date.now() / 1000;
  const count = (n, one, many = one + 's') => `${n} ${n === 1 ? one : many}`;
  const when = (ts) => (now() - ts < 60 ? 'just now' : ago(ts) + ' ago');
  const points = (v) => Math.abs(Math.round(v * 100));

  const data = { state: null, quotes: null, feed: null, discord: null };
  const view = { tab: TABS.includes(pref.get('widget.tab')) ? pref.get('widget.tab') : 'splits', open: null, why: null, more: false, sources: false, asked: 0 };
  let host = window;          // the window the widget is drawn in: this tab or the floating one
  let speaking = false;
  let installer = null;

  // ── Drawing ──────────────────────────────────────────────────────────────
  // draw() changes only the nodes that differ, so focus, scroll, selected text and
  // moving marks survive a refresh. Rows are matched by data-k.
  const drawn = new WeakMap();
  function draw(el, html) {
    if (drawn.get(el) === html) return;
    drawn.set(el, html);
    const t = document.createElement('template');
    t.innerHTML = html;
    const focused = host.document.activeElement;
    sync(el, t.content);
    if (focused !== host.document.activeElement && el.contains(focused)) focused.focus({ preventScroll: true });
  }
  const keyOf = (n) => (n.nodeType === 1 ? n.getAttribute('data-k') : null);
  function sync(into, from) {
    const keyed = new Map();
    for (const c of into.children) if (keyOf(c) !== null) keyed.set(keyOf(c), c);
    let at = into.firstChild;
    for (const want of [...from.childNodes]) {
      const k = keyOf(want);
      let have = k !== null ? keyed.get(k) : at && keyOf(at) === null ? at : null;
      if (k !== null) keyed.delete(k);
      if (have && have.nodeName === want.nodeName) {
        if (have === at) at = at.nextSibling; else into.insertBefore(have, at);
        if (have.nodeType === 1) { attributes(have, want); sync(have, want); } else if (have.data !== want.data) have.data = want.data;
      } else into.insertBefore(want, at);
    }
    while (at) { const next = at.nextSibling; at.remove(); at = next; }
  }
  function attributes(have, want) {
    for (const { name } of [...have.attributes]) if (!want.hasAttribute(name)) have.removeAttribute(name);
    for (const { name, value } of want.attributes) if (have.getAttribute(name) !== value) have.setAttribute(name, value);
  }

  // Rows keep their order while the pointer is over them or one is open, so nothing
  // moves under a click. New ones wait behind a button.
  let over = false;
  const order = {};
  function settle(name, items, key, open) {
    if (!order[name] || !(over || open)) order[name] = items.map(key);
    const by = new Map(items.map((x) => [key(x), x]));
    const rows = order[name].filter((k) => by.has(k)).map((k) => by.get(k));
    return { rows, waiting: by.size - rows.length };
  }
  const waitingButton = (n, what) => (n > 0 ? `<button type="button" class="waiting" data-k="waiting" data-do="settle">Show ${count(n, 'new ' + what)}</button>` : '');

  const empty = (title, text, action = '') => `<div class="empty" data-k="empty"><strong>${title}</strong>${text}${action ? `<br>${action}` : ''}</div>`;
  const keysButton = (label) => `<a class="btn" ${TO_KEYS}>${icon('key')}${label}</a>`;
  const runButton = () => `<button type="button" class="btn" data-do="run">${icon('sync')}Run now</button>`;

  // ── Is the picture current? ──────────────────────────────────────────────
  // A single missed answer is not news. Two in a row are, or a first load with nothing.
  const late = (f) => f.fails > 1 || (f.fails > 0 && !data[f.key]) || (f.busy && now() - f.began > 20);
  function trouble() {
    if (late(feeds.state) && late(feeds.quotes)) return 'engine';
    return late(feeds.state) ? 'agent' : '';
  }
  const isOld = (s) => !!s.generated_at && now() - s.generated_at > 150 * (s.interval_min || 10);
  const isStale = (s) => !!s.generated_at && (!!trouble() || isOld(s));

  // ── Session ──────────────────────────────────────────────────────────────
  const NEXT = { pre: 'pre-market in', open: 'opens in', post: 'closes in', overnight: 'overnight trading in', closed: 'ends in' };
  function sessionParts() {
    const c = data.quotes && data.quotes.clock;
    if (!c || !c.label) return null;
    const left = c.next_at ? c.next_at - now() : null;
    if (left !== null && left <= 0) return { lamp: c.next_session, label: c.next_label, wait: '', note: '' };
    const holiday = c.session === 'closed' && !c.trading_day && c.note;
    const early = c.trading_day && c.note && ['pre', 'open', 'overnight'].includes(c.session);
    return {
      lamp: c.session,
      label: holiday ? `Closed for ${c.note}` : c.label,
      wait: left !== null && NEXT[c.next_session] ? `${NEXT[c.next_session]} ${left < 60 ? 'under a minute' : until(c.next_at)}` : '',
      note: early ? c.note : '',
    };
  }
  function session() {
    const p = sessionParts();
    if (!p) return '';
    return `<i class="lamp ${esc(p.lamp)}"></i><span>${esc(p.label)}${p.wait ? ', ' + esc(p.wait) : ''}</span>${p.note ? `<span class="note">${esc(p.note)}</span>` : ''}`;
  }

  // ── The split ────────────────────────────────────────────────────────────
  const at = (v) => 50 + Math.max(-1, Math.min(1, v)) * 47;      // the scale Central.split draws on
  function stance(state, n, r) {
    if (state === 'agree') return 'They agree';
    if (state === 'opposite') return 'Opposite sides';
    return r > n ? (r > 0 ? 'Room more bullish' : 'Room less bearish') : (n > 0 ? 'News more bullish' : 'News less bearish');
  }
  function compared(news, room, state, gap) {
    return state && state !== 'not_enough' && has(gap) && news !== null && room !== null;
  }
  function headline(s) {
    if (!data.state) return late(feeds.state) ? 'The engine is not answering. Start LA CENTRAL SRT on this PC and this window reconnects by itself.' : '';
    if (s.status === 'error' || s.status === 'no_news') return s.message || 'The last pass found no headlines.';
    if (s.status === 'starting' && !s.generated_at) return s.message || 'The first pass is still running. Headlines appear here when it finishes.';
    return (s.compare && s.compare.text) || s.message || '';
  }
  function side(kind, name, value, note) {
    return `<div class="side ${kind}" data-k="${kind}"><p><i class="key ${kind}${value === null ? ' none' : ''}"></i>${name}${value === null ? '' : ` <b class="${tone(value)}">${score(value)}</b>`}</p><small>${note}</small></div>`;
  }
  function trail(s, n, r) {
    const from = now() - DAY, past = list(s.history).filter((p) => p && p.ts > from).reverse();
    if (past.length < 3) return '';
    const path = (k, v) => {
      let d = v === null ? '' : `M${at(v).toFixed(2)} 0`, pen = d ? 'L' : 'M';
      for (const p of past) {
        if (num(p[k]) === null) { pen = 'M'; continue; }
        d += `${pen}${at(p[k]).toFixed(2)} ${((now() - p.ts) / DAY * 100).toFixed(1)}`;
        pen = 'L';
      }
      return d;
    };
    return `<div class="trail"><svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label="News and room over the last 24 hours, newest at the top"><path class="news" d="${path('news', n)}"/><path class="room" d="${path('room', r)}"/></svg><span>24 hours ago</span></div>`;
  }
  function hero(s) {
    const news = s.news || {}, room = s.room || {}, cmp = s.compare || {};
    const n = num(news.score), r = num(room.score), both = compared(n, r, cmp.state, cmp.gap);
    const mid = both ? (at(n) + at(r)) / 2 : 50;

    const age = isStale(s) ? `<em class="old">${ago(s.generated_at)} old</em>` : '';
    const measure = both
      ? `<p class="measure" style="--mid:${mid.toFixed(2)}%"><b>${points(cmp.gap)}</b><span>points apart${age ? ` ${age}` : `, ${stance(cmp.state, n, r).toLowerCase()}`}</span></p>`
      : `<p class="measure none">${data.state ? 'Nothing to compare yet' : ''}${age}</p>`;

    const newsNote = n === null ? 'No headlines' : count(news.n || 0, 'headline');
    const roomNote = room.connected === false ? `<a ${TO_KEYS}>Connect Discord</a>`
      : r === null ? (room.n ? `${count(room.n, 'opinion')}, too few` : 'No opinions yet')
        : `${count(room.n || 0, 'opinion')} from ${count(room.authors || 0, 'person', 'people')}`;
    const sides = [side('news', 'News', n, newsNote), side('room', 'Room', r, roomNote)];
    // Each voice stands on the side of the scale its mark is on.
    if (n !== null && r !== null ? r < n : n === null ? r === null || r < 0 : n >= 0) sides.reverse();

    const say = headline(s);
    return `<p class="says">${esc(say)}</p>
      <div class="gauge${both ? '' : ' apart-unknown'}">
        <div class="over"><span>Bearish</span>${measure}<span>Bullish</span></div>
        ${split({ news: n, room: r, ends: false })}
        <div class="under">${trail(s, n, r)}${data.state ? sides.join('') : ''}</div>
      </div>`;
  }

  // ── Splits: the read, then every ticker ──────────────────────────────────
  function read(s) {
    const r = s.read;
    if (!r || !r.text) return '';
    return `<div class="read" data-k="read">
      <p class="words${view.more ? ' all' : ''}">${esc(r.text)}</p>
      <p class="by">Written by ${r.by === 'claude' ? 'Claude' : 'rules'}${r.at ? `, ${when(r.at)}` : ''}<button type="button" class="link" data-do="more" aria-expanded="${view.more}">${view.more ? 'Less' : 'More'}</button></p>
    </div>`;
  }
  // The watchlist is priced more often than the agent runs, so it wins when it has the symbol.
  function priceOf(t) {
    const q = data.quotes && list(data.quotes.quotes).find((x) => x.symbol === t.ticker);
    return q && has(q.price) ? q : t;
  }
  function splitRow(t) {
    const n = num(t.news), r = num(t.room), both = compared(n, r, t.state, t.gap), q = priceOf(t), open = view.open === t.ticker;
    const note = both ? `${points(t.gap)} apart` : n === null ? 'Room only' : r === null ? 'News only' : 'Too few';
    return `<li data-k="${esc(t.ticker)}" class="${both ? '' : 'apart-unknown'}">
      <button type="button" class="row" data-do="open" data-id="${esc(t.ticker)}" aria-expanded="${open}">
        <span class="lead"><b>${esc(t.ticker)}</b><small>${note}</small></span>
        ${split({ news: n, room: r, small: true })}
        <span class="end"><span data-tick="${esc(t.ticker)}">${has(q.price) ? money(q.price) : 'No price'}</span><small class="${tone(q.chg_pct, 0.005)}">${has(q.chg_pct) ? pct(q.chg_pct) : ''}</small></span>
      </button>${open ? detail(t, n, r, both) : ''}</li>`;
  }
  function detail(t, n, r, both) {
    const h = t.headline, said = list(data.feed && data.feed.messages).filter((m) => list(m.tickers).includes(t.ticker)).slice(0, 3);
    const room = data.state.room || {};
    const link = h && url(h.url), title = h ? esc(h.headline) : '';
    return `<div class="detail">
      <p class="voice"><i class="key news${n === null ? ' none' : ''}"></i>News ${n === null ? 'has nothing on it' : `<b class="${tone(n)}">${score(n)}</b> from ${count(t.news_n || 0, 'headline')}`}</p>
      <p class="voice"><i class="key room${r === null ? ' none' : ''}"></i>${room.connected === false ? 'Discord is not connected' : r === null ? 'Room has no opinion on it' : `Room <b class="${tone(r)}">${score(r)}</b> from ${count(t.room_n || 0, 'opinion')}, ${count(t.authors || 0, 'person', 'people')}`}</p>
      <p class="sum">${both ? stance(t.state, n, r) + `, ${points(t.gap)} points apart.` : 'Not enough on both sides to compare.'}</p>
      ${h ? `<p class="top-story">${link ? `<a href="${link}" target="_blank" rel="noopener noreferrer">${title}</a>` : title}<small>${esc(h.source)}${h.ts ? `, ${when(h.ts)}` : ''}</small></p>` : ''}
      ${said.map((m) => `<p class="quote" data-k="${esc(m.id)}"><b>${esc(m.author)}</b> ${esc(m.content)} <small>${ago(m.ts)}</small></p>`).join('')}
    </div>`;
  }
  function splits(s) {
    const all = list(s.tickers).filter((t) => t && t.ticker), open = all.some((t) => t.ticker === view.open);
    if (!all.length) {
      return read(s) + (s.generated_at ? empty('No tickers yet', 'Tickers appear when a headline or your room names one.', runButton())
        : data.state ? empty('Reading the news', 'The first list appears when the first pass finishes.') : '');
    }
    const { rows, waiting } = settle('splits', all, (t) => t.ticker, open);
    const comparable = (t) => compared(num(t.news), num(t.room), t.state, t.gap);
    const first = rows.findIndex((t) => !comparable(t)), mixed = first > 0;
    return waitingButton(waiting, 'ticker') + read(s) + `<ul class="rows">${rows.map((t, i) =>
      (mixed && i === first ? '<li class="group" data-k="~group">Not enough on both sides to compare</li>' : '') + splitRow(t)).join('')}</ul>${mood(s)}`;
  }
  function mood(s) {
    const f = s.fear_greed;
    if (!f || !has(f.index)) return '';
    return `<p class="mood" data-k="mood">Fear and greed ${Math.round(f.index)}${f.grade ? `, ${esc(String(f.grade).toLowerCase())}` : ''}${has(f.previous_day) ? `. It was ${Math.round(f.previous_day)} the day before` : ''}${has(f.one_week_ago) ? ` and ${Math.round(f.one_week_ago)} a week ago` : ''}.</p>`;
  }

  // ── Headlines ────────────────────────────────────────────────────────────
  const TONE = { bull: 'Bullish', bear: 'Bearish', flat: 'Neutral' };
  let seen = null;            // ids from earlier looks. null: first run, nothing is new
  try { seen = new Set(JSON.parse(pref.get('widget.seen'))); if (!pref.get('widget.seen')) seen = null; } catch { seen = null; }
  const stories = () => list(data.state && data.state.headlines).filter((h) => h && h.headline);
  const unseen = () => (seen ? stories().filter((h) => !seen.has(String(h.id))) : []);
  function markSeen() {
    if (!data.state) return;
    seen = new Set([...(seen || []), ...stories().map((h) => String(h.id))].slice(-400));
    pref.set('widget.seen', JSON.stringify([...seen]));
  }
  function story(h) {
    const id = esc(h.id), v = num(h.score), t = tone(v), open = view.why === String(h.id), link = url(h.url), title = esc(h.headline);
    const known = new Set(list(data.state.tickers).map((x) => x && x.ticker));
    const names = list(h.tickers).slice(0, 4).map((x) => (known.has(x)
      ? `<button type="button" class="tag" data-do="jump" data-id="${esc(x)}" title="See where ${esc(x)} splits">${esc(x)}</button>` : `<span class="tag">${esc(x)}</span>`)).join('');
    return `<li class="story" data-k="${id}">
      <p class="meta">${seen && !seen.has(String(h.id)) ? '<b class="new">New</b>' : ''}<span>${h.ts ? ago(h.ts) : ''}</span><span class="from">${esc(h.source)}</span>${names}
        <button type="button" class="tone ${t}" data-do="why" data-id="${id}" aria-expanded="${open}" title="Why this score">${v === null ? 'Not scored' : t === 'flat' ? TONE.flat : `${TONE[t]} ${score(v)}`}</button></p>
      <h3>${link ? `<a href="${link}" target="_blank" rel="noopener noreferrer">${title}</a>` : title}</h3>
      ${open ? `<p class="why">${h.why ? `Scored on: ${esc(h.why)}` : 'No word in it leans either way.'}</p>` : ''}
    </li>`;
  }
  function news(s) {
    const all = stories();
    if (!all.length) {
      const failed = list(s.sources).filter((x) => x.state === 'error').map((x) => `${esc(x.name)}: ${esc(x.message || 'no answer')}`).join('<br>');
      return data.state ? empty('No headlines', failed || esc(s.message) || 'Nothing came in on the last pass.', runButton()) : '';
    }
    const { rows, waiting } = settle('news', all, (h) => String(h.id), all.some((h) => String(h.id) === view.why));
    return `${waitingButton(waiting, 'headline')}<ul class="stories">${rows.map(story).join('')}</ul>`;
  }

  // ── Watchlist ────────────────────────────────────────────────────────────
  const EXT = { pre: 'Pre-market', post: 'After hours', overnight: 'Overnight' };
  const FEED = { webull: 'Webull', finnhub: 'Finnhub' };
  function quotes() {
    const q = data.quotes;
    if (!q) return late(feeds.quotes) ? empty('No prices', 'The engine is not answering.') : '';
    const rows = list(q.quotes).filter((x) => x && x.symbol);
    if (!rows.some((x) => has(x.price))) {
      return empty('No prices yet', `${rows.length ? `${count(rows.length, 'symbol')} on the list. ` : ''}Add a Webull or Finnhub key to see live quotes here.`, keysButton('Open Keys'));
    }
    const ext = rows.find((x) => x.ext && has(x.ext.price)), label = ext && (EXT[ext.ext.session] || 'Extended');
    const line = (x) => {
      const e = x.ext && has(x.ext.price) ? x.ext : null;
      return `<tr data-k="${esc(x.symbol)}"><th scope="row"><b>${esc(x.symbol)}</b><small>${esc(x.name)}</small></th>
        <td><span data-tick="${esc(x.symbol)}">${has(x.price) ? money(x.price) : 'No price'}</span></td>
        <td class="${tone(x.chg_pct, 0.005)}">${has(x.chg_pct) ? pct(x.chg_pct) : ''}</td>
        ${label ? `<td class="ext">${e ? `<span>${money(e.price)}</span> <small class="${tone(e.chg_pct, 0.005)}">${has(e.chg_pct) ? pct(e.chg_pct) : ''}</small>` : ''}</td>` : ''}</tr>`;
    };
    return `<table><thead><tr><th scope="col">Symbol</th><th scope="col">Last</th><th scope="col">Day</th>${label ? `<th scope="col">${label}</th>` : ''}</tr></thead><tbody>${rows.map(line).join('')}</tbody></table>
      <p class="source">${esc(FEED[q.source] || q.source || 'Quotes')}${q.as_of ? `, ${when(q.as_of)}` : ''}</p>`;
  }
  function lists() {
    const q = data.quotes, all = list(q && q.lists), pick = $('list');
    $('lists').hidden = all.length < 2;
    draw(pick, all.map((l) => `<option value="${esc(l.id)}">${esc(l.name)}</option>`).join(''));
    if (q && host.document.activeElement !== pick) pick.value = q.active;
  }

  // ── Room ─────────────────────────────────────────────────────────────────
  function talk() {
    const f = data.feed;
    if (!f) return late(feeds.feed) ? empty('No messages', 'The engine is not answering.') : '';
    const said = list(f.messages).filter((m) => m && m.id);
    if (!said.length) {
      return f.connected ? empty('Quiet so far', f.message ? esc(f.message) : 'Messages from your Discord appear here as they are written.')
        : empty('Discord is not connected', esc(f.message || 'Add a bot token in Keys to see your room here.'), keysButton('Open Keys'));
    }
    const many = new Set(said.map((m) => m.channel)).size > 1;
    return `<ol class="chat">${said.map((m) => {
      const v = num(m.score);
      return `<li data-k="${esc(m.id)}"><p class="meta"><b>${esc(m.author || 'Unknown')}</b>${m.bot ? '<span>bot</span>' : ''}<span>${m.ts ? ago(m.ts) : ''}</span>${many && m.channel ? `<span class="from">#${esc(m.channel)}</span>` : ''}${v === null ? '' : `<span class="tone ${tone(v)}">${tone(v) === 'flat' ? TONE.flat : `${TONE[tone(v)]} ${score(v)}`}</span>`}</p><p class="said">${esc(m.content)}</p></li>`;
    }).join('')}</ol>`;
  }
  function canPost() {
    const d = data.discord;
    return d ? !!(d.webhook || (d.token && d.post_channel)) : !!(data.feed && data.feed.connected);
  }
  let queued = false;
  const sent = (text, bad) => { $('sent').textContent = text; $('sent').classList.toggle('bad', !!bad); };
  async function post(e) {
    e.preventDefault();
    const box = $('text'), text = box.value.trim(), go = $('go');
    if (!text || go.disabled) { box.focus(); return; }
    go.disabled = true;
    sent('Sending');
    const got = await call('postToDiscord', text);
    go.disabled = false;
    if (!got) sent('Not sent. The engine is not answering. Your text is still here.', true);
    else if (!got.ok) sent(`Not sent. ${got.error || 'Discord did not accept it.'}`, true);
    else {
      if (box.value.trim() === text) box.value = '';
      queued = !!got.queued;
      sent(queued ? 'Queued. The bot posts it next.' : 'Sent to Discord.');
      feeds.feed.run();
      if (queued) feeds.discord.run();
    }
    box.focus();
  }
  // A queued message is only called sent once the bot has emptied its outbox without an error.
  function followQueue() {
    const box = data.discord && data.discord.outbox;
    if (!queued || !box) return;
    if (box.last_error) { sent(`Still waiting. ${box.last_error}`, true); queued = box.waiting > 0; }
    else if (!box.waiting) { sent('Sent to Discord.'); queued = false; }
  }

  // ── Agent ────────────────────────────────────────────────────────────────
  const starting = () => now() - view.asked < 12;
  const running = () => !!(data.state && data.state.running) || starting();
  function agent(s) {
    const bad = trouble(), src = list(s.sources), failed = src.filter((x) => x.state === 'error');
    const next = s.next_at ? (s.next_at - now() < 45 ? ', next any moment' : `, next in ${until(s.next_at)}`) : '';
    const line = bad ? `${bad === 'engine' ? 'The engine' : 'The agent'} is not answering. Trying again`
      : running() ? 'Reading the news now' : s.generated_at ? `Checked ${when(s.generated_at)}${next}` : data.state ? 'No pass has finished yet' : 'Connecting';
    const what = (x) => (x.state === 'ok' ? `<b>${x.count || 0}</b>` : x.state === 'empty' ? 'nothing new' : x.state === 'off' ? 'off' : esc(x.message || 'no answer'));
    return `${view.sources && src.length ? `<ul class="sources" data-k="sources">${src.map((x) => `<li class="${esc(x.state)}">${esc(x.name)} ${what(x)}</li>`).join('')}</ul>` : ''}
      <div class="agent-line${running() && !bad ? ' on' : ''}">
        <button type="button" class="link" data-do="sources" aria-expanded="${view.sources}"${src.length ? '' : ' disabled'}>${icon(bad || failed.length ? 'warn' : view.sources ? 'down' : 'up')}<span>${line}${!bad && failed.length ? `, ${count(failed.length, 'source')} failed` : ''}</span></button>
        <button type="button" class="tool" data-do="run"${running() || bad ? ' disabled' : ''}>${icon('sync')}Run now</button>
      </div>`;
  }

  // ── Header buttons ───────────────────────────────────────────────────────
  const canFloat = 'documentPictureInPicture' in window;
  const isPopup = window.name === POPUP;
  function button(id, name, label, words = '') {
    const b = $(id);
    draw(b, icon(name) + (words ? `<span>${words}</span>` : ''));
    b.setAttribute('aria-label', label);
    b.title = label;
    b.hidden = false;
  }
  function tools() {
    const floating = host !== window;
    if (floating) button('float', 'popout', 'Return to the browser tab', 'Dock');
    else if (canFloat || !isPopup) button('float', 'popout', canFloat ? 'Float on top of other windows' : 'Open in a small window', 'Float');
    else $('float').hidden = true;
    $('install').hidden = !installer || floating;
    if (!voice) return;
    button('listen', speaking ? 'stop' : 'play', speaking ? 'Stop reading' : 'Read this aloud');
    $('listen').setAttribute('aria-disabled', String(!!voice.muted));
    button('mute', voice.muted ? 'mute' : 'sound', voice.muted ? 'Turn voice on' : 'Mute voice');
    $('mute').setAttribute('aria-pressed', String(!!voice.muted));
  }

  // ── Lines into the hub ───────────────────────────────────────────────────
  const SVG = 'http://www.w3.org/2000/svg';
  const lines = {};
  function layLines() {
    const box = $('lines'), wide = box.clientWidth, high = box.clientHeight, left = box.getBoundingClientRect().left;
    if (!wide) return;
    if (!lines.hub) {
      for (const t of TABS) {
        lines[t] = { line: document.createElementNS(SVG, 'path'), bead: document.createElementNS(SVG, 'path') };
        lines[t].bead.setAttribute('class', 'bead');
        lines[t].bead.setAttribute('pathLength', '100');
      }
      lines.hub = document.createElementNS(SVG, 'circle');
      lines.hub.setAttribute('r', '3');
      box.append(...TABS.flatMap((t) => [lines[t].line, lines[t].bead]), lines.hub);
    }
    lines.hub.setAttribute('cx', wide / 2);
    lines.hub.setAttribute('cy', 3);
    for (const t of TABS) {
      const r = $('tab-' + t).getBoundingClientRect(), x = r.left - left + r.width / 2;
      const d = `M${x} ${high}C${x} ${high * 0.35} ${wide / 2} ${high * 0.75} ${wide / 2} 3`;
      lines[t].line.setAttribute('d', d);
      lines[t].bead.setAttribute('d', d);
      lines[t].line.setAttribute('class', t === view.tab ? 'on' : '');
    }
  }
  const still = () => host.matchMedia('(prefers-reduced-motion: reduce)').matches;
  // One bead down one line, once, when that feed has really delivered something.
  function delivered(tab) {
    if (!lines.hub || still() || host.document.hidden) return;
    lines[tab].bead.animate([{ strokeDashoffset: 16, opacity: 1 }, { strokeDashoffset: -100, opacity: 1 }], { duration: 1100, easing: 'cubic-bezier(.4,0,.6,1)' });
  }
  function flash(symbol, up) {
    if (still()) return;
    for (const el of root.querySelectorAll('[data-tick]')) {
      if (el.dataset.tick === symbol) el.animate([{ backgroundColor: up ? 'rgba(0,230,118,.38)' : 'rgba(255,82,82,.42)' }, { backgroundColor: 'transparent' }], { duration: 900, easing: 'ease-out' });
    }
  }

  // ── Whole picture ────────────────────────────────────────────────────────
  const BLANK = { status: 'starting', sources: [], tickers: [], headlines: [], history: [] };
  function render() {
    const s = data.state || BLANK;
    root.classList.toggle('stale', isStale(s));
    draw($('session'), session());
    draw($('hero'), hero(s));
    if (view.tab === 'splits') draw($('p-splits'), splits(s));
    if (view.tab === 'news') draw($('p-news'), news(s));
    if (view.tab === 'watch') { lists(); draw($('quotes'), quotes()); }
    if (view.tab === 'room') { draw($('log'), talk()); $('send').hidden = !canPost(); }
    draw($('agent'), agent(s));
    tools();
    const fresh = unseen().length;
    $('count-news').textContent = fresh && view.tab !== 'news' ? fresh : '';
    for (const t of TABS) {
      const on = t === view.tab, tab = $('tab-' + t);
      tab.setAttribute('aria-selected', String(on));
      tab.tabIndex = on ? 0 : -1;
      $('p-' + t).hidden = !on;
    }
    const c = s.compare || {};
    document.title = has(c.gap) && c.state !== 'not_enough' ? `${points(c.gap)} apart, LA CENTRAL SRT` : 'LA CENTRAL SRT';
    fit();
  }
  function fit() {
    layLines();
    const words = root.querySelector('.words'), more = root.querySelector('[data-do="more"]');
    if (words) more.hidden = !view.more && words.scrollHeight <= words.clientHeight + 1;
  }
  let hush = 0;
  function say(text) {
    const el = $('say');
    el.textContent = text;
    clearTimeout(hush);
    hush = setTimeout(() => { el.textContent = ''; }, 6000);
  }

  // ── Polling ──────────────────────────────────────────────────────────────
  // One request at a time per endpoint. Timers belong to the window being shown, because
  // browsers slow down the timers of a tab you are not looking at.
  function feed(key, name, args, every, take) {
    const f = { key, busy: false, began: 0, fails: 0, timer: 0, on: window };
    f.plan = () => {
      f.on.clearTimeout(f.timer);
      f.on = host;
      if (!f.busy) f.timer = host.setTimeout(f.run, every(f) * 1000);
    };
    f.run = async () => {
      f.on.clearTimeout(f.timer);
      if (f.busy) return;
      f.busy = true;
      f.began = now();
      const got = await call(name, ...args);
      f.busy = false;
      f.fails = got && typeof got === 'object' ? 0 : f.fails + 1;
      if (!f.fails) { const before = data[key]; data[key] = got; if (take) take(got, before); }
      render();
      f.plan();
    };
    return f;
  }
  const pace = (f, busy = 15) => (host.document.hidden ? 60 : f.fails ? 5 : busy);
  const feeds = {
    state: feed('state', 'getCentralState', [], (f) => pace(f, running() ? 5 : 15), tookState),
    quotes: feed('quotes', 'getWatchQuotes', [], (f) => pace(f, running() ? 5 : 15), tookQuotes),
    feed: feed('feed', 'getDiscordFeed', [60], (f) => pace(f), tookFeed),
    discord: feed('discord', 'getDiscordStatus', [], (f) => (view.tab === 'room' || queued ? (queued ? 4 : pace(f)) : 60), followQueue),
  };
  const everything = () => Object.values(feeds).forEach((f) => f.run());

  function tookState(s, before) {
    if (!seen) { markSeen(); return; }
    if (!before) return;
    if (s.generated_at !== before.generated_at) { delivered('splits'); view.asked = 0; }
    const had = new Set(list(before.headlines).map((h) => h && h.id));
    if (list(s.headlines).some((h) => h && !had.has(h.id))) delivered('news');
  }
  function tookQuotes(q, before) {
    if (!before) return;
    const was = new Map(list(before.quotes).map((x) => [x.symbol, x.price]));
    const moved = list(q.quotes).filter((x) => has(x.price) && has(was.get(x.symbol)) && was.get(x.symbol) !== x.price);
    render();
    for (const x of moved) flash(x.symbol, x.price > was.get(x.symbol));
  }
  function tookFeed(f, before) {
    if (!before) return;
    const had = new Set(list(before.messages).map((m) => m.id));
    if (list(f.messages).some((m) => !had.has(m.id))) delivered('room');
  }

  // ── Floating window ──────────────────────────────────────────────────────
  function lastSize() {
    const [w, h] = String(pref.get('widget.float', '')).split('x').map(Number);
    return w >= 200 && h >= 100 ? [w, h] : [380, 640];
  }
  const keepSize = (win) => { if (win.innerWidth && win.innerHeight) pref.set('widget.float', `${win.innerWidth}x${win.innerHeight}`); };

  function dress(win) {
    const d = win.document;
    d.documentElement.lang = document.documentElement.lang;
    d.documentElement.style.cssText = 'background:#000;color-scheme:dark';
    d.title = 'LA CENTRAL SRT';
    const ready = [...document.querySelectorAll('link[rel="stylesheet"], style')].map((from) => new Promise((done) => {
      const copy = d.importNode(from, true);
      if (from.href) { copy.href = from.href; copy.onload = copy.onerror = done; } else done();
      d.head.append(copy);
    }));
    return Promise.race([Promise.all(ready), new Promise((r) => setTimeout(r, 1500))]);
  }
  function moveTo(win) {
    const scrolled = [...root.querySelectorAll('.panel, .talk-log')].map((el) => [el, el.scrollTop]);
    const focused = root.ownerDocument.activeElement;
    listen(host, false);
    host = win;
    if (win === window) away.before(root); else win.document.body.append(root);
    listen(host, true);
    away.hidden = win === window;
    render();
    for (const [el, top] of scrolled) el.scrollTop = top;
    if (root.contains(focused)) focused.focus({ preventScroll: true });
    Object.values(feeds).forEach((f) => f.plan());
  }
  async function float() {
    if (host !== window) { host.close(); return; }
    const [width, height] = lastSize();
    if (!canFloat) {
      const win = window.open('/widget/index.html', POPUP, `popup,width=${width},height=${height}`);
      say(win ? 'Opened a small window. This browser cannot keep it on top. Chrome and Edge can.' : 'The browser blocked the window. Allow pop-ups for this page, then press Float again.');
      return;
    }
    let win;
    try { win = await window.documentPictureInPicture.requestWindow({ width, height }); } catch { say('The browser did not open the floating window. Press Float again.'); return; }
    await dress(win);
    if (win.closed) return;
    moveTo(win);
    win.addEventListener('pagehide', () => moveTo(window), { once: true });
    win.addEventListener('resize', () => keepSize(win));
  }

  // ── Voice ────────────────────────────────────────────────────────────────
  function spoken() {
    const s = data.state;
    if (!s) return 'The engine is not answering yet.';
    const words = (v) => { const x = Math.round(v * 100); return x ? `${x > 0 ? 'plus' : 'minus'} ${Math.abs(x)}` : 'zero'; };
    const n = num(s.news && s.news.score), r = num(s.room && s.room.score), p = sessionParts(), top = stories()[0], out = [];
    if (p) out.push(`${p.label}${p.wait ? ', ' + p.wait.replace(/(\d+)([dhm])\b/g, (_, k, u) => count(Number(k), { d: 'day', h: 'hour', m: 'minute' }[u])) : ''}.`);
    if (n !== null) out.push(`News ${words(n)}${r === null ? '' : `, your room ${words(r)}`}.`);
    if (headline(s)) out.push(headline(s));
    if (top) out.push(`Latest from ${top.source || 'the news'}: ${top.headline.length > 130 ? top.headline.slice(0, 130).replace(/\s+\S*$/, '') : top.headline}.`);
    return out.join(' ');
  }

  // ── What people do ───────────────────────────────────────────────────────
  function show(tab) {
    if (view.tab === 'news' && tab !== 'news') markSeen();
    if (view.tab !== tab) { view.open = null; view.why = null; over = false; }
    view.tab = tab;
    pref.set('widget.tab', tab);
    render();
    if (tab === 'room') feeds.discord.run();
  }
  const ACTIONS = {
    tab: (b) => show(b.dataset.tab),
    open: (b) => { view.open = view.open === b.dataset.id ? null : b.dataset.id; },
    why: (b) => { view.why = view.why === b.dataset.id ? null : b.dataset.id; },
    jump: (b) => {
      show('splits');
      view.open = b.dataset.id;
      render();
      const row = [...root.querySelectorAll('.row')].find((x) => x.dataset.id === b.dataset.id);
      if (row) { row.scrollIntoView({ block: 'start' }); row.focus({ preventScroll: true }); }
    },
    more: () => { view.more = !view.more; },
    sources: () => { view.sources = !view.sources; },
    settle: () => { delete order[view.tab]; $('p-' + view.tab).scrollTop = 0; },
    float,
    install: async () => { const p = installer; installer = null; if (p) await p.prompt(); },
    mute: () => { voice.setMuted(!voice.muted); if (voice.muted) voice.stop(); },
    listen: () => {
      if (speaking) voice.stop();
      else if (voice.muted) say('Voice is muted. Turn it on to listen.');
      else voice.speak(spoken());
    },
    run: async () => {
      view.asked = now();
      render();
      const got = await call('runCentralPass');
      if (!got) { view.asked = 0; say('The engine is not answering.'); } else feeds.state.run();
    },
  };
  root.addEventListener('click', async (e) => {
    const b = e.target.closest('[data-do]');
    if (!b) return;
    await ACTIONS[b.dataset.do](b);
    render();
  });
  $('send').addEventListener('submit', post);
  $('text').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); $('send').requestSubmit(); }
  });
  $('text').addEventListener('input', () => sent(''));
  $('list').addEventListener('change', async (e) => {
    const id = e.target.value;
    const got = await call('setWatchList', id);
    if (!got) { say('The list did not change. The engine is not answering.'); e.target.value = data.quotes.active; return; }
    data.quotes = { ...data.quotes, ...got };
    feeds.quotes.run();
  });
  root.querySelector('[role="tablist"]').addEventListener('keydown', (e) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key], i = TABS.indexOf(view.tab);
    const to = step ? (i + step + TABS.length) % TABS.length : e.key === 'Home' ? 0 : e.key === 'End' ? TABS.length - 1 : -1;
    if (to < 0) return;
    e.preventDefault();
    show(TABS[to]);
    $('tab-' + TABS[to]).focus();
  });
  const panels = root.querySelector('.panels');
  panels.addEventListener('pointerenter', (e) => { over = e.pointerType === 'mouse'; });
  panels.addEventListener('pointerleave', () => { over = false; render(); });
  document.getElementById('back').addEventListener('click', () => host.close());

  // Headlines count as seen when the look at them ends.
  const onVisible = () => {
    if (host.document.hidden) { if (view.tab === 'news') markSeen(); } else everything();
  };
  function listen(win, on) {
    const act = on ? 'addEventListener' : 'removeEventListener';
    win[act]('resize', fit);
    win.document[act]('visibilitychange', onVisible);
  }

  window.addEventListener('beforeinstallprompt', (e) => { e.preventDefault(); installer = e; tools(); });
  window.addEventListener('appinstalled', () => { installer = null; tools(); });
  if (voice && typeof voice.on === 'function') {
    voice.on((v) => {
      const was = speaking;
      speaking = v.state === 'loading' || v.state === 'speaking';
      if (v.state === 'error' && v.message) say(v.message);
      if (was !== speaking) tools();
    });
  }
  if (isPopup) {
    window.addEventListener('resize', () => keepSize(window));
    if (!canFloat) say('This window will not stay on top of others. Chrome and Edge can keep it there.');
  }

  $('go').innerHTML = icon('send');
  listen(window, true);
  render();
  everything();
  document.fonts.ready.then(fit);
  setInterval(render, 20000);     // ages and countdowns move even when the engine is silent
})();
