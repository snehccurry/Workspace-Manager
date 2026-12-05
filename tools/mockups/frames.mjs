// Original device and window frames drawn in HTML/CSS/SVG (no third-party frame images).
//
// Every frame is sized in `em`: place() sets the frame's `font-size` to width / 100, so a frame
// is always 100em wide and scales cleanly to any size. Screens are the app's own screenshots
// from docs/screenshots/ (served at /shots/<file>.png); the app icon is served at /icon.png.

const esc = (value) => String(value).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

const icons = {
  close: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="m5.5 5.5 9 9m0-9-9 9" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>',
  minimise: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5 10h10" stroke="currentColor" stroke-width="1.2"/></svg>',
  maximise: '<svg viewBox="0 0 20 20" aria-hidden="true"><rect x="5.5" y="5.5" width="9" height="9" rx="1.6" fill="none" stroke="currentColor" stroke-width="1.2"/></svg>',
  menu: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4.5 6h11M4.5 10h11M4.5 14h11" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>',
};

const appIcon = (cls = '') => `<img class="app-icon ${cls}" src="/icon.png" alt="">`;

/**
 * The screenshot inside a frame. `crop` ("w/h") fixes the screen's aspect ratio and shows the
 * top of a taller screenshot; otherwise the screen takes the screenshot's own aspect ratio.
 */
const screen = ({ src, crop }) => crop
  ? `<div class="crop" style="aspect-ratio:${crop}"><img class="shot" src="/shots/${esc(src)}.png" alt=""></div>`
  : `<img class="shot" src="/shots/${esc(src)}.png" alt="">`;

/** Windows 11-style window: title bar with the app icon, minimise / maximise / close. */
function windows(o) {
  const { theme = 'dark', title } = o;
  return `<div class="dev win windows theme-${theme}">
  <div class="ww-title">${appIcon()}<b>${esc(title)}</b><span class="ww-caps"><i>${icons.minimise}</i><i>${icons.maximise}</i><i class="ww-close">${icons.close}</i></span></div>
  <div class="screen">${screen(o)}</div>
</div>`;
}

/** macOS-style window: traffic lights and a centred title. */
function mac(o) {
  const { theme = 'dark', title } = o;
  return `<div class="dev win mac theme-${theme}">
  <div class="mw-title"><span class="mw-dots"><i></i><i></i><i></i></span><b>${esc(title)}</b><span></span></div>
  <div class="screen">${screen(o)}</div>
</div>`;
}

/** Linux (GNOME-style) window: header bar with a centred title and round buttons. */
function linux(o) {
  const { theme = 'dark', title } = o;
  return `<div class="dev win linux theme-${theme}">
  <div class="lw-head"><span class="lw-left">${appIcon()}</span><b>${esc(title)}</b><span class="lw-right"><i class="lw-flat">${icons.menu}</i><i class="lw-round">${icons.minimise}</i><i class="lw-round">${icons.maximise}</i><i class="lw-round">${icons.close}</i></span></div>
  <div class="screen">${screen(o)}</div>
</div>`;
}

/** Laptop: thin-bezel lid with a camera dot, aluminium deck with a thumb notch. */
function laptop(o) {
  const { finish = 'graphite' } = o;
  return `<div class="dev laptop finish-${finish}">
  <div class="lp-lid"><div class="lp-bezel"><i class="lp-cam"></i><div class="screen lp-screen">${screen(o)}<i class="glare"></i></div></div></div>
  <div class="lp-hinge"></div>
  <div class="lp-base"><i class="lp-notch"></i></div>
</div>`;
}

/** Desktop monitor: slim black bezel on a stand. */
function monitor(o) {
  return `<div class="dev monitor">
  <div class="mn-bezel"><div class="screen mn-screen">${screen(o)}<i class="glare"></i></div></div>
  <div class="mn-chin"></div><div class="mn-neck"></div><div class="mn-foot"></div>
</div>`;
}

/**
 * A rounded card holding part of a screenshot (floating panels are rendered on a desktop-like
 * backdrop; `clip: [x0, y0, x1, y1]` as fractions of the image picks the part to show, and
 * `size: [w, h]` is the image's pixel size, needed to keep the aspect ratio).
 */
function card(o) {
  const { src, clip = [0, 0, 1, 1], size = [1, 1], radius = 1.6, ring = true } = o;
  const [x0, y0, x1, y1] = clip;
  const cw = (x1 - x0) * size[0];
  const ch = (y1 - y0) * size[1];
  const imgW = 100 / (x1 - x0);
  const left = (-x0 / (x1 - x0)) * 100;
  const top = (-y0 * size[1] / cw) * 100;
  return `<div class="dev card${ring ? ' ring' : ''}" style="aspect-ratio:${cw.toFixed(1)}/${ch.toFixed(1)};border-radius:${radius}em"><img class="card-img" src="/shots/${esc(src)}.png" alt="" style="width:${imgW.toFixed(3)}%;margin-left:${left.toFixed(3)}%;margin-top:${top.toFixed(3)}%"></div>`;
}

