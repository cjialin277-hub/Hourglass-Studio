// Oryn StageKit 3.0 (2.2 compatibility) — Multi-World Dynamic Spatial Cinema Engine
// Supports 4 First-Class Switchable Visual Worlds with ZERO scene code changes:
//   1. 'apple_white_lab'  — 科技白底 · 苹果工业设计白棚（冷铂瓷面、柔和顶箱光、精密阳极银铝、深蓝铜金点缀）
//   2. 'editorial_paper'  — 浅色纸感 · 精装画册日光工坊（暖棉纸纤维肌理、实时飘移窗格日光阴影、墨黑活字、烫金古铜与朱砂）
//   3. 'cinema_set'       — 电影实体布景 · 诺兰/维伦纽瓦实景暗棚（现浇混凝土墙缝、3200K 暖钨丝实用灯 vs 6500K 冷天光、湿润微反光水泥地、影棚薄雾与变形宽银幕光晕）
//   4. 'dark_cinema'      — 深空暗房三维影棚（CNC 钛金属、香槟黄铜、蓝宝石玻璃、羽化体积光束）
// Automatically adapts material shaders, shadows, blend modes, typography ink, and living 3D space per worldTheme!

// BEGIN PATH30
// This parser is shared by the AST preflight and runtime. No SVG/XML or CSS goes to the DOM.
function path30(d) {
  const fail=()=>{throw Error('路径仅支持最多 256 条绝对 M/L/H/V/C/Q/Z 指令，坐标须在 ±4 内')}
  if(typeof d!=='string'||!d||d.length>16384)fail()
  const tokens=d.match(/[MLHVCQZ]|[+-]?(?:\d+(?:\.\d*)?|\.\d+)|[^,\s]/g)
  if(!tokens||tokens[0]!=='M')fail()
  const arity={M:2,L:2,H:1,V:1,C:6,Q:4,Z:0}
  const paths=[]
  let x=0,y=0,sub,count=0
  for(let i=0;i<tokens.length;) {
    const command=tokens[i++], n=arity[command]
    if(!Number.isInteger(n)||i+n>tokens.length||++count>256)fail()
    const args=tokens.slice(i,i+n).map(Number)
    if(args.some(v=>!Number.isFinite(v)||Math.abs(v)>4))fail()
    i+=n
    if(command==='M') {sub=[args];paths.push(sub)}
    if(command==='L')sub.push(args)
    if(command==='H')sub.push([args[0],y])
    if(command==='V')sub.push([x,args[0]])
    if(command==='Z')sub.push(sub[0])
    if(command==='C'||command==='Q'){
      for(let j=1;j<=20;j++){
        const t=j*.05,v=1-t
        const at=(a,k)=>n===6
          ?a*v**3+3*args[k]*v*v*t+3*args[k+2]*v*t*t+args[k+4]*t**3
          :a*v*v+2*args[k]*v*t+args[k+2]*t*t
        sub.push([at(x,0),at(y,1)])
      }
    }
    ;[x,y]=sub[sub.length-1]
  }
  return paths
}
// END PATH30

