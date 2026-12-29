/* The 3D globe: one engine for every screen.

     const g = CentralGlobe.create(el, { hall, wheel, inset, onTicker, onExchange, onState });

   Earth has a radius of 1. The camera stands still and the globe turns, so the
   floor under it stays put. `view` holds the point that faces the camera. */
(function (w) {
  'use strict';
  const T = w.THREE;
  const RAD = Math.PI / 180;
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const mix = (a, b, t) => a + (b - a) * t;
  const smooth = (a, b, v) => { const t = clamp((v - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };
  const wrap = (lon) => ((lon + 540) % 360 + 360) % 360 - 180;
  const HOME = { lat: 27, lon: -84 };
  const HUB = [40.71, -74.01];            // New York, where the lines run to
  const FOV = 30, FLOOR = -1.16, RING = 1.06, MAX_ZOOM = 9;

  // ── Places ─────────────────────────────────────────────────────────────────
  // Head offices by city, from company filings. Funds have none.
  const HQ = {};
  const CITY = {};
  for (const [city, lat, lon, tickers] of [
    ['Santa Clara', 37.37, -121.97, 'NVDA AMD INTC AMAT ANET MRVL NOW PANW OKLO'], ['San Jose', 37.38, -121.92, 'SMCI CSCO CDNS CRDO ADBE PYPL ZS WDC ACHR'],
    ['Palo Alto', 37.41, -122.14, 'AVGO QBTS HPQ'], ['Sunnyvale', 37.39, -122.03, 'SNPS CBRS'], ['Cupertino', 37.33, -122.01, 'AAPL'],
    ['Mountain View', 37.42, -122.08, 'GOOGL GOOG INTU'], ['Menlo Park', 37.47, -122.17, 'META SNOW HOOD'],
    ['San Francisco', 37.78, -122.4, 'CRM UBER LYFT ABNB DASH PINS RDDT V SOFI WFC OKTA NET HIMS U ANT'], ['Berkeley', 37.87, -122.29, 'RGTI'],
    ['Los Gatos', 37.26, -121.96, 'NFLX'], ['San Mateo', 37.55, -122.31, 'RBLX'], ['Fremont', 37.49, -121.94, 'LRCX'], ['Newark', 37.53, -122.04, 'LCID'],
    ['Milpitas', 37.42, -121.92, 'KLAC SNDK'], ['Redwood City', 37.49, -122.22, 'AI'], ['Santa Cruz', 36.97, -122.03, 'JOBY'],
    ['Seattle', 47.61, -122.33, 'AMZN SBUX'], ['Redmond', 47.64, -122.13, 'MSFT'], ['Issaquah', 47.53, -122.03, 'COST'], ['Bellevue', 47.61, -122.2, 'TMUS'],
    ['Beaverton', 45.49, -122.8, 'NKE'], ['Corvallis', 44.56, -123.26, 'SMR'], ['Long Beach', 33.77, -118.19, 'RKLB'], ['Irvine', 33.68, -117.83, 'RIVN'],
    ['Newport Beach', 33.62, -117.93, 'CMG'], ['Santa Monica', 34.02, -118.49, 'SNAP'], ['Burbank', 34.18, -118.31, 'DIS'], ['San Diego', 32.72, -117.16, 'QCOM'],
    ['Boise', 43.62, -116.2, 'MU'], ['Phoenix', 33.45, -112.07, 'FCX'], ['Tempe', 33.43, -111.94, 'AMKR CVNA'], ['Scottsdale', 33.49, -111.93, 'ON'],
    ['Castle Rock', 39.37, -104.86, 'RIOT'], ['Austin', 30.27, -97.74, 'TSLA ORCL CRWD'], ['Round Rock', 30.51, -97.68, 'DELL'],
    ['Dallas', 32.78, -96.8, 'T TXN APLD'], ['Irving', 32.81, -96.95, 'VST CAT'], ['Fort Worth', 32.76, -97.33, 'AAL'], ['Grapevine', 32.93, -97.08, 'GME'],
    ['Houston', 29.76, -95.37, 'CVX OXY LUNR'], ['Spring', 30.08, -95.42, 'HPE XOM'], ['Midland', 32, -102.08, 'ASTS'], ['Starbase', 25.99, -97.19, 'SPCX'],
    ['Bentonville', 36.37, -94.21, 'WMT'], ['Memphis', 35.15, -90.05, 'FDX'], ['Omaha', 41.26, -95.93, 'BRK.B'], ['Minneapolis', 44.98, -93.27, 'TGT'],
    ['Eden Prairie', 44.85, -93.47, 'UNH'], ['St. Louis', 38.63, -90.2, 'EMR'], ['Chicago', 41.88, -87.63, 'UAL MCD'], ['North Chicago', 42.33, -87.84, 'ABBV'],
    ['Moline', 41.51, -90.52, 'DE'], ['Racine', 42.73, -87.78, 'MOD'], ['Dearborn', 42.32, -83.18, 'F'], ['Detroit', 42.33, -83.05, 'GM'],
    ['Indianapolis', 39.77, -86.16, 'LLY'], ['Evendale', 39.25, -84.42, 'GE'], ['Westerville', 40.13, -82.93, 'VRT'], ['Atlanta', 33.75, -84.39, 'HD KO DAL UPS'],
    ['Charlotte', 35.23, -80.84, 'BAC'], ['Mooresville', 35.58, -80.81, 'LOW'], ['Miami', 25.96, -80.14, 'PLTR'], ['Juno Beach', 26.88, -80.05, 'NEE'],
    ['Jacksonville', 30.33, -81.66, 'RDW'], ['New York', 40.75, -73.98, 'JPM GS MS C AXP COIN DDOG MDB PFE VZ'], ['Purchase', 41.04, -73.71, 'MA PEP'],
    ['Armonk', 41.11, -73.72, 'IBM'], ['Tarrytown', 41.08, -73.83, 'REGN'], ['Livingston', 40.79, -74.33, 'CRWV'], ['New Brunswick', 40.5, -74.45, 'JNJ'],
    ['Rahway', 40.61, -74.28, 'MRK'], ['Cambridge', 42.36, -71.09, 'GEV MRNA'], ['Boston', 42.35, -71.05, 'VRTX'], ['Wilmington', 42.55, -71.17, 'ADI'],
    ['Baltimore', 39.28, -76.6, 'CEG'], ['Hanover', 39.16, -76.72, 'CIEN'], ['College Park', 38.98, -76.93, 'IONQ'], ['Bethesda', 39, -77.12, 'LMT'],
    ['Arlington', 38.88, -77.1, 'BA RTX'], ['Tysons', 38.92, -77.23, 'MSTR'], ['Vancouver', 49.28, -123.12, 'LULU'], ['Ottawa', 45.42, -75.7, 'SHOP'],
    ['Saskatoon', 52.13, -106.67, 'CCJ'], ['Cambridge', 52.2, 0.12, 'ARM'], ['Woking', 51.32, -0.56, 'LIN'], ['London', 51.51, -0.13, 'NVT'],
    ['Dublin', 53.35, -6.26, 'ETN PDD'], ['Veldhoven', 51.42, 5.4, 'ASML'], ['Amsterdam', 52.31, 4.77, 'NBIS'], ['Stockholm', 59.33, 18.07, 'SPOT'],
    ['Espoo', 60.21, 24.66, 'NOK'], ['Copenhagen', 55.76, 12.46, 'NVO'], ['Hsinchu', 24.78, 120.99, 'TSM'], ['Kaohsiung', 22.63, 120.3, 'ASX'],
    ['Hangzhou', 30.27, 120.16, 'BABA'], ['Beijing', 39.9, 116.4, 'BIDU JD'], ['Shanghai', 31.23, 121.47, 'NIO'], ['Sydney', -33.87, 151.21, 'IREN'],
  ]) for (const t of tickers.split(' ')) { HQ[t] = [lat, lon]; CITY[t] = city; }

  // What a crowd of head offices is called on the map.
  const REGIONS = [['Bay Area', 37.5, -122.1], ['Seattle', 47.6, -122.2], ['Los Angeles', 33.8, -118.1], ['Phoenix', 33.4, -112], ['Austin', 30.4, -97.7],
    ['Dallas', 32.8, -97], ['Houston', 29.9, -95.4], ['Chicago', 42.1, -87.8], ['Detroit', 42.3, -83.1], ['Atlanta', 33.8, -84.4], ['Charlotte', 35.4, -80.8],
    ['Miami', 26.4, -80.1], ['Washington', 39, -76.9], ['New York', 40.8, -74], ['Boston', 42.4, -71.1], ['Minneapolis', 44.9, -93.4], ['London', 51.6, -0.2],
    ['Taiwan', 23.7, 120.7], ['Beijing', 39.9, 116.4], ['Shanghai', 31, 121]];

  // Regular sessions in minutes of local time. Two entries mean a midday break.
  const D = 'America/New_York';
  const EXCHANGES = [
    ['NYSE', 'New York Stock Exchange', 'New York', 40.707, -74.011, D, [[570, 960]]], ['NASDAQ', 'Nasdaq', 'New York', 40.756, -73.986, D, [[570, 960]]],
    ['TSX', 'Toronto Stock Exchange', 'Toronto', 43.649, -79.382, 'America/Toronto', [[570, 960]]], ['B3', 'B3', 'São Paulo', -23.548, -46.636, 'America/Sao_Paulo', [[600, 1075]]],
    ['LSE', 'London Stock Exchange', 'London', 51.515, -0.099, 'Europe/London', [[480, 990]]], ['ENX', 'Euronext Paris', 'Paris', 48.87, 2.307, 'Europe/Paris', [[540, 1050]]],
    ['XETRA', 'Deutsche Börse Xetra', 'Frankfurt', 50.115, 8.678, 'Europe/Berlin', [[540, 1050]]], ['SIX', 'SIX Swiss Exchange', 'Zurich', 47.377, 8.542, 'Europe/Zurich', [[540, 1050]]],
    ['JSE', 'Johannesburg Stock Exchange', 'Johannesburg', -26.204, 28.047, 'Africa/Johannesburg', [[540, 1020]]],
    ['TADAWUL', 'Saudi Exchange', 'Riyadh', 24.714, 46.675, 'Asia/Riyadh', [[600, 900]], [0, 1, 2, 3, 4]],
    ['NSE', 'National Stock Exchange of India', 'Mumbai', 19.061, 72.862, 'Asia/Kolkata', [[555, 930]]], ['SGX', 'Singapore Exchange', 'Singapore', 1.279, 103.85, 'Asia/Singapore', [[540, 720], [780, 1020]]],
    ['HKEX', 'Hong Kong Exchange', 'Hong Kong', 22.283, 114.158, 'Asia/Hong_Kong', [[570, 720], [780, 960]]], ['SSE', 'Shanghai Stock Exchange', 'Shanghai', 31.23, 121.474, 'Asia/Shanghai', [[570, 690], [780, 900]]],
    ['TSE', 'Tokyo Stock Exchange', 'Tokyo', 35.682, 139.774, 'Asia/Tokyo', [[540, 690], [750, 930]]], ['KRX', 'Korea Exchange', 'Seoul', 37.522, 126.925, 'Asia/Seoul', [[540, 930]]],
    ['TWSE', 'Taiwan Stock Exchange', 'Taipei', 25.033, 121.565, 'Asia/Taipei', [[540, 810]]], ['ASX', 'Australian Securities Exchange', 'Sydney', -33.865, 151.21, 'Australia/Sydney', [[600, 960]]],
    ['NZX', 'New Zealand Exchange', 'Wellington', -41.287, 174.776, 'Pacific/Auckland', [[600, 1005]]],
  ].map(([id, name, city, lat, lon, tz, hours, days]) => ({ id, name, city, lat, lon, tz, hours, days: days || [1, 2, 3, 4, 5] }));

  const DAYS = { Sun: 0, Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6 };
  const formats = {};
  function localTime(tz, at) {
    const f = formats[tz] || (formats[tz] = new Intl.DateTimeFormat('en-US', { timeZone: tz, hourCycle: 'h23', weekday: 'short', hour: '2-digit', minute: '2-digit' }));
    const p = Object.fromEntries(f.formatToParts(at).map((x) => [x.type, x.value]));
    return { day: DAYS[p.weekday], min: Number(p.hour) * 60 + Number(p.minute), text: `${p.hour}:${p.minute}` };
  }
  const span = (min) => (min >= 60 ? `${Math.floor(min / 60)}h${min % 60 ? ` ${min % 60}m` : ''}` : `${min}m`);

  /** Whether a venue trades now, in words. The app's own clock decides for New York, since it knows the holidays. */
  function venue(x, at, clock) {
    const local = localTime(x.tz, at);
    const base = { id: x.id, name: x.name, city: x.city, local: local.text, exact: false };
    if (x.tz === D && clock && clock.session) {
      const state = { open: 'open', pre: 'pre' }[clock.session] || 'closed';
      return { ...base, exact: true, state, label: clock.label || 'Closed' };
    }
    if (!x.days.includes(local.day)) return { ...base, state: 'closed', label: 'Closed' };
    const now = x.hours.find(([a, b]) => local.min >= a && local.min < b);
    if (now) return { ...base, state: 'open', label: `Closes in ${span(now[1] - local.min)}` };
    const next = x.hours.find(([a]) => local.min < a);
    if (!next) return { ...base, state: 'closed', label: 'Closed' };
    const state = next !== x.hours[0] ? 'break' : next[0] - local.min <= 60 ? 'pre' : 'closed';
    return { ...base, state, label: state === 'closed' ? 'Closed' : `${state === 'break' ? 'Break, opens' : 'Opens'} in ${span(next[0] - local.min)}` };
  }

  // ── Geometry on the sphere ─────────────────────────────────────────────────
  function at(lat, lon, r = 1) {
    const c = Math.cos(lat * RAD);
    return new T.Vector3(r * c * Math.cos(lon * RAD), r * Math.sin(lat * RAD), -r * c * Math.sin(lon * RAD));
  }
  const latLon = (v) => [Math.asin(clamp(v.y, -1, 1)) / RAD, Math.atan2(-v.z, v.x) / RAD];
  const apart = (a, b) => Math.acos(clamp(a.dot(b), -1, 1));
  function arcPoints(from, to, lift, n = 56) {
    const angle = Math.max(1e-4, apart(from, to)), s = Math.sin(angle), out = [];
    for (let i = 0; i <= n; i++) {
      const t = i / n;
      const p = from.clone().multiplyScalar(Math.sin((1 - t) * angle) / s).addScaledVector(to, Math.sin(t * angle) / s);
      out.push(p.normalize().multiplyScalar(1.002 + lift * Math.sin(Math.PI * t)));
    }
    return out;
  }
  /** The point with the sun straight overhead. */
  function subsolar(date) {
    const day = (date - Date.UTC(date.getUTCFullYear(), 0, 0)) / 864e5;
    const b = RAD * (360 / 365) * (day - 81);
    const eot = 9.87 * Math.sin(2 * b) - 7.53 * Math.cos(b) - 1.5 * Math.sin(b);
    const hours = date.getUTCHours() + date.getUTCMinutes() / 60;
    return [-23.44 * Math.cos(RAD * (360 / 365) * (day + 10)), wrap(-15 * (hours - 12 + eot / 60))];
  }

  // ── Shaders ────────────────────────────────────────────────────────────────
  const OUT = 'gl_FragColor = linearToOutputTexel(gl_FragColor);';
  const EARTH_V = `varying vec3 vP; varying vec2 vUv;
    void main(){ vP = position; vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`;
  // In the night photo the lights live in the red channel and everything else is blue haze.
  const LIGHTS = `float lit(vec3 c){ return max(0.0, c.r - 0.25 * c.b - 0.012) / 0.30; }`;
  // Close up, a pixel of the photo covers many on screen. A cubic blend of four samples keeps it soft instead of blocky.
  const SOFT = `vec3 soft(sampler2D t, vec2 uv, vec2 size){
      vec2 p = uv * size - 0.5, f = fract(p), i = p - f;
      vec2 w0 = (1.0 - f) * (1.0 - f) * (1.0 - f) / 6.0, w1 = (4.0 - 6.0 * f * f + 3.0 * f * f * f) / 6.0;
      vec2 w3 = f * f * f / 6.0, w2 = 1.0 - w0 - w1 - w3, a = w0 + w1, b = w2 + w3;
      vec2 u0 = (i - 0.5 + w1 / a) / size, u1 = (i + 1.5 + w3 / b) / size;
      return (texture2D(t, vec2(u0.x, u0.y)).rgb * a.x + texture2D(t, vec2(u1.x, u0.y)).rgb * b.x) * a.y
           + (texture2D(t, vec2(u0.x, u1.y)).rgb * a.x + texture2D(t, vec2(u1.x, u1.y)).rgb * b.x) * b.y;
    }`;
  const EARTH_F = `uniform sampler2D tDay, tNight, tWater, tRelief;
    uniform vec3 uSun, uEye, uHub; uniform float uReveal, uZoom;
    varying vec3 vP; varying vec2 vUv;
    ${LIGHTS} ${SOFT}
    void main(){
      vec3 n = normalize(vP), v = normalize(uEye - vP);
      const vec2 size = vec2(4096.0, 2048.0);
      bool close = uZoom > 0.02;
      vec3 east = normalize(vec3(n.z, 0.0, -n.x) + 1e-5), north = cross(n, east);
      float water = texture2D(tWater, vUv).r;
      vec2 p = vec2(1.0 / 2048.0, 1.0 / 1024.0);
      vec2 slope = vec2(texture2D(tRelief, vUv + vec2(p.x, 0.0)).r - texture2D(tRelief, vUv - vec2(p.x, 0.0)).r,
                        texture2D(tRelief, vUv + vec2(0.0, p.y)).r - texture2D(tRelief, vUv - vec2(0.0, p.y)).r);
      vec3 nb = normalize(n - (east * slope.x + north * slope.y) * 2.6 * (1.0 - water));
      float sun = dot(n, uSun), day = smoothstep(-0.10, 0.20, sun);

      vec3 land = close ? soft(tDay, vUv, size) : texture2D(tDay, vUv).rgb;
      float grey = dot(land, vec3(0.3, 0.59, 0.11));
      land = mix(vec3(grey), land, 0.78);
      land = mix(land, land * land * 2.2, 0.35) * vec3(0.94, 0.97, 1.05);
      vec3 lightDay = land * (0.05 + 1.05 * max(dot(nb, uSun), 0.0)) * mix(vec3(1.35, 0.82, 0.55), vec3(1.0), smoothstep(0.0, 0.35, sun));
      vec3 h = normalize(uSun + v);
      float shine = max(dot(n, h), 0.0);
      lightDay += vec3(1.0, 0.80, 0.52) * (pow(shine, 130.0) * 0.10 + pow(shine, 1400.0) * 0.35) * water;

      vec3 raw = close ? soft(tNight, vUv, size) : texture2D(tNight, vUv).rgb;
      float core = lit(raw), glow = lit(texture2D(tNight, vUv, 2.2).rgb) * 0.7 + lit(texture2D(tNight, vUv, 4.0).rgb) * 0.8;
      float shade = 0.5 + 0.5 * clamp(dot(nb, normalize(n + east * 0.7 + north * 0.5)) * 6.0 - 5.0, 0.0, 1.0);
      vec3 night = mix(vec3(0.0065, 0.0085, 0.0125) * shade * (0.5 + raw.b * 2.2), vec3(0.0009, 0.0016, 0.0032), water);
      float reach = smoothstep(0.0, 0.35, uReveal * 3.7 - acos(clamp(dot(n, uHub), -1.0, 1.0)));
      vec3 gold = mix(vec3(1.0, 0.42, 0.10), vec3(1.0, 0.80, 0.48), clamp(core * 1.4, 0.0, 1.0));
      night += (gold * pow(core, mix(1.25, 2.0, uZoom)) * 2.6 + vec3(1.0, 0.45, 0.13) * glow * 0.42) * reach * mix(1.0, 0.50, uZoom);

      vec3 c = mix(night, lightDay * reach, day);
      float rim = pow(1.0 - max(dot(n, v), 0.0), 3.4);
      c += mix(vec3(0.10, 0.20, 0.42), vec3(0.30, 0.55, 1.0), day) * rim * (0.05 + 0.75 * smoothstep(-0.22, 0.35, sun)) * reach;
      gl_FragColor = vec4(1.0 - exp(-c * 1.35), 1.0);
      ${OUT}
    }`;
  // How much air a line of sight crosses just outside the limb.
  const AIR_F = `uniform vec3 uSun, uEye; uniform float uReveal; varying vec3 vP; varying vec2 vUv;
    void main(){
      vec3 dir = normalize(vP - uEye), q = uEye - dir * dot(uEye, dir);
      float b = length(q), sun = dot(q / b, uSun);
      float air = exp(-max(b - 1.0, 0.0) / 0.011) * smoothstep(1.05, 1.03, b);
      vec3 c = mix(vec3(0.95, 0.42, 0.16), vec3(0.32, 0.58, 1.0), smoothstep(-0.05, 0.28, sun));
      gl_FragColor = vec4(c * air * (0.022 + 0.85 * smoothstep(-0.20, 0.30, sun)) * uReveal, 1.0);
      ${OUT}
    }`;
  // Hair-thin lines laid in the floor, all running to one ring.
  const FLOOR_N = 240;
  const FLOOR_F = `uniform float uReveal, uFloor, uRing; uniform vec3 uRingColor; varying vec2 vP;
    float hash(float i){ return fract(sin(i * 91.345) * 47453.5453); }
    void main(){
      float r = length(vP), k = ${FLOOR_N}.0 / 6.2831853, cell = atan(vP.y, vP.x) * k;
      // Worked out by hand: the derivative of atan jumps where the angle wraps round.
      vec2 dx = dFdx(vP), dy = dFdy(vP);
      float wide = k * length(vec2(vP.x * dx.y - vP.y * dx.x, vP.x * dy.y - vP.y * dy.x)) / (r * r);
      float id = floor(cell + 0.5), px = length(vec2(dFdx(r), dFdy(r)));
      float line = 1.0 - smoothstep(0.25 * wide, 0.95 * wide, abs(cell - id));
      line = mix(line, 0.30, smoothstep(0.30, 0.8, wide));
      float a = hash(mod(id + ${FLOOR_N}.0, ${FLOOR_N}.0)), far = ${RING.toFixed(2)} + 1.6 + 6.0 * hash(a * 311.0);
      float in1 = smoothstep(mix(9.0, ${RING.toFixed(2)}, uReveal) - 0.02, mix(9.0, ${RING.toFixed(2)}, uReveal) + 0.5, r);
      line *= (0.10 + 0.90 * a * a * a) * (1.0 - smoothstep(far - 2.2, far, r)) * exp(-(r - ${RING.toFixed(2)}) * 0.50) * step(${RING.toFixed(2)}, r) * in1;
      float ring = (1.0 - smoothstep(0.4 * px, 1.3 * px, abs(r - ${RING.toFixed(2)}))) + 0.30 * (1.0 - smoothstep(0.3 * px, 1.2 * px, abs(r - ${(RING * 0.93).toFixed(3)})));
      float halo = exp(-abs(r - ${RING.toFixed(2)}) * 9.0) * (0.010 + 0.045 * uRing);
      vec3 c = vec3(1.0, 0.55, 0.20) * line * 0.34 + mix(vec3(1.0, 0.62, 0.26), uRingColor, min(uRing, 1.0)) * (ring * (0.55 + uRing) + halo) * smoothstep(0.75, 1.0, uReveal);
      gl_FragColor = vec4(c * uFloor, 1.0);
      ${OUT}
    }`;
  const FLOOR_V = `varying vec2 vP; void main(){ vP = position.xz; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`;
  const STAR_V = `attribute float aSize; attribute vec3 aTone; uniform float uDpr; varying vec3 vC;
    void main(){ vC = aTone; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); gl_PointSize = aSize * uDpr; }`;
  const STAR_F = `varying vec3 vC; void main(){ float d = length(gl_PointCoord - 0.5); gl_FragColor = vec4(vC * smoothstep(0.5, 0.1, d), 1.0); ${OUT} }`;
  const NEEDLE_V = `attribute vec3 aColor; attribute float aHot; varying vec3 vC; varying float vH, vHot;
    void main(){ vC = aColor; vH = position.y; vHot = aHot; gl_Position = projectionMatrix * modelViewMatrix * instanceMatrix * vec4(position, 1.0); }`;
  const NEEDLE_F = `uniform float uReveal; varying vec3 vC; varying float vH, vHot;
    void main(){
      if (vH > uReveal) discard;
      vec3 c = vC * mix(0.22, 1.0, vH) + vec3(1.0, 0.95, 0.88) * smoothstep(0.86, 1.0, vH) * 0.6;
      gl_FragColor = vec4(c * mix(1.0, 1.6, vHot), 1.0);
      ${OUT}
    }`;
  // Flat marks on the ground: 0 a dot, 1 a lit exchange, 2 an unlit one, 3 the selection ring.
  const MARK_V = `attribute vec3 aColor; attribute float aKind; varying vec3 vC; varying vec2 vQ; varying float vK;
    void main(){ vC = aColor; vK = aKind; vQ = position.xz; gl_Position = projectionMatrix * modelViewMatrix * instanceMatrix * vec4(position, 1.0); }`;
  const MARK_F = `uniform float uReveal; varying vec3 vC; varying vec2 vQ; varying float vK;
    void main(){
      float r = length(vQ), px = fwidth(r), a;
      if (vK < 0.5) a = 1.0 - smoothstep(0.5 - px, 0.5 + px, r);
      else if (vK < 1.5) a = (1.0 - smoothstep(0.34 - px, 0.34 + px, r)) + 0.42 * exp(-r * r * 7.0) * step(r, 1.0);
      else if (vK < 2.5) a = 0.62 * (1.0 - smoothstep(px * 0.6, px * 1.7, abs(r - 0.36)));
      else a = 1.0 - smoothstep(px * 0.8, px * 2.0, abs(r - 0.82));
      if (a < 0.004) discard;
      gl_FragColor = vec4(vC * min(a, 1.2) * uReveal, 1.0);
      ${OUT}
    }`;
  // A ribbon of constant width on screen, with an optional bead of light travelling along it.
  const BEAM_V = `attribute vec3 next; attribute float side, along; uniform vec2 uRes; uniform float uWidth; varying float vS, vA;
    void main(){
      vec4 a = projectionMatrix * modelViewMatrix * vec4(position, 1.0), b = projectionMatrix * modelViewMatrix * vec4(next, 1.0);
      vec2 d = normalize((b.xy / b.w - a.xy / a.w) * uRes + vec2(1e-5));
      a.xy += vec2(-d.y, d.x) * side * uWidth / uRes * a.w;
      vS = side; vA = along; gl_Position = a;
    }`;
  const BEAM_F = `uniform vec3 uColor; uniform float uBase, uHead, uTail, uAlpha; varying float vS, vA;
    void main(){
      float gap = uHead - vA, bead = gap < 0.0 ? 0.0 : pow(max(0.0, 1.0 - gap / uTail), 2.0);
      float a = (uBase * smoothstep(0.0, 0.08, vA) * smoothstep(1.0, 0.92, vA) + bead) * (1.0 - smoothstep(0.45, 1.0, abs(vS))) * uAlpha;
      if (a < 0.003) discard;
      gl_FragColor = vec4(uColor * a, 1.0);
      ${OUT}
    }`;

  const linear = (hex) => new T.Color(hex);          // THREE converts sRGB hex to linear for us
  const ADD = { transparent: true, depthWrite: false, blending: 2 };      // THREE.AdditiveBlending

  function beam(points, color, { width = 1.3, base = 0.5, tail = 0.16, alpha = 1 } = {}) {
    const n = points.length, pos = [], next = [], side = [], along = [], index = [];
    points.forEach((p, i) => {
      const q = points[i + 1] || p.clone().multiplyScalar(2).sub(points[i - 1]);
      for (const s of [-1, 1]) { pos.push(p.x, p.y, p.z); next.push(q.x, q.y, q.z); side.push(s); along.push(i / (n - 1)); }
      if (i < n - 1) index.push(2 * i, 2 * i + 1, 2 * i + 2, 2 * i + 1, 2 * i + 3, 2 * i + 2);
    });
    const g = new T.BufferGeometry();
    g.setAttribute('position', new T.Float32BufferAttribute(pos, 3));
    g.setAttribute('next', new T.Float32BufferAttribute(next, 3));
    g.setAttribute('side', new T.Float32BufferAttribute(side, 1));
    g.setAttribute('along', new T.Float32BufferAttribute(along, 1));
    g.setIndex(index);
    const m = new T.Mesh(g, new T.ShaderMaterial({
      vertexShader: BEAM_V, fragmentShader: BEAM_F, side: T.DoubleSide, ...ADD,
      uniforms: { uColor: { value: color.clone() }, uBase: { value: base }, uHead: { value: -1 }, uTail: { value: tail }, uAlpha: { value: alpha }, uWidth: { value: width }, uRes: { value: new T.Vector2(1, 1) } },
    }));
    m.frustumCulled = false;
    return m;
  }

  // ── Words for the tooltip ──────────────────────────────────────────────────
  const C = () => w.Central;
  function companyTip(t) {
    const { esc, money, pct, tone, has } = C();
    const price = has(t.price) ? `${money(t.price)}${has(t.chg_pct) ? ` <em class="${tone(t.chg_pct, 0.005)}">${pct(t.chg_pct)}</em>` : ''}` : 'No price yet';
    const signal = String(t.action || '').toLowerCase();
    return `<strong>${esc(t.ticker)}</strong><small>${esc(CITY[t.ticker] || '')}${t.sector ? `, ${esc(t.sector)}` : ''}</small>
      <p>${price}</p><p>${signal ? `${esc(signal[0].toUpperCase() + signal.slice(1))}, ${Math.round(t.conviction || 0)}% conviction` : ''}</p>${t.simulated ? '<p class="sim">Simulated</p>' : ''}`;
  }
  function venueTip(v) {
    const { esc } = C();
    return `<strong>${esc(v.name)}</strong><small>${esc(v.city)}, ${esc(v.local)} local time</small><p>${esc(v.label)}</p>${v.exact ? '' : '<p class="sim">Holidays not included</p>'}`;
  }

  /** Head offices that sit close together form one group. */
  function group(places) {
    const left = [...places].sort((a, b) => (b.tile.conviction || 0) - (a.tile.conviction || 0)), out = [];
    while (left.length) {
      const seed = left[0], members = left.filter((p) => apart(p.home, seed.home) < 1.7 * RAD);
      members.forEach((m) => left.splice(left.indexOf(m), 1));
      const middle = members.reduce((v, m) => v.add(m.home), new T.Vector3()).normalize();
      const near = REGIONS.map((r) => [r[0], apart(middle, at(r[1], r[2]))]).sort((a, b) => a[1] - b[1])[0];
      out.push({ members, middle, name: near[1] < 3 * RAD ? near[0] : CITY[seed.tile.ticker] || '' });
    }
    return out;
  }

  // ── The globe ──────────────────────────────────────────────────────────────
  function create(el, options = {}) {
    const calls = { onTicker() {}, onExchange() {}, onState() {}, ...options };
    let host = null, box = { w: 1, h: 1 }, inset = { left: 0, right: 0, top: 0, bottom: 0 }, hall = false, wheel = true;
    const view = { ...HOME, zoom: 1 };
    let tiles = [], layer = 'all', mode = 'all', alerts = [], clock = null, selected = null;
    let spinning = false, following = false, touchedAt = -1e9, moving = null, speed = null, dead = false;
    let reveal = 0, revealFrom = 0, ready = false;
    const calm = w.matchMedia('(prefers-reduced-motion: reduce)');

    const root = document.createElement('div');
    root.className = 'cg';
    root.innerHTML = '<div class="cg-labels" aria-hidden="true"></div><div class="cg-tip" hidden></div><p class="cg-say" aria-live="polite"></p>';
    const labels = root.firstChild, tip = root.children[1], say = root.children[2];
    const tell = (state, info) => { try { calls.onState(state, info); } catch (e) { console.error(e); } };
    const tellView = () => tell('view', { rotating: spinning, followingSun: following, zoom: view.zoom, selected, mode });

    let renderer = null;
    if (T) {
      try {
        renderer = new T.WebGLRenderer({ antialias: true, alpha: false, powerPreference: 'high-performance' });
      } catch { renderer = null; }
    }
    if (!renderer) return flatMap();

    // ── Scene ────────────────────────────────────────────────────────────────
    const canvas = renderer.domElement;
    canvas.className = 'cg-canvas';
    canvas.tabIndex = 0;
    canvas.setAttribute('role', 'application');
    canvas.setAttribute('aria-label', 'Globe of company head offices and exchanges. Arrow keys turn it, plus and minus zoom, zero resets, N and P step through companies, Enter opens the one shown.');
    root.prepend(canvas);
    renderer.setClearColor(0x000000, 1);
    let quality = Math.min(w.devicePixelRatio || 1, 2);

    const scene = new T.Scene(), camera = new T.PerspectiveCamera(FOV, 1, 0.05, 80), earth = new T.Group(), stage = new T.Group();
    scene.add(stage, earth);
    const maps = {};
    const shared = {
      uSun: { value: new T.Vector3(1, 0, 0) }, uEye: { value: new T.Vector3(0, 0, 5) }, uHub: { value: at(...HUB) }, uReveal: { value: 0 }, uZoom: { value: 0 },
      uFloor: { value: 1 }, uRing: { value: 0 }, uRingColor: { value: linear('#ffc46b') }, uDpr: { value: quality },
      tDay: { value: null }, tNight: { value: null }, tWater: { value: null }, tRelief: { value: null },
    };
    const material = (vertexShader, fragmentShader, extra = {}) => new T.ShaderMaterial({ vertexShader, fragmentShader, uniforms: shared, ...extra });
    const ball = new T.SphereGeometry(1, 160, 112);
    const earthMesh = new T.Mesh(ball, material(EARTH_V, EARTH_F));
    const air = new T.Mesh(new T.SphereGeometry(1.06, 96, 64), material(EARTH_V, AIR_F, { side: T.BackSide, ...ADD }));
    earthMesh.visible = air.visible = false;
    earth.add(earthMesh, air);

    const floorShape = new T.BufferGeometry();
    floorShape.setAttribute('position', new T.Float32BufferAttribute([-12, 0, -12, 12, 0, -12, 12, 0, 12, -12, 0, 12], 3));
    floorShape.setIndex([0, 2, 1, 0, 3, 2]);
    const floor = new T.Mesh(floorShape, material(FLOOR_V, FLOOR_F, { side: T.DoubleSide, extensions: { derivatives: true }, ...ADD }));
    floor.position.y = FLOOR;
    floor.renderOrder = -2;
    stage.add(floor);

    const stars = (() => {
      let seed = 7;
      const rnd = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
      const pos = [], size = [], tone = [];
      for (let i = 0; i < 900; i++) {
        const a = rnd() * 6.2832, y = rnd() * 2 - 1, r = Math.sqrt(1 - y * y), k = Math.pow(rnd(), 5);
        pos.push(40 * r * Math.cos(a), 40 * y, 40 * r * Math.sin(a));
        size.push(1.1 + k * 1.9);
        const b = 0.10 + 0.65 * k, warm = rnd();
        tone.push(b, b * mix(0.86, 0.97, warm), b * mix(0.72, 1.08, 1 - warm));
      }
      const g = new T.BufferGeometry();
      g.setAttribute('position', new T.Float32BufferAttribute(pos, 3));
      g.setAttribute('aSize', new T.Float32BufferAttribute(size, 1));
      g.setAttribute('aTone', new T.Float32BufferAttribute(tone, 3));
      return new T.Points(g, material(STAR_V, STAR_F, ADD));
    })();
    stars.renderOrder = -4;
    scene.add(stars);

    // Companies are instances, so sixty of them cost one draw call.
    const MAX = 220;
    const needleShape = new T.CylinderGeometry(0.32, 1, 1, 6, 1, true).translate(0, 0.5, 0);
    needleShape.setAttribute('aColor', new T.InstancedBufferAttribute(new Float32Array(MAX * 3), 3));
    needleShape.setAttribute('aHot', new T.InstancedBufferAttribute(new Float32Array(MAX), 1));
    const needles = new T.InstancedMesh(needleShape, material(NEEDLE_V, NEEDLE_F), MAX);
    const markShape = new T.BufferGeometry();
    markShape.setAttribute('position', new T.Float32BufferAttribute([-1, 0, -1, 1, 0, -1, 1, 0, 1, -1, 0, 1], 3));
    markShape.setIndex([0, 2, 1, 0, 3, 2]);
    markShape.setAttribute('aColor', new T.InstancedBufferAttribute(new Float32Array(2 * MAX * 3), 3));
    markShape.setAttribute('aKind', new T.InstancedBufferAttribute(new Float32Array(2 * MAX), 1));
    const marks = new T.InstancedMesh(markShape, material(MARK_V, MARK_F, { extensions: { derivatives: true }, ...ADD }), 2 * MAX);
    needles.frustumCulled = marks.frustumCulled = false;
    needles.count = marks.count = 0;
    const lines = new T.Group(), flows = new T.Group();
    earth.add(marks, needles, lines, flows);
    const beads = [];                        // light running down the floor lines

    const COLOR = { bull: linear('#00e676'), bear: linear('#ff5252'), flat: linear('#f5e6cc'), gold: linear('#ffc46b'), sys: linear('#00e5ff'), room: linear('#a3aaff') };
    const toneOf = (t) => (t.simulated || Math.abs(t.net_score || 0) < 0.05 ? 'flat' : t.net_score > 0 ? 'bull' : 'bear');

    // ── Loading ──────────────────────────────────────────────────────────────
    tell('loading');
    const loader = new T.TextureLoader();
    const load = (name, file, color) => new Promise((ok, no) => loader.load(`/shared/earth/${file}`, (t) => {
      if (color) t.colorSpace = T.SRGBColorSpace;
      t.wrapS = T.RepeatWrapping;
      t.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
      maps[name] = t;
      shared[name].value = t;
      ok();
    }, undefined, no));
    Promise.all([load('tDay', 'day.jpg', true), load('tNight', 'night.jpg'), load('tWater', 'water.jpg'), load('tRelief', 'relief.jpg')])
      .then(() => {
        if (dead) return;
        ready = earthMesh.visible = air.visible = true;
        reveal = calm.matches ? 1 : 0;
        revealFrom = performance.now();
        tell('ready');
        draw();
      }, () => { if (!dead) tell('error', { message: 'The Earth images did not load.' }); });

    // ── Camera ───────────────────────────────────────────────────────────────
    let radius = 1, ppu = 400, tiltDown = 0, pitch = 0;      // globe radius, pixels per unit at the point in front of us
    const front = new T.Vector3(), ahead = new T.Vector3();
    function aim() {
      const { w: W, h: H } = box;
      const freeW = Math.max(120, W - inset.left - inset.right), freeH = Math.max(120, H - inset.top - inset.bottom);
      const in1 = smooth(1.15, 2.2, view.zoom);        // how far the hall has been left behind
      radius = Math.min(freeW * 0.47, freeH * (hall ? 0.385 : 0.45)) * view.zoom;
      const half = Math.tan(FOV / 2 * RAD), d = 1 / Math.sin(Math.atan(radius * half * 2 / H));
      ppu = H / 2 / half / (d - 1);
      tiltDown = hall ? mix(8.5, 0, in1) * RAD : 0;
      pitch = 50 * RAD * smooth(1.5, 4.6, view.zoom);  // closer in, look across the ground so companies stand up
      camera.aspect = W / H;
      camera.near = Math.max(0.01, (d - 1) * 0.4);
      front.set(0, Math.sin(tiltDown), Math.cos(tiltDown));
      ahead.set(0, Math.cos(tiltDown), -Math.sin(tiltDown));
      camera.position.copy(front).multiplyScalar(1 + (d - 1) * Math.cos(pitch)).addScaledVector(ahead, -(d - 1) * Math.sin(pitch));
      camera.lookAt(front);
      const cx = inset.left + freeW / 2, cy = inset.top + freeH * (hall ? mix(0.445, 0.5, in1) : 0.5);
      camera.setViewOffset(W, H, W / 2 - cx, H / 2 - cy, W, H);
      camera.updateMatrixWorld();
      stage.visible = hall && in1 < 0.999;
      shared.uFloor.value = 1 - in1;
      shared.uZoom.value = smooth(1, 6, view.zoom);
      turn();
    }
    const unturn = new T.Quaternion();
    function turn() {
      earth.rotation.set(view.lat * RAD - tiltDown, -(90 + view.lon) * RAD, 0, 'XYZ');
      earth.updateMatrixWorld();
      unturn.copy(earth.quaternion).invert();
      shared.uEye.value.copy(camera.position).applyQuaternion(unturn);
    }

    // ── Placing things ───────────────────────────────────────────────────────
    let places = [], groups = [], missing = [];
    const shown = (t) => layer === 'all' || t.layer === layer;
    function settle() {
      const known = tiles.filter((t) => HQ[t.ticker]);
      missing = tiles.filter((t) => !HQ[t.ticker]).map((t) => t.ticker);
      places = (mode === 'exchanges' ? [] : known.filter(shown)).map((tile) => ({ tile, home: at(...HQ[tile.ticker]), foot: new T.Vector3(), top: new T.Vector3() }));
      if (mode === 'flow') {
        const talked = new Set(flowAlerts().map((a) => a.data.ticker));
        places = places.filter((p) => talked.has(p.tile.ticker));
      }
      groups = group(places);
      spread();
      drawVenues();
      drawFlows();
      draw();
    }

    // Members of a crowded place stand in a small spiral that closes in on the real spots as you come nearer.
    const UP = new T.Vector3(0, 1, 0), M = new T.Matrix4(), Q = new T.Quaternion(), S = new T.Vector3(), east = new T.Vector3(), north = new T.Vector3();
    let spreadAt = 0;
    function spread() {
      spreadAt = ppu;
      const step = Math.min(0.0148, 30 / ppu), near = smooth(2500, 9000, ppu);
      const wide = clamp(1.7 * Math.pow(view.zoom, 0.35), 1.7, 3.4) / ppu;
      let i = 0, k = 0;
      const mark = (pos, size, color, kind) => {
        Q.setFromUnitVectors(UP, east.copy(pos).normalize());
        M.compose(north.copy(pos).normalize().multiplyScalar(1.0012), Q, S.setScalar(size / ppu));
        marks.setMatrixAt(k, M);
        color.toArray(markShape.attributes.aColor.array, k * 3);
        markShape.attributes.aKind.array[k++] = kind;
      };
      for (const g of groups) {
        g.members.forEach((p, n) => {
          p.foot.copy(g.middle).lerp(p.home, g.members.length > 1 ? near : 1);
          if (g.members.length > 1) {
            const e = east.set(g.middle.z, 0, -g.middle.x).normalize().clone(), up = north.crossVectors(g.middle, e).clone();
            const r = step * Math.sqrt(n + (g.members.length > 2 ? 0 : 0.4)), a = n * 2.39996;
            p.foot.addScaledVector(e, r * Math.cos(a)).addScaledVector(up, r * Math.sin(a));
          }
          p.foot.normalize();
          const tall = (0.045 + 0.20 * clamp((p.tile.conviction || 0) / 100, 0, 1)) * mix(1, 0.2, smooth(1.4, 7, view.zoom));
          p.top.copy(p.foot).multiplyScalar(1 + tall);
          if (i >= MAX) return;
          Q.setFromUnitVectors(UP, p.foot);
          M.compose(p.foot, Q, S.set(wide, tall, wide));
          needles.setMatrixAt(i, M);
          const color = COLOR[toneOf(p.tile)], hot = p.tile.ticker === selected;
          color.toArray(needleShape.attributes.aColor.array, i * 3);
          needleShape.attributes.aHot.array[i++] = hot ? 1 : 0;
          mark(p.foot, 3.4, color, 0);
          if (hot) mark(p.foot, 15, COLOR.sys, 3);
        });
      }
      if (mode === 'all' || mode === 'exchanges') for (const v of venues) if (!v.twin) mark(v.pos, 9, v.now.state === 'open' ? COLOR.gold : v.now.state === 'closed' ? DIM : COLOR.gold, v.now.state === 'open' ? 1 : 2);
      needles.count = i;
      marks.count = k;
      for (const a of [needles.instanceMatrix, marks.instanceMatrix, needleShape.attributes.aColor, needleShape.attributes.aHot, markShape.attributes.aColor, markShape.attributes.aKind]) a.needsUpdate = true;
    }

    const DIM = linear('#a8762f');
    const venues = EXCHANGES.map((x) => ({ ...x, pos: at(x.lat, x.lon), twin: x.id === 'NASDAQ', now: venue(x, new Date(), null) }));
    function drawVenues() {
      const key = mode + venues.map((v) => v.now.state).join();
      if (lines.userData.key === key) return;
      lines.userData.key = key;
      clear(lines);
      if (mode === 'companies' || mode === 'flow') return;
      const hub = at(...HUB);
      for (const v of venues) {
        if (v.tz === D || v.now.state !== 'open') continue;
        lines.add(beam(arcPoints(v.pos, hub, 0.05 + 0.17 * apart(v.pos, hub) / Math.PI * 2), COLOR.gold, { width: 1.25, base: 0.34 }));
      }
      size();
    }
    const FLOW = new Set(['WHALE_BLOCK', 'OPTIONS_SWEEP', 'INSIDER_FLOW']);
    const flowAlerts = () => alerts.filter((a) => a && FLOW.has(a.type) && a.data && a.data.simulated === false && HQ[a.data.ticker]).slice(0, 14);
    function drawFlows() {
      clear(flows);
      if (mode === 'companies' || mode === 'exchanges') return;
      const hub = at(...HUB);
      flowAlerts().forEach((a, i) => {
        const place = at(...HQ[a.data.ticker]), up = a.data.direction !== 'bearish';
        if (apart(place, hub) < 0.02) return;
        const path = arcPoints(up ? place : hub, up ? hub : place, 0.05 + 0.28 * apart(place, hub) / Math.PI);
        const m = beam(path, up ? COLOR.bull : COLOR.bear, { width: 2, base: 0.22, tail: 0.3 });
        m.userData.phase = i * 0.37;
        flows.add(m);
      });
      size();
    }
    function clear(g) {
      for (const m of [...g.children]) { g.remove(m); m.geometry.dispose(); m.material.dispose(); }
    }
    const res = new T.Vector2();
    function size() {
      res.set(box.w, box.h);
      for (const g of [lines, flows, stage]) g.traverse((m) => m.material?.uniforms?.uRes && m.material.uniforms.uRes.value.copy(res));
    }

    // ── Labels ───────────────────────────────────────────────────────────────
    const pool = [];
    let boxes = [];                          // what is on screen, for clicking
    const world = new T.Vector3();
    function project(p) {
      world.copy(p).applyMatrix4(earth.matrixWorld);
      const facing = (world.dot(camera.position) - world.lengthSq()) / (world.length() * camera.position.length());
      world.project(camera);
      return { x: (world.x + 1) / 2 * box.w, y: (1 - world.y) / 2 * box.h, facing };
    }
    function seen(p) {
      const s = project(p);
      return s.facing > 0.02 && s.x > -40 && s.y > -40 && s.x < box.w + 40 && s.y < box.h + 40 ? s : null;
    }
    function layLabels() {
      const wanted = [], open = view.zoom >= 2.4;
      for (const g of groups) {
        const many = g.members.length >= 3 && !open;
        if (many) {
          const s = seen(g.middle);
          if (s) wanted.push({ ...s, y: s.y - 6, text: `${g.name} ${g.members.length}`, kind: 'crowd', group: g, rank: 1e4 + g.members.length * 10 });
        }
        for (const p of g.members) {
          const s = seen(p.top), hot = p.tile.ticker === selected;
          p.at = s;
          p.base = s && project(p.foot);
          if (s && (hot || !many)) wanted.push({ ...s, text: p.tile.ticker, kind: toneOf(p.tile), place: p, hot, rank: (hot ? 1e6 : 0) + (p.tile.conviction || 0) });
        }
      }
      if (mode === 'exchanges' || (mode === 'all' && view.zoom < 2.4)) {
        const crowds = new Set(wanted.map((l) => l.group?.name));
        for (const v of venues) {
          v.at = v.twin ? null : seen(v.pos);
          if (v.at && !crowds.has(v.city)) wanted.push({ ...v.at, y: v.at.y + 20, text: v.city, kind: v.now.state === 'open' ? 'venue on' : 'venue', venue: v, rank: mode === 'exchanges' ? 1e5 : v.now.state === 'open' ? 40 : 5 });
        }
      } else for (const v of venues) v.at = mode === 'all' && !v.twin ? seen(v.pos) : null;
      wanted.sort((a, b) => b.rank - a.rank);
      const limit = mode === 'exchanges' ? 40 : open ? 46 : 18, used = [];
      for (const l of wanted) {
        if (used.length >= limit) break;
        const wide = l.text.length * 7.2 + 14, r = { l: l.x - wide / 2, r: l.x + wide / 2, t: l.y - 23, b: l.y - 3 };
        const free = r.l > inset.left + 4 && r.r < box.w - inset.right - 4 && r.t > 4 && r.b < box.h - 4;
        if (!l.hot && (!free || used.some((u) => r.l < u.r + 4 && r.r > u.l - 4 && r.t < u.b + 2 && r.b > u.t - 2))) continue;
        used.push({ ...r, ...l, l: r.l, r: r.r, t: r.t, b: r.b });
      }
      boxes = used;
      while (pool.length < used.length) { const s = document.createElement('span'); labels.append(s); pool.push(s); }
      pool.forEach((s, i) => {
        const u = used[i];
        if (!u) { s.style.display = 'none'; return; }
        if (s.textContent !== u.text) s.textContent = u.text;
        const cls = `cg-label ${u.kind}${u.hot ? ' hot' : ''}`;
        if (s.className !== cls) s.className = cls;
        s.style.display = '';
        s.style.opacity = u.hot ? 1 : smooth(0.02, 0.22, u.facing).toFixed(2);
        s.style.transform = `translate(${u.x.toFixed(1)}px, ${(u.b).toFixed(1)}px) translate(-50%, -100%)`;
      });
    }

    // ── Finding what is under the pointer ────────────────────────────────────
    function hit(x, y, reach = 11) {
      const l = boxes.find((b) => x >= b.l - 2 && x <= b.r + 2 && y >= b.t - 3 && y <= b.b + 3);
      if (l) return l.group ? { group: l.group } : l.venue ? { venue: l.venue } : { place: l.place };
      let best = null, close = reach;
      for (const p of places) {
        if (!p.at || !p.base) continue;
        const dx = p.at.x - p.base.x, dy = p.at.y - p.base.y, t = clamp(((x - p.base.x) * dx + (y - p.base.y) * dy) / (dx * dx + dy * dy || 1), 0, 1);
        const d = Math.hypot(x - p.base.x - dx * t, y - p.base.y - dy * t);
        if (d < close) { close = d; best = { place: p }; }
      }
      for (const v of venues) {
        const d = v.at ? Math.hypot(x - v.at.x, y - v.at.y) : 1e9;
        if (d < Math.min(close, reach)) { close = d; best = { venue: v }; }
      }
      // Far out, a crowd is one target.
      if (best?.place && view.zoom < 2.4) {
        const g = groups.find((q) => q.members.includes(best.place));
        if (g.members.length >= 3) return { group: g };
      }
      return best;
    }
    function showTip(found, x, y) {
      const html = found?.place ? companyTip(found.place.tile) : found?.venue ? venueTip(found.venue.now)
        : found?.group ? `<strong>${C().esc(found.group.name)}</strong><small>${found.group.members.length} companies</small><p>Click to fly there</p>` : '';
      tip.hidden = !html;
      if (!html) return;
      if (tip.dataset.html !== html) { tip.innerHTML = html; tip.dataset.html = html; }
      const wide = tip.offsetWidth, high = tip.offsetHeight;
      tip.style.transform = `translate(${clamp(x + 16 + wide > box.w - 8 ? x - wide - 14 : x + 16, 8, Math.max(8, box.w - wide - 8))}px, ${clamp(y - high / 2, 8, Math.max(8, box.h - high - 8))}px)`;
    }

    // ── Moving the view ──────────────────────────────────────────────────────
    function groundAt(x, y) {
      const ray = new T.Raycaster();
      ray.setFromCamera(new T.Vector2(x / box.w * 2 - 1, 1 - y / box.h * 2), camera);
      const p = ray.ray.intersectSphere(new T.Sphere(new T.Vector3(), 1), new T.Vector3());
      return p && latLon(p.applyQuaternion(unturn));
    }
    function touched() { touchedAt = performance.now(); moving = null; }
    function unfollow() { if (following) { following = false; tellView(); } }
    function pan(dx, dy) {
      unfollow();
      view.lon = wrap(view.lon - dx / ppu / RAD / Math.max(0.35, Math.cos(view.lat * RAD)));
      view.lat = clamp(view.lat + dy / ppu / RAD / Math.max(0.5, Math.cos(pitch)), -78, 78);
      draw();
    }
    function zoomTo(z, x, y) {
      const before = has2(x) ? groundAt(x, y) : null;
      view.zoom = clamp(z, 0.7, MAX_ZOOM);
      aim();
      const after = before && groundAt(x, y);
      if (after) { view.lat = clamp(view.lat + before[0] - after[0], -78, 78); view.lon = wrap(view.lon + before[1] - after[1]); }
      draw();
    }
    const has2 = (v) => v !== undefined && v !== null;
    function fly(lat, lon, zoom, ms = 1100) {
      touchedAt = performance.now();
      speed = null;
      if (calm.matches || !box.w) { Object.assign(view, { lat, lon, zoom }); draw(); return; }
      const from = { ...view }, dLon = wrap(lon - from.lon), far = Math.hypot(dLon, lat - from.lat);
      const dip = far > 25 ? Math.min(0.6, far / 160) * Math.max(0, Math.log(Math.min(from.zoom, zoom))) : 0;
      moving = { t0: performance.now(), ms: ms + far * 5, step(t) {
        const e = t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
        view.lat = mix(from.lat, lat, e);
        view.lon = wrap(from.lon + dLon * e);
        view.zoom = Math.exp(mix(Math.log(from.zoom), Math.log(zoom), e) - dip * Math.sin(Math.PI * e));
      } };
      draw();
    }

    // ── Pointer, touch, wheel and keys ───────────────────────────────────────
    const fingers = new Map();
    let press = null, pinch = 0;
    const spot = (e) => { const r = canvas.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
    canvas.addEventListener('pointerdown', (e) => {
      if (e.button > 0) return;
      const p = spot(e);
      fingers.set(e.pointerId, p);
      try { canvas.setPointerCapture(e.pointerId); } catch { /* the pointer is already gone */ }
      touched();
      speed = null;
      if (fingers.size === 1) press = { ...p, far: 0, vx: 0, vy: 0, t: performance.now() };
      else { press = null; pinch = 0; }
      canvas.classList.add('held');
      tip.hidden = true;
    });
    canvas.addEventListener('pointermove', (e) => {
      const p = spot(e), was = fingers.get(e.pointerId);
      if (!was) {
        const found = hit(p.x, p.y);
        canvas.style.cursor = found ? 'pointer' : '';
        showTip(found, p.x, p.y);
        return;
      }
      fingers.set(e.pointerId, p);
      touchedAt = performance.now();
      if (fingers.size === 2) {
        const [a, b] = [...fingers.values()], d = Math.hypot(a.x - b.x, a.y - b.y);
        if (pinch) zoomTo(view.zoom * d / pinch, (a.x + b.x) / 2, (a.y + b.y) / 2);
        pinch = d;
        return;
      }
      if (!press) return;
      const dx = p.x - was.x, dy = p.y - was.y, now = performance.now(), dt = Math.max(1, now - press.t);
      press.far = Math.max(press.far, Math.hypot(p.x - press.x, p.y - press.y));
      press.vx = mix(press.vx, dx / dt, 0.4);
      press.vy = mix(press.vy, dy / dt, 0.4);
      press.t = now;
      if (press.far >= 5) pan(dx, dy);
    });
    const release = (e) => {
      if (!fingers.delete(e.pointerId)) return;
      const p = spot(e);
      pinch = 0;
      if (!fingers.size) canvas.classList.remove('held');
      if (e.type === 'pointerup' && press && press.far < 5) choose(hit(p.x, p.y, e.pointerType === 'touch' ? 20 : 11), p, e.pointerType === 'touch');
      else if (press && performance.now() - press.t < 60 && !calm.matches) { speed = { x: press.vx, y: press.vy, t: performance.now() }; draw(); }
      press = null;
      touchedAt = performance.now();
    };
    canvas.addEventListener('pointerup', release);
    canvas.addEventListener('pointercancel', release);
    canvas.addEventListener('lostpointercapture', release);
    canvas.addEventListener('pointerleave', () => { tip.hidden = true; });
    canvas.addEventListener('wheel', (e) => {
      if (!wheel) return;
      e.preventDefault();
      const p = spot(e);
      touched();
      unfollow();
      zoomTo(view.zoom * Math.exp(-clamp(e.deltaY * (e.deltaMode === 1 ? 30 : 1), -160, 160) * 0.0022), p.x, p.y);
      tellView();
    }, { passive: false });
    function choose(found, p, touch) {
      if (found?.group) { const [lat, lon] = latLon(found.group.middle); fly(lat, lon, Math.max(view.zoom, 4.2)); tip.hidden = true; }
      else if (found?.venue) { calls.onExchange(found.venue.id); if (touch) showTip(found, p.x, p.y); }
      else if (found?.place) { api.select(found.place.tile.ticker); calls.onTicker(found.place.tile.ticker); }
      else tip.hidden = true;
    }
    canvas.addEventListener('keydown', (e) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const turn1 = { ArrowLeft: [60, 0], ArrowRight: [-60, 0], ArrowUp: [0, 60], ArrowDown: [0, -60] }[e.key];
      if (turn1) { touched(); pan(...turn1); }
      else if (e.key === '+' || e.key === '=') api.zoomBy(1.3);
      else if (e.key === '-') api.zoomBy(1 / 1.3);
      else if (e.key === '0') api.reset();
      else if (e.key === 'n' || e.key === 'N') api.cycle(1);
      else if (e.key === 'p' || e.key === 'P') api.cycle(-1);
      else if (e.key === 'Enter' && selected) calls.onTicker(selected);
      else if (e.key === 'Escape' && selected) api.select(null);
      else return;
      e.preventDefault();
      e.stopPropagation();
    });

    // ── Drawing, only when something changes ─────────────────────────────────
    let frame = 0, last = 0, onScreen = true, slow = [], sunAt = 0;
    const visible = () => !dead && onScreen && !document.hidden && box.w > 1 && box.h > 1;
    function draw() { if (!frame && visible()) frame = requestAnimationFrame(tick); }
    function tick(now) {
      frame = 0;
      if (!visible()) return;
      const busy = moving || speed || fingers.size || reveal < 1 || beads.length;
      // Turning by itself, or a bead on an arc, is fine at half rate. This page stays open all day.
      if (!busy && now - last < 30) { frame = requestAnimationFrame(tick); return; }
      const dt = Math.min(0.1, (now - last) / 1000);
      measure(now - last, busy);
      last = now;
      if (now - sunAt > 30000) { sunAt = now; watchTheClock(); }
      if (ready && reveal < 1) reveal = Math.min(1, (now - revealFrom) / 1700);
      const seenSoFar = 1 - Math.pow(1 - reveal, 2.2);
      shared.uReveal.value = seenSoFar;
      if (moving) {
        const m = moving, t = Math.min(1, (now - m.t0) / m.ms);
        m.step(t);
        if (t >= 1 && moving === m) { moving = null; tellView(); }
      } else if (speed) {
        pan(speed.x * dt * 1000, speed.y * dt * 1000);
        const k = Math.exp(-dt * 4.2);
        speed.x *= k;
        speed.y *= k;
        if (Math.hypot(speed.x, speed.y) < 0.015) speed = null;
      } else if (following) {
        view.lon = subsolar(new Date())[1];
      } else if (turning(now)) view.lon = wrap(view.lon + dt * 1.1 / Math.max(1, view.zoom));
      aim();
      if (Math.abs(ppu / spreadAt - 1) > 0.04) spread();
      for (const m of flows.children) m.material.uniforms.uHead.value = calm.matches ? -1 : ((now / 2600 + m.userData.phase) % 1) * 1.3;
      for (const m of [...lines.children, ...flows.children]) m.material.uniforms.uAlpha.value = seenSoFar;
      runBeads(now, dt);
      renderer.render(scene, camera);
      layLabels();
      if (busy || turning(now) || (flows.children.length && !calm.matches) || shared.uRing.value > 0.01) draw();
      else if (spinning && !calm.matches) { clearTimeout(resume); resume = setTimeout(draw, 8100); }
    }
    let resume = 0;
    const turning = (now) => spinning && !calm.matches && !following && !fingers.size && now - touchedAt > 8000 && !document.activeElement?.isSameNode(canvas);

    // Lower the resolution when frames are slow, never the other way: hunting up and down is worse than either.
    function measure(ms, busy) {
      if (!busy || ms > 400) return;
      slow.push(ms);
      if (slow.length < 24) return;
      const mean = slow.sort((a, b) => a - b)[12];
      slow = [];
      if (mean > 34 && quality > 0.75) { quality = Math.max(0.75, quality * 0.8); fit(); }
    }

    function watchTheClock() {
      const now = new Date();
      shared.uSun.value.copy(at(...subsolar(now)));
      let changed = false;
      for (const v of venues) {
        const next = venue(v, now, clock);
        changed = changed || next.state !== v.now.state;
        v.now = next;
      }
      if (changed) { drawVenues(); spread(); }
    }

    // ── Light on the floor lines ─────────────────────────────────────────────
    const FROM = { news: [0, 34], room: [180, 34], quotes: [90, 42] };       // degrees round the ring: right, left, front
    function runBeads(now, dt) {
      shared.uRing.value *= Math.exp(-dt * 3);
      for (const b of [...beads]) {
        const t = (now - b.t0) / 1150;
        b.mesh.material.uniforms.uHead.value = t < 0 ? -1 : t * t * (3 - 2 * Math.min(t, 1)) * 1.02;
        b.mesh.material.uniforms.uAlpha.value = shared.uFloor.value;
        if (t < 1.25) continue;
        beads.splice(beads.indexOf(b), 1);
        stage.remove(b.mesh);
        b.mesh.geometry.dispose();
        b.mesh.material.dispose();
        if (b.rings) { shared.uRingColor.value.copy(b.color); shared.uRing.value = Math.min(1.4, shared.uRing.value + 0.9); }
      }
    }

    // ── Size and home ────────────────────────────────────────────────────────
    function fit() {
      box = { w: root.clientWidth, h: root.clientHeight };
      if (!box.w || !box.h) return;
      renderer.setPixelRatio(quality);
      renderer.setSize(box.w, box.h, false);
      shared.uDpr.value = quality;
      size();
      aim();
      spread();
      draw();
    }
    const sizes = new ResizeObserver(fit);
    const sight = new IntersectionObserver((list) => { onScreen = list[list.length - 1].isIntersecting; draw(); });
    const onHidden = () => draw();
    document.addEventListener('visibilitychange', onHidden);
    calm.addEventListener('change', draw);
    canvas.addEventListener('webglcontextlost', (e) => { e.preventDefault(); tell('lost'); });
    canvas.addEventListener('webglcontextrestored', () => { tell('restored'); drawAll(); });
    function drawAll() { lines.userData.key = ''; settle(); fit(); }

    // ── What screens can do with it ──────────────────────────────────────────
    const api = {
      mount(target, opts = {}) {
        if (dead || !target) return;
        hall = !!opts.hall;
        wheel = opts.wheel !== false;
        inset = { left: 0, right: 0, top: 0, bottom: 0, ...opts.inset };
        canvas.style.touchAction = wheel ? 'none' : 'pan-y';
        if (host !== target) { host = target; target.append(root); }
        fit();
      },
      setTiles(list) { tiles = Array.isArray(list) ? list : []; settle(); },
      setFilter(name) { if (layer !== (name || 'all')) { layer = name || 'all'; settle(); } },
      setAlerts(list) { alerts = Array.isArray(list) ? list : []; settle(); },
      setClock(c) { clock = c; watchTheClock(); draw(); },
      setMode(m) { if (m !== mode) { mode = m; settle(); tellView(); } },
      flyTo(where, { zoom = 4.2 } = {}) {
        const to = Array.isArray(where) ? where : HQ[String(where).toUpperCase()];
        if (!to) return false;
        unfollow();
        fly(to[0], to[1], zoom);
        return true;
      },
      select(ticker) {
        selected = ticker ? String(ticker).toUpperCase() : null;
        const t = tiles.find((x) => x.ticker === selected);
        say.textContent = t ? `${t.ticker}, ${CITY[t.ticker] || 'no head office on the map'}` : '';
        spread();
        tellView();
        draw();
      },
      cycle(step) {
        const order = places.map((p) => p.tile).sort((a, b) => (b.conviction || 0) - (a.conviction || 0));
        if (!order.length) return;
        const i = order.findIndex((t) => t.ticker === selected);
        const t = order[(i < 0 ? (step > 0 ? 0 : order.length - 1) : i + step + order.length) % order.length];
        api.select(t.ticker);
        api.flyTo(t.ticker);
      },
      setRotate(on) { spinning = !!on; touchedAt = spinning ? -1e9 : performance.now(); if (spinning) unfollow(); tellView(); draw(); },
      isRotating: () => spinning,
      followSun(on) {
        following = !!on;
        if (following) fly(12, subsolar(new Date())[1], 1);
        tellView();
        draw();
      },
      isFollowingSun: () => following,
      zoomBy(f) { fly(view.lat, view.lon, clamp(view.zoom * f, 0.7, MAX_ZOOM), 260); },
      reset() { unfollow(); api.select(null); fly(HOME.lat, HOME.lon, 1); },
      resize: fit,
      pulse(channel, tone = 0) {
        if (!hall || !visible() || calm.matches || !ready || beads.length > 26 || view.zoom > 1.9) return;
        const [mid, wide] = FROM[channel] || FROM.quotes, color = tone > 0.05 ? COLOR.bull : tone < -0.05 ? COLOR.bear : COLOR.flat;
        for (let i = 0; i < 3; i++) {
          const line = Math.round((mid + (Math.random() * 2 - 1) * wide) / 360 * FLOOR_N), a = line / FLOOR_N * 2 * Math.PI, far = 5.4 + Math.random() * 1.6;
          const p = (r) => new T.Vector3(Math.cos(a) * r, FLOOR + 0.004, Math.sin(a) * r), path = [];
          for (let k = 0; k <= 24; k++) path.push(p(mix(far, RING, k / 24)));
          const mesh = beam(path, color, { width: 3.2, base: 0, tail: 0.2 });
          mesh.renderOrder = -1;
          stage.add(mesh);
          beads.push({ mesh, color, rings: i === 0, t0: performance.now() + i * 110 });
        }
        size();
        draw();
      },
      exchanges: () => venues.map((v) => ({ ...v.now })),
      unplaced: () => [...missing],
      destroy() {
        dead = true;
        cancelAnimationFrame(frame);
        clearTimeout(resume);
        sizes.disconnect();
        sight.disconnect();
        document.removeEventListener('visibilitychange', onHidden);
        calm.removeEventListener('change', draw);
        scene.traverse((m) => { m.geometry?.dispose(); m.material?.dispose?.(); });
        Object.values(maps).forEach((t) => t.dispose());
        renderer.dispose();
        renderer.forceContextLoss();
        root.remove();
      },
      debug: () => ({ view: { ...view }, quality, ppu, radius, frames: renderer.info.render.frame, memory: { ...renderer.info.memory }, places: places.map((p) => ({ ticker: p.tile.ticker, at: p.at, base: p.base })), labels: boxes.map((b) => ({ text: b.text, x: b.x, y: (b.t + b.b) / 2 })) }),
    };
    watchTheClock();
    api.mount(el, options);
    sizes.observe(root);
    sight.observe(root);
    return api;

    // ── Without WebGL ────────────────────────────────────────────────────────
    function flatMap() {
      root.classList.add('cg-flat');
      root.innerHTML = `<div class="cg-map"></div><div class="cg-tip" hidden></div>
        <p class="cg-note">3D is off in this browser. In Chrome, open Settings, System, and turn on "Use graphics acceleration when available".</p>`;
      const map = root.firstChild, hint = root.children[1];
      const now = () => new Date();
      const pin = (lat, lon, cls, text, title) => `<button type="button" class="cg-pin ${cls}" style="left:${((lon + 180) / 3.6).toFixed(2)}%;top:${((90 - lat) / 1.8).toFixed(2)}%" data-pin="${text}" aria-label="${title}"></button>`;
      const venuesNow = () => EXCHANGES.map((x) => venue(x, now(), clock));
      function paint() {
        const { esc } = C(), here = {};
        const co = mode === 'exchanges' ? [] : tiles.filter((t) => HQ[t.ticker] && (layer === 'all' || t.layer === layer));
        map.innerHTML = (mode === 'companies' || mode === 'flow' ? '' : venuesNow().map((v, i) => pin(EXCHANGES[i].lat, EXCHANGES[i].lon, `venue ${v.state}`, `x:${v.id}`, esc(`${v.name}, ${v.label}`))).join(''))
          + co.map((t) => {
            const [lat, lon] = HQ[t.ticker], key = `${Math.round(lat)},${Math.round(lon)}`, n = here[key] = (here[key] || 0) + 1;
            const r = 1.1 * Math.sqrt(n - 1), a = n * 2.4, score = t.simulated ? 0 : t.net_score || 0;
            return pin(lat + r * Math.sin(a), lon + r * Math.cos(a), `${score > 0.05 ? 'bull' : score < -0.05 ? 'bear' : 'flat'}${t.ticker === selected ? ' hot' : ''}`, `t:${esc(t.ticker)}`, esc(t.ticker));
          }).join('');
      }
      const target = (e) => { const [kind, id] = (e.target.dataset?.pin || '').split(':'); return kind === 't' ? { tile: tiles.find((t) => t.ticker === id) } : kind === 'x' ? { v: venuesNow().find((v) => v.id === id) } : null; };
      const over = (e) => {
        const f = target(e), html = f?.tile ? companyTip(f.tile) : f?.v ? venueTip(f.v) : '';
        hint.hidden = !html;
        if (!html) return;
        hint.innerHTML = html;
        const r = root.getBoundingClientRect(), p = e.target.getBoundingClientRect();
        hint.style.transform = `translate(${clamp(p.left - r.left + 14, 8, Math.max(8, r.width - hint.offsetWidth - 8))}px, ${clamp(p.top - r.top + 14, 8, Math.max(8, r.height - hint.offsetHeight - 8))}px)`;
      };
      root.addEventListener('pointerover', over);
      root.addEventListener('focusin', over);
      root.addEventListener('click', (e) => { const f = target(e); if (f?.tile) { flat.select(f.tile.ticker); calls.onTicker(f.tile.ticker); } else if (f?.v) calls.onExchange(f.v.id); });
      const none = () => {};
      const flat = {
        mount(target2, opts = {}) { inset = { left: 0, right: 0, top: 0, bottom: 0, ...opts.inset }; root.style.padding = `${inset.top}px ${inset.right}px ${inset.bottom}px ${inset.left}px`; if (host !== target2) { host = target2; target2.append(root); } paint(); },
        setTiles(l) { tiles = l || []; missing2 = tiles.filter((t) => !HQ[t.ticker]).map((t) => t.ticker); paint(); }, setFilter(n) { layer = n || 'all'; paint(); }, setAlerts: none,
        setClock(c) { clock = c; paint(); }, setMode(m) { mode = m; paint(); tellView(); }, flyTo: (x) => Array.isArray(x) || !!HQ[String(x).toUpperCase()],
        select(t) { selected = t ? String(t).toUpperCase() : null; paint(); tellView(); }, cycle: none, setRotate: none, isRotating: () => false, followSun: none, isFollowingSun: () => false,
        zoomBy: none, reset: none, resize: none, pulse: none, exchanges: venuesNow, unplaced: () => [...missing2], destroy() { root.remove(); }, debug: () => ({ flat: true }),
      };
      let missing2 = [];
      flat.mount(el, options);
      tell('no-webgl');
      return flat;
    }
  }

  w.CentralGlobe = { create, HQ, EXCHANGES };
})(window);
