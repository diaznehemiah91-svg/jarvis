/* The Keys panel: every connection, what it gives you and how to get it. */

const link = (href, text) => `<a href="${href}" target="_blank" rel="noopener noreferrer">${text}</a>`;

const KEYS = {
  webull: {
    title: 'Webull',
    gives: 'Live quotes, your watchlists, company news and your positions. Read only: there is no code here that can place an order.',
    steps: [
      'On the Webull website, open OpenAPI Management and apply for access. Webull reviews it, usually in one or two business days.',
      'Create an app and copy its App Key and App Secret. Webull shows the secret once.',
      'Paste both here. If Webull asks, approve the login in the Webull app on your phone.',
    ],
    fields: [{ id: 'key', label: 'App Key' }, { id: 'secret', label: 'App Secret', secret: true }],
    save: (v) => call('setWebullKeys', v.key, v.secret),
    clear: () => call('setWebullKeys', '', ''),
    needs: (v) => (v.key && v.secret ? '' : 'Enter both the App Key and the App Secret.'),
  },
  finnhub: {
    title: 'Finnhub',
    gives: 'Free live quotes, company news, analyst ratings and insider filings.',
    steps: [`Create a free account at ${link('https://finnhub.io/register', 'finnhub.io')} and copy the API key from your dashboard.`],
    fields: [{ id: 'key', label: 'API key', secret: true }],
    save: (v) => call('setApiKey', 'finnhub', v.key),
    clear: () => call('setApiKey', 'finnhub', ''),
  },
  discord: {
    title: 'Discord',
    gives: 'Reads the channels you choose, answers slash commands in your server and posts what you send from here.',
    steps: [
      `In the ${link('https://discord.com/developers/applications', 'Discord Developer Portal')}, create an application named LA CENTRAL SRT and open its Bot page.`,
      'Turn on Message Content Intent, then reset and copy the bot token. Paste it below and save.',
      'Use the invite link that appears here to add the bot to your server. You need the Manage Server permission there.',
      'For a room where you cannot add bots: make your own server, press Follow on its announcement channels and send them to one channel there. Read that channel.',
      'In Discord, turn on Developer Mode under Advanced settings. Then right-click a channel and choose Copy Channel ID.',
    ],
    fields: [
      { id: 'bot_token', label: 'Bot token', secret: true },
      { id: 'channels', label: 'Channels to read', hint: 'One or more channel IDs, separated by commas', from: (st) => (st.channels || []).join(', ') },
      { id: 'admins', label: 'Admins to credit in followed posts', hint: 'Names, separated by commas', from: (st) => (st.admins || []).join(', ') },
      { id: 'post_channel', label: 'Channel to post in', hint: 'One channel ID', from: (st) => st.post_channel || '' },
      { id: 'webhook', label: 'Webhook URL (only if you post without a bot)', secret: true },
      { id: 'digests', label: 'Post a digest before the open and after the close', toggle: true, from: (st) => !!st.digests },
    ],
    status: () => call('getDiscordStatus'),
    save: async (v, st) => {
      let out = null;
      const was = { channels: (st?.channels || []).join(', '), admins: (st?.admins || []).join(', '), post_channel: st?.post_channel || '', digests: !!st?.digests };
      for (const id of ['bot_token', 'webhook', 'channels', 'admins', 'post_channel', 'digests']) {
        const now = id === 'digests' ? !!v.digests : v[id] || '';
        const changed = id in was ? now !== was[id] : now !== '';
        if (changed) out = await call('setApiKey', 'discord_' + id, id === 'digests' ? (now ? '1' : '') : now);
        if (out?.error) return out;
      }
      return out || st;
    },
    clear: async () => {
      let out = null;
      for (const id of ['bot_token', 'webhook', 'channels', 'admins', 'post_channel', 'digests']) out = await call('setApiKey', 'discord_' + id, '');
      return out;
    },
    extra: (st) => `
      ${st?.invite_url ? `<p class="hint">Invite link: ${link(url(st.invite_url), 'add the bot to a server')}</p>` : ''}
      <p class="row"><button class="btn" type="button" id="discordTest">Send a test message</button>
        <button class="btn" type="button" id="discordDigest">Post the current picture</button></p>`,
  },
  elevenlabs: {
    title: 'ElevenLabs voice',
    gives: 'Daniel, a British newsreader voice, reads your briefings and alerts. Without a key, your browser\u2019s own voice does it.',
    steps: [`In ${link('https://elevenlabs.io/app/settings/api-keys', 'ElevenLabs')}, create an API key with access to Text to Speech.`],
    fields: [{ id: 'key', label: 'API key', secret: true }],
    status: () => call('getVoiceStatus'),
    save: (v) => call('setApiKey', 'elevenlabs', v.key),
    clear: () => call('setApiKey', 'elevenlabs', ''),
    extra: (st) => `
      ${has(st?.daily_cap) ? `<p class="hint">Used today: ${Number(st.chars_today || 0).toLocaleString()} of ${Number(st.daily_cap).toLocaleString()} characters. After that the browser voice takes over until midnight.</p>` : ''}
      <label class="switch"><input type="checkbox" id="soundOn"${window.Voice?.muted ? '' : ' checked'} /><span>Sound on</span></label>
      <p class="row"><button class="btn" type="button" id="voiceTest">Hear the voice</button></p>`,
  },
  x: {
    title: 'X',
    gives: 'Adds posts from Walter Bloomberg, First Squawk, Reuters and the CEOs you follow to the headlines.',
    steps: [`Paste the Bearer Token of your app from the ${link('https://developer.x.com/en/portal/dashboard', 'X Developer Portal')}. X may refuse reads on the free plan.`],
    fields: [{ id: 'key', label: 'Bearer token', secret: true }],
    save: (v) => call('setApiKey', 'x', v.key),
    clear: () => call('setApiKey', 'x', ''),
  },
  anthropic: {
    title: 'Claude',
    gives: 'Lets Claude write the read on the Central screen. A call costs two or three cents, at most 12 a day. The read works without it.',
    steps: [`Create an API key in the ${link('https://platform.claude.com/settings/keys', 'Claude Console')}, then run pip install anthropic. The headlines and recent Discord messages, without names, are sent to Anthropic.`],
    fields: [{ id: 'key', label: 'API key', secret: true }],
    save: (v) => call('setApiKey', 'anthropic', v.key),
    clear: () => call('setApiKey', 'anthropic', ''),
  },
  watchlist: { title: 'Watchlist' },
};

