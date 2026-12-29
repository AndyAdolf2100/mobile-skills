const fs = require('node:fs/promises');
const path = require('node:path');

// The caller owns navigation, fixture data, target choice and viewport scrolling.
async function captureMarked(page, outputPath, selectors = []) {
  const id = `red-circle-docs-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  await fs.mkdir(path.dirname(outputPath), { recursive: true });
  try {
    await page.evaluate(({ id, selectors }) => {
      const targets = selectors.map(selector => {
        const matches = document.querySelectorAll(selector);
        if (matches.length !== 1) throw Error(`Expected one target for ${selector}, got ${matches.length}`);
        const element = matches[0], rect = element.getBoundingClientRect();
        if (!rect.width || !rect.height || rect.top < 0 || rect.left < 0 || rect.bottom > innerHeight || rect.right > innerWidth)
          throw Error(`Target must be visible inside viewport: ${selector}`);
        return { element, rect };
      });
      if (!targets.length) return;
      const ns = 'http://www.w3.org/2000/svg', svg = document.createElementNS(ns, 'svg');
      svg.id = id; svg.setAttribute('width', innerWidth); svg.setAttribute('height', innerHeight);
      svg.style.cssText = 'position:fixed;inset:0;z-index:2147483647;pointer-events:none;overflow:hidden';
      for (const { rect } of targets) {
        const ellipse = document.createElementNS(ns, 'ellipse');
        const x1 = Math.max(2, rect.left - 4), x2 = Math.min(innerWidth - 2, rect.right + 4);
        const y1 = Math.max(2, rect.top - 5), y2 = Math.min(innerHeight - 2, rect.bottom + 5);
        for (const [key, value] of Object.entries({ cx: (x1+x2)/2, cy: (y1+y2)/2, rx: (x2-x1)/2, ry: (y2-y1)/2, fill: 'none', stroke: '#e12626', 'stroke-width': 3 })) ellipse.setAttribute(key, value);
        svg.append(ellipse);
      }
      const dialogs = [...document.querySelectorAll('dialog[open]')];
      const parent = targets[0].element.closest('dialog[open]') || dialogs.at(-1) || document.body;
      parent.append(svg);
    }, { id, selectors });
    await page.screenshot({ path: outputPath, fullPage: false, animations: 'disabled' });
  } finally {
    await page.evaluate(id => document.getElementById(id)?.remove(), id).catch(() => {});
  }
  return outputPath;
}
module.exports = { captureMarked };
