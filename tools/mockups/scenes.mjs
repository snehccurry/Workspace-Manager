// Workspace Manager mockup scenes (1600x1000 CSS px, rendered at 2x by generate.mjs).
//
// Screens are docs/screenshots/<name>.png, referenced by name without ".png". Every scene
// becomes docs/mockups/<NN>-<id>.webp, numbered in the order below.
import { place } from './frames.mjs';
import { backdrop, copy } from './layout.mjs';

export const APP = {
  name: 'Workspace Manager',
  icon: 'wsm/assets/icon.png',
  fonts: 'wsm/assets/fonts',
  css: '.copy{--accent:#4cc3f5}',
};

const T = APP.name;

// Floating panels, cut out of their screenshots (fractions of the image, and its pixel size).
const DECK = { src: 'macro-deck-dark', clip: [0.077, 0.104, 0.923, 0.896], size: [1312, 972], radius: 4.3, ring: false };
const DOCK = { src: 'dock-dark', clip: [0.0946, 0.150, 0.9055, 0.278], size: [1068, 672], radius: 2.9, ring: false };
// The quick panel shots: the dock and the panel beside it, and the other tabs side by side.
const QDOCK = { src: 'quick-panel-dark', clip: [0.0470, 0.0789, 0.5427, 0.1577], size: [1872, 1116], radius: 2.8, ring: false };
const QPANEL = { src: 'quick-panel-dark', clip: [0.5513, 0.0789, 0.9530, 0.9211], size: [1872, 1116], radius: 4.26, ring: false };
const QTAB = (i) => ({ src: 'quick-panel-tabs-dark', clip: [(88 + i * 816) / 2560, 0.0789, (840 + i * 816) / 2560, 0.9211], size: [2560, 1116], radius: 4.26, ring: false });
const CLI = { src: 'cli-dark', clip: [0.034, 0.0246, 0.966, 0.975], size: [1376, 1912], radius: 1.9, ring: false };

const night = (glows) => backdrop({ base: 'linear-gradient(140deg,#060d16 0%,#0b1d2e 52%,#0a1522 100%)', glows });
const day = (glows) => backdrop({ base: 'linear-gradient(140deg,#eaf4fb 0%,#d6e9f6 55%,#e6eef7 100%)', glows, dots: 'rgba(20,60,100,.08)' });

