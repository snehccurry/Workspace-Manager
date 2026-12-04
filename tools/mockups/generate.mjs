#!/usr/bin/env node
// Framed mockups for the README, made from the app's own screenshots.
//
//   cd tools/mockups && npm install          # once: puppeteer-core (uses your installed Chrome)
//   node tools/mockups/generate.mjs           # every scene -> docs/mockups/<NN>-<id>.webp (2x)
//   node tools/mockups/generate.mjs --only=hero,insights
//   node tools/mockups/generate.mjs --png     # also write lossless PNG masters to build/mockups/
//
// Reads docs/screenshots/*.png (made by tools/screenshots.py), draws them into the original
// frames in frames.mjs, composes the scenes in scenes.mjs and renders them with headless Chrome.
// Text uses the Inter fonts bundled with the app. Set CHROME_PATH if Chrome is somewhere unusual.
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer-core';
import { FRAME_CSS, READY_SCRIPT } from './frames.mjs';
import { SCENE_CSS } from './layout.mjs';
import { APP, scenes } from './scenes.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '../..');
const args = process.argv.slice(2);
const flag = (name) => args.find((a) => a.startsWith(`--${name}=`))?.split('=').slice(1).join('=');
const only = flag('only')?.split(',').filter(Boolean);
const masters = args.includes('--png');
const SCALE = 2;
const QUALITY = Number(flag('quality') ?? 84);

const shotsDir = path.join(root, 'docs', 'screenshots');
const outDir = path.join(root, 'docs', 'mockups');
const mastersDir = path.join(root, 'build', 'mockups');
const fontsDir = path.join(root, APP.fonts);
const iconFile = path.join(root, APP.icon);

const chromePath = process.env.CHROME_PATH || [
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
  `${process.env.LOCALAPPDATA ?? ''}/Google/Chrome/Application/chrome.exe`,
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  '/usr/bin/google-chrome', '/usr/bin/google-chrome-stable', '/usr/bin/chromium', '/usr/bin/chromium-browser',
].find((p) => p && fs.existsSync(p));

function fail(message) { console.error(`\nerror: ${message}\n`); process.exit(1); }