export const frames = { windows, mac, linux, laptop, monitor, card };

/** Wrap a frame so it is `width` px wide at a given position, rotation and depth. */
export function place(kind, opts) {
  const { x, y, width, rotate = 0, anchor = 'center', z = 1, shadow = 'soft', style = '' } = opts;
  const draw = frames[kind];
  if (!draw) throw new Error(`Unknown frame "${kind}"`);
  const shift = anchor === 'top' ? 'translate(-50%,0)' : anchor === 'bottom' ? 'translate(-50%,-100%)' : 'translate(-50%,-50%)';
  return `<div class="placed shadow-${shadow}" style="left:${x}px;top:${y}px;width:${width}px;font-size:${(width / 100).toFixed(4)}px;z-index:${z};transform:${shift} rotate(${rotate}deg);${style}">${draw(opts)}</div>`;
}

// Waits for every image to decode and the fonts to load, then flags the page as ready.
export const READY_SCRIPT = `
(() => {
  const imgs = [...document.querySelectorAll('img')];
  return Promise.all(imgs.map((img) => img.complete && img.naturalWidth ? img.decode().catch(() => null) : new Promise((ok, fail) => { img.onload = ok; img.onerror = () => fail(new Error('Image failed: ' + img.src)); })))
    .then(() => document.fonts.ready)
    .then(() => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok))))
    .then(() => { window.__mockupReady = true; });
})()`;

