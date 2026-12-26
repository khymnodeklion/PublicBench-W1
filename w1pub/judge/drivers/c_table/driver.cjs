// 容器从标准输入收网页和场景，无须挂载本机目录。
// 需要 playwright-core（判卷镜像见 docker/browser.Dockerfile）。
// 浏览器路径：环境变量 BROWSER_PATH，否则依次试 chromium-browser、chromium、google-chrome。
const fs = require('fs');
const { chromium } = require('playwright-core');

const [, , pagePath, jobPath] = process.argv;
const job = JSON.parse(fs.readFileSync(jobPath || 0, 'utf8'));
const html = pagePath ? fs.readFileSync(pagePath, 'utf8') : job.html;
const candidates = [process.env.BROWSER_PATH, '/usr/bin/chromium-browser', '/usr/bin/chromium', '/usr/bin/google-chrome'].filter(Boolean);
const executablePath = candidates.find((p) => fs.existsSync(p));

// 看得见才算显示：不存在、display:none、visibility:hidden、opacity 为 0（含祖先）、宽或高为 0 都算没显示。
async function observe(page) {
  return await page.evaluate(() => {
    const q = (sel) => document.querySelector(sel);
    const shown = (el) => {
      if (!el) return false;
      const r = el.getBoundingClientRect();
      if (r.width < 1 || r.height < 1) return false;
      return el.checkVisibility({ opacityProperty: true, visibilityProperty: true });
    };
    const text = (el) => (shown(el) ? el.innerText : '').replace(/\s+/g, ' ').trim();
    const trs = [...document.querySelectorAll('#grid tbody tr[data-id]')];
    const el = q('#empty');
    return {
      ids: trs.map((tr) => tr.getAttribute('data-id')),
      cells: trs.map((tr) => [...tr.cells].map((td) => text(td))),
      heads: [...document.querySelectorAll('#grid thead th')].map((th) => [th.getAttribute('data-key'), text(th)]),
      page: q('#page') ? q('#page').textContent : null,
      prev_disabled: q('#prev') ? !!q('#prev').disabled : null,
      next_disabled: q('#next') ? !!q('#next').disabled : null,
      empty: shown(el),
      empty_text: text(el),
    };
  });
}

(async () => {
  const browser = await chromium.launch({ executablePath, headless: true, args: ['--no-sandbox'] });
  const context = await browser.newContext({ offline: true });
  await context.route('**/*', (route) => route.abort());
  const results = [];
  for (const sc of job.scenarios) {
    const page = await context.newPage();
    page.setDefaultTimeout(2000);
    try {
      // 先放数据再放考生页面：setContent 不跑 init script，所以直接在文档最前面插一段脚本。
      const inject = '<script>window.DATA = ' + JSON.stringify(job.data).replace(/</g, '\\u003c') + ';</script>';
      const m = html.match(/^\s*<!doctype[^>]*>/i);
      const doc = m ? m[0] + inject + html.slice(m[0].length) : inject + html;
      await page.setContent(doc, { waitUntil: 'load', timeout: 5000 });
      await page.waitForTimeout(150);
      for (const [op, sel, value] of sc.steps) {
        if (op === 'click') await page.locator(sel).first().click({ force: true, timeout: 2000 });
        else if (op === 'fill') await page.locator(sel).first().fill(value, { timeout: 2000 });
        await page.waitForTimeout(30);
      }
      // 题面规定：点击后 100 毫秒内、输入后 300 毫秒内刷新完（允许防抖）。最后一步之后按这个时限多等一点再看。
      await page.waitForTimeout(sc.steps.some((s) => s[0] === 'fill') ? 420 : 130);
      results.push(await observe(page));
    } catch (e) {
      results.push({ error: String(e && e.message ? e.message.split('\n')[0] : e) });
    }
    await page.close();
  }
  await browser.close();
  process.stdout.write(JSON.stringify({ scenarios: results }));
})().catch((e) => { console.error(e); process.exit(1); });