let keysOpen = 'webull';

function openKeys(id) {
  keysOpen = KEYS[id] ? id : keysOpen;
  if (!$('keys').open) $('keys').showModal();
  renderKeysList();
  renderKeysPane();
}

function renderKeysList() {
  if (!$('keys').open) return;
  const state = Object.fromEntries(State.connections.map((c) => [c.id, c]));
  paint($('keysList'), Object.entries(KEYS).map(([id, k]) => {
    const st = state[id]?.state || (id === 'watchlist' ? '' : 'off');
    const word = { live: 'Connected', saved: 'Saved', waiting: 'Needs you', error: 'Problem', off: '' }[st] || '';
    return `<button type="button" data-pane="${id}" ${id === keysOpen ? 'aria-current="true"' : ''}>
      ${st ? `<i class="dot ${st}"></i>` : `<i class="dot none"></i>`}<span>${k.title}</span><em>${word}</em></button>`;
  }).join(''));
}

let paneStatus = null;
async function renderKeysPane() {
  const id = keysOpen, k = KEYS[id], pane = $('keysPane');
  if (id === 'watchlist') return renderWatchPane();
  paneStatus = k.status ? await k.status() : null;
  if (keysOpen !== id) return;
  const conn = State.connections.find((c) => c.id === id);
  pane._html = null;
  paint(pane, `
    <h3>${k.title}</h3>
    <p>${k.gives}</p>
    ${conn?.message && conn.state !== 'off' ? `<p class="state"><i class="dot ${conn.state}"></i>${esc(conn.message)}</p>` : ''}
    <ol class="steps">${k.steps.map((s) => `<li>${s}</li>`).join('')}</ol>
    <form id="keysForm" autocomplete="off">
      ${k.fields.map((f) => fieldHtml(f, paneStatus)).join('')}
      <p class="row"><button class="btn primary" type="submit">Save</button>
        ${conn && conn.state !== 'off' ? '<button class="btn quiet" type="button" id="keysClear">Remove</button>' : ''}</p>
      <p class="form-note" id="keysNote" role="status"></p>
    </form>
    ${k.extra ? k.extra(paneStatus) : ''}`);
}

function fieldHtml(f, st) {
  const v = f.from && st ? f.from(st) : '';
  if (f.toggle) return `<label class="switch"><input type="checkbox" name="${f.id}"${v ? ' checked' : ''} /><span>${f.label}</span></label>`;
  return `<label class="input"><span>${f.label}</span>
    <span class="with-eye"><input class="field" name="${f.id}" type="${f.secret ? 'password' : 'text'}" value="${esc(v)}" autocomplete="off" spellcheck="false" />
      ${f.secret ? `<button class="btn quiet icon" type="button" data-eye aria-label="Show or hide">${icon('eye')}</button>` : ''}</span>
    ${f.hint ? `<small>${f.hint}</small>` : ''}</label>`;
}