// --- Checks ------------------------------------------------------------------
if (!chromePath) fail('Chrome was not found. Set CHROME_PATH to a Chrome, Edge or Chromium executable.');
const selected = only ? scenes.filter((s) => only.includes(s.id)) : scenes;
if (only && selected.length !== only.length) fail(`Unknown scene id(s): ${only.filter((id) => !scenes.some((s) => s.id === id)).join(', ')}\nKnown: ${scenes.map((s) => s.id).join(', ')}`);
const needed = new Set(selected.flatMap((s) => [...s.html.matchAll(/src="\/shots\/([^"]+)\.png"/g)].map((m) => m[1])));
const missing = [...needed].filter((ref) => !fs.existsSync(path.join(shotsDir, `${ref}.png`)));
if (missing.length) fail(`Missing screenshots in docs/screenshots (run tools/screenshots.py first):\n  ${missing.map((m) => `${m}.png`).join('\n  ')}`);

// --- Local server: screenshots, fonts, icon and scene pages ----------------
const FONTS = [
  ['Inter', 400, 'Inter-Regular.otf'], ['Inter', 500, 'Inter-Medium.otf'], ['Inter', 600, 'Inter-SemiBold.otf'],
  ['Inter', 700, 'Inter-Bold.otf'], ['Inter Display', 400, 'InterDisplay-Regular.otf'], ['Inter Display', 600, 'InterDisplay-SemiBold.otf'],
];
const fontFaces = FONTS.map(([family, weight, file]) => `@font-face{font-family:'${family}';font-weight:${weight};font-style:normal;src:url(/fonts/${file}) format('opentype')}`).join('\n');

const scenePage = (scene) => `<!doctype html><html><head><meta charset="utf-8"><style>
${fontFaces}
html,body{margin:0;background:transparent}
.stage{position:relative;width:${scene.w}px;height:${scene.h}px;overflow:hidden}
${FRAME_CSS}
${SCENE_CSS}
${APP.css ?? ''}
${scene.css ?? ''}
</style></head><body><div class="stage">${scene.html}</div></body></html>`;

const inside = (dir, file) => path.resolve(file).startsWith(path.resolve(dir) + path.sep);

const server = http.createServer((req, res) => {
  const url = decodeURIComponent(new URL(req.url, 'http://x').pathname);
  const send = (status, type, body) => { res.writeHead(status, { 'Content-Type': type, 'Cache-Control': 'no-store' }); res.end(body); };
  if (url.startsWith('/scene/')) {
    const scene = scenes.find((s) => s.id === url.slice(7));
    return scene ? send(200, 'text/html; charset=utf-8', scenePage(scene)) : send(404, 'text/plain', 'no scene');
  }
  if (url === '/icon.png') return send(200, 'image/png', fs.readFileSync(iconFile));
  if (url.startsWith('/shots/')) {
    const file = path.join(shotsDir, url.slice(7));
    return inside(shotsDir, file) && fs.existsSync(file) ? send(200, 'image/png', fs.readFileSync(file)) : send(404, 'text/plain', 'missing');
  }
  if (url.startsWith('/fonts/')) {
    const file = path.join(fontsDir, url.slice(7));
    return inside(fontsDir, file) && fs.existsSync(file) ? send(200, 'font/otf', fs.readFileSync(file)) : send(404, 'text/plain', 'no font');
  }
  send(404, 'text/plain', 'not found');
});

// --- Render ------------------------------------------------------------------
const kb = (bytes) => `${Math.round(bytes / 1024)} KB`;
const fileName = (scene) => `${String(scenes.indexOf(scene) + 1).padStart(2, '0')}-${scene.id}`;

async function main() {
  await new Promise((ok) => server.listen(0, '127.0.0.1', ok));
  const origin = `http://127.0.0.1:${server.address().port}`;
  fs.mkdirSync(outDir, { recursive: true });
  if (masters) fs.mkdirSync(mastersDir, { recursive: true });
  if (!only) {
    // This generator owns docs/mockups: start clean so renamed scenes leave nothing behind.
    for (const f of fs.readdirSync(outDir)) if (/\.(webp|png)$/.test(f)) fs.rmSync(path.join(outDir, f));
  }

  const browser = await puppeteer.launch({
    executablePath: chromePath,
    headless: true,
    args: ['--hide-scrollbars', '--force-color-profile=srgb', '--font-render-hinting=none', '--disable-lcd-text'],
  });
  let total = 0;
  try {
    const page = await browser.newPage();
    const pageErrors = [];
    page.on('pageerror', (error) => pageErrors.push(error.message));
    for (const scene of selected) {
      await page.setViewport({ width: scene.w, height: scene.h, deviceScaleFactor: SCALE });
      await page.goto(`${origin}/scene/${scene.id}`, { waitUntil: 'load' });
      await page.evaluate(READY_SCRIPT);
      await page.waitForFunction('window.__mockupReady === true', { timeout: 20000 });
      if (pageErrors.length) throw new Error(`Scene ${scene.id}: ${pageErrors.join('; ')}`);
      const clip = { x: 0, y: 0, width: scene.w, height: scene.h };
      const webp = await page.screenshot({ type: 'webp', quality: scene.quality ?? QUALITY, clip });
      fs.writeFileSync(path.join(outDir, `${fileName(scene)}.webp`), webp);
      total += webp.length;
      let line = `docs/mockups/${fileName(scene)}.webp  ${scene.w * SCALE}x${scene.h * SCALE}  ${kb(webp.length)}`;
      if (masters) {
        const png = await page.screenshot({ type: 'png', clip });
        fs.writeFileSync(path.join(mastersDir, `${fileName(scene)}.png`), png);
        line += `  (+ build/mockups/${fileName(scene)}.png ${kb(png.length)})`;
      }
      console.log(line);
    }
  } finally {
    await browser.close();
    server.close();
  }
  console.log(`\n${selected.length} mockup(s), ${kb(total)} in docs/mockups`);
}

main().catch((error) => { console.error(error); server.close(); process.exit(1); });
