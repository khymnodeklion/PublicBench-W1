// C前2 浏览器驱动：标准输入收 {html, scenarios, ids}，stdout 输出每个场景结束时页面上的状态（JSON）
// 需要 playwright-core（判卷镜像见 docker/browser.Dockerfile）。浏览器路径：环境变量 BROWSER_PATH，否则依次试常见路径。
const fs = require('fs');
const { chromium } = require('playwright-core');

const job = JSON.parse(fs.readFileSync(0, 'utf8'));   // 标准输入，容器里不用挂载本机目录
const html = job.html;
const candidates = [process.env.BROWSER_PATH, '/usr/bin/chromium-browser', '/usr/bin/chromium', '/usr/bin/google-chrome'].filter(Boolean);
const executablePath = candidates.find((p) => fs.existsSync(p));

(async () => {
  const browser = await chromium.launch({ executablePath, headless: true, args: ['--no-sandbox', '--disable-component-update'] });
  const context = await browser.newContext({ offline: true });
  await context.route('**/*', (route) => route.abort());
  const results = [];
  for (const sc of job.scenarios) {
    const page = await context.newPage();
    page.setDefaultTimeout(2000);
    try {
      await page.setContent(html, { waitUntil: 'load', timeout: 5000 });
      await page.waitForTimeout(80);
      for (const [op, sel, value] of sc.steps) {
        if (op === 'click') await page.locator(sel).first().click({ force: true, timeout: 2000 });
        else if (op === 'fill') await page.locator(sel).first().fill(value, { timeout: 2000 });
        await page.waitForTimeout(20);
      }
      results.push(await page.evaluate((ids) => {
        const t = (sel) => { const e = document.querySelector(sel); return e ? e.textContent : null; };
        return {
          lines: [...document.querySelectorAll('#cart tr[data-id]')].map((tr) => [tr.getAttribute('data-id'), tr.cells[0] ? tr.cells[0].textContent : null, (tr.querySelector('.qty') || {}).textContent || null]),
          line_amounts: [...document.querySelectorAll('#cart tr[data-id]')].map((tr) => [tr.getAttribute('data-id'), tr.cells[2] ? tr.cells[2].textContent : null]),
          inc_disabled: [...document.querySelectorAll('#cart tr[data-id]')].map((tr) => tr.getAttribute('data-id')).filter((id) => { const b = document.getElementById('inc-' + id); return !b || b.disabled; }),
          products: ids.map((id) => { const b = document.getElementById('add-' + id); const tr = b && b.closest('tr'); return [id, tr && tr.cells[0] ? tr.cells[0].textContent : null, tr && tr.cells[1] ? tr.cells[1].textContent : null]; }),
          msg: t('#coupon-msg'),
          subtotal: t('#subtotal'), discount: t('#discount'), shipping: t('#shipping'), total: t('#total'), count: t('#count'),
          add_disabled: ids.filter((id) => { const b = document.getElementById('add-' + id); return !b || b.disabled; }),
        };
      }, job.ids));
    } catch (e) {
      results.push({ error: String(e && e.message ? e.message.split('\n')[0] : e) });
    }
    await page.close();
  }
  await browser.close();
  process.stdout.write(JSON.stringify({ scenarios: results }));
})().catch((e) => { console.error(e); process.exit(1); });
