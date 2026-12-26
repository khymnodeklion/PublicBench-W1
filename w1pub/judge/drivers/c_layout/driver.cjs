// C前3 浏览器驱动：标准输入收 {html, widths, ids}，stdout 输出每个宽度下带 id 元素的位置和大小（JSON）
const fs = require('fs');
const { chromium } = require('playwright-core');

const job = JSON.parse(fs.readFileSync(0, 'utf8'));   // 标准输入，容器里不用挂载本机目录
const html = job.html;
const candidates = [process.env.BROWSER_PATH, '/usr/bin/chromium-browser', '/usr/bin/chromium', '/usr/bin/google-chrome'].filter(Boolean);
const executablePath = candidates.find((p) => fs.existsSync(p));

(async () => {
  const browser = await chromium.launch({ executablePath, headless: true, args: ['--no-sandbox', '--disable-component-update', '--hide-scrollbars'] });
  const out = {};
  for (const w of job.widths) {
    const context = await browser.newContext({ offline: true, viewport: { width: w, height: 900 }, deviceScaleFactor: 1, javaScriptEnabled: false });
    await context.route('**/*', (route) => route.abort());
    const page = await context.newPage();
    try {
      await page.setContent(html, { waitUntil: 'load', timeout: 5000 });
      await page.waitForTimeout(100);
      out[w] = await page.evaluate((ids) => {
        const res = { scrollWidth: document.documentElement.scrollWidth, rects: {} };
        for (const id of ids) {
          const el = document.getElementById(id);
          if (!el) { res.rects[id] = null; continue; }
          const r = el.getBoundingClientRect();
          const cs = getComputedStyle(el);
          res.rects[id] = { x: r.left + scrollX, y: r.top + scrollY, w: r.width, h: r.height,
            visible: cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 0 && r.height > 0,
            position: cs.position, text: (el.innerText || '').trim().slice(0, 40) };
        }
        return res;
      }, job.ids);
    } catch (e) {
      out[w] = { error: String(e && e.message ? e.message.split('\n')[0] : e) };
    }
    await context.close();
  }
  await browser.close();
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