export const FRAME_CSS = `
.placed{position:absolute}
.dev{position:relative;width:100em;font-family:'Inter',system-ui,sans-serif}
.dev svg{fill:none}
.dev img.shot{display:block;width:100%;height:auto}
.screen{position:relative;overflow:hidden}
.crop{position:relative;overflow:hidden}
.crop img.shot{position:absolute;left:0;top:0;width:100%;height:auto}
.glare{position:absolute;inset:0;pointer-events:none;background:linear-gradient(118deg,rgba(255,255,255,.10) 0%,rgba(255,255,255,.03) 26%,rgba(255,255,255,0) 42%)}
.app-icon{display:block;flex:none}

/* Shadows (in em so they scale with the frame) */
.shadow-soft .dev{filter:drop-shadow(0 2em 3em rgba(4,8,20,.42)) drop-shadow(0 .4em .8em rgba(4,8,20,.22))}
.shadow-deep .dev{filter:drop-shadow(0 3em 4.4em rgba(2,6,16,.6)) drop-shadow(0 .7em 1.2em rgba(2,6,16,.3))}
.shadow-none .dev{filter:none}

/* Desktop windows (shared) */
.win{overflow:hidden;background:#111}
.win .screen{background:#0e1015}

/* Windows 11 */
.windows{--title:#f3f3f3;--ink:#1b1b1f;border-radius:.62em;box-shadow:0 0 0 .07em rgba(0,0,0,.25)}
.windows.theme-dark{--title:#1f1f1f;--ink:#f3f3f3;box-shadow:0 0 0 .07em rgba(255,255,255,.12)}
.windows .ww-title{height:2.7em;display:flex;align-items:center;gap:.85em;padding-left:1.05em;background:var(--title);color:var(--ink)}
.windows .ww-title .app-icon{width:1.35em;height:1.35em;border-radius:.25em}
.windows .ww-title b{flex:1;font-size:1em;font-weight:400}
.windows .ww-caps{display:flex;height:100%}
.windows .ww-caps i{width:3.9em;display:grid;place-items:center}
.windows .ww-caps svg{width:1.15em;height:1.15em}

/* macOS */
.mac{--title:#ececec;--ink:#3a3a3c;border-radius:1em;box-shadow:0 0 0 .07em rgba(0,0,0,.22)}
.mac.theme-dark{--title:#2a2a2d;--ink:#d8d8dc;box-shadow:0 0 0 .07em rgba(255,255,255,.14)}
.mac .mw-title{height:2.6em;display:grid;grid-template-columns:1fr auto 1fr;align-items:center;padding:0 1.1em;background:var(--title);color:var(--ink)}
.mac .mw-title b{font-size:1em;font-weight:600}
.mac .mw-dots{display:flex;gap:.6em}
.mac .mw-dots i{width:1em;height:1em;border-radius:50%;background:#ff5f57;box-shadow:inset 0 0 0 .06em rgba(0,0,0,.14)}
.mac .mw-dots i:nth-child(2){background:#febc2e}.mac .mw-dots i:nth-child(3){background:#28c840}

/* Linux (GNOME-style) */
.linux{--head:#ebebed;--ink:#2e3436;--btn:rgba(0,0,0,.08);border-radius:1.05em;box-shadow:0 0 0 .07em rgba(0,0,0,.2)}
.linux.theme-dark{--head:#303032;--ink:#f2f2f2;--btn:rgba(255,255,255,.12);box-shadow:0 0 0 .07em rgba(255,255,255,.12)}
.linux .lw-head{height:3.4em;display:grid;grid-template-columns:1fr auto 1fr;align-items:center;padding:0 .9em;background:var(--head);color:var(--ink)}
.linux .lw-head b{font-size:1.05em;font-weight:700}
.linux .lw-head .app-icon{width:1.6em;height:1.6em;border-radius:.3em;margin-left:.4em}
.linux .lw-left,.linux .lw-right{display:flex;align-items:center;gap:.55em}
.linux .lw-right{justify-content:flex-end}
.linux .lw-flat{width:2.4em;height:2.2em;display:grid;place-items:center}
.linux .lw-flat svg{width:1.35em;height:1.35em}
.linux .lw-round{width:1.8em;height:1.8em;display:grid;place-items:center;border-radius:50%;background:var(--btn)}
.linux .lw-round svg{width:1.05em;height:1.05em}

/* Laptop */
.finish-silver{--rim:linear-gradient(135deg,#f4f5f7 0%,#c3c7cd 22%,#eef0f2 46%,#a9aeb5 70%,#e9ebee 100%)}
.finish-graphite{--rim:linear-gradient(135deg,#5b5d62 0%,#2a2b2f 25%,#55575c 50%,#1d1e21 75%,#47494e 100%)}
.laptop{padding-top:.1em}
.laptop .lp-lid{width:84em;margin:0 auto;border-radius:2.6em 2.6em .5em .5em;padding:.34em;background:var(--rim)}
.laptop .lp-bezel{position:relative;border-radius:2.3em 2.3em .3em .3em;padding:1.9em 1.45em 2.3em;background:#08090b;box-shadow:inset 0 0 .4em rgba(255,255,255,.06)}
.laptop .lp-cam{position:absolute;top:.66em;left:50%;width:.66em;height:.66em;margin-left:-.33em;border-radius:50%;background:radial-gradient(circle at 40% 38%,#33405f,#05060a 70%)}
.laptop .lp-screen{border-radius:.4em}
.laptop .lp-hinge{width:84em;height:.5em;margin:0 auto;background:linear-gradient(#56595f,#8e9298 40%,#3f4146)}
.laptop .lp-base{position:relative;height:2.4em;margin:0 auto;background:linear-gradient(180deg,#eef0f2 0%,#d3d6da 30%,#aeb2b8 72%,#80848a 100%);border-radius:.25em .25em 50% 50%/.25em .25em 100% 100%;box-shadow:inset 0 .12em 0 rgba(255,255,255,.75)}
.laptop .lp-notch{position:absolute;top:0;left:50%;width:15em;height:.8em;margin-left:-7.5em;border-radius:0 0 1.2em 1.2em;background:linear-gradient(180deg,#9b9fa5,#c7cace)}
.laptop.finish-graphite .lp-base{background:linear-gradient(180deg,#6b6e74 0%,#4a4c51 30%,#323438 72%,#1c1d20 100%);box-shadow:inset 0 .12em 0 rgba(255,255,255,.25)}
.laptop.finish-graphite .lp-notch{background:linear-gradient(180deg,#2a2b2e,#45474b)}
.laptop.finish-graphite .lp-hinge{background:linear-gradient(#202124,#3a3c40 40%,#151618)}

/* Monitor */
.monitor .mn-bezel{border-radius:1.1em;padding:.9em .9em 0;background:linear-gradient(180deg,#17181b,#0c0d0f);box-shadow:inset 0 0 0 .1em rgba(255,255,255,.07)}
.monitor .mn-screen{border-radius:.25em}
.monitor .mn-chin{height:2.2em;border-radius:0 0 1.1em 1.1em;background:linear-gradient(180deg,#0c0d0f,#1d1e22);margin-top:-.1em}
.monitor .mn-neck{width:12em;height:7em;margin:0 auto;background:linear-gradient(90deg,#8b8f96,#d9dce0 45%,#9da1a8);clip-path:polygon(14% 0,86% 0,100% 100%,0 100%)}
.monitor .mn-foot{width:32em;height:1.2em;margin:0 auto;border-radius:.6em .6em .3em .3em;background:linear-gradient(180deg,#e1e4e8,#9ea2a9)}

/* Card */
.card{overflow:hidden;background:#1b2030}
.card.ring{box-shadow:0 0 0 .12em rgba(255,255,255,.12)}
.card .card-img{display:block;height:auto}
`;