export function stageV22(input) {
  const {
    width: W, height: H, skin: s, frames, seed, sceneFn, lineText = '',
    envMode = 'server_chamber', worldTheme = 'apple_white_lab',
  } = input;
  const tau = Math.PI * 2;
  const portrait = W < H;
  const size = Math.min(W, H);
  const clamp = (v, a = 0, b = 1) => Number.isFinite(v) ? Math.max(a, Math.min(b,v)) : Math.max(a,Math.min(0,b));
  const mul = (x, y) => Math.imul(x, y) >>> 0;

  function rng(a) {
    return () => {
      a = (a + 0x6d2b79f5) >>> 0;
      let b = mul(a ^ (a >>> 15), a | 1);
      b ^= b + mul(b ^ (b >>> 7), b | 61);
      return ((b ^ (b >>> 14)) >>> 0) / 4294967296;
    };
  }

  function surface(w = W, h = H) {
    const c = document.createElement('canvas');
    c.width = w; c.height = h;
    return c.getContext('2d', { willReadFrequently: true });
  }

  const ctx = surface();
  const back = surface();

  // World-calibrated luxury palettes (auto-harmonized so scenes NEVER look inverted or muddy!)
  const THEMES = {
    apple_white_lab: {
      base: '#eef2f7',
      surfaceDark: '#dce4ee',
      ink: '#0f172a',
      accent: '#c47b20',   // Machined anodized bronze-gold
      aux: '#1a66e0',      // Precision Swiss cobalt
      warn: '#dc3f32',
      mint: '#0e8a72',
      labelOnDark: '#ffffff',
      labelOnGold: '#1a1207',
      gridCol: '#7b92ad',
      shadowCol: 'rgba(15, 28, 48, 0.22)',
      beamBlend: 'multiply',
    },
    editorial_paper: {
      base: '#f4ede0',
      surfaceDark: '#e4d8c3',
      ink: '#1e1915',
      accent: '#b85328',   // Editorial vermilion / terracotta foil
      aux: '#2c5c6b',      // Archival Prussian ink teal
      warn: '#b83527',
      mint: '#2c6e58',
      labelOnDark: '#fcf8f0',
      labelOnGold: '#fff9ee',
      gridCol: '#9b8870',
      shadowCol: 'rgba(48, 34, 18, 0.24)',
      beamBlend: 'multiply',
    },
    cinema_set: {
      base: '#121519',
      surfaceDark: '#0b0d10',
      ink: '#f6efe2',
      accent: '#f0a64b',   // 3200K Practical Tungsten Key
      aux: '#6ec4de',      // 6500K Studio Skylight Rim
      warn: '#e85b42',
      mint: '#5fd4b2',
      labelOnDark: '#f6efe2',
      labelOnGold: '#191108',
      gridCol: '#698399',
      shadowCol: 'rgba(0, 0, 0, 0.92)',
      beamBlend: 'screen',
    },
    dark_cinema: {
      base: '#06111c',
      surfaceDark: '#040a12',
      ink: '#fffaf0',
      accent: '#ffd074',
      aux: '#8ad8f8',
      warn: '#ff684e',
      mint: '#6ae3c2',
      labelOnDark: '#fffaf0',
      labelOnGold: '#101622',
      gridCol: '#8ad8f8',
      shadowCol: 'rgba(1, 4, 10, 0.90)',
      beamBlend: 'screen',
    },
  };

  const validColor = c => typeof c === 'string' && /^#[a-f0-9]{6}$/i.test(c);
  const custom = validColor(input.customTheme?.palette?.base) ? input.customTheme : null;
  const T = { ...(Object.hasOwn(THEMES, worldTheme) ? THEMES[worldTheme] : THEMES.dark_cinema) };
  const channels = hex => [1,3,5].map(i => parseInt(hex.slice(i,i+2),16));
  const rgb = c => channels(validColor(c) ? c : brightCyan);
  function luminance(hex) {
    const [r,g,b] = channels(hex).map(n => n / 255)
      .map(x => x <= .04045 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4);
    return .2126 * r + .7152 * g + .0722 * b;
  }
  function contrast(a,b) {
    const x = luminance(a), y = luminance(b);
    return (Math.max(x,y) + .05) / (Math.min(x,y) + .05);
  }
  // Move only as far as needed, testing the rounded sRGB result. Middle grey
  // may need a slight background adjustment even against pure black or white.
  function readable(color, against, pole, minimum) {
    if (contrast(color, against) >= minimum) return color;
    let lo = 0, hi = 1;
    for (let i=0; i<10; ++i) {
      const mid = (lo + hi) / 2;
      if (contrast(tone(color, pole, mid), against) >= minimum) hi = mid;
      else lo = mid;
    }
    return tone(color, pole, hi);
  }
  if (custom) {
    for (const key of ['base','surfaceDark','ink','accent','aux','warn','mint']) {
      if (validColor(custom.palette[key])) T[key] = custom.palette[key];
    }
    const black = '#000000', white = '#ffffff';
    const light = contrast(T.base, black) >= contrast(T.base, white);
    const pole = light ? black : white;
    T.base = readable(T.base, pole, light ? white : black, 7);
    T.ink = readable(T.ink, T.base, pole, 7);
    for (const key of ['accent','aux','warn','mint']) T[key] = readable(T[key], T.base, pole, 3);
    T.gridCol = tone(T.base,T.aux,.64);
    T.labelOnGold = contrast(T.accent,black) >= contrast(T.accent,white) ? black : white;
  }
  const isLight = custom ? luminance(T.base) > luminance(T.ink) :
    worldTheme === 'apple_white_lab' || worldTheme === 'editorial_paper';
  const isPaper = isLight && worldTheme === 'editorial_paper';
  const isWhite = isLight && !isPaper;
  const isCinemaSet = !isLight && worldTheme === 'cinema_set';
  const bounded = (v, lo, hi, fallback) => Number.isFinite(v) ? clamp(v,lo,hi) : fallback;
  const type = custom?.typography, motion = custom?.motion;
  const titleScale = bounded(type?.titleScale, .8, 1.25, 1);
  const titleFamily = typeof type?.serifTitle !== 'boolean' ? null : type.serifTitle
    ? '"Songti SC","Songti TC","STSong",serif' : '-apple-system,"PingFang SC",sans-serif';
  const drift = [18,10].map((v,i) => bounded(motion?.drift?.[i], -48,48, bounded(s?.drift?.[i],-48,48,v)));
  const cameraPush = bounded(motion?.pulse, .005, .12, .042);
  const base = T.base;
  const brightInk = T.ink;
  const brightGold = T.accent;
  const brightCyan = T.aux;
  const warn = T.warn;
  const mint = T.mint;
  const colors = Object.freeze({ bg: base, ink: brightInk, accent: brightGold, aux: brightCyan, warn, mint });

  const rgba = (c, a = 1) => {
    if (typeof c === 'string' && c.startsWith('rgba(')) return c;
    const [r, g, b] = rgb(c);
    return `rgba(${r},${g},${b},${clamp(a).toFixed(4)})`;
  };
  function tone(a, b, u) {
    const ca = rgb(a), cb = rgb(b), t = clamp(u);
    return '#' + ca.map((v, i) => Math.round(v + (cb[i] - v) * t).toString(16).padStart(2, '0')).join('');
  }

  const smooth = (u) => { u = clamp(u); return u * u * (3 - 2 * u); };
  const easeOut = (u) => 1 - Math.pow(1 - clamp(u), 3);
  const easeOutExpo = (u) => { u = clamp(u); return u >= 1 ? 1 : 1 - Math.pow(2, -9 * u); };
  const easeIn = (u) => Math.pow(clamp(u), 2.6);
  const easeInOut = (u) => { u = clamp(u); return u < 0.5 ? 4 * u * u * u : 1 - Math.pow(-2 * u + 2, 3) / 2; };
  const spring = (u, overshoot = 1.0) => {
    u = clamp(u);
    if (u <= 0) return 0; if (u >= 1) return 1;
    return clamp(1 - Math.exp(-6.0 * u) * Math.cos(u * Math.PI * 2.5) * overshoot, 0, 1.18);
  };
  const popScale = (u, peak = 1.09) => { u = clamp(u); return 1 + (peak - 1) * Math.sin(Math.PI * u) * Math.exp(-1.15 * u); };
  const pulse = (u) => Math.pow(Math.sin(Math.PI * clamp(u)), 1.3);
  const ramp = (p, a, b, curve = smooth) => curve((p - a) / Math.max(1e-5, b - a));
  const lerp = (a, b, u) => a + (b - a) * clamp(u);

  const layout=input.layoutMode
  const sceneBox = {
    split_left:portrait?[.02,.287,.96,.52]:[.327,.055,.655,.756],
    top_bottom:portrait?[.02,.29,.96,.513]:[.035,.313,.93,.49],
    full_stage:portrait?[.025,.202,.95,.595]:[.035,.178,.93,.625],
    media_overlay:portrait?[.02,.204,.96,.61]:[.035,.185,.93,.622],
    hero_data:portrait?[.03,.18,.94,.624]:[.024,.174,.952,.628],
  }
  const modern=Object.hasOwn(sceneBox,layout)
  const rect30=modern?sceneBox[layout]:portrait?[0,.24,1,.76]:[.315,0,.685,1]
  const pane=rect30.map((x,i)=>x*(i%2?H:W))
  const cx = modern?pane[0]+pane[2]*.5:portrait?W*.5:W*.655
  const cy = modern?pane[1]+pane[3]*.5:portrait?H*.56:H*.515
  const subjectScale=bounded(input.subjectFraction,.48,.76,.68)
  const worldScale=Math.min(pane[2]/2.27,pane[3]/(input.source?2.13:1.76))
  const unit = (modern?worldScale*Math.min(1,subjectScale/.68):portrait?Math.min(W*.46,H*.258):W*.258)*Math.min(1,1.042/(1+cameraPush))

  // =========================================================================
  // 1. PROCEDURAL SURFACE MICRO-TEXTURES (Brushed Aluminum / Cotton Paper / Poured Concrete / Film Grain)
  // =========================================================================
  function buildBrushedTexture(seedVal, tintHex, alphaByte = 52) {
    const tw = 256, th = 256;
    const tc = surface(tw, th);
    const r = rng(seedVal);
    const img = tc.createImageData(tw, th);
    const [tr, tg, tb] = rgb(tintHex);
    const rowBias = Array.from({ length: th }, () => (r() - 0.5) * 40);
    for (let y = 0; y < th; y++) {
      let streak = rowBias[y];
      for (let x = 0; x < tw; x++) {
        streak = streak * 0.90 + (r() - 0.5) * 26;
        const v = clamp(128 + streak + (r() - 0.5) * 22, 24, 236);
        const idx = (y * tw + x) * 4;
        img.data[idx] = clamp(Math.round((v / 128) * tr), 0, 255);
        img.data[idx + 1] = clamp(Math.round((v / 128) * tg), 0, 255);
        img.data[idx + 2] = clamp(Math.round((v / 128) * tb), 0, 255);
        img.data[idx + 3] = alphaByte;
      }
    }
    tc.putImageData(img, 0, 0);
    for (let i = 0; i < 65; i++) {
      tc.fillStyle = r() > 0.45 ? 'rgba(255,255,255,0.12)' : 'rgba(0,0,0,0.12)';
      tc.fillRect(r() * tw, r() * th, 18 + r() * 90, 1);
    }
    const pat = ctx.createPattern(tc.canvas, 'repeat');
    if (pat && pat.setTransform) pat.setTransform(new DOMMatrix().scale(1 / unit, 1 / unit));
    return pat;
  }

  // Real tactile fine cotton-rag archival paper fiber texture (for editorial_paper!)
  function buildCottonPaperPattern() {
    const tw = 256, th = 256;
    const tc = surface(tw, th);
    const r = rng(seed + 808);
    const img = tc.createImageData(tw, th);
    const [red,green,blue]=custom?rgb(base):[238,229,212]
    for (let i = 0; i < tw * th; i++) {
      const grain = (r() - 0.5) * 24;
      img.data[i * 4] = clamp(Math.round(red + grain), 0, 255);
      img.data[i * 4 + 1] = clamp(Math.round(green + grain), 0, 255);
      img.data[i * 4 + 2] = clamp(Math.round(blue + grain), 0, 255);
      img.data[i * 4 + 3] = 42;
    }
    tc.putImageData(img, 0, 0);
    // Tiny organic linen paper fibers
    for (let i = 0; i < 220; i++) {
      const x = r() * tw, y = r() * th, len = 4 + r() * 14, ang = r() * tau;
      tc.strokeStyle = r() > 0.5 ? 'rgba(130, 108, 78, 0.11)' : 'rgba(255, 252, 244, 0.22)';
      tc.lineWidth = 0.7;
      tc.beginPath(); tc.moveTo(x, y); tc.lineTo(x + Math.cos(ang) * len, y + Math.sin(ang) * len); tc.stroke();
    }
    return ctx.createPattern(tc.canvas, 'repeat');
  }

  // Real poured architectural concrete studio wall texture (for cinema_set!)
  function buildConcretePattern() {
    const tw = 320, th = 320;
    const tc = surface(tw, th);
    const r = rng(seed + 909);
    const img = tc.createImageData(tw, th);
    const [red,green,blue]=custom?rgb(base):[32,34,37]
    const field = Array.from({ length: 64 * 64 }, () => r());
    function n2(x, y) {
      const i = Math.floor(x) & 63, j = Math.floor(y) & 63;
      const fx = x - Math.floor(x), fy = y - Math.floor(y);
      return (field[j * 64 + i] * (1 - fx) + field[j * 64 + ((i + 1) & 63)] * fx) * (1 - fy)
           + (field[((j + 1) & 63) * 64 + i] * (1 - fx) + field[((j + 1) & 63) * 64 + ((i + 1) & 63)] * fx) * fy;
    }
    for (let y = 0; y < th; y++) {
      for (let x = 0; x < tw; x++) {
        const m = n2(x * 0.04, y * 0.04) * 0.65 + n2(x * 0.12, y * 0.12) * 0.35;
        const fine = (r() - 0.5) * 18;
        const v = clamp(Math.round(32 + (m - 0.5) * 34 + fine), 10, 72);
        const idx = (y * tw + x) * 4;
        img.data[idx] = v-32+red; img.data[idx + 1] = v-32+green; img.data[idx + 2] = v-32+blue; img.data[idx + 3] = 88;
      }
    }
    tc.putImageData(img, 0, 0);
    // Subtle architectural concrete formwork seam (Tadao Ando / Villeneuve soundstage concrete) & tie-rod cone dimples
    tc.strokeStyle = 'rgba(0, 0, 0, 0.38)';
    tc.lineWidth = 1.6;
    tc.beginPath(); tc.moveTo(0, 160); tc.lineTo(tw, 160); tc.moveTo(160, 0); tc.lineTo(160, th); tc.stroke();
    tc.strokeStyle = 'rgba(255, 238, 212, 0.08)';
    tc.lineWidth = 1.0;
    tc.beginPath(); tc.moveTo(0, 161.8); tc.lineTo(tw, 161.8); tc.moveTo(161.8, 0); tc.lineTo(161.8, th); tc.stroke();
    for (const [dx, dy] of [[42, 42], [278, 42], [42, 278], [278, 278]]) {
      tc.fillStyle = 'rgba(0,0,0,0.44)'; tc.beginPath(); tc.arc(dx, dy, 3.6, 0, tau); tc.fill();
      tc.strokeStyle = 'rgba(255, 240, 220, 0.09)'; tc.lineWidth = 0.8;
      tc.beginPath(); tc.arc(dx, dy, 4.2, 0.3, Math.PI * 0.9); tc.stroke();
    }
    return ctx.createPattern(tc.canvas, 'repeat');
  }

  function buildCrystalFrostTexture(seedVal) {
    const tw = 192, th = 192;
    const tc = surface(tw, th);
    const r = rng(seedVal);
    const img = tc.createImageData(tw, th);
    for (let i = 0; i < tw * th; i++) {
      const v = r() > 0.5 ? 255 : 20;
      img.data[i * 4] = v; img.data[i * 4 + 1] = v; img.data[i * 4 + 2] = v;
      img.data[i * 4 + 3] = Math.round(r() * 18);
    }
    tc.putImageData(img, 0, 0);
    const pat = ctx.createPattern(tc.canvas, 'repeat');
    if (pat && pat.setTransform) pat.setTransform(new DOMMatrix().scale(1 / unit, 1 / unit));
    return pat;
  }

  function buildScanlineTexture() {
    const tc = surface(8, 8);
    tc.clearRect(0, 0, 8, 8);
    tc.fillStyle = isLight ? 'rgba(20, 40, 70, 0.14)' : 'rgba(255, 252, 240, 0.24)'; tc.fillRect(0, 0, 8, 1.5);
    tc.fillStyle = isLight ? 'rgba(255, 255, 255, 0.18)' : 'rgba(0, 10, 24, 0.22)'; tc.fillRect(0, 3.5, 8, 2);
    const pat = ctx.createPattern(tc.canvas, 'repeat');
    if (pat && pat.setTransform) pat.setTransform(new DOMMatrix().scale(0.85 / unit, 0.85 / unit));
    return pat;
  }

  function buildCloudSprite(colHex, seedOffset, maxA = 0.16) {
    const cw = 320, ch = 320;
    const sc = surface(cw, ch);
    const r = rng(seed + seedOffset);
    for (let i = 0; i < 14; i++) {
      const x = cw * (0.28 + r() * 0.44), y = ch * (0.28 + r() * 0.44), rad = cw * (0.16 + r() * 0.24);
      const g = sc.createRadialGradient(x, y, 0, x, y, rad);
      g.addColorStop(0, rgba(colHex, maxA)); g.addColorStop(0.45, rgba(colHex, maxA * 0.36)); g.addColorStop(1, rgba(colHex, 0));
      sc.fillStyle = g; sc.fillRect(0, 0, cw, ch);
    }
    return sc.canvas;
  }

  const brushedSteelPat = buildBrushedTexture(seed + 101, isWhite ? '#d6e1ed' : isPaper ? '#cfc1a8' : '#b8d4e8', isLight ? 40 : 56);
  const brushedGoldPat = buildBrushedTexture(seed + 202, isPaper ? '#d48858' : '#ffe0a8', isLight ? 44 : 56);
  const crystalFrostPat = buildCrystalFrostTexture(seed + 303);
  const holoScanPat = buildScanlineTexture();

  const paperPat = isPaper ? buildCottonPaperPattern() : null;
  const concretePat = isCinemaSet ? buildConcretePattern() : null;

  const hazeWarm = buildCloudSprite(custom?brightGold:isCinemaSet ? '#e89b48' : '#f0a848', 522, 0.14);
  const hazeCool = buildCloudSprite(custom?brightCyan:isCinemaSet ? '#5cb8d8' : '#4fa8d8', 411, 0.15);

  const prng = rng(seed ^ 0x4b71a9);
  const dustMotes = Array.from({ length: 42 }, () => ({
    x: prng() * W, y: prng() * H, r: 1.2 + prng() * 2.8,
    vx: (prng() - 0.32) * 22, vy: -6 - prng() * 16,
    phase: prng() * tau, warm: prng() > 0.52, alpha: 0.14 + prng() * 0.26,
  }));
  const bokehNear = Array.from({ length: 6 }, () => ({
    x: prng() * W, y: prng() * H, r: 24 + prng() * 44,
    vx: (prng() - 0.3) * 42, vy: -12 - prng() * 20,
    phase: prng() * tau, warm: prng() > 0.5, alpha: isLight ? 0.045 : 0.038,
  }));

  let time = 0, p = 0;
  let camImpulseZoom = 0, camImpulseX = 0, camImpulseY = 0;
  let envEnergy = 0, envAlert = 0, envWave = 0, envWaveCol = brightCyan, envCameraPanX = 0, envCameraPanY = 0;

  function setImpulse(zoomDelta = 0, sx = 0, sy = 0) {
    camImpulseZoom = clamp(zoomDelta, -0.02, 0.04);
    camImpulseX = clamp(sx, -0.035, 0.035);
    camImpulseY = clamp(sy, -0.035, 0.035);
  }
  function setEnvState(opts = {}) {
    if (opts.energy !== undefined) envEnergy = clamp(opts.energy);
    if (opts.alert !== undefined) envAlert = clamp(opts.alert);
    if (opts.wave !== undefined) envWave = clamp(opts.wave);
    if (opts.waveCol !== undefined) envWaveCol = opts.waveCol;
    if (opts.panX !== undefined) envCameraPanX = clamp(opts.panX, -1, 1);
    if (opts.panY !== undefined) envCameraPanY = clamp(opts.panY, -1, 1);
  }

  // =========================================================================
  // 2. MULTI-WORLD 3D LIVING CINEMA SPACE RENDERER
  // =========================================================================
  function drawFeatheredShaft(xTop, widthTop, spread, angleRad, col, alpha, blend = 'screen') {
    const a = clamp(alpha);
    if (a <= 0.002) return;
    ctx.save();
    ctx.globalCompositeOperation = blend;
    ctx.translate(xTop, -110);
    ctx.rotate(angleRad);
    const len = H * 1.48;
    for (let k = 0; k < 6; k++) {
      const f = (k + 1) / 6;
      const wT = widthTop * (0.35 + f * 0.85), sp = spread * (0.45 + f * 0.85);
      const layerA = a * (0.28 * (1 - f * 0.55));
      const g = ctx.createLinearGradient(0, 0, 0, len);
      g.addColorStop(0.00, rgba(col, layerA * 0.95));
      g.addColorStop(0.38, rgba(col, layerA * 0.45));
      g.addColorStop(0.78, rgba(col, layerA * 0.12));
      g.addColorStop(1.00, rgba(col, 0));
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.moveTo(-wT / 2, 0); ctx.lineTo(wT / 2, 0);
      ctx.lineTo(wT / 2 + sp, len); ctx.lineTo(-wT / 2 - sp, len);
      ctx.closePath(); ctx.fill();
    }
    ctx.restore();
  }

  function drawPerspectiveFloor(horizonY, vanishX, scrollZ, alpha) {
    ctx.save();
    const poolX = cx + envCameraPanX * 42;
    const poolY = horizonY + (H - horizonY) * 0.36;

    if (isWhite) {
      // Apple Porcelain White Studio Cyclorama Floor — seamless curved infinity sweep + grounded AO
      const fg = ctx.createLinearGradient(0, horizonY - 68, 0, H);
      fg.addColorStop(0.0, custom?rgba(tone(base,T.surfaceDark,0.0),0):'rgba(236, 242, 249, 0)');
      fg.addColorStop(0.24, custom?rgba(tone(base,T.surfaceDark,0.24),0.72):'rgba(222, 231, 242, 0.72)');
      fg.addColorStop(0.58, custom?rgba(tone(base,T.surfaceDark,0.58),0.90):'rgba(232, 239, 247, 0.90)');
      fg.addColorStop(1.0, custom?rgba(tone(base,T.surfaceDark,1.0),0.98):'rgba(206, 218, 234, 0.98)');
      ctx.fillStyle = fg;
      ctx.fillRect(0, horizonY - 68, W, H - (horizonY - 68));

      // Grounded soft contact shadow directly beneath the elevated hero hardware
      const ao = ctx.createRadialGradient(poolX, poolY, 24, poolX, poolY, W * 0.38);
      ao.addColorStop(0, rgba(custom?brightInk:'#162b4a', 0.14 + envEnergy * 0.05));
      ao.addColorStop(0.48, rgba('#305480', 0.055));
      ao.addColorStop(1, 'rgba(22, 43, 74, 0)');
      ctx.fillStyle = ao;
      ctx.fillRect(0, horizonY, W, H - horizonY);
    } else if (isPaper) {
      // Warm Tactile Editorial Drafting Desk Plinth — authentic matte gallery table edge & sunlight cast shadow
      const fg = ctx.createLinearGradient(0, horizonY - 14, 0, H);
      fg.addColorStop(0.0, custom?rgba(tone(base,T.surfaceDark,0.0),0):'rgba(228, 214, 188, 0)');
      fg.addColorStop(0.10, custom?rgba(tone(base,T.surfaceDark,0.1),0.72):'rgba(224, 209, 182, 0.72)');
      fg.addColorStop(0.55, custom?rgba(tone(base,T.surfaceDark,0.55),0.86):'rgba(216, 199, 170, 0.86)');
      fg.addColorStop(1.0, custom?rgba(tone(base,T.surfaceDark,1.0),0.94):'rgba(198, 180, 148, 0.94)');
      ctx.fillStyle = fg;
      ctx.fillRect(0, horizonY - 14, W, H - (horizonY - 14));

      // Preserve organic cotton-rag fibers across the desk surface too
      if (paperPat) {
        ctx.save(); ctx.globalAlpha = 0.65; ctx.fillStyle = paperPat;
        ctx.fillRect(0, horizonY, W, H - horizonY); ctx.restore();
      }

      const ao = ctx.createRadialGradient(poolX + 24, poolY, 20, poolX + 24, poolY, W * 0.36);
      ao.addColorStop(0, rgba(custom?brightInk:'#4e361a', 0.13 + envEnergy * 0.04));
      ao.addColorStop(1, 'rgba(78, 54, 26, 0)');
      ctx.fillStyle = ao;
      ctx.fillRect(0, horizonY, W, H - horizonY);
    } else if (isCinemaSet) {
      // Wet / Satin Polished Concrete Film Soundstage Floor — strong warm tungsten & cool cyan specular floor streaks!
      const fg = ctx.createLinearGradient(0, horizonY - 36, 0, H);
      fg.addColorStop(0.0, custom?rgba(tone(base,T.surfaceDark,0.0),0):'rgba(12, 15, 19, 0)');
      fg.addColorStop(0.14, custom?rgba(tone(base,T.surfaceDark,0.14),0.90):'rgba(10, 13, 17, 0.90)');
      fg.addColorStop(1.0, custom?rgba(tone(base,T.surfaceDark,1.0),0.98):'rgba(5, 7, 10, 0.98)');
      ctx.fillStyle = fg;
      ctx.fillRect(0, horizonY - 36, W, H - (horizonY - 36));

      // Warm 3200K tungsten practical floor reflection + 6500K cool cyan skylight reflection!
      ctx.save(); ctx.globalCompositeOperation = 'screen';
      const wg = ctx.createRadialGradient(poolX - 210, poolY + 10, 14, poolX - 210, poolY + 10, W * 0.36);
      wg.addColorStop(0, rgba(brightGold, 0.32 + envEnergy * 0.16));
      wg.addColorStop(0.45, rgba(brightGold, 0.10));
      wg.addColorStop(1, 'rgba(240, 166, 75, 0)');
      ctx.fillStyle = wg; ctx.fillRect(0, horizonY, W, H - horizonY);

      const cg = ctx.createRadialGradient(poolX + 210, poolY + 18, 14, poolX + 210, poolY + 18, W * 0.35);
      cg.addColorStop(0, rgba(brightCyan, 0.26 + envEnergy * 0.14));
      cg.addColorStop(0.48, rgba(brightCyan, 0.08));
      cg.addColorStop(1, 'rgba(110, 196, 222, 0)');
      ctx.fillStyle = cg; ctx.fillRect(0, horizonY, W, H - horizonY);

      // Subtle wet concrete horizontal trowel specular streaks across floor
      for (let sIdx = 0; sIdx < 7; sIdx++) {
        const sy = horizonY + 18 + sIdx * ((H - horizonY - 24) / 7);
        const sg = ctx.createLinearGradient(W * 0.18, sy, W * 0.94, sy);
        sg.addColorStop(0, 'rgba(255,255,255,0)');
        sg.addColorStop(0.36, rgba(brightGold, 0.045));
        sg.addColorStop(0.68, rgba(brightCyan, 0.050));
        sg.addColorStop(1, 'rgba(255,255,255,0)');
        ctx.fillStyle = sg; ctx.fillRect(W * 0.18, sy, W * 0.76, 3.2);
      }
      ctx.restore();
    } else {
      const hg = ctx.createLinearGradient(0, horizonY - 100, 0, H);
      hg.addColorStop(0.0, 'rgba(6, 17, 28, 0)');
      hg.addColorStop(0.28, rgba(brightCyan, (0.10 + envEnergy * 0.08) * alpha));
      hg.addColorStop(1.0, custom?rgba(T.surfaceDark,.94):'rgba(3, 9, 17, 0.90)');
      ctx.fillStyle = hg; ctx.fillRect(0, horizonY - 100, W, H - (horizonY - 100));
    }

    // World-calibrated architectural floor geometry
    ctx.save();
    ctx.beginPath(); ctx.rect(0, horizonY, W, H - horizonY); ctx.clip();
    if (isPaper) {
      // Tactile Editorial Drafting Plinth — crisp horizontal gallery baseline + fine architect scale ticks (no sci-fi wire grid!)
      ctx.strokeStyle = rgba('#7a6246', 0.26 * alpha);
      ctx.lineWidth = 1.0;
      for (let tx = 60; tx < W - 60; tx += 36) {
        const major = ((tx - 60) / 36) % 5 === 0;
        ctx.beginPath(); ctx.moveTo(tx, horizonY); ctx.lineTo(tx, horizonY + (major ? 14 : 7)); ctx.stroke();
      }
      // Two delicate large-format mat-board fold hairlines
      ctx.strokeStyle = rgba('#8a7256', 0.12 * alpha); ctx.lineWidth = 1.0;
      ctx.beginPath(); ctx.moveTo(W * 0.315, horizonY); ctx.lineTo(W * 0.26, H); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(W * 0.655, horizonY); ctx.lineTo(W * 0.655, H); ctx.stroke();
    } else {
      const cols = isCinemaSet ? 6 : 14;
      const rows = isCinemaSet ? 4 : 10;
      const halfCols = Math.floor(cols / 2);
      const lineOpacity = isLight ? 0.22 : isCinemaSet ? 0.18 : 0.32;
      for (let i = -halfCols; i <= halfCols; i++) {
        const spreadX = vanishX + i * (W * (isCinemaSet ? 0.28 : 0.14));
        const dist = 1 - Math.min(1, Math.abs(i) / (halfCols + 1));
        const lg = ctx.createLinearGradient(vanishX, horizonY, spreadX, H);
        lg.addColorStop(0, rgba(T.gridCol, 0));
        lg.addColorStop(0.25, rgba(T.gridCol, lineOpacity * 0.65 * dist * alpha));
        lg.addColorStop(1.0, rgba(T.gridCol, lineOpacity * dist * alpha));
        ctx.strokeStyle = lg;
        ctx.lineWidth = isCinemaSet ? 1.5 : (i === 0 ? 1.3 : 0.9);
        ctx.beginPath(); ctx.moveTo(vanishX, horizonY); ctx.lineTo(spreadX + (spreadX - vanishX) * 1.15, H + 40); ctx.stroke();
      }
      for (let j = 0; j < rows; j++) {
        const zFrac = ((j + (scrollZ % 1 + 1) % 1) / rows);
        const persp = Math.pow(zFrac, 2.35);
        const y = horizonY + persp * (H - horizonY);
        ctx.strokeStyle = rgba(T.gridCol, Math.sin(zFrac * Math.PI) * lineOpacity * alpha);
        ctx.lineWidth = 0.8 + persp * 1.2;
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke();
      }
    }
    // Reactive expanding optical shockwave ring across the floor
    if (envWave > 0.01 && envWave < 0.99) {
      const wrx = (0.12 + envWave * 0.70) * W, wry = (0.04 + envWave * 0.23) * H;
      ctx.strokeStyle = rgba(envWaveCol, Math.sin(envWave * Math.PI) * (isLight ? 0.42 : 0.62));
      ctx.lineWidth = 2.4;
      ctx.beginPath(); ctx.ellipse(poolX, poolY, wrx, wry, 0, 0, tau); ctx.stroke();
    }
    ctx.restore();

    // Physical architectural wall-to-floor seam / steel skirting rail in cinema_set!
    if (isCinemaSet) {
      const skirtG = ctx.createLinearGradient(0, horizonY - 8, 0, horizonY + 4);
      skirtG.addColorStop(0, 'rgba(4, 6, 9, 0.92)');
      skirtG.addColorStop(0.45, 'rgba(30, 38, 48, 0.88)');
      skirtG.addColorStop(1, 'rgba(5, 7, 10, 0.95)');
      ctx.fillStyle = skirtG;
      ctx.fillRect(0, horizonY - 8, W, 12);
      // Warm & cool studio specular glint along the brushed steel baseboard lip!
      ctx.save(); ctx.globalCompositeOperation = 'screen';
      const lipG = ctx.createLinearGradient(W * 0.15, horizonY - 7, W * 0.92, horizonY - 7);
      lipG.addColorStop(0, 'rgba(240, 166, 75, 0)');
      lipG.addColorStop(0.35, rgba(brightGold, 0.45 * alpha));
      lipG.addColorStop(0.68, rgba(brightCyan, 0.42 * alpha));
      lipG.addColorStop(1, 'rgba(110, 196, 222, 0)');
      ctx.fillStyle = lipG; ctx.fillRect(0, horizonY - 8, W, 1.8);
      ctx.restore();
    } else {
      const hlg = ctx.createLinearGradient(0, horizonY, W, horizonY);
      hlg.addColorStop(0, rgba(T.gridCol, 0.04));
      hlg.addColorStop(0.55, rgba(T.gridCol, (isPaper ? 0.42 : isLight ? 0.28 : 0.36) * alpha));
      hlg.addColorStop(1, rgba(T.gridCol, 0.05));
      ctx.strokeStyle = hlg; ctx.lineWidth = isPaper ? 1.4 : 1.1;
      ctx.beginPath(); ctx.moveTo(0, horizonY); ctx.lineTo(W, horizonY); ctx.stroke();
    }
    ctx.restore();
  }

  function drawLivingWorld() {
    ctx.resetTransform();
    const vx = cx + envCameraPanX * 65 + Math.sin(time * 0.4) * 14;

    if (isWhite) {
      // === WORLD 1: APPLE WHITE INDUSTRIAL DESIGN STUDIO (科技白底) ===
      const bgGrad = ctx.createRadialGradient(W * (0.62 + envCameraPanX * 0.04), H * 0.32, 60, W * 0.50, H * 0.50, W * 0.88);
      bgGrad.addColorStop(0.0, custom?tone(base,"#ffffff",isLight?.45:.056):'#ffffff');
      bgGrad.addColorStop(0.45, custom?base:'#f2f6fb');
      bgGrad.addColorStop(1.0, custom?tone(base,T.surfaceDark,.85):'#dde6f0');
      ctx.fillStyle = bgGrad;
      ctx.fillRect(0, 0, W, H);

      // Soft overhead daylight studio softbox reflection panels + moving subtle cool architectural caustics
      drawFeatheredShaft(W * 0.56 + Math.sin(time * 0.35) * 36, 220, 340, 0.14, '#ffffff', 0.55, 'source-over');
      drawFeatheredShaft(W * 0.80 - Math.cos(time * 0.3) * 28, 160, 260, -0.18, custom?brightCyan:'#c8dff8', 0.24, 'multiply');

      // Seamless full-height architectural studio glass diffusers (run smoothly from ceiling y=0 to floor cove!)
      ctx.save();
      const hyW = H * 0.74 + envCameraPanY * 18;
      for (let i = 0; i < 6; i++) {
        const bx = W * (0.34 + i * 0.12) - envCameraPanX * 28;
        const colW = 86;
        const g = ctx.createLinearGradient(bx - colW / 2, 0, bx + colW / 2, 0);
        g.addColorStop(0, 'rgba(150, 175, 205, 0)');
        g.addColorStop(0.5, rgba('#94b0cf', 0.075 + envEnergy * 0.035));
        g.addColorStop(1, 'rgba(150, 175, 205, 0)');
        ctx.fillStyle = g; ctx.fillRect(bx - colW / 2, 0, colW, hyW);
        const vg = ctx.createLinearGradient(0, 0, 0, hyW);
        vg.addColorStop(0, 'rgba(255, 255, 255, 0.08)');
        vg.addColorStop(0.25, 'rgba(255, 255, 255, 0.62)');
        vg.addColorStop(0.85, 'rgba(255, 255, 255, 0.45)');
        vg.addColorStop(1, 'rgba(255, 255, 255, 0)');
        ctx.strokeStyle = vg; ctx.lineWidth = 1.1;
        ctx.beginPath(); ctx.moveTo(bx, 0); ctx.lineTo(bx, hyW); ctx.stroke();
      }
      // Overhead soft studio diffuser ceiling glow (motivated Apple keynote softbox light!)
      const topBox = ctx.createRadialGradient(W * 0.64, -40, 40, W * 0.64, 0, W * 0.45);
      topBox.addColorStop(0, 'rgba(255, 255, 255, 0.92)');
      topBox.addColorStop(0.55, 'rgba(246, 250, 255, 0.35)');
      topBox.addColorStop(1, 'rgba(246, 250, 255, 0)');
      ctx.fillStyle = topBox; ctx.fillRect(0, 0, W, H * 0.32);
      ctx.restore();

      drawPerspectiveFloor(H * 0.74 + envCameraPanY * 18, vx, time * 0.28, 1.0);

      // Subtle cobalt/silver precision floating telemetry dust motes
      ctx.save();
      for (const d of dustMotes) {
        const mx = ((d.x + d.vx * time - envCameraPanX * 42) % W + W) % W;
        const my = ((d.y + d.vy * time - envCameraPanY * 30) % H + H) % H;
        ctx.fillStyle = rgba(d.warm ? brightGold : brightCyan, d.alpha * 0.45);
        ctx.beginPath(); ctx.arc(mx, my, d.r * 0.85, 0, tau); ctx.fill();
      }
      ctx.restore();

      // Ultra-soft perimeter edge falloff
      const vig = ctx.createRadialGradient(W * 0.56, H * 0.48, W * 0.28, W * 0.50, H * 0.50, W * 0.78);
      vig.addColorStop(0, 'rgba(255,255,255,0)');
      vig.addColorStop(1, 'rgba(145, 168, 194, 0.28)');
      ctx.fillStyle = vig; ctx.fillRect(0, 0, W, H);
    } else if (isPaper) {
      // === WORLD 2: TACTILE ARCHIVAL COTTON PAPER + WARM SUNLIT ATELIER (浅色纸感) ===
      const bgGrad = ctx.createRadialGradient(W * 0.64, H * 0.36, 40, W * 0.50, H * 0.50, W * 0.86);
      bgGrad.addColorStop(0.0, custom?tone(base,"#ffffff",isLight?.45:.056):'#fbf6ec');
      bgGrad.addColorStop(0.55, custom?base:'#f2e9d8');
      bgGrad.addColorStop(1.0, custom?tone(base,T.surfaceDark,.85):'#e0d2ba');
      ctx.fillStyle = bgGrad;
      ctx.fillRect(0, 0, W, H);

      // Real organic cotton-rag paper fibers across the entire frame!
      ctx.save();
      ctx.fillStyle = paperPat;
      ctx.fillRect(0, 0, W, H);
      ctx.restore();

      // Real-time slowly drifting warm afternoon window gobo sunlight bars (authentic sunlit desk feeling!)
      ctx.save();
      ctx.translate(W * 0.68 + Math.sin(time * 0.25) * 42 - envCameraPanX * 36, H * 0.10);
      ctx.rotate(-0.42);
      for (let i = -2; i <= 2; i++) {
        const sx = i * 240;
        // Soft sunlit bright band
        const lg = ctx.createLinearGradient(sx - 90, 0, sx + 90, 0);
        lg.addColorStop(0, 'rgba(255, 248, 228, 0)');
        lg.addColorStop(0.5, 'rgba(255, 250, 236, 0.34)');
        lg.addColorStop(1, 'rgba(255, 248, 228, 0)');
        ctx.fillStyle = lg; ctx.fillRect(sx - 90, -H * 0.4, 180, H * 1.8);
        // Soft warm window-mullion shadow band beside it
        const sh = ctx.createLinearGradient(sx + 85, 0, sx + 155, 0);
        sh.addColorStop(0, 'rgba(92, 68, 40, 0)');
        sh.addColorStop(0.5, 'rgba(92, 68, 40, 0.065)');
        sh.addColorStop(1, 'rgba(92, 68, 40, 0)');
        ctx.fillStyle = sh; ctx.fillRect(sx + 85, -H * 0.4, 70, H * 1.8);
      }
      ctx.restore();

      // Subtle architectural fine-ink compass rings & drafting margin marks
      ctx.save();
      ctx.strokeStyle = rgba('#7a654b', 0.14);
      ctx.lineWidth = 1.0;
      ctx.strokeRect(36, 36, W - 72, H - 72);
      // Corner registration crop marks (fine editorial press touch!)
      for (const [cx0, cy0, dx, dy] of [[36, 36, 1, 1], [W - 36, 36, -1, 1], [36, H - 36, 1, -1], [W - 36, H - 36, -1, -1]]) {
        ctx.strokeStyle = rgba(brightGold, 0.45); ctx.lineWidth = 1.6;
        ctx.beginPath(); ctx.moveTo(cx0, cy0 + dy * 18); ctx.lineTo(cx0, cy0); ctx.lineTo(cx0 + dx * 18, cy0); ctx.stroke();
      }
      ctx.restore();

      drawPerspectiveFloor(H * 0.76 + envCameraPanY * 16, vx, time * 0.22, 0.92);

      // Warm golden sunlit dust motes floating lazily in window light
      ctx.save();
      for (const d of dustMotes) {
        const mx = ((d.x + d.vx * 0.6 * time) % W + W) % W;
        const my = ((d.y + d.vy * 0.6 * time) % H + H) % H;
        ctx.fillStyle = rgba(d.warm ? '#d48d3b' : '#7b6245', d.alpha * 0.36);
        ctx.beginPath(); ctx.arc(mx, my, d.r * 0.8, 0, tau); ctx.fill();
      }
      ctx.restore();

      const vig = ctx.createRadialGradient(W * 0.56, H * 0.48, W * 0.26, W * 0.50, H * 0.50, W * 0.78);
      vig.addColorStop(0, 'rgba(244,237,224,0)');
      vig.addColorStop(1, 'rgba(130, 102, 68, 0.24)');
      ctx.fillStyle = vig; ctx.fillRect(0, 0, W, H);
    } else if (isCinemaSet) {
      // === WORLD 3: PHYSICAL FILM SOUNDSTAGE (电影实体布景 · 诺兰/维伦纽瓦实景影棚) ===
      const bgGrad = ctx.createLinearGradient(0, 0, 0, H);
      bgGrad.addColorStop(0.0, custom?tone(base,"#ffffff",isLight?.45:.056):'#161b21');
      bgGrad.addColorStop(0.65, custom?base:'#11151a');
      bgGrad.addColorStop(1.0, custom?tone(base,T.surfaceDark,.85):'#07090c');
      ctx.fillStyle = bgGrad;
      ctx.fillRect(0, 0, W, H);

      // Physical poured architectural concrete back wall with subtle parallax shift!
      ctx.save();
      ctx.translate(-envCameraPanX * 26, -envCameraPanY * 14);
      ctx.fillStyle = concretePat;
      ctx.fillRect(-60, -40, W + 120, H * 0.78 + 40);
      ctx.restore();

      // Practical 3200K Warm Tungsten Wall-Washer Sconces + Overhead Studio Lighting Gantry Fixture!
      ctx.save();
      // Subtle dark steel studio ceiling lighting rail + two physical luminaire housings at top edge
      ctx.fillStyle = 'rgba(6, 8, 11, 0.86)';
      ctx.fillRect(0, 0, W, 16);
      ctx.strokeStyle = 'rgba(120, 145, 168, 0.16)'; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(0, 16.5); ctx.lineTo(W, 16.5); ctx.stroke();
      for (const [fx, fw, fcol] of [
        [W * 0.40 - envCameraPanX * 20, 128, '#ffbe6b'],
        [W * 0.64 - envCameraPanX * 20, 180, '#8fe0ff'],
      ]) {
        ctx.fillStyle = '#090c10';
        ctx.fillRect(fx - fw / 2, 6, fw, 14);
        ctx.save(); ctx.globalCompositeOperation = 'screen';
        const lg = ctx.createLinearGradient(fx - fw / 2, 18, fx + fw / 2, 18);
        lg.addColorStop(0, rgba(fcol, 0)); lg.addColorStop(0.5, rgba(fcol, 0.85)); lg.addColorStop(1, rgba(fcol, 0));
        ctx.fillStyle = lg; ctx.fillRect(fx - fw / 2, 17, fw, 3.5);
        ctx.restore();
      }
      ctx.globalCompositeOperation = 'screen';
      for (const [lx, ly, col, rad, pow] of [
        [W * 0.40 - envCameraPanX * 26, H * 0.18, custom?brightGold:'#f0a24a', 460, 0.25 + envEnergy * 0.08],
        [W * 0.86 - envCameraPanX * 26, H * 0.24, custom?brightGold:'#f0a24a', 380, 0.16 + envEnergy * 0.06],
        [W * 0.64 - envCameraPanX * 18, H * 0.06, custom?brightCyan:'#66c2e0', 560, 0.24 + envEnergy * 0.10],
      ]) {
        const pg = ctx.createRadialGradient(lx, ly, 12, lx, ly, rad);
        pg.addColorStop(0, rgba(col, pow));
        pg.addColorStop(0.45, rgba(col, pow * 0.35));
        pg.addColorStop(1, rgba(col, 0));
        ctx.fillStyle = pg; ctx.fillRect(lx - rad, ly - rad, rad * 2, rad * 2);
      }
      ctx.restore();

      // Drifting cinema hazer smoke clouds catching the warm 3200K & cool 6500K studio lights!
      ctx.save(); ctx.globalCompositeOperation = 'screen';
      ctx.globalAlpha = 0.44 + envEnergy * 0.12;
      ctx.drawImage(hazeWarm, W * 0.18 + Math.sin(time * 0.25) * 55, H * 0.18, W * 0.62, H * 0.62);
      ctx.globalAlpha = 0.42 + envEnergy * 0.14;
      ctx.drawImage(hazeCool, W * 0.46 - Math.cos(time * 0.22) * 48, H * 0.06, W * 0.60, H * 0.64);
      ctx.restore();

      // Feathered 6500K Overhead Studio Skylight Beams + 3200K Side Warm Practical Shaft
      drawFeatheredShaft(W * 0.64 + Math.sin(time * 0.3) * 20, 180, 320, 0.16, '#70c8e8', 0.15 + envEnergy * 0.07, 'screen');
      drawFeatheredShaft(W * 0.40, 120, 260, 0.28, custom?brightGold:'#f0a24a', 0.13 + envEnergy * 0.06, 'screen');

      // Wet / Satin Polished Concrete Studio Floor with 3D slab joints & warm/cool specular reflections!
      drawPerspectiveFloor(H * 0.74 + envCameraPanY * 18, vx, time * 0.18, 1.0);

      // Subtle Anamorphic Horizontal Optical Lens Streak across top stage highlight!
      ctx.save(); ctx.globalCompositeOperation = 'screen';
      const ay = H * 0.50;
      const ag = ctx.createLinearGradient(W * 0.25, ay, W * 0.96, ay);
      ag.addColorStop(0, 'rgba(110, 196, 222, 0)');
      ag.addColorStop(0.5, rgba(brightCyan, 0.07 + envEnergy * 0.06));
      ag.addColorStop(1, 'rgba(110, 196, 222, 0)');
      ctx.fillStyle = ag; ctx.fillRect(W * 0.25, ay - 2, W * 0.71, 4);
      ctx.restore();

      // Floating backlit studio haze dust motes
      ctx.save(); ctx.globalCompositeOperation = 'screen';
      for (const d of dustMotes) {
        const mx = ((d.x + d.vx * time - envCameraPanX * 48) % W + W) % W;
        const my = ((d.y + d.vy * time - envCameraPanY * 32) % H + H) % H;
        ctx.fillStyle = rgba(d.warm ? brightGold : brightCyan, d.alpha * 0.65);
        ctx.beginPath(); ctx.arc(mx, my, d.r * 0.9, 0, tau); ctx.fill();
      }
      ctx.restore();

      const vig = ctx.createRadialGradient(W * 0.56, H * 0.48, W * 0.22, W * 0.50, H * 0.50, W * 0.75);
      vig.addColorStop(0, 'rgba(0,0,0,0)');
      vig.addColorStop(1, 'rgba(0, 0, 0, 0.64)');
      ctx.fillStyle = vig; ctx.fillRect(0, 0, W, H);
    } else {
      // === WORLD 4: DARK CINEMA (V2.1 Baseline) ===
      const bgGrad = ctx.createRadialGradient(W * 0.64, H * 0.48, 40, W * 0.52, H * 0.50, W * 0.88);
      bgGrad.addColorStop(0.0, custom?tone(base,"#ffffff",isLight?.45:.056):'#10263c'); bgGrad.addColorStop(0.48, custom?base:'#081524'); bgGrad.addColorStop(1.0, custom?tone(base,T.surfaceDark,.85):'#030811');
      ctx.fillStyle = bgGrad; ctx.fillRect(0, 0, W, H);
      ctx.save(); ctx.globalCompositeOperation = 'screen';
      ctx.globalAlpha = 0.44 + envEnergy * 0.14;
      ctx.drawImage(hazeCool, W * 0.36 + Math.sin(time * 0.35) * 55, H * 0.14, W * 0.68, H * 0.68);
      ctx.globalAlpha = 0.28 + envEnergy * 0.12;
      ctx.drawImage(hazeWarm, W * 0.48 - Math.cos(time * 0.3) * 48, H * 0.30, W * 0.54, H * 0.54);
      ctx.restore();
      drawFeatheredShaft(W * 0.56, 140, 260, 0.18, brightCyan, 0.12 + envEnergy * 0.06, 'screen');
      drawPerspectiveFloor(H * 0.74, vx, time * 0.26, 0.90);
      const vig = ctx.createRadialGradient(W * 0.56, H * 0.50, W * 0.22, W * 0.50, H * 0.50, W * 0.76);
      vig.addColorStop(0, 'rgba(0,0,0,0)'); vig.addColorStop(1, 'rgba(2, 6, 14, 0.56)');
      ctx.fillStyle = vig; ctx.fillRect(0, 0, W, H);
    }
  }

  function drawNearBokeh() {
    ctx.save(); ctx.resetTransform();
    ctx.globalCompositeOperation = isLight ? 'source-over' : 'screen';
    for (const b of bokehNear) {
      const mx = ((b.x + b.vx * time - envCameraPanX * 95) % (W + 160) + (W + 160)) % (W + 160) - 80;
      const my = ((b.y + b.vy * time - envCameraPanY * 70) % (H + 160) + (H + 160)) % (H + 160) - 80;
      const col = b.warm ? brightGold : brightCyan;
      const g = ctx.createRadialGradient(mx, my, 0, mx, my, b.r);
      g.addColorStop(0, rgba(col, b.alpha * 0.6)); g.addColorStop(0.75, rgba(col, b.alpha * 0.8)); g.addColorStop(1, rgba(col, 0));
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(mx, my, b.r, 0, tau); ctx.fill();
    }
    ctx.restore();
  }

  function applyStageTransform(depth = 1) {
    const baseZoom = 1 + cameraPush * easeInOut(p) * depth + camImpulseZoom * depth;
    const dx = (drift[0] * 0.00010 * W * (p - 0.5) + envCameraPanX * 18 + camImpulseX * unit) * depth;
    const dy = (drift[1] * 0.00010 * H * (p - 0.5) + envCameraPanY * 14 + camImpulseY * unit) * depth;
    ctx.setTransform(baseZoom, 0, 0, baseZoom, cx + dx, cy + dy);
    ctx.scale(unit, unit);
  }

  // =========================================================================
  // 3. WORLD-ADAPTIVE CNC PHYSICAL MATERIALS & OPTICAL PRIMITIVES
  // =========================================================================
  // All geometry is checked here, after scene expressions have been evaluated.
  // Skip a degenerate subframe primitive without affecting its neighbours.
  const finite = (...values) => values.every(Number.isFinite)
  const countOf = (v, fallback, lo, hi) => Number.isFinite(v) ? Math.max(lo, Math.min(hi, Math.round(v))) : fallback
  function halo(x, y, rx, ry, col, alpha = 0.5, mode = null) {
    if (!finite(x,y,rx,ry,alpha)) return;
    const a = clamp(alpha) * (isLight ? 0.42 : 1.0);
    if (a <= 0.002 || rx <= 0 || ry <= 0) return;
    ctx.save();
    ctx.globalCompositeOperation = mode || (isLight ? 'source-over' : 'screen');
    ctx.translate(x, y); ctx.scale(rx, ry);
    const g = ctx.createRadialGradient(0, 0, 0, 0, 0, 1);
    g.addColorStop(0, rgba(col, a)); g.addColorStop(0.32, rgba(col, a * 0.45)); g.addColorStop(1, rgba(col, 0));
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(0, 0, 1, 0, tau); ctx.fill();
    ctx.restore();
  }

  function spark(x, y, r, col, intensity = 1) {
    if (!finite(x,y,r) || r <= 1e-4) return;
    const a = clamp(intensity);
    if (a <= 0.005 || r <= 0) return;
    ctx.save();
    ctx.globalCompositeOperation = isLight ? 'source-over' : 'lighter';
    halo(x, y, r * 1.35, r * 1.35, col, (isLight ? 0.38 : 0.54) * a);
    const coreCol = isLight ? col : '#ffffff';
    ctx.save(); ctx.translate(x, y); ctx.scale(r * 1.9, r * 0.065);
    const gx = ctx.createRadialGradient(0, 0, 0, 0, 0, 1);
    gx.addColorStop(0, rgba(coreCol, 0.92 * a)); gx.addColorStop(0.45, rgba(col, 0.45 * a)); gx.addColorStop(1, rgba(col, 0));
    ctx.fillStyle = gx; ctx.beginPath(); ctx.arc(0, 0, 1, 0, tau); ctx.fill(); ctx.restore();
    ctx.save(); ctx.translate(x, y); ctx.scale(r * 0.055, r * 1.1);
    const gy = ctx.createRadialGradient(0, 0, 0, 0, 0, 1);
    gy.addColorStop(0, rgba(coreCol, 0.85 * a)); gy.addColorStop(0.5, rgba(col, 0.35 * a)); gy.addColorStop(1, rgba(col, 0));
    ctx.fillStyle = gy; ctx.beginPath(); ctx.arc(0, 0, 1, 0, tau); ctx.fill(); ctx.restore();
    ctx.fillStyle = rgba(isLight ? '#fffdf8' : '#ffffff', 0.95 * a);
    ctx.beginPath(); ctx.arc(x, y, r * 0.095, 0, tau); ctx.fill();
    ctx.restore();
  }

  function arcStroke(x, y, r, a0, a1, col, w, alpha = 1, glowW = 0) {
    if (!finite(x,y,r,a0,a1,w,alpha) || r <= 1e-4 || alpha <= 0.003 || w <= 0) return;
    ctx.save();
    ctx.strokeStyle = rgba(col, alpha); ctx.lineWidth = w; ctx.lineCap = 'round';
    if (glowW > 0 && !isLight) { ctx.shadowColor = col; ctx.shadowBlur = glowW * unit; }
    ctx.beginPath(); ctx.arc(x, y, r, a0, a1); ctx.stroke();
    ctx.restore();
  }

  function orbitRing(x, y, r, col, u = 1, opts = {}) {
    if (!finite(x,y,r) || r <= 1e-4) return;
    const ticks = countOf(opts.ticks, 60, 0, 512);
    const { rotSpeed = 0.06, rotOffset = 0, alpha = 1, outerArcs = true } = opts;
    ctx.save(); ctx.translate(x, y); ctx.rotate(time * rotSpeed + rotOffset);
    for (let i = 0; i < ticks; i++) {
      ctx.rotate(tau / ticks);
      const major = i % 5 === 0;
      ctx.strokeStyle = rgba(col, (major ? 0.68 : 0.30) * clamp(u) * alpha);
      ctx.lineWidth = major ? 0.0032 : 0.0015;
      ctx.beginPath(); ctx.moveTo(0, r * (major ? 0.90 : 0.935)); ctx.lineTo(0, r * (major ? 1.0 : 0.968)); ctx.stroke();
    }
    for (const [rr, w, o] of [[0.64, 0.0022, 0.56], [0.74, 0.0034, 0.72], [0.82, 0.0018, 0.38], [1.06, 0.0018, 0.32]]) {
      arcStroke(0, 0, r * rr, 0, tau, col, w, o * alpha);
    }
    if (outerArcs) {
      for (let j = 0; j < 4; j++) {
        const a = (j * tau) / 4 + u * 0.48;
        arcStroke(0, 0, r * 0.86, a, a + tau * 0.078, col, 0.0058, 0.82 * alpha, 0.012);
      }
    }
    ctx.restore();
  }

  function bezierStream(x1, y1, x2, y2, col, u, alpha = 1, opts = {}) {
    if (!finite(x1,y1,x2,y2)) return;
    const {
      startNode = true, endNode = false, nodeR: radius = 0.024, headFlare = true,
      c1x = x1 + (x2 - x1) * 0.46, c1y = y1, c2x = x2 - (x2 - x1) * 0.46, c2y = y2,
      lineW = 0.0034, dashed = false,
    } = opts;
    const nodeR = clamp(radius,0.0001,1);
    const v = clamp(u);
    function pt(z) {
      const m = 1 - z;
      return [
        m * m * m * x1 + 3 * m * m * z * c1x + 3 * m * z * z * c2x + z * z * z * x2,
        m * m * m * y1 + 3 * m * m * z * c1y + 3 * m * z * z * c2y + z * z * z * y2,
      ];
    }
    ctx.save();
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.bezierCurveTo(c1x, c1y, c2x, c2y, x2, y2);
    if (dashed) ctx.setLineDash([0.022, 0.018]);
    ctx.strokeStyle = rgba(col, (isLight ? 0.42 : 0.34) * alpha); ctx.lineWidth = lineW; ctx.stroke();
    ctx.setLineDash([]);
    const nodeFill = isLight ? '#ffffff' : base;
    if (startNode && Number.isFinite(nodeR) && nodeR > 1e-4) {
      ctx.fillStyle = rgba(nodeFill, 0.92 * alpha); ctx.beginPath(); ctx.arc(x1, y1, nodeR, 0, tau); ctx.fill();
      arcStroke(x1, y1, nodeR, 0, tau, col, 0.0034, 0.85 * alpha);
    }
    if (endNode && Number.isFinite(nodeR) && nodeR > 1e-4) {
      ctx.fillStyle = rgba(nodeFill, 0.92 * alpha); ctx.beginPath(); ctx.arc(x2, y2, nodeR, 0, tau); ctx.fill();
      arcStroke(x2, y2, nodeR, 0, tau, col, 0.0034, 0.85 * alpha);
    }
    if (v > 0.005) {
      const tailStart = Math.max(0, v - 0.36);
      ctx.save();
      ctx.globalCompositeOperation = isLight ? 'source-over' : 'lighter';
      ctx.beginPath();
      for (let j = 0; j <= 36; j++) {
        const [px, py] = pt(tailStart + ((v - tailStart) * j) / 36);
        if (!j) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }
      ctx.strokeStyle = rgba(col, (isLight ? 0.22 : 0.28) * alpha); ctx.lineWidth = lineW * 4.4; ctx.lineCap = 'round'; ctx.stroke();
      ctx.strokeStyle = rgba(isLight ? col : tone(col, '#ffffff', 0.58), 0.94 * alpha); ctx.lineWidth = lineW * 1.55; ctx.stroke();
      ctx.restore();
      const [hx, hy] = pt(v);
      if (headFlare && v < 0.995) spark(hx, hy, 0.046, col, alpha * (0.45 + 0.55 * Math.sin(Math.PI * v)));
    }
    ctx.restore();
  }

  function rivet(x, y, r = 0.0085, col = brightCyan) {
    if (!finite(x,y,r) || r <= 1e-4) return;
    ctx.save();
    ctx.fillStyle = isLight ? 'rgba(30, 45, 65, 0.36)' : 'rgba(2, 6, 14, 0.92)';
    ctx.beginPath(); ctx.arc(x, y, r * 1.25, 0, tau); ctx.fill();
    const g = ctx.createLinearGradient(x - r, y - r, x + r, y + r);
    if (isLight) {
      g.addColorStop(0, '#ffffff'); g.addColorStop(0.55, isPaper ? '#c6b497' : '#b8c6d6'); g.addColorStop(1, isPaper ? '#7d6a51' : '#64768c');
    } else {
      g.addColorStop(0, tone(col, '#fffaf0', 0.65)); g.addColorStop(0.5, tone(base, col, 0.45)); g.addColorStop(1, tone(base, col, 0.12));
    }
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, r, 0, tau); ctx.fill();
    ctx.fillStyle = 'rgba(255,255,255,0.82)'; ctx.beginPath(); ctx.arc(x - r * 0.32, y - r * 0.32, r * 0.28, 0, tau); ctx.fill();
    ctx.restore();
  }

  function renderShape(pathFn, mat, col, opts = {}) {
    const {
      alpha = 1, edgeCol = null, edgeW = 0.0032, glowR = 0.024,
      sheen = true, shadow = true, fillAlpha = null, bounds = [-0.28, -0.28, 0.28, 0.28],
    } = opts;
    const a = clamp(alpha);
    if (!Number.isFinite(a) || a <= 0.003 || !Array.isArray(bounds) || bounds.length !== 4 || !finite(...bounds)) return;
    ctx.save(); ctx.globalAlpha *= a;
    const [bx0, by0, bx1, by1] = bounds;

    if (mat === 'metal' || mat === 'goldMetal') {
      const isGold = mat === 'goldMetal';
      if (shadow) {
        ctx.save();
        ctx.shadowColor = T.shadowCol;
        ctx.shadowBlur = (isLight ? 0.042 : 0.036) * unit;
        ctx.shadowOffsetX = (isPaper ? 0.014 : 0.006) * unit;
        ctx.shadowOffsetY = (isLight ? 0.022 : 0.015) * unit;
        ctx.beginPath(); pathFn(ctx);
        ctx.fillStyle = isLight ? (isPaper ? '#d4c5ab' : '#cfd9e6') : (isGold ? '#1c1308' : '#08111c');
        ctx.fill();
        ctx.restore();
      }
      ctx.beginPath(); pathFn(ctx);
      const mg = ctx.createLinearGradient(bx0, by0, bx1, by1);
      if (isWhite) {
        if (isGold) {
          // Satin Machined Champagne-Bronze / Copper Gold on White Lab
          mg.addColorStop(0.00, '#fff4dc'); mg.addColorStop(0.18, '#e8b668');
          mg.addColorStop(0.45, '#b87624'); mg.addColorStop(0.62, '#dfa550');
          mg.addColorStop(0.86, '#7a4b12'); mg.addColorStop(1.00, '#9c6622');
        } else {
          // CNC Bead-Blasted Apple Space-Silver Anodized Aluminum!
          mg.addColorStop(0.00, '#ffffff'); mg.addColorStop(0.16, '#eef3f9');
          mg.addColorStop(0.44, '#d3dde9'); mg.addColorStop(0.60, '#e6edf6');
          mg.addColorStop(0.84, '#aebdd0'); mg.addColorStop(1.00, '#c7d3e2');
        }
      } else if (isPaper) {
        if (isGold) {
          // Warm Embossed Antique Brass / Editorial Terracotta Foil
          mg.addColorStop(0.00, '#f8d7a8'); mg.addColorStop(0.20, '#d88b48');
          mg.addColorStop(0.50, '#a84f26'); mg.addColorStop(0.72, '#c46c36');
          mg.addColorStop(1.00, '#6e3116');
        } else {
          // Tactile Warm Embossed Archival Cardstock + Pewter Drafting Bezel
          mg.addColorStop(0.00, '#fdfaf3'); mg.addColorStop(0.20, '#f2e8d6');
          mg.addColorStop(0.52, '#dfd0b8'); mg.addColorStop(0.76, '#ebdfc9');
          mg.addColorStop(1.00, '#c5b396');
        }
      } else if (isCinemaSet) {
        if (isGold) {
          // 3200K Tungsten-lit Heavy Brushed Brass
          mg.addColorStop(0.00, '#ffefd0'); mg.addColorStop(0.16, '#e8a852');
          mg.addColorStop(0.42, '#694218'); mg.addColorStop(0.58, '#c98838');
          mg.addColorStop(0.84, '#2a1a0a'); mg.addColorStop(1.00, '#59422a');
        } else {
          // Real Poured-Gunmetal / Brushed Cinema Steel (warm key top-left -> cool skylight rim bottom-right!)
          mg.addColorStop(0.00, '#9e9284'); mg.addColorStop(0.16, '#485461');
          mg.addColorStop(0.46, '#232b34'); mg.addColorStop(0.64, '#364452');
          mg.addColorStop(0.88, '#101419'); mg.addColorStop(1.00, '#305466');
        }
      } else {
        // dark_cinema
        if (isGold) {
          mg.addColorStop(0.00, '#fff2cf'); mg.addColorStop(0.14, tone(col, '#fffaf0', 0.35));
          mg.addColorStop(0.36, tone(col, '#3d2810', 0.28)); mg.addColorStop(0.54, tone(col, '#fff4d4', 0.48));
          mg.addColorStop(0.76, '#4b3316'); mg.addColorStop(0.92, '#2d1e0c'); mg.addColorStop(1.00, tone(col, '#52391b', 0.52));
        } else {
          mg.addColorStop(0.00, tone(col, '#fffaf0', 0.38)); mg.addColorStop(0.15, tone(base, col, 0.50));
          mg.addColorStop(0.40, tone(base, col, 0.24)); mg.addColorStop(0.56, tone(base, col, 0.42));
          mg.addColorStop(0.80, tone(base, col, 0.11)); mg.addColorStop(0.94, '#070f1a'); mg.addColorStop(1.00, tone(base, col, 0.24));
        }
      }
      ctx.fillStyle = mg; ctx.fill();

      ctx.save(); ctx.clip();
      ctx.globalCompositeOperation = 'overlay';
      ctx.fillStyle = isGold ? brushedGoldPat : brushedSteelPat;
      ctx.fillRect(-3.0, -3.0, 6, 6);
      if (isPaper && !isGold && paperPat) {
        ctx.globalCompositeOperation = 'multiply';
        ctx.fillStyle = paperPat; ctx.fillRect(-3.0, -3.0, 6, 6);
      }
      if (edgeW > 0) {
        ctx.globalCompositeOperation = 'source-over';
        ctx.save(); ctx.translate(0.0036, 0.0040); ctx.beginPath(); pathFn(ctx);
        ctx.strokeStyle = isLight ? 'rgba(255, 255, 255, 0.85)' : (isGold ? 'rgba(255, 250, 232, 0.72)' : rgba(tone(col, '#fffaf0', 0.65), 0.56));
        ctx.lineWidth = edgeW * 1.12; ctx.stroke(); ctx.restore();
        ctx.save(); ctx.translate(-0.0040, -0.0044); ctx.beginPath(); pathFn(ctx);
        ctx.strokeStyle = isLight ? 'rgba(30, 42, 60, 0.22)' : 'rgba(1, 4, 10, 0.78)';
        ctx.lineWidth = edgeW * 1.4; ctx.stroke(); ctx.restore();
      }
      ctx.restore();

      if (edgeW > 0) {
        ctx.beginPath(); pathFn(ctx);
        const eg = ctx.createLinearGradient(bx0, by0, bx1, by1);
        if (isLight) {
          eg.addColorStop(0.0, 'rgba(255, 255, 255, 0.92)');
          eg.addColorStop(0.5, rgba(isGold ? brightGold : T.gridCol, 0.55));
          eg.addColorStop(1.0, rgba(isPaper ? '#5a4630' : '#4a5f78', 0.55));
        } else {
          const hiEdge = edgeCol || (isGold ? '#fff4d2' : (isCinemaSet ? '#e0cfb8' : tone(col, '#fffaf0', 0.62)));
          eg.addColorStop(0.0, rgba(hiEdge, 0.90));
          eg.addColorStop(0.45, rgba(tone(col, base, 0.25), 0.65));
          eg.addColorStop(1.0, isCinemaSet ? rgba(brightCyan, 0.45) : 'rgba(3, 8, 16, 0.90)');
        }
        ctx.strokeStyle = eg; ctx.lineWidth = edgeW; ctx.lineJoin = 'round'; ctx.lineCap = 'round'; ctx.stroke();
      }
    } else if (mat === 'glass') {
      ctx.beginPath(); pathFn(ctx);
      const fa = fillAlpha !== null ? fillAlpha : (isLight ? 0.48 : 0.22);
      const g = ctx.createLinearGradient(bx0, by0, bx1, by1);
      if (isLight) {
        // Architectural Frosted Acrylic (Apple White) / Warm Archival Ivory Vellum (Editorial Paper)
        const glassBase = isPaper ? '#fbf6ea' : '#ffffff';
        const isDarkTint = col === base || col === T.surfaceDark;
        if (isDarkTint) {
          g.addColorStop(0.0, isPaper ? 'rgba(54, 42, 30, 0.86)' : 'rgba(18, 30, 48, 0.88)');
          g.addColorStop(1.0, isPaper ? 'rgba(34, 26, 18, 0.94)' : 'rgba(12, 22, 38, 0.95)');
        } else if (isPaper) {
          // Harmonize vellum glass plates in warm cream-ivory rather than cold cyan!
          g.addColorStop(0.0, rgba('#fffdf7', Math.min(0.92, fa * 1.48)));
          g.addColorStop(0.50, rgba('#f5ecdc', Math.min(0.84, fa * 1.12)));
          g.addColorStop(1.0, rgba('#e8dac2', Math.min(0.90, fa * 1.28)));
        } else {
          g.addColorStop(0.0, rgba(glassBase, Math.min(0.90, fa * 1.45)));
          g.addColorStop(0.45, rgba(tone(glassBase, col, 0.12), fa * 0.65));
          g.addColorStop(1.0, rgba(tone(glassBase, col, 0.20), Math.min(0.86, fa * 1.15)));
        }
      } else {
        g.addColorStop(0.0, rgba(tone(col, '#fffaf0', 0.55), fa * 1.35));
        g.addColorStop(0.32, rgba(col, fa * 0.30));
        g.addColorStop(0.72, rgba(tone(base, col, 0.35), fa * 0.55));
        g.addColorStop(1.0, rgba(col, fa * 1.05));
      }
      ctx.fillStyle = g; ctx.fill();
      ctx.save(); ctx.clip();
      ctx.globalCompositeOperation = 'overlay'; ctx.fillStyle = crystalFrostPat; ctx.fillRect(-3.0, -3.0, 6, 6);
      if (sheen) {
        ctx.globalCompositeOperation = isLight ? 'source-over' : 'screen';
        const sg = ctx.createLinearGradient(bx0 - 0.1, by0 - 0.1, bx1 + 0.1, by1 + 0.1);
        sg.addColorStop(0.00, 'rgba(255,255,255,0)'); sg.addColorStop(0.20, isLight ? 'rgba(255,255,255,0.42)' : 'rgba(255,255,255,0.22)');
        sg.addColorStop(0.25, 'rgba(255,255,255,0.03)'); sg.addColorStop(0.32, isLight ? 'rgba(255,255,255,0.18)' : 'rgba(255,255,255,0.09)');
        sg.addColorStop(0.35, 'rgba(255,255,255,0)');
        ctx.fillStyle = sg; ctx.fillRect(-3.0, -3.0, 6, 6);
      }
      ctx.restore();
      if (edgeW > 0) {
        ctx.beginPath(); pathFn(ctx);
        ctx.strokeStyle = rgba(edgeCol || (isLight ? tone(col, T.gridCol, 0.45) : tone(col, '#fffaf0', 0.6)), isLight ? 0.72 : 0.85);
        ctx.lineWidth = edgeW; ctx.lineJoin = 'round'; ctx.lineCap = 'round'; ctx.stroke();
      }
    } else if (mat === 'holo') {
      ctx.save();
      ctx.globalCompositeOperation = isLight ? 'source-over' : 'screen';
      ctx.beginPath(); pathFn(ctx);
      ctx.fillStyle = rgba(col, (fillAlpha !== null ? fillAlpha : 0.25) * (isLight ? 0.5 : 1));
      ctx.fill();
      ctx.save(); ctx.clip(); ctx.fillStyle = holoScanPat; ctx.fillRect(-3.0, -3.0, 6, 6); ctx.restore();
      if (edgeW > 0) { ctx.strokeStyle = rgba(edgeCol || col, 0.82); ctx.lineWidth = edgeW; ctx.stroke(); }
      ctx.restore();
    } else if (edgeW > 0) {
      ctx.beginPath(); pathFn(ctx);
      if (glowR > 0 && !isLight) { ctx.shadowColor = col; ctx.shadowBlur = glowR * unit; }
      ctx.strokeStyle = rgba(col, 0.95); ctx.lineWidth = edgeW; ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.stroke();
    }
    ctx.restore();
  }

  function roundBox(x, y, w, h, r, mat, col, opts = {}) {
    if (!finite(x,y,w,h)) return;
    w = Math.abs(w); h = Math.abs(h);
    if (w < 1e-4 || h < 1e-4) return;
    r = Number.isFinite(r) ? Math.max(0, Math.min(r, w/2, h/2)) : 0;
    renderShape((c) => c.roundRect(x - w / 2, y - h / 2, w, h, r), mat, col,
      { bounds: [x - w / 2, y - h / 2, x + w / 2, y + h / 2], ...opts });
  }
  function circle(x, y, r, mat, col, opts = {}) {
    if (!finite(x,y,r) || r <= 1e-4) return;
    renderShape((c) => c.arc(x, y, r, 0, tau), mat, col, { bounds: [x - r, y - r, x + r, y + r], ...opts });
  }
  function line(x1, y1, x2, y2, col, w = 0.0034, alpha = 1, glowR = 0.012) {
    if (!finite(x1,y1,x2,y2)) return;
    renderShape((c) => { c.moveTo(x1, y1); c.lineTo(x2, y2); }, 'hairline', col, { alpha, edgeW: w, glowR });
  }
  function poly(pts, mat, col, opts = {}) {
    if (!Array.isArray(pts) || !pts.length || !pts.every(pt=>Array.isArray(pt) && finite(pt[0],pt[1]))) return;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const [px, py] of pts) { if (px < x0) x0 = px; if (py < y0) y0 = py; if (px > x1) x1 = px; if (py > y1) y1 = py; }
    renderShape((c) => {
      c.moveTo(pts[0][0], pts[0][1]);
      for (let i = 1; i < pts.length; i++) c.lineTo(pts[i][0], pts[i][1]);
      if (opts.close !== false) c.closePath();
    }, mat, col, { bounds: [x0, y0, x1, y1], ...opts });
  }

  function drawEtchedLabel(x, y, text, opts = {}) {
    const { col = brightInk, sizeU = 0.044, alpha = 1, align = 'center', weight = 600, maxWidthU = 0, serif = true, onDark = false } = opts;
    const a = clamp(alpha);
    if (a <= 0.008 || !text) return;
    ctx.save(); ctx.translate(x, y); ctx.scale(1 / unit, 1 / unit);
    let px = Math.round(clamp(sizeU * unit, 10, 200));
    const fam = serif ? '"Songti SC","Songti TC","STSong",serif' : '"PingFang SC","PingFang TC",sans-serif';
    ctx.font = `${weight} ${px}px ${fam}`;
    if (maxWidthU > 0) {
      const maxPx = maxWidthU * unit;
      while (px > 14 && ctx.measureText(text).width > maxPx) { px -= 1; ctx.font = `${weight} ${px}px ${fam}`; }
    }
    ctx.textAlign = align; ctx.textBaseline = 'middle'; ctx.globalAlpha *= a;
    if (!isLight || onDark) {
      ctx.shadowColor = 'rgba(2, 6, 14, 0.90)'; ctx.shadowBlur = 7; ctx.shadowOffsetY = 1.5;
    } else {
      ctx.shadowColor = 'rgba(255, 255, 255, 0.55)'; ctx.shadowBlur = 3; ctx.shadowOffsetY = 1;
    }
    ctx.fillStyle = onDark ? T.labelOnDark : col;
    ctx.fillText(text, 0, 0);
    ctx.restore();
  }

  function drawMicroIcon(x, y, r, kind, col, alpha = 1) {
    ctx.save(); ctx.translate(x, y); ctx.globalAlpha *= clamp(alpha);
    const w = 0.0040;
    const drawCol = isLight ? '#fffaf0' : col; // Icon sits inside dark recessed jewel bay -> crisp high contrast in ALL worlds!
    const hiGold = isLight ? '#ffd685' : brightGold;
    if (kind === 'stack') {
      for (let i = -1; i <= 1; i++) {
        const dy = i * r * 0.44;
        poly([[0, dy - r * 0.28], [r * 0.85, dy], [0, dy + r * 0.28], [-r * 0.85, dy]], 'glass', drawCol, { edgeW: w * 0.85, fillAlpha: i === -1 ? 0.36 : 0.16, sheen: false });
      }
    } else if (kind === 'dial') {
      arcStroke(0, r * 0.15, r * 0.82, Math.PI * 1.1, Math.PI * 1.9, drawCol, w, 0.92);
      const na = Math.PI * 1.66 + Math.sin(time * 4) * 0.14;
      line(0, r * 0.15, Math.cos(na) * r * 0.66, r * 0.15 + Math.sin(na) * r * 0.66, hiGold, w * 1.15, 0.96, 0.01);
      circle(0, r * 0.15, r * 0.14, 'goldMetal', hiGold, { edgeW: 0.0018, shadow: false });
    } else if (kind === 'memory') {
      for (let row = 0; row < 2; row++) for (let colIdx = 0; colIdx < 3; colIdx++) {
        roundBox((colIdx - 1) * r * 0.56, (row - 0.5) * r * 0.56, r * 0.40, r * 0.38, r * 0.08, colIdx < 2 ? 'goldMetal' : 'glass', colIdx < 2 ? hiGold : drawCol, { edgeW: 0.002, shadow: false, sheen: false });
      }
    } else if (kind === 'bolt') {
      poly([[r * 0.12, -r * 0.85], [-r * 0.45, r * 0.06], [r * 0.05, r * 0.06], [-r * 0.14, r * 0.85], [r * 0.48, -r * 0.08], [-r * 0.02, -r * 0.08]], 'goldMetal', hiGold, { edgeW: 0.0022, shadow: false });
    } else if (kind === 'pulse') {
      const pts = [[-r * 0.88, 0], [-r * 0.42, 0], [-r * 0.22, -r * 0.58], [0, r * 0.48], [r * 0.22, -r * 0.28], [r * 0.42, 0], [r * 0.88, 0]];
      renderShape((c) => { c.moveTo(pts[0][0], pts[0][1]); for (let i = 1; i < pts.length; i++) c.lineTo(pts[i][0], pts[i][1]); }, 'hairline', drawCol, { edgeW: w * 1.15, glowR: 0.014 });
    }
    ctx.restore();
  }

  const blocks = Object.freeze({
    chassis(x, y, w, h, opts = {}) {
      if (!finite(x,y,w,h) || Math.min(Math.abs(w),Math.abs(h)) < 1e-4) return;
      w = Math.abs(w); h = Math.abs(h);
      const { r = 0.036, col = brightCyan, alpha = 1, rivets = true, recess = true, mat = 'metal' } = opts;
      if (clamp(alpha) <= 0.005) return;
      roundBox(x, y, w, h, r, mat, col, { alpha, edgeW: 0.0038 });
      if (recess) {
        const pad = Math.min(w, h) * 0.075;
        roundBox(x, y, Math.max(0.004, w - pad * 2), Math.max(0.004, h - pad * 2), Math.max(0.012, r * 0.65), 'glass', isLight ? tone(base, col, 0.08) : tone(base, col, 0.22), { alpha: alpha * 0.88, fillAlpha: isLight ? 0.35 : 0.55, edgeW: 0.0022, sheen: false });
      }
      if (rivets) {
        const ox = w / 2 - 0.026, oy = h / 2 - 0.026;
        for (const [sx, sy] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) { ctx.save(); ctx.globalAlpha *= clamp(alpha); rivet(x + sx * ox, y + sy * oy, 0.0075, col); ctx.restore(); }
      }
    },
    glassPlate(x, y, w, h, opts = {}) {
      if (!finite(x,y,w,h) || Math.min(Math.abs(w),Math.abs(h)) < 1e-4) return;
      w = Math.abs(w); h = Math.abs(h);
      const { label = '', col = brightCyan, accentCol = brightGold, alpha = 1, header = true, r = 0.024 } = opts;
      if (clamp(alpha) <= 0.005) return;
      roundBox(x, y, w, h, r, 'glass', col, { alpha, fillAlpha: isLight ? 0.82 : 0.26, edgeW: isLight ? 0.0042 : 0.0034 });
      if (header) roundBox(x, y - h / 2 + h * 0.22, w * 0.90, h * 0.20, 0.010, 'goldMetal', accentCol, { alpha: alpha * 0.95, edgeW: 0.002, shadow: false });
      if (label) drawEtchedLabel(x, y - h / 2 + h * 0.22, label, { col: T.labelOnGold, sizeU: Math.min(0.044, h * 0.16), alpha, weight: 700, maxWidthU: w * 0.84, serif: false, onDark: isPaper });
      const bars = countOf(opts.bars, 3, 0, 64);
      const startY = y - h / 2 + h * (header ? 0.49 : 0.26), stepY = (h * (header ? 0.42 : 0.56)) / Math.max(1, bars);
      for (let i = 0; i < bars; i++) {
        const bw = w * (i === bars - 1 ? 0.54 : 0.78 - (i % 2) * 0.10);
        roundBox(x - w * 0.40 + bw / 2, startY + i * stepY, bw, Math.max(0.011, stepY * 0.28), 0.006, 'holo', col, { alpha: alpha * (isLight ? 0.65 : 0.55), edgeW: 0.0016, fillAlpha: 0.22 });
      }
    },
    checkSlot(x, y, w, h, label, activeU = 0, opts = {}) {
      if (!finite(x,y,w,h) || Math.min(Math.abs(w),Math.abs(h)) < 1e-4) return;
      w = Math.abs(w); h = Math.abs(h);
      const { icon = 'stack', col = brightCyan, accentCol = brightGold, alpha = 1 } = opts;
      if (clamp(alpha) <= 0.005) return;
      const act = clamp(activeU);
      const frameCol = act > 0.1 ? tone(col, accentCol, act * 0.35) : col;
      roundBox(x, y, w, h, h * 0.24, 'metal', frameCol, { alpha, edgeW: 0.0032 });
      roundBox(x + 0.01, y, Math.max(0.004, w - 0.028), Math.max(0.004, h - 0.024), h * 0.18, 'glass', frameCol, { alpha: alpha * (0.72 + act * 0.28), fillAlpha: isLight ? 0.45 : (0.16 + act * 0.10), edgeW: 0.0018, sheen: act > 0.3 });
      const ix = x - w / 2 + h * 0.54;
      circle(ix, y, h * 0.34, 'glass', base, { alpha, fillAlpha: 0.88, edgeCol: act > 0.45 ? accentCol : col, edgeW: 0.0028, sheen: false });
      if (act > 0.45) halo(ix, y, h * 0.42, h * 0.42, accentCol, 0.24 * act * alpha);
      drawMicroIcon(ix, y, h * 0.22, icon, act > 0.45 ? accentCol : col, alpha * (0.68 + 0.32 * act));
      drawEtchedLabel(ix + h * 0.48, y, label, { col: act > 0.3 ? brightInk : tone(brightInk, T.gridCol, 0.45), sizeU: Math.min(0.048, h * 0.40), alpha: alpha * (0.58 + 0.42 * act), align: 'left', weight: 700, maxWidthU: Math.max(0.004, w - h * 1.85) });
      const rx = x + w / 2 - h * 0.46;
      roundBox(rx, y, h * 0.52, h * 0.32, h * 0.14, 'glass', base, { alpha, fillAlpha: 0.78, edgeW: 0.002, sheen: false });
      const knobX = lerp(rx - h * 0.11, rx + h * 0.11, easeOut(act));
      circle(knobX, y, h * 0.115, act > 0.45 ? 'goldMetal' : 'metal', act > 0.45 ? accentCol : col, { alpha, edgeW: 0.0018, shadow: false });
      if (act > 0.45) halo(knobX, y, h * 0.34, h * 0.34, accentCol, 0.42 * act * alpha);
    },
    dashedFrame(x, y, w, h, col = warn, phase = 0, opts = {}) {
      if (!finite(x,y,w,h) || Math.min(Math.abs(w),Math.abs(h)) < 1e-4) return;
      w = Math.abs(w); h = Math.abs(h);
      const { alpha = 1, cornerLen = 0.085, label = '', gap = 0.18, labelSize = 0.048 } = opts;
      const a = clamp(alpha);
      if (a <= 0.008) return;
      ctx.save(); ctx.globalAlpha *= a;
      roundBox(x, y, w, h, 0.026, 'holo', col, { alpha: 0.28, fillAlpha: 0.14, edgeW: 0 });
      ctx.strokeStyle = rgba(col, 0.85); ctx.lineWidth = 0.0036; ctx.setLineDash([0.028, 0.022]); ctx.lineDashOffset = -phase * 0.14;
      ctx.beginPath();
      const x0 = x - w / 2, x1 = x + w / 2, y0 = y - h / 2, y1 = y + h / 2, gHalf = w * gap * 0.5;
      ctx.moveTo(x - gHalf, y0); ctx.lineTo(x0, y0); ctx.lineTo(x0, y1); ctx.lineTo(x1, y1); ctx.lineTo(x1, y0); ctx.lineTo(x + gHalf, y0);
      ctx.stroke(); ctx.setLineDash([]);
      ctx.strokeStyle = rgba(isLight ? col : tone(col, '#fffaf0', 0.5), 0.95); ctx.lineWidth = 0.0054;
      for (const [sx, sy] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) {
        const cx0 = x + sx * (w / 2), cy0 = y + sy * (h / 2);
        ctx.beginPath(); ctx.moveTo(cx0 - sx * cornerLen, cy0); ctx.lineTo(cx0, cy0); ctx.lineTo(cx0, cy0 - sy * cornerLen); ctx.stroke();
      }
      if (label) drawEtchedLabel(x, y, label, { col: isLight ? brightInk : tone(col, '#fffaf0', 0.72), sizeU: labelSize, alpha: 0.94 * a, weight: 700 });
      ctx.restore();
    },
    lockClamp(x, y, w, h, label, clampU = 1, opts = {}) {
      if (!finite(x,y,w,h) || Math.min(Math.abs(w),Math.abs(h)) < 1e-4) return;
      w = Math.abs(w); h = Math.abs(h);
      const { col = brightCyan, accentCol = brightGold, alpha = 1 } = opts;
      if (clamp(alpha) <= 0.005) return;
      const u = easeOut(clamp(clampU));
      roundBox(x, y, w * 0.68, h * 0.78, 0.020, 'glass', col, { alpha, fillAlpha: isLight ? 0.65 : 0.28, edgeW: 0.0032 });
      drawEtchedLabel(x, y, label, { col: brightInk, sizeU: Math.min(0.046, h * 0.36), alpha, weight: 700, maxWidthU: w * 0.62 });
      const jawW = w * 0.18, travel = (1 - u) * w * 0.24;
      for (const dir of [-1, 1]) {
        const jx = x + dir * (w * 0.34 + jawW * 0.42 + travel);
        roundBox(jx, y, jawW, h * 0.98, 0.016, 'goldMetal', accentCol, { alpha, edgeW: 0.0032 });
        roundBox(jx - dir * jawW * 0.38, y - h * 0.42, jawW * 0.56, h * 0.16, 0.006, 'goldMetal', accentCol, { alpha, edgeW: 0.002, shadow: false });
        roundBox(jx - dir * jawW * 0.38, y + h * 0.42, jawW * 0.56, h * 0.16, 0.006, 'goldMetal', accentCol, { alpha, edgeW: 0.002, shadow: false });
        ctx.save(); ctx.globalAlpha *= clamp(alpha); rivet(jx, y, 0.0072, accentCol); ctx.restore();
      }
    },
    loopTrack(cx0, cy0, rx, ry, totalLapsProgress, maxLaps = 3, opts = {}) {
      if (!finite(cx0,cy0,rx,ry,totalLapsProgress) || Math.min(rx,ry) <= 1e-4) return;
      maxLaps = countOf(maxLaps,3,1,64);
      const { col = brightCyan, accentCol = brightGold, alpha = 1 } = opts;
      const a = clamp(alpha);
      if (a <= 0.005) return;
      ctx.save(); ctx.globalAlpha *= a;
      renderShape((c) => c.ellipse(cx0, cy0, rx + 0.030, ry + 0.026, 0, 0, tau), 'metal', col, { bounds: [cx0 - rx, cy0 - ry, cx0 + rx, cy0 + ry], edgeW: 0.0034 });
      renderShape((c) => c.ellipse(cx0, cy0, Math.max(0.002, rx - 0.030), Math.max(0.002, ry - 0.026), 0, 0, tau), 'glass', base, { bounds: [cx0 - rx, cy0 - ry, cx0 + rx, cy0 + ry], fillAlpha: 0.90, edgeW: 0.0026, sheen: false });
      ctx.strokeStyle = rgba(col, 0.48); ctx.lineWidth = 0.0026;
      ctx.beginPath(); ctx.ellipse(cx0, cy0, rx, ry, 0, 0, tau); ctx.stroke();
      for (let i = 0; i < 36; i++) {
        const ang = (i / 36) * tau, major = i % 9 === 0, r0 = major ? 0.90 : 0.95, r1 = major ? 1.08 : 1.03;
        line(cx0 + Math.cos(ang) * rx * r0, cy0 + Math.sin(ang) * ry * r0, cx0 + Math.cos(ang) * rx * r1, cy0 + Math.sin(ang) * ry * r1, major ? accentCol : col, major ? 0.003 : 0.0016, major ? 0.78 : 0.35, 0);
      }
      for (const dir of [-1, 1]) {
        const gx = cx0 + dir * rx;
        roundBox(gx, cy0, 0.068, 0.092, 0.014, 'goldMetal', accentCol, { edgeW: 0.0026 });
        roundBox(gx, cy0, 0.028, 0.056, 0.008, 'glass', col, { fillAlpha: 0.42, edgeW: 0.0018, sheen: false });
      }
      const lp = Math.max(0, totalLapsProgress), headAng = -Math.PI / 2 + lp * tau;
      if (lp > 0.001) {
        ctx.save(); ctx.globalCompositeOperation = isLight ? 'source-over' : 'lighter';
        const tailSteps = 34, tailArc = Math.min(1.65, lp * tau);
        ctx.beginPath();
        for (let k = 0; k <= tailSteps; k++) {
          const ang = headAng - tailArc * (1 - k / tailSteps);
          const px = cx0 + Math.cos(ang) * rx, py = cy0 + Math.sin(ang) * ry;
          if (k === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
        }
        ctx.strokeStyle = rgba(isLight ? accentCol : col, isLight ? 0.36 : 0.34); ctx.lineWidth = isLight ? 0.022 : 0.020; ctx.lineCap = 'round'; ctx.stroke();
        ctx.strokeStyle = rgba(isLight ? accentCol : tone(accentCol, '#ffffff', 0.55), 0.96); ctx.lineWidth = isLight ? 0.0068 : 0.0054; ctx.stroke();
        ctx.restore();
        const hx = cx0 + Math.cos(headAng) * rx, hy = cy0 + Math.sin(headAng) * ry;
        if (isLight) {
          circle(hx, hy, 0.019, 'goldMetal', accentCol, { edgeW: 0.0022, shadow: false });
          spark(hx, hy, 0.072, accentCol, 0.92);
        } else {
          spark(hx, hy, 0.070, accentCol, 0.96);
        }
      }
      const doneLaps = Math.floor(lp + 0.02);
      for (let i = 0; i < maxLaps; i++) {
        const bx = cx0 + (i - (maxLaps - 1) / 2) * 0.076;
        const lit = i < doneLaps ? 1 : i === doneLaps ? clamp(lp - doneLaps) : 0;
        circle(bx, cy0, 0.020, lit > 0.85 ? 'goldMetal' : 'metal', lit > 0.85 ? accentCol : col, { edgeW: 0.0022, shadow: false });
      }
      ctx.restore();
    },
    scopeWindow(x, y, w, h, label, waveFn, reveal = 1, opts = {}) {
      if (!finite(x,y,w,h) || Math.min(Math.abs(w),Math.abs(h)) < 1e-4) return;
      w = Math.abs(w); h = Math.abs(h);
      if (typeof waveFn !== 'function') return;
      const { col = brightCyan, waveCol = brightGold, alpha = 1 } = opts;
      const a = clamp(alpha);
      if (a <= 0.008) return;
      const rev = clamp(reveal);
      roundBox(x, y, w, h, 0.022, 'metal', col, { alpha: a, edgeW: 0.0030 });
      const iw = Math.max(0.004,w - 0.028), ih = Math.max(0.004,h - 0.028);
      roundBox(x, y, iw, ih, 0.015, 'glass', base, { alpha: a, fillAlpha: 0.88, edgeW: 0.0018, sheen: true });
      ctx.save(); ctx.globalAlpha *= a;
      for (let gx = -2; gx <= 2; gx++) line(x + (gx / 3) * (iw / 2), y - ih / 2 + 0.01, x + (gx / 3) * (iw / 2), y + ih / 2 - 0.01, '#8ad8f8', 0.0012, 0.22 * a, 0);
      line(x - iw / 2 + 0.01, y + ih * 0.10, x + iw / 2 - 0.01, y + ih * 0.10, '#8ad8f8', 0.0015, 0.30 * a, 0);
      if (rev > 0.02) {
        const samples = 44, maxIdx = Math.max(2, Math.round(samples * rev));
        ctx.save(); ctx.globalCompositeOperation = 'lighter';
        ctx.beginPath();
        for (let i = 0; i <= maxIdx; i++) {
          const u = i / samples, px = x - iw * 0.44 + u * iw * 0.88, py = y + ih * 0.10 + clamp(waveFn(u), -1, 1) * ih * 0.28;
          if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
        }
        const traceCol = isLight ? (waveCol === brightGold ? '#ffd278' : '#7ae8c8') : waveCol;
        ctx.strokeStyle = rgba(traceCol, 0.34 * a); ctx.lineWidth = 0.014; ctx.lineCap = 'round'; ctx.stroke();
        ctx.strokeStyle = rgba(tone(traceCol, '#ffffff', 0.48), 0.96 * a); ctx.lineWidth = 0.0038; ctx.stroke();
        ctx.restore();
      }
      drawEtchedLabel(x - iw * 0.44, y - ih * 0.32, label, { col: '#ffffff', sizeU: 0.038, alpha: 0.94 * a, align: 'left', weight: 700, onDark: true });
      ctx.restore();
    },
    gear(cx0, cy0, r, teeth = 12, rot = 0, mat = 'metal', col = brightCyan, opts = {}) {
      if (!finite(cx0,cy0,r,rot) || r <= 1e-4) return;
      const { alpha = 1 } = opts;
      teeth = countOf(teeth, 12, 3, 64);
      const holeR = Math.max(0.001, Math.min(r, Number.isFinite(opts.holeR) ? opts.holeR : r * 0.36));
      if (clamp(alpha) <= 0.005) return;
      const pts = [], outerR = r * 1.12, rootR = r * 0.88;
      for (let i = 0; i < teeth; i++) {
        const a0 = rot + (i / teeth) * tau, step = tau / teeth;
        pts.push([cx0 + Math.cos(a0) * rootR, cy0 + Math.sin(a0) * rootR]);
        pts.push([cx0 + Math.cos(a0 + step * 0.16) * outerR, cy0 + Math.sin(a0 + step * 0.16) * outerR]);
        pts.push([cx0 + Math.cos(a0 + step * 0.46) * outerR, cy0 + Math.sin(a0 + step * 0.46) * outerR]);
        pts.push([cx0 + Math.cos(a0 + step * 0.62) * rootR, cy0 + Math.sin(a0 + step * 0.62) * rootR]);
      }
      poly(pts, mat, col, { alpha, edgeW: 0.0026 });
      circle(cx0, cy0, r * 0.62, 'glass', base, { alpha, fillAlpha: 0.62, edgeW: 0.002, sheen: false });
      circle(cx0, cy0, holeR, mat === 'goldMetal' ? 'metal' : 'goldMetal', mat === 'goldMetal' ? brightCyan : brightGold, { alpha, edgeW: 0.0024, shadow: false });
      ctx.save(); ctx.globalAlpha *= clamp(alpha); rivet(cx0, cy0, holeR * 0.38, col); ctx.restore();
    },
    miniServer(x, y, w, h, activeU = 1, opts = {}) {
      if (!finite(x,y,w,h) || Math.min(Math.abs(w),Math.abs(h)) < 1e-4) return;
      w = Math.abs(w); h = Math.abs(h);
      const { col = brightCyan, accentCol = brightGold, alpha = 1 } = opts;
      if (clamp(alpha) <= 0.005) return;
      const act = clamp(activeU);
      blocks.chassis(x, y, w, h, { col, alpha, r: 0.032, rivets: true, recess: true });
      for (let i = 0; i < 10; i++) {
        const px = x - w * 0.34 + (i / 9) * w * 0.68;
        roundBox(px, y - h * 0.52, 0.012, 0.032, 0.003, 'goldMetal', accentCol, { alpha, edgeW: 0.0014, shadow: false });
        roundBox(px, y + h * 0.52, 0.012, 0.032, 0.003, 'goldMetal', accentCol, { alpha, edgeW: 0.0014, shadow: false });
      }
      for (let i = 0; i < 7; i++) {
        roundBox(x, y - h * 0.28 + (i / 6) * h * 0.56, w * 0.68, h * 0.048, 0.006, 'metal', col, { alpha, edgeW: 0.0018, shadow: false });
      }
      const coreR = Math.min(w, h) * 0.20;
      roundBox(x, y, coreR * 2.1, coreR * 2.1, 0.022, 'goldMetal', accentCol, { alpha, edgeW: 0.0028 });
      roundBox(x, y, coreR * 1.35, coreR * 1.35, 0.014, 'glass', col, { alpha, fillAlpha: 0.42, edgeW: 0.002 });
      halo(x, y, coreR * 2.6, coreR * 2.6, act > 0.5 ? accentCol : col, (0.28 + 0.35 * act) * alpha);
      spark(x, y, coreR * 0.90, isLight ? accentCol : '#fffaf0', (0.45 + 0.5 * act) * alpha);
    },
    balanceScale(cx0, cy0, span, tiltRad = 0, reveal = 1, opts = {}) {
      if (!finite(cx0,cy0,span,tiltRad) || span <= 1e-4) return;
      const { col = brightCyan, accentCol = brightGold, alpha = 1 } = opts;
      if (clamp(alpha) <= 0.005) return;
      const rev = clamp(reveal);
      roundBox(cx0, cy0 + span * 0.28, span * 0.44, 0.036, 0.012, 'metal', col, { alpha, edgeW: 0.0028 });
      roundBox(cx0, cy0 + span * 0.06, 0.032, span * 0.44, 0.010, 'metal', col, { alpha, edgeW: 0.0024 });
      ctx.save(); ctx.translate(cx0, cy0 - span * 0.14); ctx.rotate(tiltRad);
      roundBox(0, 0, span * rev, 0.024, 0.008, 'goldMetal', accentCol, { alpha, edgeW: 0.0024 });
      ctx.restore();
      circle(cx0, cy0 - span * 0.14, 0.028, 'goldMetal', accentCol, { alpha, edgeW: 0.0024 });
      ctx.save(); ctx.globalAlpha *= clamp(alpha); rivet(cx0, cy0 - span * 0.14, 0.008, accentCol); ctx.restore();
      for (const dir of [-1, 1]) {
        const px = cx0 + Math.cos(tiltRad) * dir * (span * 0.46 * rev);
        const py = cy0 - span * 0.14 + Math.sin(tiltRad) * dir * (span * 0.46 * rev);
        const panY = py + span * 0.24;
        line(px, py, px - 0.065, panY, accentCol, 0.0024, 0.80 * alpha, 0);
        line(px, py, px + 0.065, panY, accentCol, 0.0024, 0.80 * alpha, 0);
        roundBox(px, panY + 0.012, 0.16, 0.026, 0.012, 'glass', col, { alpha, fillAlpha: isLight ? 0.62 : 0.34, edgeW: 0.0026 });
        if (rev > 0.5) roundBox(px, panY - 0.022, 0.068, 0.044, 0.009, dir < 0 ? 'metal' : 'goldMetal', dir < 0 ? col : accentCol, { alpha: alpha * rev, edgeW: 0.002, shadow: false });
      }
    },
    thresholdGate(cx0, cy0, w, h, scanPhase = 0, opts = {}) {
      if (!finite(cx0,cy0,w,h) || Math.min(Math.abs(w),Math.abs(h)) < 1e-4) return;
      w = Math.abs(w); h = Math.abs(h);
      const { col = brightCyan, accentCol = brightGold, alpha = 1 } = opts;
      if (clamp(alpha) <= 0.005) return;
      const pillarW = 0.064;
      for (const dir of [-1, 1]) {
        const px = cx0 + dir * (w / 2);
        roundBox(px, cy0, pillarW, h, 0.018, 'metal', col, { alpha, edgeW: 0.0034 });
        ctx.save(); ctx.globalAlpha *= clamp(alpha);
        for (let t = -4; t <= 4; t++) {
          const ty = cy0 + (t / 5) * (h * 0.40);
          line(px - dir * pillarW * 0.18, ty, px - dir * pillarW * 0.46, ty, accentCol, 0.0022, 0.72, 0);
        }
        rivet(px, cy0 - h * 0.43, 0.0075, col); rivet(px, cy0 + h * 0.43, 0.0075, col);
        ctx.restore();
      }
      roundBox(cx0, cy0 - h / 2, w + pillarW * 1.15, 0.056, 0.014, 'metal', col, { alpha, edgeW: 0.0032 });
      roundBox(cx0, cy0 + h / 2, w + pillarW * 1.15, 0.056, 0.014, 'metal', col, { alpha, edgeW: 0.0032 });
      roundBox(cx0, cy0, Math.max(0.004, w - pillarW * 0.9), Math.max(0.004, h - 0.058), 0.012, 'glass', col, { alpha: alpha * 0.92, fillAlpha: isLight ? 0.42 : 0.20, edgeW: 0.0032, sheen: true });
      const sy = cy0 + Math.sin(scanPhase) * (h * 0.38);
      halo(cx0, sy, w * 0.42, 0.048, col, 0.34 * alpha);
      line(cx0 - (w - pillarW) * 0.46, sy, cx0 + (w - pillarW) * 0.46, sy, isLight ? col : tone(col, '#fffaf0', 0.65), 0.0028, 0.82 * alpha, 0.014);
    },
  });

  function drawEditorialText({ title, subtitle, subColor = brightGold }) {
    ctx.save(); ctx.resetTransform();
    const x = portrait ? W * 0.5 : W * 0.058;
    ctx.textAlign = portrait ? 'center' : 'left'; ctx.textBaseline = 'middle';
    const tIn = easeOut(ramp(p, 0.0, 0.10)), sIn = easeOut(ramp(p, 0.03, 0.15)), barIn = easeOutExpo(ramp(p, 0.0, 0.14));
    const yBar = portrait ? H * 0.095 : H * 0.382, yTitle = portrait ? H * 0.145 : H * 0.458, ySub = portrait ? H * 0.210 : H * 0.548;
    const barW = (portrait ? 58 : 74) * barIn, barX = portrait ? x - barW / 2 : x;
    ctx.save(); ctx.globalAlpha = 0.95 * barIn;
    const bgGrad = ctx.createLinearGradient(barX, yBar, barX + barW, yBar);
    bgGrad.addColorStop(0, isLight ? subColor : brightInk); bgGrad.addColorStop(0.4, subColor); bgGrad.addColorStop(1, rgba(subColor, 0.12));
    if (!isLight) { ctx.shadowColor = subColor; ctx.shadowBlur = 10; }
    ctx.fillStyle = bgGrad; ctx.fillRect(barX, yBar - 1.5, barW, 3);
    ctx.restore();

    const maxW = portrait ? W * 0.86 : W * 0.255;
    let titlePx = Math.round(size * (portrait ? 0.072 : 0.058) * titleScale);
    ctx.save(); ctx.globalAlpha = custom ? 1 : tIn;
    const family = titleFamily || '"Songti SC","Songti TC","STSong",serif';
    for (; titlePx >= 32; titlePx -= 2) { ctx.font = `700 ${titlePx}px ${family}`; if (ctx.measureText(title).width <= maxW) break; }
    if (!isLight) { ctx.shadowColor = 'rgba(2, 6, 14, 0.96)'; ctx.shadowBlur = 22; ctx.shadowOffsetY = 4; }
    else { ctx.shadowColor = 'rgba(255, 255, 255, 0.65)'; ctx.shadowBlur = 4; ctx.shadowOffsetY = 1; }
    ctx.fillStyle = brightInk;
    ctx.fillText(title, x, yTitle + (1 - tIn) * 12, maxW); ctx.restore();

    let subPx = Math.round(size * (portrait ? 0.040 : 0.034));
    ctx.save(); ctx.globalAlpha = custom ? 1 : sIn;
    for (; subPx >= 20; subPx -= 2) { ctx.font = `600 ${subPx}px "Songti SC","Songti TC","PingFang SC",serif`; if (ctx.measureText(subtitle).width <= maxW) break; }
    if (!isLight) { ctx.shadowColor = 'rgba(2, 6, 14, 0.96)'; ctx.shadowBlur = 16; ctx.shadowOffsetY = 3; }
    ctx.fillStyle = custom ? brightInk : subColor;
    ctx.fillText(subtitle, x, ySub + (1 - sIn) * 10, maxW); ctx.restore();
    ctx.restore();
  }

  // Stage 3.0 coordinates are in world units. The only way in is an immutable
  // capability set. Frame budgets include every primitive, even inside a loop.
  const safeCol = (value, fallback=brightCyan) => validColor(value)?value:fallback
  const words = x => typeof x==='string' ? [...x.trim()].slice(0,16).join('') : ''
  let cost30=0, cameraUsed=false, boxes=[]
  const costOf = n=>{if((cost30+=n)>20000)throw Error('本帧图形过于复杂')}
  const pointOK = (x,y)=>finite(x,y)&&Math.abs(x)<=4&&Math.abs(y)<=4
  const num = (x,d,a,b)=>x===undefined?d:bounded(x,a,b,d)
  function lengths(paths){
    const seg=[]
    let total=0
    for(const sub of paths) {
      costOf(sub.length)
      for(let i=1;i<sub.length;i++){
        const [x,y]=sub[i-1],[u,v]=sub[i],length=Math.hypot(u-x,v-y)
        if(length>1e-6)seg.push({x,y,u,v,length,start:total,end:total+=length})
      }
    }
    return {seg,total}
  }
  const onSegment=(s,t)=>[lerp(s.x,s.u,t),lerp(s.y,s.v,t)]
  function svgPath(d,opts={}){
    const paths=path30(d),{seg,total}=lengths(paths)
    if(!total)return
    const lo=num(opts.trimStart,0,0,1)*total,hi=num(opts.trimEnd,1,0,1)*total
    if(hi<=lo)return
    const col=safeCol(opts.col||opts.stroke)
    ctx.save()
    ctx.globalAlpha*=num(opts.alpha,1,0,1)
    if(opts.shadow){ctx.shadowColor=rgba(brightInk,.19);ctx.shadowBlur=18;ctx.shadowOffsetY=9}
    if(opts.fill){
      const trace=c=>{for(const pts of paths){
        c.moveTo(...pts[0]);for(let i=1;i<pts.length;i++)c.lineTo(...pts[i]);c.closePath()
      }}
      if(['metal','glass','goldMetal'].includes(opts.fill)) {
        const all=paths.flat(), xs=all.map(q=>q[0]),ys=all.map(q=>q[1])
        renderShape(trace,opts.fill,col,{edgeW:0,shadow:!!opts.shadow,bounds:[Math.min(...xs),Math.min(...ys),Math.max(...xs),Math.max(...ys)]})
      } else {ctx.fillStyle=safeCol(opts.fill,col);ctx.beginPath();trace(ctx);ctx.fill()}
      ctx.shadowBlur=ctx.shadowOffsetY=0
    }
    ctx.beginPath()
    let lastX,lastY
    for(const s of seg){
      if(s.end<=lo||s.start>=hi)continue
      const [x,y]=onSegment(s,(lo-s.start)/s.length)
      if(x!==lastX||y!==lastY)ctx.moveTo(x,y)
      ;[lastX,lastY]=onSegment(s,(hi-s.start)/s.length)
      ctx.lineTo(lastX,lastY)
    }
    if(opts.gradient){
      const g=ctx.createLinearGradient(-.75,-.3,.75,.3)
      g.addColorStop(0,col);g.addColorStop(1,safeCol(opts.gradient,brightGold));ctx.strokeStyle=g
    } else ctx.strokeStyle=col
    ctx.lineWidth=num(opts.width??opts.edgeW,.009,.001,.12)
    ctx.lineCap='round';ctx.lineJoin='round';ctx.stroke();ctx.restore()
  }
  function camera({x=0,y=0,zoom=1,rot=0}={}){
    if(cameraUsed)return
    cameraUsed=true
    ctx.translate(clamp(x,-.1,.1),clamp(y,-.08,.08))
    ctx.rotate(clamp(rot,-.09,.09))
    const z=bounded(zoom,.84,1.13,1);ctx.scale(z,z)
  }
  function flowParticles(points,count,progress,opts={}){
    if(!finite(count,progress)||count<1)return
    const paths=typeof points==='string'?path30(points):[points]
    if(typeof points!=='string' && (!Array.isArray(points)||points.length>256||
      !points.every(v=>Array.isArray(v)&&pointOK(v[0],v[1]))))throw Error('无效粒子轨迹')
    const {seg,total}=lengths(paths)
    if(!total)return
    const n=countOf(count,8,1,80),col=safeCol(opts.col,brightGold)
    costOf(n*4)
    for(let i=0;i<n;i++){
      const z=(((progress+i/n)%1+1)%1)*total
      let a=0,b=seg.length-1
      while(a<b){const mid=(a+b)>>1;if(z>seg[mid].end)a=mid+1;else b=mid}
      const s=seg[a],[x,y]=onSegment(s,(z-s.start)/s.length)
      const r=num(opts.radius,.011,.002,.06)*(.75+.25*Math.sin(time*4+i))
      ctx.beginPath();ctx.arc(x,y,r,0,tau);ctx.fillStyle=col;ctx.fill()
      if(i%4===0)spark(x,y,r*2.2,col,.64)
    }
  }
  const font30='-apple-system,"PingFang SC",sans-serif'
  function type30(x,y,label,px,maxWidth,col=brightInk,weight=700,align='center',font=font30) {
    ctx.save()
    ctx.font=weight+' '+Math.round(px)+'px '+font
    ctx.textBaseline='middle'; ctx.textAlign=align;ctx.fillStyle=col
    ctx.fillText(label,x,y,maxWidth)
    ctx.restore()
  }
  function callout(x,y,targetX,targetY,label,revealU=1,opts={}){
    if(!pointOK(x,y)||!pointOK(targetX,targetY)||!words(label)||!(revealU>0))return
    costOf(120)
    const m=ctx.getTransform()
    const toScreen=(u,v)=>[m.a*u+m.c*v+m.e,m.b*u+m.d*v+m.f]
    const goal=toScreen(targetX,targetY),src=toScreen(x,y)
    const [left,up,width,height]=pane
    const val=words(label)
    if(boxes.some(b=>b.val===val))return
    ctx.save();ctx.resetTransform()
    const fs=portrait?40:34, h=fs*1.72
    ctx.font='650 '+fs+'px '+font30
    const w=Math.min(width*.58,ctx.measureText(val).width+fs*1.32)
    let bx=clamp(src[0],left+12+w/2,left+width-12-w/2),by
    const gap=h+10
    for(let n=0;n<22;n++){
      const testY=clamp(src[1]+Math.ceil(n/2)*(n%2?-gap:gap),up+h/2+10,up+height-h/2-10)
      if(boxes.every(b=>Math.abs(b.x-bx)*2>b.w+w+10||Math.abs(b.y-testY)>h+7)){by=testY;break}
    }
    if(by===undefined){ctx.restore();return}
    boxes.push({x:bx,y:by,w,val})
    const col=safeCol(opts.col,brightGold),u=clamp(revealU)
    const [a,b]=goal,dx=bx+(bx>=a?-w:w)/2
    ctx.globalAlpha*=easeOut(u)
    ctx.beginPath();ctx.moveTo(a,b);ctx.lineTo(dx+(a-dx)*.23,by);ctx.lineTo(dx,by)
    ctx.strokeStyle=col;ctx.lineWidth=3.4;ctx.lineJoin='round';ctx.stroke()
    ctx.beginPath();ctx.arc(a,b,7,0,tau);ctx.fillStyle=col;ctx.fill()
    ctx.beginPath();ctx.arc(a,b,15+6*Math.sin(time*5),0,tau);ctx.strokeStyle=rgba(col,.42);ctx.stroke()
    for(const b of boxes){
      ctx.beginPath();ctx.roundRect(b.x-b.w/2,b.y-h/2,b.w,h,11)
      ctx.fillStyle=brightInk;ctx.fill()
      type30(b.x,b.y,b.val,fs,b.w-fs*.7,base,650)
    }
    ctx.restore()
  }
  // Quantitative charts may only quote the title and spoken copy. An untrusted
  // scene cannot make its invented numbers valid by writing them into visual.
  const data30 = new Set()
  const digits30 = '零一二三四五六七八九'
  const spoken30 = (input.title+' '+lineText).replace(/，/g,';').normalize('NFKC').replace(/−/g,'-')
  const compound30=/(?:元|块钱?|圆)\s*[\d零〇一二两三四五六七八九]+\s*[角毛分]|(?:小时|分(?:钟)?)\s*[\d.零〇一二两三四五六七八九十百]+\s*[分秒]/.test(spoken30)
  for(const match of spoken30.matchAll(/[+-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?/g)){
    if(/[第每]\s*$/u.test(spoken30.slice(0,match.index)))continue
    data30.add(Number(match[0].replace(/,/g,'')))
  }
  for(const match of spoken30.matchAll(/[一二两三四五六七八九十百零]+(?=折|毫升|升|元|个|项|人|倍|年|月|条|度|次|台|秒|名|票|件|张|分|千米|公里|万|亿)/g)){
    if(/[第每]\s*$/u.test(spoken30.slice(0,match.index)))continue
    let sum=0,digit=0
    for(const ch of match[0]){
      if(ch==='百'||ch==='十'){sum+=(digit||1)*(ch==='百'?100:10);digit=0}
      else digit=digit*10+(ch==='两'?2:digits30.indexOf(ch))
    }
    data30.add(sum+digit)
  }
  function chart(kind,series,revealU=1,opts={}){
    if(!Array.isArray(series)||series.length<1||series.length>64||!['line','bar','ring','compare'].includes(kind))
      throw Error('无效图表类型或长度')
    const n=series.length,u=easeOut(revealU),col=safeCol(opts.col)
    const x=num(opts.x,0,-1,1),y=num(opts.y,0,-1,1),w=num(opts.w,1.5,.2,1.86),h=num(opts.h,.8,.1,1.3)
    costOf(100+n*12)
    if(series.every(v=>typeof v==='string'&&words(v))){
      if(n>6)throw Error('定性标签过多')
      // No made-up bar magnitudes for qualitative comparisons.
      series.forEach((v,i)=>drawEtchedLabel(x,y+h*((i+.5)/n-.5),words(v),{maxWidthU:w,sizeU:Math.min(.105,h/n*.72),serif:false,alpha:u}))
      return
    }
    const values=series.map(v=>typeof v==='number'?v:v?.value)
    if(compound30||!values.every(v=>Number.isFinite(v)&&Math.abs(v)<1e14&&data30.has(v)))throw Error('图表需要真实数值')
    const lo=Math.min(...values,0),hi=Math.max(...values,0),span=hi-lo||1
    const top=y-h/2,left=x-w/2
    const Y=v=>top+h*(hi-u*v)/span
    if(kind==='ring'){
      if(lo<0)throw Error('环图比例不能为负')
      const sum=values.reduce((a,b)=>a+b,0)
      if(!(sum>0))return
      let a=-tau/4
      values.forEach((v,i)=>{
        const b=a+tau*u*v/sum
        if(b>a)arcStroke(x,y,Math.min(w,h)*.44,a,b,[col,brightGold,mint,brightInk][i%4],.06,.94)
        a=b
      })
    } else if(kind==='compare') {
      if(n!==2)throw Error('双条对比需要两个数值')
      const zero=left-w*lo/span
      values.forEach((v,i)=>roundBox(zero+u*w*v/span/2,y+(i-.5)*h*.5,Math.abs(u*w*v/span),h*.28,.012,'glass',i?brightGold:col))
    } else {
      line(left,Y(0),left+w,Y(0),brightInk,.003,.45)
      values.forEach((v,i)=>{
        const a=left+w*(i+.5)/n,b=Y(v)
        if(kind==='bar')roundBox(a,(Y(0)+b)/2,w/n*.67,Math.abs(Y(0)-b),.01,'glass',i===n-1?brightGold:col)
        else {
          if(i)line(a-w/n,Y(values[i-1]),a,b,col,.01)
          circle(a,b,.018,'goldMetal',brightGold)
        }
      })
    }
  }
  function mediaLayer(opts={}){
    const img=input.image30
    if(!img||layout!=='media_overlay')return
    costOf(5000)
    ctx.save();ctx.resetTransform()
    const iw=img.naturalWidth,ih=img.naturalHeight
    const scale=Math.max(W/iw,H/ih)*num(opts.zoom,1.06+.08*p,1,1.4)
    const dw=scale*iw,dh=scale*ih
    ctx.drawImage(img,(W-dw)*(.5+num(opts.pan,.28*(p-.5),-.48,.48)),(H-dh)*.5,dw,dh)
    const alpha=num(opts.dim,.23,0,.9)
    const grad=ctx.createRadialGradient(W*.5,H*.5,size*.1,W*.5,H*.5,Math.max(W,H)*.59)
    grad.addColorStop(0,rgba(base,alpha));grad.addColorStop(1,rgba(base,clamp(alpha+num(opts.vignette,.38,0,.8))))
    ctx.fillStyle=grad;ctx.fillRect(0,0,W,H);ctx.restore()
  }
  // Editorial components. The input is always authored or extracted from this
  // shot. In particular, a percentage is never inferred from a non-numeric line.
  const cues30 = Array.isArray(input.cues)?input.cues.filter(v=>v?.word&&finite(v.frame)).slice(0,3):[]
  const labels30 = (input.labels?.length?input.labels:cues30.length>1?cues30.map(v=>v.word):
      lineText.split(/[，。；？！、；,\n]+/)).map(words).filter(Boolean).slice(0,5)
  const title30 = words(input.title)
  const line30 = lineText.trim().replace(/[。！？]+$/,'')
  // Preserve the direction of a difference even for hand-authored compact
  // numerals. An isolated price must never turn a saving into a total.
  const delta30=line30.match(/(多花|多付|少付|少花|节省|省下|省|相差|多出|差额为|增加|减少|增长|下降|上升|降低|提高)\s*(?=[0-9０-９零两一二三四五六七八九十百千万亿+−-])/)
  // No second number miner here: an empty planner metric may be deliberate
  // (two values, a rate, an ordinal or a comparison, including when revoiced).
  const rawMeasure30=input.metric&& !/[第每]\s*$/.test(line30.split(input.metric)[0])?input.metric:''
  const measure30 = delta30&&rawMeasure30&&/^[+−-]?[0-9０-９零一二三四五六七八九十百千万亿]/.test(rawMeasure30) ? delta30[1]+rawMeasure30 : rawMeasure30
  const hasMap=layout==='media_overlay'&&input.image30
  const label30 = x=>[...x].length>10?[...x].slice(0,9).join('')+'…':x
  const phrase30 = labels30.length?labels30:[title30]
  const all30 = (phrase30.length===1&&title30&&title30!==phrase30[0]?[title30,...phrase30]:phrase30)
  const number30=i=>String(i+1).padStart(2,'0')
  const z30 = [brightCyan,brightGold,mint,brightInk,brightCyan]
  let hot30=-1, beat30=0
  function plaque(x,y,text,w,px=.085,fg=brightInk,bg=base,opaque=true){
    const value=px>.15?text:label30(text)
    ctx.save();ctx.translate(x,y);ctx.scale(1/unit,1/unit)
    const fontSize=clamp(px*unit,30,152)
    ctx.font='700 '+Math.round(fontSize)+'px '+font30
    const width=Math.min(w*unit,ctx.measureText(value).width)
    if(opaque){
      ctx.fillStyle=bg;ctx.beginPath()
      ctx.roundRect(-width/2-fontSize*.39,-fontSize*.79,width+fontSize*.78,fontSize*1.58,fontSize*.24)
      ctx.fill()
    }
    type30(0,0,value,fontSize,w*unit,fg)
    ctx.restore()
  }
  function ticks30(x,y,r,n,start,end,col,phase=0){
    ctx.save();ctx.translate(x,y);ctx.rotate(phase)
    for(let i=0;i<n;i++){
      const a=lerp(start,end,i/n),co=Math.cos(a),si=Math.sin(a),k=r-(i%5===0?.054:.022)
      line(co*r,si*r,co*k,si*k,col,i%5===0?.004:.002,i%5===0?.75:.39,0)
    }
    ctx.restore()
  }
  function ribbon30(d,col,v){
    svgPath(d,{width:.033,col,alpha:.16})
    svgPath(d,{width:.008,col,trimEnd:v,gradient:true})
    flowParticles(d,9,time*.21,{col:brightGold,radius:.013})
  }
  function panel30(x,y,index,active,radius){
    const col=z30[index]
    ctx.save();ctx.translate(x,y)
    halo(0,0,radius*1.9,radius*1.9,col,.24+active*.4)
    circle(0,0,radius,'metal',col,{edgeW:.003})
    circle(0,0,radius*.88,'glass',col,{edgeW:.006,fillAlpha:.5})
    arcStroke(0,0,radius*1.075,time*.8+index,time*.8+index+tau*(.22+.62*active),col,.009,.85)
    ctx.beginPath();ctx.arc(0,0,radius*.69,0,tau);ctx.fillStyle=active>.5?brightInk:base;ctx.fill()
    drawEtchedLabel(0,0,number30(index),{sizeU:radius*.69,maxWidthU:radius,weight:740,serif:false,col:active>.5?base:brightInk})
    ctx.restore()
  }
  function layered30(items,hot,q){
    const n=Math.max(2,items.length)
    const A=input.focusIndex>=0&&Number.isInteger(input.focusIndex)?clamp(input.focusIndex,0,n-1):hot
    const gap=lerp(.094,1.0/Math.max(n-1,2),q)
    const lift=.015*Math.sin(time*1.9)-.035
    for(let i=n-1;i>=0;i--){
      const selected=i===A
      const y=(i-(n-1)/2)*gap+lift, x=-.28-(selected?.045:0)
      const col=z30[i]
      const thick=.056+(selected?.039:0)
      ctx.save();ctx.translate(x,y)
      const top=[[0,-.24],[.58,0],[0,.24],[-.58,0]]
      if(selected)halo(0,0,.87,.34,col,.63)
      const side=(u,v)=>[u,v,[v[0],v[1]+thick],[u[0],u[1]+thick]]
      poly(side(top[2],top[3]),'metal',col,{edgeW:.002})
      poly(side(top[1],top[2]),'goldMetal',col,{edgeW:.002})
      poly(top,selected?'goldMetal':'glass',col,{edgeW:selected?.006:.003,fillAlpha:.68})
      ctx.beginPath()
      top.forEach(([a,b],j)=>j?ctx.lineTo(a,b):ctx.moveTo(a,b))
      ctx.closePath();ctx.clip()
      ctx.fillStyle=rgba(col,selected?.66:.23);ctx.fillRect(-.6,-.25,1.2,.5)
      for(let j=-12;j<=12;j++){
        const a=.046*j
        line(a-.4,-.24,a+.55,.24,base,.003,.45,0)
        if(i%2===0)line(a+.4,-.24,a-.55,.24,base,.002,.41,0)
      }
      ctx.restore()
      if(items[i]){
        const start=x+.36, end=.46
        line(start,y-.05,end,y-.05,col,.005,q,0)
        circle(start,y-.05,.014,'goldMetal',col)
        if(q>.38)plaque(.728,y-.05,items[i],.471,.078,selected?base:brightInk,selected?brightInk:base)
      }
    }
  }
  // Local diagrams use only measurements and clauses taken from this line by
  // the host. The two bars share a zero, a denominator AND a reveal function.
  function ink30(x,y,val,w,h,col=brightInk,align='center',weight=680){
    ctx.save();ctx.translate(x,y);ctx.scale(1/unit,1/unit)
    type30(0,0,val,h*unit,w*unit,col,weight,align)
    ctx.restore()
  }
  function rule30(x,y,w,h,r,col,opacity=1){
    ctx.save();ctx.fillStyle=col;ctx.globalAlpha*=opacity
    ctx.beginPath();ctx.roundRect(x,y,w,h,Math.min(r,w/2,h/2));ctx.fill();ctx.restore()
  }
  function bars30(rows,q){
    const peak=Math.max(...rows.map(r=>r.value))
    const left=-.94,width=1.88
    for(let k=0;k<=8;k++){
      const x=left+width*k/8
      line(x,-.695,x,.662,brightInk,.002,k===0?.38:.12,0)
    }
    rows.forEach(({value,word,label},i)=>{
      const y=i*.726-.386
      const start=label.lastIndexOf(word)
      const name=label.slice(0,start)+label.slice(start+word.length)
      const col=i?brightGold:brightCyan
      // Keep a grammatical clause intact when a qualifier follows its number.
      if(label.endsWith(word)&&name){
        ink30(left,y-.128,name,1.05,.12,brightInk,'left')
        ink30(left+width,y-.136,word,.77,.166,col,'right',780)
      }else{
        ink30(left,y-.128,label,width,.135,brightInk,'left')
      }
      const w=width*q*(value/peak)
      rule30(left,y+.031,width,.175,.023,brightInk,.10)
      if(w>0){
        const g=ctx.createLinearGradient(left,0,left+width,0)
        g.addColorStop(0,tone(col,brightInk,.16));g.addColorStop(1,col)
        rule30(left,y+.031,w,.175,.023,g)
        rule30(left,y+.047,w,.012,.004,base,.32)
        rule30(left+w-.006,y+.012,.012,.213,.002,brightInk)
      }
    })
  }
  function arrow30(ax,ay,bx,by,col,u){
    const len=Math.hypot(bx-ax,by-ay)
    if(len<.01||u<=0)return
    ctx.save();ctx.translate(ax,ay);ctx.rotate(Math.atan2(by-ay,bx-ax))
    const l=len*clamp(u)
    line(0,0,l,0,col,.013,.88)
    ctx.beginPath();ctx.moveTo(l,0);ctx.lineTo(l-.06,.03);ctx.lineTo(l-.06,-.03)
    ctx.fillStyle=col;ctx.fill()
    ctx.restore()
  }
  function optics30(kind,q){
    const mirror=(x,y,angle,width)=>{
      ctx.save();ctx.translate(x,y);ctx.rotate(angle)
      roundBox(0,0,width,.055,.01,'metal',brightCyan)
      line(-width/2,0,width/2,0,brightCyan,.013,1)
      ctx.restore()
    }
    let pts
    if(kind==='periscope'){
      rule30(-.318,-.514,.636,1.028,.02,brightCyan,.12)
      for(const s of [-1,1])mirror(0,.353*s,Math.PI/4,.61)
      pts=[[-.96,-.353],[0,-.353],[0,.353],[.96,.353]]
    }else{
      const bend=kind==='refract'
      if(bend)rule30(-.975,0,1.95,.522,.01,brightCyan,.19)
      else mirror(0,.028,0,1.94)
      line(-.975,0,.975,0,brightCyan,.01)
      for(let i=-6;i<6;i++)line(0,i*.086,0,i*.086+.048,brightInk,.004,.52,0)
      pts=[[-.75,-.489],[0,0],bend?[.424,.489]:[.75,-.489]]
      arcStroke(0,0,.24,Math.atan2(-.489,-.75),-Math.PI/2,brightGold,.008)
      arcStroke(0,0,.24,bend?Math.atan2(.489,.424):-Math.PI/2,bend?Math.PI/2:Math.atan2(-.489,.75),brightGold,.008)
    }
    for(let i=1;i<pts.length;i++){
      const [x,y]=pts[i-1],[a,b]=pts[i],f=clamp(q*(pts.length-1)-(i-1))
      if(f<=0)continue
      arrow30(x,y,a,b,brightGold,f)
      const t=f*((time*1.05+.42*i)%1)
      spark(lerp(x,a,t),lerp(y,b,t),.045,brightGold,.9)
    }
  }
  function acoustic30(q){
    const phase=time*7.6, driver=.055*Math.sin(phase)
    // Compressions travel to the right. Individual particles only oscillate
    // about fixed rest positions. The loudspeaker is coupled to the first row.
    const receive=/鼓膜|耳膜|耳内|耳朵/.test(line30)
    const drum=/鼓面|敲鼓|鼓皮|打鼓/.test(line30)
    if(drum){
      roundBox(-.84,0,.32,.61,.03,'metal',brightGold)
      for(const y of [-.22,0,.22])line(-.96,y-.08,-.71,y+.08,brightCyan,.012)
      const u=.47+.14*(1-Math.sin(phase))
      line(-.94,-.54,-.76,-u+.16,brightGold,.027)
      circle(-.76,-u+.16,.056,'goldMetal',brightGold)
    }else if(!receive){
      poly([[-.94,-.1],[-.75,-.36],[-.75,.36],[-.94,.1]],'metal',brightCyan)
      roundBox(-.955,0,.14,.275,.028,'metal',brightGold)
    }
    if(drum||!receive)roundBox(-.67+driver,0,.048,.78,.02,'glass',brightCyan)
    if(receive){
      const shift=.047*Math.sin(phase-13.55)
      for(const z of [-1,1]){
        line(.42,z*.36,.87,z*.226,brightGold,.036)
        line(.87,z*.226,1.01,z*.226,brightGold,.036)
      }
      ctx.beginPath();ctx.moveTo(.87,-.22);ctx.quadraticCurveTo(.87+shift*2,0,.87,.22)
      ctx.strokeStyle=brightCyan;ctx.lineWidth=.032;ctx.stroke()
      ink30(.88,.49,/耳膜/.test(line30)?'耳膜':'鼓膜',.36,.092)
    }
    for(let k=0;k<(receive?26:30);k++){
      const s=k*.053,offset=.055*Math.sin(phase-s*10),x=-.574+s+offset
      const intensity=.54+.46*Math.cos(phase-s*10)
      for(let j=-4;j<=4;j++){
        const y=j*(.075+s*.018),r=.009+.006*intensity
        ctx.fillStyle=rgba(j===0?brightGold:brightCyan,q*(.45+.55*intensity))
        ctx.beginPath();ctx.arc(x,y,r,0,tau);ctx.fill()
      }
    }
    arrow30(-.56,-.51,receive?.79:.96,-.51,brightGold,q)
  }
  function sublime30(q){
    // Molecules leave an ordered solid directly, without a liquid layer.
    for(let i=0;i<15;i++){
      const x=.108*(i-7)
      for(let j=0;j<3;j++){
        const y=.22+j*.122
        if(j)line(x,y-.122,x,y,brightCyan,.006,.5)
        if(i)line(x-.108,y,x,y,brightCyan,.006,.5)
        circle(x,y,.037,'glass',brightCyan)
      }
      const u=(time*.48+.618*i)%1
      ctx.save();ctx.globalAlpha*=q*Math.min(1,(1-u)*6,u*12)
      circle(x+Math.cos(time*3+i)*.19*u,.22-.77*u,.028,'glass',brightGold)
      ctx.restore()
    }
  }
  function phase30(vapor,q){
    const y=.273+.014*Math.sin(time*2.1)
    rule30(-.935,y,1.87,.51-y,.035,brightCyan,.23)
    line(-.93,y,.93,y,brightCyan,.009)
    for(let j=0;j<2;j++)for(let i=0;i<19;i++){
      const x=(i-9)*.094+.012*Math.sin(i+j+time*3)
      circle(x,y+.06+j*.094,.029,'glass',brightCyan,{edgeW:.004,fillAlpha:.5})
    }
    for(let i=0;i<19;i++){
      const age=(.618*i+.56*time)%1, t=vapor?age:1-age
      const x=(i-9)*.085+.087*Math.sin(time*3+i)*t
      const h=y-.804*t
      ctx.save();ctx.globalAlpha*=q*Math.min(1,age*6,(1-age)*5)
      const r=vapor?.022:.017+.033*age
      circle(x,h,r,'glass',i%3?brightCyan:brightGold,{edgeW:.006,fillAlpha:.65})
      ctx.restore()
    }
    for(const x of [-.94,.94])arrow30(x,vapor?.12:-.46,x,vapor?-.46:.12,brightGold,q)
  }
  function parallel30(q){
    for(const d of [-1,1]){
      const y=d*.314
      line(-.62,0,-.62,y,brightCyan,.013);line(.62,0,.62,y,brightCyan,.013)
      line(-.62,y,.62,y,brightCyan,.013)
      roundBox(0,y,.37,.174,.025,'metal',brightGold)
      for(const x of [-.1,0,.1])line(x,y-.08,x,y+.08,brightInk,.022,.8,0)
      const path='M-.62 0 V'+y+' H-.19 M.19 '+y+' H.62 V0'
      flowParticles(path,9,time*.72,{col:brightGold,radius:.017})
    }
    arrow30(-1,0,-.62,0,brightGold,q);arrow30(.62,0,1,0,brightGold,q)
    for(const x of [-.62,.62])circle(x,0,.038,'goldMetal',brightGold)
  }
  function illustration30(kind,items,q){
    if(kind==='sound')acoustic30(q)
    else if(kind==='sublime')sublime30(q)
    else if(kind==='evaporate'||kind==='condense')phase30(kind==='evaporate',q)
    else if(kind==='parallel')parallel30(q)
    else optics30(kind,q)
    const rows=items.slice(0,2)
    rows.forEach((s,i)=>ink30(0,i?.694:-.694,s,1.91,.104))
  }
  function steps30(items,hot,q){
    const n=items.length
    // Rows share a spine so a long Chinese phrase is never cropped by the
    // narrow axis. In landscape a two-stage relation reads left to right.
    if(n===2&&!portrait&&items.every(s=>[...s].length<=7)){
      arrow30(-.155,0,.155,0,brightGold,q)
      for(const [i,label] of items.entries()){
        const x=i?.604:-.604,col=i?brightGold:brightCyan
        rule30(x-.377,-.36,.754,.72,.058,base,.91)
        rule30(x-.377,-.36,.754,.72,.058,col,.085)
        panel30(x,-.139,i,i===hot?1:0,.115)
        ink30(x,.125,label,.69,.100)
        rule30(x-.24,.27,.48*clamp(q*2-i),.015,.006,col)
      }
      return
    }
    const gap=Math.min(.615,1.29/Math.max(1,n-1))
    const top=-(n-1)*gap/2
    const x=-.792
    for(let i=0;i<n;i++){
      const y=top+i*gap,h=Math.min(.232,gap*.75)
      const col=z30[i],a=i===hot
      if(i)arrow30(x,y-gap+.113,x,y-.126,col,q)
      rule30(-.60,y-h/2,1.595,h,.036,base,.94)
      rule30(-.60,y-h/2,1.595,h,.036,col,a?.18:.055)
      rule30(-.60,y-h/2,.018,h,.006,col)
      circle(x,y,.102,'glass',col,{edgeW:.008,fillAlpha:.67})
      ink30(x,y,number30(i),.151,.075,brightInk)
      ink30(-.52,y,items[i],1.431,.107,brightInk,'left')
    }
  }
  function compare30(items,hot,q){
    const vertical=portrait
    const hh=vertical?.34:.61, hw=vertical?.9:.476
    for(let i=0;i<2;i++){
      const sign=i*2-1,col=z30[i]
      const x=vertical?0:sign*(.52+.06*(1-q)),y=vertical?sign*.393:0
      ctx.save();ctx.translate(x,y)
      roundBox(0,0,hw*2,hh*2,.064,'glass',col,{fillAlpha:.29,edgeW:.003,shadow:true})
      const radius=vertical?.231:.268
      const u=vertical?-.535:0,v=vertical?0:-.154
      halo(u,v,radius*1.8,radius*1.8,col,.45)
      ticks30(u,v,radius,56,0,tau,col,sign*time*.16)
      arcStroke(u,v,radius*.82,0,tau,col,.003,.6)
      arcStroke(u,v,radius*.82,time*.68,time*.68+q*tau*.31,col,.018,.92)
      plaque(u,v,number30(i),radius,.12,brightInk,base)
      const active=hot===i
      ink30(vertical?.28:0,vertical?0:.31,items[i],vertical?1.04:.845,.103,brightInk)
      if(i===1&&input.trend) {
        const h=input.trend==='up'?-1:1
        ctx.translate(u+.18,v-h*.15);ctx.scale(.15,h*.15)
        svgPath('M-.45 -.45 L.45 .45 H-.1 M.45 .45 V-.1',{width:.078,col,trimEnd:q})
      }
      ctx.restore()
    }
  }
  function timeline30(items,hot,q){
    const n=items.length,d=1.25/Math.max(1,n-1)
    const x=portrait?-.58:-.72
    const path='M'+x+' -.625 V.625'
    ribbon30(path,brightCyan,q)
    items.forEach((v,i)=>{
      const y=-.625+i*d,selected=hot===i,r=.073+.012*+selected
      ctx.save();ctx.translate(.12*(1-easeOut(3*p-i/n)),0)
      ctx.fillStyle=selected?brightInk:base;ctx.beginPath();ctx.arc(x,y,r,0,tau);ctx.fill()
      arcStroke(x,y,r,0,tau,z30[i],.008)
      drawEtchedLabel(x,y,number30(i),{sizeU:.06,weight:780,serif:false,col:selected?base:brightInk})
      line(x+r,y,x+.22,y,z30[i],.004,.75,0)
      ctx.translate(x+.26,y);ctx.scale(1/unit,1/unit)
      const fs=portrait?51:56
      ctx.font='700 '+fs+'px '+font30
      const w=Math.min(1.36*unit,ctx.measureText(v).width)
      ctx.fillStyle=selected?brightInk:base;ctx.beginPath();ctx.roundRect(-18,-fs*.78,w+36,fs*1.56,10);ctx.fill()
      type30(0,0,v,fs,w,selected?base:brightInk,670,'left')
      ctx.restore()
    })
  }
  function impact30(key,q){
    const r=.669
    ctx.save()
    ctx.rotate(.04*Math.sin(time))
    halo(0,0,1.4,.86,brightCyan,.27)
    ticks30(0,0,r,132,0,tau,brightInk,.055*time)
    const a=-.41*tau+.09*time
    const pct=key.match(/^([0-9]+(?:\.[0-9]+)?)[%％]$/)
    const span=pct&&Number(pct[1])<=100?Number(pct[1])/100:.23
    arcStroke(0,0,r-.08,0,tau,brightCyan,.007,.35)
    arcStroke(0,0,r-.08,a,a+q*tau*span,brightGold,.025,.95)
    const end=a+q*tau*span
    spark(Math.cos(end)*(r-.08),Math.sin(end)*(r-.08),.057,brightGold,1)
    ctx.restore()
    const z=1+beat30*.047
    ctx.save();ctx.scale(z,z);ctx.translate(0,.071*(1-q))
    const fs=measure30?.335:.192
    // Reveal the original figures unchanged. Rolling intermediate figures can
    // turn qualifiers, ranges and percentages into false claims in freeze-frames.
    plaque(0,0,key,portrait?1.64:1.96,fs,brightInk,base)
    ctx.restore()
    line(-.46,.265,-.46+.92*q,.265,brightGold,.016,.91)
    // Keep the subject and qualifier together, with no fabricated winner.
    const phrase=line30.split(/[，。；！？]/).find(s=>s.includes(key)&&s!==key&&[...s].length<=16)
    if(phrase)ink30(0,.435,phrase,.99,.105,brightInk,'center',690)
  }
  function focus30(items,hot,q){
    const key=items[hot]||items[0]
    halo(0,0,1.09,.83,brightCyan,.28)
    for(let i=0;i<5;i++){
      ctx.save();ctx.rotate((time*.28+i*tau/5))
      ctx.scale(1,.56+.16*Math.sin(i+time))
      arcStroke(0,0,.722+.026*i,0,tau,z30[i],.0028,.45)
      const a=time*.58+i*1.36
      circle(Math.cos(a)*(.722+.026*i),Math.sin(a)*(.722+.026*i),.031,'goldMetal',z30[i])
      ctx.restore()
    }
    circle(0,0,.446+.018*q,'glass',brightCyan,{edgeW:.0038,fillAlpha:.4})
    arcStroke(0,0,.465,-tau*.25,-tau*.25+tau*p,brightGold,.009,.92)
    plaque(0,0,key,1.36,.158)
  }
  // Title-only local openings get a single typeset question, not a ring
  // containing a duplicate fragment of the header, subtitle and cue.
  let drewQuestion30=false
  const opening30=modern&&!hasMap&&(layout!=='split_left'||portrait)&&input.start===0&&title30===lineText.trim()&&
          !input.explicitComponent&&!input.metric&&!input.observations?.length&&
          /[?？]$|为什么|为何|怎样|如何|怎么|哪家|多少|有多|是否/.test(title30)
  function question30(q){
    const subject=title30.replace(/[?？]$/,'')
    const col=brightGold
    const side=portrait?.675:.76
    const r=.31
    ctx.save();ctx.translate(0,-.32)
    halo(0,0,.79,.53,col,.36)
    const a=time*.24
    arcStroke(0,0,r,a,a+tau*.72*q,brightCyan,.009,.82)
    arcStroke(0,0,r+.032,Math.PI+a,Math.PI+a+tau*.53*q,col,.006,.87)
    ink30(0,.03,'?',.36,.44,brightInk,'center',780)
    spark(Math.cos(a)*r,Math.sin(a)*r,.044,col,.92)
    ctx.restore()
    const count=[...subject].length
    const size=Math.min(.213,1.97/Math.max(1,count))
    ink30(0,.30+.07*(1-q),subject,1.94,size,brightInk,'center',760)
    line(-side,.565,side,.565,brightInk,.003,.33,0)
    line(-side,.565,-side+2*side*p,.565,col,.012)
  }
  function semantic30(f,t,v){
    const q=easing30(v*2.6,easeOut)
    const items=all30
    const hot=hot30>=0?Math.min(hot30,items.length-1):Math.min(items.length-1,Math.floor(v*items.length))
    if(opening30){drewQuestion30=true;question30(q);return}
    if(hasMap){
      const cue=cues30[hot30]
      if(cue)callout(.64,-.48,.06,.02,cue.word,clamp((f+input.start-cue.frame+1)/7))
      else if(!cues30.length)callout(.64,-.48,.06,.02,items[0],q)
    }else if(input.observations?.length===2){
      bars30(input.observations,q)
    }else if(input.diagram){
      illustration30(input.diagram,phrase30,q)
    }else if(input.component==='dual_compare'&&items.length===2&&!input.metric){
      compare30(items,hot,q)
    }else if(input.component==='metric_impact'&&measure30){
      impact30(measure30,q)
    }else if(input.component==='layered_cutaway')layered30(items,hot,q)
    else if(input.component==='flow_journey'&&items.length>1)steps30(items,hot,q)
    else if(input.component==='dual_compare'&&items.length===2)compare30(items,hot,q)
    else if(input.component==='timeline_steps'&&items.length>1)timeline30(items,hot,q)
    else if(items.length>1&&input.component!=='concept_focus')steps30(items,hot,q)
    else focus30(items,hot,q)
  }
  function header30(){
    if(drewQuestion30)return
    ctx.save();ctx.resetTransform()
    const align=layout==='split_left'&&!portrait?'left':'center'
    const family=titleFamily||(isPaper?'"Songti SC",serif':font30)
    const title=title30||line30
    const q=easeOut(p*4)
    const d=(1-q)*15
    const split=layout==='split_left', paired=layout==='top_bottom'
    const x=align==='left'?W*.052:W*.5
    const inkWidth=align==='left'?W*.245:W*(portrait?.82:.77)
    const h=split?(portrait?.121:.423):paired?(portrait?.122:.13):.091
    const targetSize=(split?(portrait?80:71):paired?(portrait?81:92):(portrait?63:56))*titleScale
    const chars=[...title].length
    const targetRows=align==='left'?Math.min(3,Math.ceil(chars/8)):portrait?Math.min(2,Math.ceil(chars/12)):1
    const titleSize=Math.round(Math.min(targetSize,inkWidth/Math.ceil(chars/Math.max(1,targetRows)),portrait?83:96))||54
    const sub=paired||split
    const line=title===line30?'':line30
    const rows=(text,px,weight,fam,limit)=>{
      ctx.font=weight+' '+px+'px '+fam
      const out=[]
      let cur=''
      for(const ch of text){
        if(cur&&ctx.measureText(cur+ch).width>inkWidth&&!/[，。、％%！？,:：”]/.test(ch)){
          if(out.length===limit-1){cur=[...cur].slice(0,-1).join('')+'…';break}
          out.push(cur);cur=''
        }
        cur+=ch
      }
      if(cur)out.push(cur)
      return out
    }
    const head=rows(title,titleSize,740,family,align==='left'?3:portrait?2:1)
    if(head.length===2&&head[1].length<=2&&head[0].length>4){
      const chars=[...head.join('')],mid=Math.ceil(chars.length/2)
      head[0]=chars.slice(0,mid).join('');head[1]=chars.slice(mid).join('')
    }
    const titleStep=titleSize*1.18
    const first=H*h-(head.length-1)*titleStep*.5+d
    const last=first+(head.length-1)*titleStep
    const bodyPx=portrait?39:36
    const body=sub?rows(line,bodyPx,550,font30,align==='left'?4:portrait?2:1):[]
    const bodyStart=last+titleStep*.65+bodyPx
    const bottom=body.length?bodyStart+(body.length-1)*bodyPx*1.44+bodyPx:last+titleStep*.65
    const barY=first-titleStep*.69
    const grad=align==='left'?ctx.createLinearGradient(0,0,W*.367,0):ctx.createLinearGradient(0,0,0,bottom+76)
    grad.addColorStop(0,base);grad.addColorStop(align==='left'?.828:bottom/(bottom+76),base);grad.addColorStop(1,rgba(base,0))
    ctx.fillStyle=grad;ctx.fillRect(0,0,align==='left'?W*.37:W,align==='left'?H:bottom+78)
    const barWidth=59+q*58
    ctx.fillStyle=brightGold;ctx.fillRect(x-(align==='left'?0:barWidth/2),barY,barWidth,7)
    head.forEach((v,i)=>type30(x,first+i*titleStep,v,titleSize,inkWidth,brightInk,740,align,family))
    body.forEach((v,i)=>type30(x,bodyStart+i*bodyPx*1.44,v,bodyPx,inkWidth,brightInk,550,align))
    if(paired){
      const y=Math.min(pane[1],bottom+22)
      const pad=portrait?67:154
      ctx.fillStyle=rgba(brightInk,.3);ctx.fillRect(pad,y,W-pad*2,2)
      ctx.fillStyle=brightGold;ctx.fillRect(pad,y-1,(W-pad*2)*p,4)
    }
    const cue=cues30[hot30]
    if(cue&&!hasMap){
      const txt=cue.word
      ctx.font='650 39px '+font30
      const width=Math.min(W*.7,ctx.measureText(txt).width)+80
      const y=H*(portrait?.856:.872)+7*beat30
      const x0=split&&!portrait?cx:W/2
      ctx.fillStyle=brightInk;ctx.beginPath()
      ctx.roundRect(x0-width/2,y-35,width,70,35);ctx.fill()
      type30(x0,y,txt,39,width-48,base,650)
      ctx.fillStyle=brightGold;ctx.beginPath();ctx.arc(x0-width/2+19,y,5+2*beat30,0,tau);ctx.fill()
    }
    ctx.restore()
  }
  const kit = Object.freeze({
    semantic: semantic30, svgPath, camera, callout, chart, flowParticles, mediaLayer,
    W, H, unit, colors, base, ink: brightInk, accent: brightGold, aux: brightCyan, warn, mint, tau,
    titleScale, titleFamily, bodyOpacity: custom ? 1 : .79,
    ctx, clamp, smooth, easeOut, easeOutExpo, easeIn, easeInOut, spring, popScale, pulse, ramp, lerp,
    tone, rgba, setImpulse, setEnvState,
    halo, spark, arcStroke, orbitRing, bezierStream, rivet,
    renderShape, roundBox, circle, line, poly, drawEtchedLabel, drawEditorialText,
    blocks, ...blocks, lineText,
  });

  const userDraw = modern&&!input.source?semantic30:sceneFn(kit);

  // Keep the world's textured lighting under the reference colours. A separate
  // opaque base behind the type prevents haze or bokeh washing out the ink.
  let textBase;
  if (custom&&!modern) {
    textBase = ctx.createLinearGradient(0,0,portrait ? 0 : W,portrait ? H : 0);
    textBase.addColorStop(0, base);
    textBase.addColorStop(portrait ? .286 : .316, base);
    textBase.addColorStop(portrait ? .345 : .415, rgba(base,0));
  }

  // Compare a few downsampled on-screen foreground pixels against the same
  // exposure before drawing. Camera drift on an empty stage is not a subject.
  const sample = surface(160,90)
  const metrics={sampled:0,inside:0,outside:0}
  let lastDiff, visible=false,moving=false
  function pixels(){
    sample.drawImage(ctx.canvas,0,0,160,90)
    return sample.getImageData(0,0,160,90).data
  }
  function easing30(u,otherwise){
    if(input.easing==='easeOutExpo')return easeOutExpo(u)
    if(input.easing==='easeInOut')return easeInOut(u)
    if(input.easing==='linear')return clamp(u)
    return otherwise(u)
  }
  function drawSubframe(f) {
    time = f / 60;
    p = clamp(f / Math.max(1, frames - 1));
    camImpulseZoom = 0; camImpulseX = 0; camImpulseY = 0;
    envEnergy = 0; envAlert = 0; envWave = 0; envWaveCol = brightCyan; envCameraPanX = 0; envCameraPanY = 0;

    if (typeof userDraw.env === 'function') userDraw.env(p, time);
    if (typeof userDraw.impulse === 'function') userDraw.impulse(p, time);

    // Cache the expensive stage illumination when it is independent of time.
    if (userDraw.env || f === 0) {
      drawLivingWorld();

      if (!userDraw.env) back.drawImage(ctx.canvas,0,0);
    } else ctx.drawImage(back.canvas,0,0);

    cost30=0;cameraUsed=false;boxes=[]
    hot30=-1;beat30=0;drewQuestion30=false
    for(const [i,event] of cues30.entries()){
      const dt=f+input.start-event.frame
      if(dt>=0){hot30=i;beat30=Math.max(beat30,1-clamp(dt/15))}
    }
    if(hasMap)mediaLayer()
    ctx.save(); ctx.resetTransform()
    ctx.beginPath()
    if(hasMap)ctx.rect(0,0,W,H);else ctx.rect(...pane)
    ctx.clip()
    const authored=modern&&input.source
    if(authored)ctx.setTransform(unit,0,0,unit,cx,cy)
    else applyStageTransform(1)
    if(modern&&!authored){
      const into=input.enterStyle,out=input.exitStyle
      const start=into==='none'?0:1-easing30(f/15,easeOut)
      const end=out==='none'?0:easing30((f-frames+16)/15,smooth)
      const rise=into==='rise_fade'?start:0
      const settle=out==='soft_settle'?end:0
      const scale=1-rise*.045-(into==='scale_in'?start*.16:0)-settle*.025+.012*beat30
      ctx.translate((into==='slide_in'?-.105*start:0)+(out==='slide_out'?.105*end:0),
                    .076*rise+.024*settle)
      ctx.scale(scale,scale)
      ctx.globalAlpha*=clamp(1-(into==='fade'?.8:.25)*start-(out==='fade'?.8:.1)*end,.1,1)
    }
    const sampleNow = (f%10===0 || f===frames-1) && (!visible || (modern && !moving))
    const prior = sampleNow ? pixels() : null
    userDraw(f,time,p)
    if(prior) {
      const actual=pixels(),diff=new Int16Array(actual.length/4)
      let changed=0,inner=0,moved=0
      for(let j=0,k=0;j<prior.length;j+=4,k++){
        diff[k]=Math.abs(prior[j]-actual[j])+Math.abs(prior[j+1]-actual[j+1])+Math.abs(prior[j+2]-actual[j+2])
        if(diff[k]>12) {
          ++changed
          const x=((k%160)+.5)*W/160,y=(Math.floor(k/160)+.5)*H/90
          if(Math.abs(x-cx)<pane[2]*.425&&Math.abs(y-cy)<pane[3]*.425)++inner
        }
        if(lastDiff&&Math.abs(diff[k]-lastDiff[k])>9)++moved
      }
      metrics.sampled++;metrics.inside+=inner;metrics.outside+=changed-inner
      if(changed>=4&&(!modern||inner>=3))visible=true
      if(moved>=2)moving=true
      lastDiff=diff
    }
    if(f===frames-1){
      if(!visible && !hasMap)throw Error('未绘制可见主体或主体超出安全区')
      if(modern&&frames>=12&&!moving&&!hasMap)throw Error('主体没有动态变化')
    }
    ctx.restore()
    drawNearBokeh()
    if(modern)header30()
    else {
      if(custom){
        ctx.save();ctx.resetTransform();ctx.fillStyle=textBase;ctx.fillRect(0,0,W,H);ctx.restore()
      }
      if(typeof userDraw.text==='function')userDraw.text(p,time)
    }
  }

  // Crisp 60 Hz sampling. Drawing each frame once also preserves exact cue timing.
  window.frame22 = i => {
    drawSubframe(i)
    return ctx.canvas.toDataURL('image/jpeg',.93).split(',')[1]
  }
}

// The local fallback shares the scene's light, materials, and palette.
// Only show text from the supplied title and narration, never a forged quotation.
function quick22(k,spec) {
  const {ctx, W, H, aux, ink, accent} = k
  const line=spec.lineText.trim()
  const words=line.split(/[。！？；，、：!?\n]+|[.,](?![0-9])/).filter(Boolean)
  // Preserve decimals, signs, qualifiers and units. Never animate invented values.
  const number=line.match(/(?:预计|大约|不超过|超过|不到|约|至少|至多|近|[<>≈≥≤])?\s*[+−-]?[0-9０-９]+(?:[,，.．][0-9０-９]+)*(?:%|％|‰|亿元|亿美元|万元|美元|千瓦|微秒|毫秒|分钟|小时|兆瓦|秒|瓦|万|亿|倍|元|年|天|(?:G|T|M)?Hz|GB|TB)/)?.[0]?.trim()
  const quote=line.match(/[「“]([^」”]{2,42})[」”]/u)?.[1]
  const key=words.find(x=>/[\d%]/.test(x)&&x.length<=15) || words[0] || line
  const title=spec.title || key
  const hero=key===title && words.length>1 ? words[1] : key
  // An adjacent shot always changes the composition, even if the narration
  // changes topic midway through the sentence. Keep the visual palette fixed.
  const board=spec.board || 0
  const variant=(board+2)%3
  const focus=number||quote
  const short=txt=>[...txt].length>20?[...txt].slice(0,19).join('')+'…':txt
  function draw(frame,t,p) {
    const q=k.easeOut(p*2.5)
    const alpha=.65+.35*q
    k.halo(0,0,.92,.85,aux,.25)
    if(focus){
      const y=.08*(1-q)
      if(board===1) k.dashedFrame(0,y,1.79,1.01,aux,p)
      else if(board===2) k.chassis(0,y,1.79,1.01,{col:accent,alpha:.68})
      else k.roundBox(0,y,1.79,1.01,.063,'glass',aux,{edgeW:.0026,fillAlpha:.5})
      k.line(-.72,y+.29,.72,y+.29,aux,.0028,.28)
      k.line(-.72,y+.29,-.72+1.44*p,y+.29,accent,.007,1)
      k.circle(-.72+1.44*p,y+.29,.017,'goldMetal',accent)
      if(number) {
        k.drawEtchedLabel(0,y-.06,number,{sizeU:.235,maxWidthU:1.52,alpha,weight:700,serif:false})
      } else {
        const chars=[...quote]
        const rows=[]
        while(chars.length){
          let n=Math.ceil(chars.length/Math.ceil(chars.length/14))
          if(chars[n] && /[，。、；：！？,.!?]/.test(chars[n]))n++
          rows.push(chars.splice(0,n).join(''))
        }
        rows.forEach((row,i)=>k.drawEtchedLabel(0,y-.05+(i-(rows.length-1)/2)*.133,row,{sizeU:.093,maxWidthU:1.44,alpha,weight:650}))
        k.drawEtchedLabel(-.72,y-.34,'“',{sizeU:.17,col:accent})
      }
    } else if(/光.{0,9}(折射|水面|转弯)|折射|水里.{0,3}铅笔|空气进入水/.test(line+title)) {
      // Water-to-air light path below the critical angle, using Snell's law.
      const a=.37+.23*(.5-.5*Math.cos(t*1.46+spec.seed%4))
      const b=Math.asin(1.333*Math.sin(a))
      const mirror=board===1?-1:1
      const x=-mirror*.57*Math.tan(a), u=mirror*.50*Math.tan(b)
      const beam=(x1,y1,x2,y2,col)=>{
        k.line(x1,y1,x2,y2,col,.011,.98,.017)
        const z=(t*.66)%1
        k.circle(x1+(x2-x1)*z,y1+(y2-y1)*z,.023,'goldMetal',accent)
        const h=Math.atan2(y2-y1,x2-x1),X=x1+.56*(x2-x1),Y=y1+.56*(y2-y1)
        for(const j of [-.55,.55]) k.line(X,Y,X-.065*Math.cos(h+j),Y-.065*Math.sin(h+j),col,.009,1)
      }
      k.roundBox(0,.325,1.86,.65,.056,'glass',aux,{fillAlpha:.56,edgeW:.003})
      k.line(-.94,0,.94,0,aux,.008,.89)
      for(let j=-10;j<=10;j++)k.line(0,j*.067,0,j*.067+.028,ink,.003,.52)
      const reverse=/空气进入水/.test(line)
      if(reverse){beam(u,-.5,0,0,accent);beam(0,0,x,.57,aux)}
      else{beam(x,.57,0,0,aux);beam(0,0,u,-.5,accent)}
      k.circle(0,0,.02,'goldMetal',accent)
      if(board===2 || /偏离|方向|法线/.test(line)) {
        for(let j=0;j<10;j++)k.line(-x*j*.085,-.57*j*.085,-x*(j+.45)*.085,-.57*(j+.45)*.085,aux,.004,.58)
      }
      if(board===2) {
        // A stationary protractor makes the angles to the normal explicit.
        k.orbitRing(0,0,.57,ink,.85,{ticks:72,rotSpeed:0,alpha:.54,outerArcs:false})
        k.arcStroke(0,0,.25,-Math.PI/2,-Math.PI/2+b,accent,.014)
        k.arcStroke(0,0,.25, Math.PI/2, Math.PI/2+a,aux,.014)
        const angle=(theta,side,col)=>k.drawEtchedLabel(side*.4*Math.sin(theta/2),
          -side*.4*Math.cos(theta/2),Math.round(theta*180/Math.PI)+'°',
          {sizeU:.057,col,serif:false,weight:700})
        angle(a,-1,aux)
        angle(b,1,accent)
      }
      const label=(x,y,text)=>k.drawEtchedLabel(x,y,text,{sizeU:.074,col:ink,serif:false,weight:600})
      label(-mirror*.66,-.16,'空气');label(mirror*.67,.19,'水')
      label(0,-.76,'法线')
    } else if(variant===0) {
      k.orbitRing(0,0,.69,aux,.95,{rotSpeed:.27,ticks:60})
      k.gear(-.26,.12,.25,16,t*1.1,'metal',aux,{alpha})
      k.gear(.177,-.209,.197,13,-t*1.1*16/13,'goldMetal',accent,{alpha})
      k.gear(.25,.268,.247,16,t*1.1,'metal',aux,{alpha})
    } else if (variant===1) {
      k.loopTrack(0,-.08,.81,.48,.18+p*1.82,2,{alpha})
      k.bezierStream(-.44,.11,.44,-.25,aux,p,1,{nodeR:.024,headFlare:true})
    } else {
      k.dashedFrame(0,-.07,1.33,1.08,aux,p)
      k.miniServer(0,-.08,.84+.06*q,.68,p)
      k.orbitRing(0,-.08,.62,accent,.85,{rotSpeed:-.37,ticks:24})
    }
    if (!quote && hero!==title && hero!==focus && words.length>1 && focus) k.drawEtchedLabel(0,.74,short(hero),{sizeU:.074,maxWidthU:1.56,alpha,weight:650,serif:false})
  }
  draw.text=(p,t)=>{
    ctx.save(); ctx.resetTransform()
    const portrait=W<H
    const x=portrait?W*.5:W*.065, width=W*(portrait ? .83 : .238)
    function wrap(text,size,weight,count) {
      const family=weight===700 && k.titleFamily || '-apple-system, "PingFang SC", sans-serif'
      ctx.font=weight+' '+size+'px '+family
      let row='',rows=[]
      for(const ch of text){
        if(row && ctx.measureText(row+ch).width>width && !/[，。、；：！？%％,.!?”’》）】」…]/u.test(ch)){
          rows.push(row)
          if(rows.length===count){rows[count-1]=[...row].slice(0,-1).join('')+'…';return rows}
          row=''
        }
        row+=ch
      }
      if(row)rows.push(row)
      return rows
    }
    const h=wrap(title,Math.round((portrait?70:61)*k.titleScale),700,portrait?2:3)
    const step=Math.round((portrait?87:78)*k.titleScale)
    const y=(portrait?H*.147:H*.47)-(h.length-1)*step/2+(1-k.easeOut(p*6))*18
    const bar=53+65*k.easeOut(p*3)
    ctx.textAlign=portrait?'center':'left'
    ctx.fillStyle=aux;ctx.fillRect(portrait?x-bar/2:x,y-109,bar,7)
    ctx.fillStyle=ink; h.forEach((row,i)=>ctx.fillText(row,x,y+step*i,width))
    const yy=y+step*h.length
    ctx.fillStyle=ink;ctx.globalAlpha=k.bodyOpacity
    if(title!==line)wrap(line,portrait?39:32,500,portrait?3:4)
        .forEach((row,i)=>ctx.fillText(row,x,yy+(portrait?56:47)*i,width))
    const left=portrait?x-width/2:x, bottom=H*(portrait ? .826 : .847)
    ctx.globalAlpha=.16;ctx.fillRect(left,bottom,width,4)
    ctx.globalAlpha=1;ctx.fillStyle=accent;ctx.fillRect(left,bottom,width*p,4)
    ctx.restore()
  }
  return draw
}

export function install22(input, factory) {
  const {image30,source,...data}=input
  const pin=v=>{if(v&&typeof v==='object'){Object.values(v).forEach(pin);Object.freeze(v)}return v}
  const spec=pin({...data,line:input.lineText})
  stageV22({...input,sceneFn:raw=>{
    if(factory===quick22)return quick22(raw,spec)
    const {ctx,renderShape,...publicKit}=raw
    const draw=factory(Object.freeze(publicKit),spec)
    if(typeof draw!=='function')throw Error('createScene 必须返回 draw(frame,t,p)')
    const abridge=(text,n)=>[...text].length>n?[...text].slice(0,n-1).join('')+'…':text
    if(!draw.text)draw.text=()=>raw.drawEditorialText({title:abridge(input.title,11),subtitle:input.title===input.lineText?'':abridge(input.lineText,17)})
    return draw
  }})
}