export const scenes = [
  {
    id: 'hero', w: 1600, h: 1000,
    html: night([[1220, 260, 760, '#1E9BD7', 0.42], [260, 940, 620, '#3b5bdb', 0.3], [1560, 980, 420, '#22d3ee', 0.22]])
      + copy({ app: T, title: 'Your virtual desktops, <em>one click or one key</em> away.', lead: 'A floating dock, global shortcuts, a macro deck, one-click workspaces, OBS scene switching and private insights for Windows 11.', align: 'left' })
      + place('laptop', { src: 'hero-dark', x: 1050, y: 480, width: 1020, shadow: 'deep' })
      + place('card', { ...DECK, clip: [0.077, 0.104, 0.923, 0.655], x: 1390, y: 820, width: 340, shadow: 'deep', z: 3 }),
  },
  {
    id: 'dock-and-desktops', w: 1600, h: 1000,
    html: day([[1300, 120, 620, '#7cc7f5', 0.5], [200, 900, 560, '#a5b4fc', 0.4]])
      + copy({ title: 'Every desktop by name, <em>one click away</em>', lead: 'The dock shows where you are. Click a desktop, press Ctrl+Alt+1…9, or summon the dock at your pointer with a mouse button.', ink: 'dark' })
      + place('windows', { src: 'desktops-light', theme: 'light', title: T, x: 800, y: 318, width: 1120, anchor: 'top', shadow: 'soft' })
      + place('card', { ...DOCK, src: 'dock-light', x: 800, y: 300, width: 600, shadow: 'deep', z: 3 }),
  },
  {
    id: 'quick-panel', w: 1600, h: 1000,
    html: night([[1250, 300, 680, '#1E9BD7', 0.38], [260, 860, 560, '#6366f1', 0.26], [1500, 940, 420, '#22d3ee', 0.2]])
      + copy({ title: 'A quick panel <em>beside the dock</em>', lead: 'Keep awake, dark mode, volume, brightness, live CPU, GPU and memory, the power mode and a focus timer, one click or Ctrl+Alt+Q away.', align: 'left' })
      + place('card', { ...QDOCK, x: 860, y: 250, width: 441, anchor: 'top', shadow: 'deep', z: 3 })
      + place('card', { ...QPANEL, x: 1268, y: 250, width: 357, anchor: 'top', shadow: 'deep', z: 3 })
      + place('card', { ...QTAB(0), x: 858, y: 330, width: 312, anchor: 'top', shadow: 'soft', z: 2 }),
  },
  {
    id: 'macro-deck', w: 1600, h: 1000,
    html: night([[300, 200, 640, '#7c3aed', 0.3], [1350, 820, 680, '#1E9BD7', 0.38]])
      + copy({ title: 'A macro deck for the things you do <em>every day</em>', lead: 'Chain steps into one key: switch desktops, change OBS scenes, open apps, wait and press shortcuts. Give any macro its own global shortcut.' })
      + place('windows', { src: 'macro-editor-dark', title: T, x: 660, y: 300, width: 1000, anchor: 'top', shadow: 'soft', z: 1 })
      + place('card', { ...DECK, clip: [0.077, 0.104, 0.923, 0.655], x: 1270, y: 700, width: 480, shadow: 'deep', z: 2 }),
  },
  {
    id: 'workspaces-and-obs', w: 1600, h: 1000,
    html: night([[1400, 220, 620, '#1E9BD7', 0.35], [200, 860, 600, '#0ea5e9', 0.22], [820, 1040, 520, '#6366f1', 0.25]])
      + copy({ title: 'Workspaces and OBS scenes <em>follow your desktops</em>', lead: 'One click opens your apps, sites and folders on the right desktops. Each desktop can switch OBS Studio to its own scene.' })
      + place('windows', { src: 'workspaces-dark', title: T, x: 600, y: 300, width: 900, anchor: 'top', shadow: 'soft', z: 1 })
      + place('windows', { src: 'obs-settings-dark', title: T, x: 1030, y: 410, width: 900, anchor: 'top', shadow: 'deep', z: 2 }),
  },
  {
    id: 'insights', w: 1600, h: 1000,
    html: night([[300, 860, 600, '#38bdf8', 0.3], [1380, 260, 620, '#1E9BD7', 0.36]])
      + copy({ title: 'See where your time goes', lead: 'Time per desktop, how you switch, top macros and a weekday × hour heatmap, in light or dark. Everything stays on your PC.' })
      + place('windows', { src: 'insights-light', theme: 'light', title: T, x: 600, y: 300, width: 900, anchor: 'top', shadow: 'soft', z: 1 })
      + place('windows', { src: 'insights-dark', title: T, x: 1010, y: 410, width: 900, anchor: 'top', shadow: 'deep', z: 2 }),
  },
  {
    id: 'shortcuts-and-cli', w: 1600, h: 1000,
    html: night([[260, 260, 560, '#1E9BD7', 0.32], [1420, 900, 640, '#22d3ee', 0.2]])
      + copy({ title: 'Global shortcuts and a <em>command line</em>', lead: 'Every action has a shortcut that works from any app. Script it all with wsm: list, switch, run macros and read your stats.' })
      + place('windows', { src: 'shortcuts-dark', title: T, x: 650, y: 290, width: 980, anchor: 'top', shadow: 'soft', z: 1 })
      + place('card', { ...CLI, x: 1290, y: 320, width: 390, anchor: 'top', shadow: 'deep', z: 2 }),
  },
];
