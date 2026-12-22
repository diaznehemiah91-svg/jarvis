/* LA CENTRAL SRT: helpers shared by the command center and the widget. */
(function (w) {
  'use strict';

  // ── Talking to the engine ────────────────────────────────────────────────
  // Same call for the web server (/api/<name>) and the Eel desktop app.
  // Resolves to the parsed result, or null when the engine cannot answer.
  function parse(v) {
    if (typeof v !== 'string') return v ?? null;
    try { return JSON.parse(v); } catch { return v; }
  }
  function call(name, ...args) {
    if (w.eel && typeof w.eel[name] === 'function') {
      return new Promise((resolve) => {
        try {
          const p = w.eel[name](...args)((r) => resolve(parse(r)));
          if (p && typeof p.then === 'function') p.then((r) => resolve(parse(r)), () => resolve(null));
        } catch (e) { console.error('[central]', name, e); resolve(null); }
      });
    }
    return fetch('/api/' + name, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(args),
    }).then((r) => r.json()).then((d) => parse(d.result)).catch(() => null);
  }

  // ── Text from outside: headlines, Discord messages, names ────────────────
  // Everything that did not come from this app goes through esc() or url().
  const MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => MAP[c]);
  function url(u) {
    try {
      const x = new URL(String(u));
      return x.protocol === 'https:' || x.protocol === 'http:' ? esc(x.href) : '';
    } catch { return ''; }
  }

  // ── Figures ──────────────────────────────────────────────────────────────
  const has = (v) => v !== null && v !== undefined && Number.isFinite(Number(v));
  const sign = (v) => (v > 0 ? '+' : v < 0 ? '\u2212' : '');
  const pct = (v, d = 2) => (has(v) ? sign(v) + Math.abs(v).toFixed(d) + '%' : '\u2013');
  function money(v) {
    if (!has(v)) return '\u2013';
    const a = Math.abs(v), d = a >= 10000 ? 0 : a < 1 ? 4 : 2;
    return (v < 0 ? '\u2212' : '') + '$' + a.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  // Sentiment is -1..1 inside the engine and -100..100 on screen.
  const score = (v) => (has(v) ? sign(Math.round(v * 100)) + Math.abs(Math.round(v * 100)) : '\u2013');
  const tone = (v, band = 0.08) => (!has(v) || Math.abs(v) < band ? 'flat' : v > 0 ? 'bull' : 'bear');

  function ago(epoch) {
    if (!has(epoch) || !epoch) return '';
    const s = Math.max(0, Date.now() / 1000 - epoch);
    if (s < 60) return 'now';
    if (s < 3600) return Math.floor(s / 60) + 'm';
    if (s < 86400) return Math.floor(s / 3600) + 'h';
    return Math.floor(s / 86400) + 'd';
  }
  function until(epoch) {
    if (!has(epoch) || !epoch) return '';
    const m = Math.max(0, Math.round((epoch - Date.now() / 1000) / 60));
    const h = Math.floor(m / 60), d = Math.floor(h / 24);
    if (d >= 1) return d + 'd ' + (h % 24) + 'h';
    return h ? h + 'h ' + (m % 60) + 'm' : m + 'm';
  }

  // ── Icons (24px grid, stroke) ────────────────────────────────────────────
  const ICONS = {
    globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3.2 3 14.8 0 18M12 3c-3 3.2-3 14.8 0 18"/>',
    home: '<path d="M4 11l8-7 8 7v9h-5v-6H9v6H4z"/>',
    grid: '<path d="M4 4h7v7H4zM13 4h7v4h-7zM13 10h7v10h-7zM4 13h7v7H4z"/>',
    bulb: '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.8 10.7c.7.6 1.1 1.4 1.1 2.3h5.4c0-.9.4-1.7 1.1-2.3A6 6 0 0 0 12 3z"/>',
    layers: '<path d="M12 3l9 5-9 5-9-5zM3 13l9 5 9-5"/>',
    flow: '<path d="M3 7c5 0 5 4 9 4s4-4 9-4M3 13c5 0 5 4 9 4s4-4 9-4"/>',
    news: '<path d="M4 5h13v14H6a2 2 0 0 1-2-2zM17 9h3v8a2 2 0 0 1-2 2M7.5 9h6M7.5 12.5h6M7.5 16h3"/>',
    wallet: '<path d="M4 7h14a2 2 0 0 1 2 2v9H6a2 2 0 0 1-2-2zM4 7a2 2 0 0 1 2-2h10v2M16 13h.01"/>',
    chat: '<path d="M4 5h16v11H9l-5 4z"/>',
    sync: '<path d="M20 11a8 8 0 0 0-14-4L4 9M4 4v5h5M4 13a8 8 0 0 0 14 4l2-2M20 20v-5h-5"/>',
    search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
    key: '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M16 7l3 3M13.5 9.5l2 2"/>',
    play: '<path d="M7 5l12 7-12 7z"/>',
    stop: '<path d="M7 7h10v10H7z"/>',
    mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
    sound: '<path d="M4 9.5v5h4l5 4v-13l-5 4zM16.5 9a4 4 0 0 1 0 6M19 6.5a8 8 0 0 1 0 11"/>',
    mute: '<path d="M4 9.5v5h4l5 4v-13l-5 4zM17 9.5l5 5M22 9.5l-5 5"/>',
    close: '<path d="M6 6l12 12M18 6L6 18"/>',
    popout: '<path d="M13 4h7v7M20 4l-9 9M18 14v6H4V6h6"/>',
    send: '<path d="M4 12l16-8-6 16-3-6z"/>',
    rotate: '<path d="M21 12a9 3.6 0 1 1-4.5-3.1M21 5v4h-4"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6L7 7M17 17l1.4 1.4M5.6 18.4L7 17M17 7l1.4-1.4"/>',
    target: '<circle cx="12" cy="12" r="7"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    minus: '<path d="M5 12h14"/>',
    up: '<path d="M12 19V5M6 11l6-6 6 6"/>',
    down: '<path d="M12 5v14M6 13l6 6 6-6"/>',
    right: '<path d="M5 12h14M13 6l6 6-6 6"/>',
    check: '<path d="M4 12.5l5.5 5.5L20 6.5"/>',
    warn: '<path d="M12 4l9 16H3zM12 10v4.5M12 17.5v.01"/>',
    eye: '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/>',
  };
  const icon = (name) => `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name] || ''}</svg>`;

  // ── The split: where the news stands and where the room stands ───────────
  // news / room are -1..1 or null. Screen readers get the sentence instead.
  function split({ news = null, room = null, small = false, ends = !small } = {}) {
    const at = (v) => 50 + Math.max(-1, Math.min(1, v)) * 47;
    const n = has(news), r = has(room);
    const words = [n ? `News ${score(news)}` : 'No news score', r ? `Discord ${score(room)}` : 'no Discord score'].join(', ');
    let inner = '';
    if (n && r) {
      const a = Math.min(at(news), at(room)), b = Math.max(at(news), at(room));
      inner += `<i class="split-gap" style="left:${a}%;width:${b - a}%"></i>`;
    }
    if (n) inner += `<i class="split-mark news" style="left:${at(news)}%"></i>`;
    if (r) inner += `<i class="split-mark room" style="left:${at(room)}%"></i>`;
    return `<div class="split${small ? ' small' : ''}" role="img" aria-label="${esc(words)}">
      <div class="split-track">${inner}</div>
      ${ends ? '<div class="split-ends"><span>Bearish</span><span>Neutral</span><span>Bullish</span></div>' : ''}
    </div>`;
  }

  // Small persistent preferences. Storage can be blocked, so never rely on it.
  const pref = {
    get(k, d = null) { try { return localStorage.getItem('central.' + k) ?? d; } catch { return d; } },
    set(k, v) { try { localStorage.setItem('central.' + k, v); } catch { /* private window */ } },
  };

  w.Central = { call, esc, url, has, pct, money, score, tone, ago, until, icon, split, pref };
})(window);
