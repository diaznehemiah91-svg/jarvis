/* The voice, shared by the command center and the widget: window.Voice

   ElevenLabs reads when a key is saved. When it cannot, the browser's own voice
   reads the same words. Listeners get {state, engine, text, level, message} with
   state idle | loading | speaking | listening | blocked | error. */
(function (w) {
  'use strict';
  const { call, pref } = w.Central;
  const FRESH = 20000;                 // ms an alert stays worth hearing
  const synth = w.speechSynthesis;
  const Recognition = w.SpeechRecognition || w.webkitSpeechRecognition;

  // ── State ──────────────────────────────────────────────────────────────────
  const listeners = new Set();
  let now = { state: 'idle', engine: null, text: '', level: null, message: '' };
  function emit(change) {
    now = { ...now, ...change };
    for (const fn of listeners) { try { fn(now); } catch (e) { console.error(e); } }
  }

  function savedMute() {
    const mine = pref.get('muted');
    if (mine !== null) return mine === '1';
    let old = null;                    // the switch of the first version
    try { old = localStorage.getItem('jarvis_squawk'); } catch { /* storage is blocked */ }
    return old === '0';
  }
  let muted = savedMute();

  // ── How things are read aloud ──────────────────────────────────────────────
  const NAMES = { NVDA: 'Nvidia', TSLA: 'Tesla', AAPL: 'Apple', MSFT: 'Microsoft', GOOGL: 'Google', GOOG: 'Google', AMZN: 'Amazon', META: 'Meta', PLTR: 'Palantir',
    MU: 'Micron', AVGO: 'Broadcom', INTC: 'Intel', ORCL: 'Oracle', NFLX: 'Netflix', COIN: 'Coinbase', HOOD: 'Robinhood', SNOW: 'Snowflake', CRM: 'Salesforce',
    NOW: 'ServiceNow', ADBE: 'Adobe', SMCI: 'Super Micro', DELL: 'Dell', ARM: 'Arm', RIVN: 'Rivian', IONQ: 'Ion Q', RGTI: 'Rigetti', QBTS: 'D-Wave', CEG: 'Constellation',
    MRVL: 'Marvell', CSCO: 'Cisco', ANET: 'Arista', VRT: 'Vertiv', RKLB: 'Rocket Lab', JPM: 'J P Morgan', BA: 'Boeing', DIS: 'Disney', UBER: 'Uber', SOFI: 'SoFi',
    SPY: 'spy', QQQ: 'triple Q', VIX: 'vix' };
  const WORDS = new Set('A I AM PM NATO NASA OPEC COVID LA'.split(' '));      // capitals that are already right
  const BIG = { K: 'thousand', M: 'million', B: 'billion', T: 'trillion' };

  function speakable(text) {
    let t = String(text ?? '').replace(/https?:\/\/\S+/g, ' ').replace(/[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}]/gu, ' ').replace(/\u2212/g, '-').replace(/\s+/g, ' ').trim();
    const words = t.match(/[A-Za-z]{3,}/g) || [];
    if (words.length >= 4 && words.filter((x) => x === x.toUpperCase()).length > words.length * 0.7) t = t.toLowerCase();
    return t
      .replace(/LA CENTRAL SRT/gi, 'La Central S R T')
      .replace(/([+-])?\$(\d[\d,]*)(?:\.(\d+))?(?:\s?(thousand|million|billion|trillion|[KMBT])\b)?/gi, (_, sign, whole, cents, size) => {
        const lead = sign === '-' ? 'minus ' : '';
        if (size) return `${lead}${whole}${cents ? `.${cents}` : ''} ${BIG[size.toUpperCase()] || size.toLowerCase()} dollars`;
        return `${lead}${whole} dollars${cents && Number(cents) ? ` ${cents.replace(/^0(?=\d)/, 'oh ')}` : ''}`;
      })
      .replace(/([+-])(\d[\d.,]*)\s?%/g, (_, sign, n) => `${sign === '-' ? 'down' : 'up'} ${n} percent`)
      .replace(/%/g, ' percent')
      .replace(/(^|[\s(])([+-])(\d)/g, (_, before, sign, n) => `${before}${sign === '-' ? 'minus' : 'plus'} ${n}`)
      .replace(/(\d)x\b/g, '$1 times').replace(/\bS&P\b/g, 'S and P').replace(/&/g, ' and ').replace(/\bvs\.?(?=\s)/gi, 'versus').replace(/\bET\b/g, 'Eastern')
      .replace(/\$?\b([A-Z]{2,5})\b(?!')/g, (m, s) => NAMES[s] || (WORDS.has(s) ? s : s.split('').join(' ')))
      .replace(/\s+/g, ' ').trim();
  }

  /** Whole sentences where possible. The first piece is short, so the voice starts sooner. */
  function pieces(text, first, rest = first) {
    const out = [];
    let limit = first;
    for (let s of text.match(/[^.!?]+(?:[.!?]+(?=\s|$)|\.(?=\S)|$)+/g)?.reduce((a, p) => {      // "141.44" is not the end of a sentence
      if (a.length && /\.$/.test(a[a.length - 1]) && !/^\s/.test(p)) a[a.length - 1] += p; else a.push(p);
      return a;
    }, []) || []) {
      s = s.trim();
      while (s.length > limit) {
        const cut = Math.max(s.lastIndexOf(', ', limit) + 1, s.lastIndexOf(' ', limit) > limit * 0.6 ? s.lastIndexOf(' ', limit) : 0) || limit;
        out.push(s.slice(0, cut).trim());
        s = s.slice(cut).trim();
        limit = rest;
      }
      if (!s) continue;
      const last = out.length - 1;
      if (last >= 0 && out[last].length + s.length + 1 <= (last ? rest : first)) out[last] += ` ${s}`;
      else { out.push(s); limit = rest; }
    }
    return out;
  }

  // ── Sound ──────────────────────────────────────────────────────────────────
  let audio = null, meter = null;
  function desk() {
    const Kind = w.AudioContext || w.webkitAudioContext;
    if (!audio && Kind) {
      audio = new Kind();
      meter = audio.createAnalyser();
      meter.fftSize = 512;
      meter.connect(audio.destination);
    }
    return audio;
  }
  // Browsers keep a page silent until someone has clicked or typed in it.
  const allowed = () => (w.navigator.userActivation ? w.navigator.userActivation.hasBeenActive : !audio || audio.state === 'running');

  let waiting = null, tired = 0;
  function block(job) {
    waiting = { ...job, at: Date.now() };              // only the newest line is worth keeping
    clearTimeout(tired);
    tired = setTimeout(() => { if (now.state === 'blocked') stop(); }, FRESH);
    emit({ state: 'blocked', engine: null, text: job.text, level: null, message: 'Click anywhere to turn on sound.' });
  }
  function unlock() {
    if (!waiting) return;
    const job = waiting;
    waiting = null;
    if (Date.now() - job.at < FRESH) start(job);
    else emit({ state: 'idle', text: '', message: '' });
  }
  for (const kind of ['pointerdown', 'keydown']) w.addEventListener(kind, () => setTimeout(unlock, 0), { capture: true });

  function chime(kind) {
    const ctx = desk();
    if (!ctx) return 0;
    const tones = { bull: [660, 990], bear: [740, 560] }[kind] || [880, 880];
    tones.forEach((hz, i) => {
      const at = ctx.currentTime + 0.02 + i * 0.09, osc = ctx.createOscillator(), gain = ctx.createGain();
      osc.type = 'triangle';
      osc.frequency.value = hz;
      gain.gain.setValueAtTime(0.0001, at);
      gain.gain.exponentialRampToValueAtTime(0.16, at + 0.012);
      gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.16);
      osc.connect(gain).connect(ctx.destination);
      osc.start(at);
      osc.stop(at + 0.18);
    });
    return 0.3;
  }

  // ── Speaking ───────────────────────────────────────────────────────────────
  let run = 0, job = null, playing = [], queue = [];
  const pause = (ms) => new Promise((done) => setTimeout(done, ms));

  function start(next) {
    halt();
    const mine = ++run;
    job = next;
    emit({ state: 'loading', engine: null, text: next.text, level: null, message: '' });
    read(next, mine).catch((e) => {
      console.error('[voice]', e);
      if (mine === run) emit({ state: 'error', engine: null, level: null, message: 'The voice stopped. Try again.' });
    }).finally(() => {
      if (mine !== run) return;
      job = null;
      if (now.state !== 'error') emit({ state: 'idle', engine: null, text: '', level: null, message: '' });
      nextAlert();
    });
  }

  async function read(next, mine) {
    const ctx = desk();
    if (ctx && ctx.state === 'suspended') await Promise.race([ctx.resume(), pause(400)]);
    if (next.kind) await pause(chime(next.kind) * 1000);
    const parts = pieces(speakable(next.text), 130, 270);
    let at = 0, ahead = parts.length ? call('speakText', parts[0]) : null;
    for (let i = 0; i < parts.length; i++) {
      const got = await ahead;
      if (mine !== run) return;
      ahead = got?.ok && i + 1 < parts.length ? call('speakText', parts[i + 1]) : null;
      const clip = got?.ok && ctx ? await decode(ctx, got.audio) : null;
      if (mine !== run) return;
      if (!clip) {
        if (at) await pause(Math.max(0, (at - ctx.currentTime) * 1000));
        if (mine === run) await browserVoice(parts.slice(i).join(' '), mine, got?.reason || '');
        return;
      }
      const source = ctx.createBufferSource();
      source.buffer = clip;
      source.connect(meter);
      at = Math.max(at, ctx.currentTime + 0.03);
      source.start(at);
      at += clip.duration;
      playing.push(source);
      emit({ state: 'speaking', engine: 'elevenlabs', message: '' });
      if (i === 0) watchLevel(mine);
      // Come back a little before this piece ends, so the next one follows without a gap.
      const left = at - ctx.currentTime - (i + 1 < parts.length ? 0.6 : 0);
      await pause(Math.max(0, left * 1000));
      if (mine !== run) return;
    }
  }

  async function decode(ctx, base64) {
    try {
      const raw = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
      return await ctx.decodeAudioData(raw.buffer);
    } catch { return null; }
  }

  function watchLevel(mine) {
    const wave = new Uint8Array(meter.fftSize);
    let last = 0;
    const look = (t) => {
      if (mine !== run || now.state !== 'speaking' || now.engine !== 'elevenlabs') return;
      if (t - last > 45) {
        last = t;
        meter.getByteTimeDomainData(wave);
        const power = Math.sqrt(wave.reduce((sum, v) => sum + ((v - 128) / 128) ** 2, 0) / wave.length);
        emit({ level: Math.min(1, power * 3.4) });
      }
      requestAnimationFrame(look);
    };
    requestAnimationFrame(look);
  }

  let chosen = null;
  function pickVoice() {
    const all = synth ? synth.getVoices() : [];
    chosen = all.find((v) => /Google UK English Male/i.test(v.name)) || all.find((v) => /Daniel|Arthur|Ryan/i.test(v.name)) || all.find((v) => v.lang === 'en-GB')
      || all.find((v) => /^en/.test(v.lang)) || null;
  }
  if (synth) { pickVoice(); synth.addEventListener?.('voiceschanged', pickVoice); }

  async function browserVoice(text, mine, why) {
    if (!synth) { emit({ state: 'error', engine: null, message: 'This browser has no voice of its own. Add an ElevenLabs key in Keys.' }); return; }
    emit({ state: 'speaking', engine: 'browser', level: null, message: why });
    for (const part of pieces(text, 180)) {            // Chrome cuts a single line off after about 15 seconds
      if (mine !== run) return;
      await new Promise((done) => {
        const u = new SpeechSynthesisUtterance(part);
        if (chosen) u.voice = chosen;
        u.lang = chosen?.lang || 'en-GB';
        u.rate = 1.03;
        const guard = setTimeout(done, 3000 + part.length * 130);      // some browsers never report the end
        u.onend = u.onerror = () => { clearTimeout(guard); done(); };
        synth.speak(u);
      });
    }
  }

  function halt() {
    run++;
    job = null;
    for (const s of playing) { try { s.stop(); } catch { /* already over */ } }
    playing = [];
    if (synth) synth.cancel();
  }

  function speak(text, { force = false } = {}) {
    text = String(text ?? '').trim();
    if (!text || (muted && !force)) return;
    stopListening();
    if (allowed()) start({ text }); else block({ text });
  }
  function stop() {
    queue = [];
    waiting = null;
    halt();
    emit({ state: 'idle', engine: null, text: '', level: null, message: '' });
  }

  /** A chime and one line. It waits for whatever is being read, and is dropped when it is no longer news. */
  function alert(text, kind = 'neutral') {
    if (muted || !text) return;
    queue.push({ text: String(text), kind, at: Date.now() });
    if (!job && now.state !== 'listening') nextAlert();
  }
  function nextAlert() {
    queue = queue.filter((a) => Date.now() - a.at < FRESH).slice(-3);
    const a = queue.shift();
    if (!a || muted) return;
    if (allowed()) start(a); else block(a);
  }

  // ── Listening ──────────────────────────────────────────────────────────────
  const REFUSED = { 'not-allowed': 'The microphone is blocked for this page. Allow it in the address bar.', 'service-not-allowed': 'The microphone is blocked for this page. Allow it in the address bar.',
    'audio-capture': 'No microphone was found.', network: 'Speech recognition needs the internet.', 'no-speech': 'I did not hear anything.' };
  let ear = null;
  function listen(onText) {
    if (ear) { stopListening(); return; }
    if (!Recognition) { emit({ state: 'error', engine: null, text: '', level: null, message: 'This browser cannot listen. Use Chrome or Edge.' }); return; }
    stop();
    const mine = ear = new Recognition();
    mine.lang = 'en-US';
    mine.interimResults = true;
    let said = '', failed = '';
    mine.onresult = (e) => {
      said = [...e.results].map((r) => r[0].transcript).join(' ').trim();
      emit({ state: 'listening', text: said });
    };
    mine.onerror = (e) => { if (e.error !== 'aborted') failed = REFUSED[e.error] || 'Listening stopped. Try again.'; };
    mine.onend = () => {
      if (ear === mine) ear = null;
      emit(failed && !said ? { state: 'error', text: '', message: failed } : { state: 'idle', text: '', message: '' });
      if (said && onText) onText(said);
      else nextAlert();
    };
    emit({ state: 'listening', engine: null, text: '', level: null, message: '' });
    try { mine.start(); } catch { ear = null; emit({ state: 'error', message: 'Listening stopped. Try again.' }); }
  }
  function stopListening() { if (ear) ear.stop(); }

  w.Voice = {
    speak, stop, alert, listen, stopListening, speakable,
    on(fn) { listeners.add(fn); return () => listeners.delete(fn); },
    get muted() { return muted; },
    setMuted(on) {
      muted = !!on;
      pref.set('muted', muted ? '1' : '0');
      if (muted) stop(); else desk();
    },
  };
})(window);