function renderWatchPane() {
  const w = State.watch || {}, pane = $('keysPane');
  pane._html = null;
  paint(pane, `
    <h3>Watchlist</h3>
    <p>Used by the tape, the widget and the agent. Your symbols stay on this computer.</p>
    ${(w.lists || []).length > 1 || w.lists?.[0]?.from === 'webull' ? `<label class="input"><span>Show this list</span>
      <select class="field" id="watchPick">${w.lists.map((l) => `<option value="${esc(l.id)}"${l.id === w.active ? ' selected' : ''}>${esc(l.name)}${l.from === 'webull' ? ' (Webull)' : ''}</option>`).join('')}</select></label>` : ''}
    <form id="watchForm"><label class="input"><span>Or type your own symbols</span>
      <textarea class="field" name="symbols" spellcheck="false" placeholder="NVDA, AAPL, SPY">${w.active === 'typed' ? esc((w.quotes || []).map((q) => q.symbol).join(', ')) : ''}</textarea>
      <small>Commas, spaces or one per line.</small></label>
      <p class="row"><button class="btn primary" type="submit">Save symbols</button></p>
      <p class="form-note" id="keysNote" role="status"></p></form>`);
}

function initKeys() {
  $('keysBtn').addEventListener('click', () => openKeys());
  $('keysClose').addEventListener('click', () => $('keys').close());
  $('keys').addEventListener('click', (e) => { if (e.target === $('keys')) $('keys').close(); });
  $('keys').addEventListener('close', () => { if (location.hash.startsWith('#keys')) history.replaceState(null, '', '#' + State.view); });
  $('keysList').addEventListener('click', (e) => {
    const b = e.target.closest('[data-pane]');
    if (b) { keysOpen = b.dataset.pane; renderKeysList(); renderKeysPane(); }
  });
  $('keysPane').addEventListener('click', async (e) => {
    const eye = e.target.closest('[data-eye]');
    if (eye) { const i = eye.previousElementSibling; i.type = i.type === 'password' ? 'text' : 'password'; return; }
    const act = e.target.closest('button')?.id;
    if (act === 'keysClear') { await KEYS[keysOpen].clear(); await loadConnections(); renderKeysPane(); toast('Removed.'); }
    if (act === 'voiceTest') window.Voice?.speak('La Central is online.', { force: true });
    if (act === 'discordTest' || act === 'discordDigest') {
      const r = await call(act === 'discordTest' ? 'sendDiscordTest' : 'sendCentralDigest');
      toast(r?.ok ? 'Sent to Discord.' : r?.error || 'Not sent.', r?.ok ? 'good' : 'bad');
    }
  });
  $('keysPane').addEventListener('change', async (e) => {
    if (e.target.id === 'soundOn') { window.Voice?.setMuted(!e.target.checked); renderSound(); }
    if (e.target.id === 'watchPick') { await call('setWatchList', e.target.value); await loadWatch(); renderWatchPane(); $('keysNote').textContent = 'Switched.'; }
  });
  $('keysPane').addEventListener('submit', async (e) => {
    e.preventDefault();
    const form = e.target, note = $('keysNote');
    if (form.id === 'watchForm') {
      const r = await call('setWatchSymbols', form.symbols.value);
      await loadWatch();
      renderWatchPane();
      $('keysNote').textContent = r?.count ? `Saved ${plural(r.count, 'symbol')}.` : 'No symbols found in that text.';
      return;
    }
    const id = keysOpen, k = KEYS[id], v = {};
    k.fields.forEach((f) => { v[f.id] = f.toggle ? form[f.id].checked : form[f.id].value.trim(); });
    const missing = k.needs ? k.needs(v) : id !== 'discord' && !v[k.fields[0].id] ? 'Paste the key first.' : '';
    if (missing) { note.textContent = missing; return; }
    note.textContent = 'Checking with ' + k.title.split(' ')[0];
    const r = await k.save(v, paneStatus);
    await loadConnections();
    if (keysOpen !== id) return;
    const conn = State.connections.find((c) => c.id === id);
    const bad = r === null || r?.error || r?.valid === false || conn?.state === 'error';
    await renderKeysPane();
    $('keysNote').textContent = r === null ? 'Not saved. The engine did not answer.' : r?.error || (r?.valid === false && r.message) || conn?.message || 'Saved.';
    $('keysNote').className = 'form-note ' + (bad ? 'bad' : 'good');
    if (!bad) { loadWatch(); loadRoom(); }
  });
}
