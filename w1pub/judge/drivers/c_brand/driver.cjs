// C美 浏览器驱动（C美1、C美2 共用同一份）：标准输入收 {html, measure}，stdout 输出 {desktop, mobile} 两个宽度下的测量结果（JSON）
// 需要 playwright-core（判卷镜像见 docker/browser.Dockerfile）。浏览器路径：环境变量 BROWSER_PATH，否则依次试常见路径。
const fs = require('fs');
const { chromium } = require('playwright-core');

const job = JSON.parse(fs.readFileSync(0, 'utf8'));   // 标准输入，容器里不用挂载本机目录
const html = job.html;
const measure = job.measure;   // measure.js 的内容，由 item.py 一起传进来
const candidates = [process.env.BROWSER_PATH, '/usr/bin/chromium-browser', '/usr/bin/chromium', '/usr/bin/google-chrome'].filter(Boolean);
const executablePath = candidates.find((p) => fs.existsSync(p));
const VIEWS = { desktop: { width: 1280, height: 900 }, mobile: { width: 375, height: 812 } };

(async () => {
  const browser = await chromium.launch({ executablePath, headless: true, args: ['--no-sandbox', '--disable-component-update'] });
  const out = {};
  for (const [name, viewport] of Object.entries(VIEWS)) {
    const context = await browser.newContext({ offline: true, viewport, deviceScaleFactor: 1, javaScriptEnabled: false });
    await context.route('**/*', (route) => route.abort());
    const page = await context.newPage();
    try {
      await page.setContent(html, { waitUntil: 'load', timeout: 5000 });
      await page.waitForTimeout(150);
      out[name] = await page.evaluate('(' + measure + ')()');
    } catch (e) {
      out[name] = { error: String(e && e.message ? e.message.split('\n')[0] : e) };
    }
    await context.close();
  }
  await browser.close();
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
