// Shared pieces for scenes.mjs: backdrops, headline blocks and their CSS.

const esc = (value) => String(value).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

/**
 * A soft backdrop: a base gradient, blurred colour glows and a faint dot grid.
 * `glows` are [x, y, size, colour, opacity] in stage pixels.
 */
export const backdrop = ({ base, glows = [], dots = 'rgba(255,255,255,.07)' }) => `<div class="bg" style="background:${base}">${glows
  .map(([x, y, size, c, o = 0.55]) => `<i class="glow" style="left:${x}px;top:${y}px;width:${size}px;height:${size}px;background:${c};opacity:${o}"></i>`)
  .join('')}${dots ? `<i class="dots" style="--dot:${dots}"></i>` : ''}</div>`;

/** Headline block. `align` is 'top' (centred above the frames) or 'left' (a column on the left). */
export const copy = ({ app, title, lead, align = 'top', ink = 'light', x, y, width }) => {
  const pos = [x != null ? `left:${x}px` : '', y != null ? `top:${y}px` : '', width != null ? `width:${width}px` : ''].filter(Boolean).join(';');
  return `<div class="copy align-${align} ink-${ink}" style="${pos}">
  ${app ? `<p class="eyebrow"><img src="/icon.png" alt="">${esc(app)}</p>` : ''}
  <h1>${title}</h1>
  ${lead ? `<p class="lead">${lead}</p>` : ''}
</div>`;
};

export const SCENE_CSS = `
.bg{position:absolute;inset:0;overflow:hidden}
.glow{position:absolute;border-radius:50%;transform:translate(-50%,-50%);filter:blur(90px)}
.dots{position:absolute;inset:0;background:radial-gradient(circle,var(--dot) 0 1.2px,transparent 1.7px) 0 0/26px 26px;-webkit-mask-image:radial-gradient(ellipse 75% 70% at 50% 40%,#000 20%,transparent 75%);mask-image:radial-gradient(ellipse 75% 70% at 50% 40%,#000 20%,transparent 75%)}
.copy{position:absolute;z-index:20;font-family:'Inter',sans-serif}
.copy.align-top{left:0;right:0;top:64px;text-align:center}
.copy.align-left{left:100px;top:50%;width:450px;transform:translateY(-50%)}
.copy.ink-light{color:#f5f7fb}
.copy.ink-dark{color:#10131a}
.eyebrow{display:inline-flex;align-items:center;gap:10px;margin:0 0 18px;padding:7px 16px 7px 8px;border-radius:999px;font:600 16px/1 'Inter',sans-serif;letter-spacing:.01em}
.ink-light .eyebrow{background:rgba(255,255,255,.08);box-shadow:inset 0 0 0 1px rgba(255,255,255,.12)}
.ink-dark .eyebrow{background:rgba(255,255,255,.7);box-shadow:inset 0 0 0 1px rgba(0,0,0,.08)}
.eyebrow img{width:26px;height:26px;border-radius:7px}
.copy h1{margin:0;font:600 50px/1.08 'Inter Display','Inter',sans-serif;letter-spacing:-.025em}
.copy.align-left h1{font-size:50px}
.copy .lead{margin:16px auto 0;max-width:860px;font:500 21px/1.45 'Inter',sans-serif;opacity:.74}
.copy.align-left .lead{margin-left:0;font-size:20px}
.copy h1 em{font-style:normal;color:var(--accent,#7cc7ff)}
`;
