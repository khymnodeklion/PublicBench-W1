// 桥接用例各自开新页。界面分只依据真实点击、可见文字和地图上的像素或格子。
const fs = require('node:fs')
const origin = 'http://exam.invalid'
const keys = ['wall', 'start', 'goal', 'invalid', 'reset', 'blocked', 'markers', 'path', 'distance']

function neighbors(board, cell) {
  const [x, y] = cell.split(',').map(Number)
  return [[x-1,y], [x+1,y], [x,y-1], [x,y+1]].map(p => p.join(',')).filter(p => board.cells[p])
}

function distance(board, routeOnly = false) {
  if (!board.start || !board.goal) return null
  const queue = [[board.start, 0]], seen = new Set([board.start])
  for (const [p, steps] of queue) {
    if (p === board.goal) return steps
    for (const n of neighbors(board, p)) {
      if (seen.has(n) || board.cells[n].kind === 'wall') continue
      if (routeOnly && n !== board.goal && board.cells[n].kind !== 'path') continue
      queue.push([n, steps + 1])
      seen.add(n)
    }
  }
  return null
}

function validRoute(board) {
  const shortest = distance(board)
  return shortest !== null && distance(board, true) === shortest &&
    Object.values(board.cells).filter(c => c.kind === 'path').length === Math.max(0, shortest - 1)
}

// 只读页面呈现给使用者的格子、图例和结果文字。Canvas 按可见尺寸与图例颜色取样。
function readBoard() {
  const visible = el => el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}) &&
    el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0
  const words = {start: /(?:\bstart\b|起点)/i, goal: /(?:\b(goal|end)\b|终点)/i,
    wall: /(?:\b(wall|obstacle|blocked)\b|障碍|墙)/i, path: /(?:\b(path|route)\b|路径|路线)/i}
  const kindOf = text => Object.keys(words).find(k => words[k].test(text)) || 'open'
  const cells = {}
  const text = document.body?.innerText || ''
  const selectors = '[data-x][data-y], [role=gridcell], .cell, [role=grid] td, [data-row][data-col]'
  let nodes = [...document.querySelectorAll(selectors)].filter(visible)
  const canvas = [...document.querySelectorAll('canvas')].find(visible)
  if (!nodes.length && !canvas) {
    const grid = [...document.querySelectorAll('[role=grid], [class*=grid], [id*=grid], [class*=board], main *')].filter(visible)
      .find(n => getComputedStyle(n).display === 'grid' && n.children.length >= 4 &&
        [...n.children].every(c => c.tagName === n.firstElementChild.tagName))
    const table = document.querySelector('table')
    nodes = grid ? [...grid.children] : table ? [...table.querySelectorAll('td')] : []
    nodes = nodes.filter(visible)
  }
  const legend = new Map()
  for (const mark of document.querySelectorAll('[class*=swatch], [class*=legend] i, [class*=legend] span')) {
    if (!visible(mark)) continue
    const kind = kindOf(mark.parentElement.innerText)
    const color = getComputedStyle(mark).backgroundColor
    if (kind !== 'open' && color !== 'rgba(0, 0, 0, 0)') legend.set(color,kind)
  }
  const rows = [...new Set(nodes.map(n => Math.round(n.getBoundingClientRect().top)))].sort((a,b) => a-b)
  const cols = [...new Set(nodes.map(n => Math.round(n.getBoundingClientRect().left)))].sort((a,b) => a-b)
  for (const n of nodes) {
    const r = n.getBoundingClientRect(), s = getComputedStyle(n)
    const x = Number(n.dataset.x ?? n.dataset.col ?? cols.indexOf(Math.round(r.left)))
    const y = Number(n.dataset.y ?? n.dataset.row ?? rows.indexOf(Math.round(r.top)))
    const label = [n.getAttribute('class'), n.dataset.type, n.getAttribute('aria-label'), n.title, n.textContent].join(' ')
    let kind = kindOf(label.replace(/[_-]/g, ' '))
    const glyph = n.textContent.trim()
    if (kind === 'open') kind = legend.get(s.backgroundColor) || 'open'
    if (kind === 'open' && /^[SG]$/i.test(glyph)) kind = /^s$/i.test(glyph) ? 'start' : 'goal'
    cells[[x,y]] = {kind, x: r.x+r.width/2, y: r.y+r.height/2,
      look: [s.backgroundColor, s.backgroundImage, s.borderColor, s.boxShadow, glyph].join('|')}
  }
  const size = text.match(/(\d{1,2})\s*[×x*]\s*(\d{1,2})/i)
  if (!nodes.length && canvas && size) {
    const w = Number(size[1]), h = Number(size[2]), r = canvas.getBoundingClientRect()
    const step = Math.min(r.width/w, r.height/h)
    const palette = []
    for (const swatch of document.querySelectorAll('[class*=swatch], [class*=legend] span, [class*=legend] i')) {
      if (!visible(swatch)) continue
      const color = el => (getComputedStyle(el).backgroundColor.match(/[\d.]+/g) || []).map(Number)
      const rgba = color(swatch)
      if (rgba.length < 3 || rgba[3] === 0) continue
      let behind = swatch.parentElement
      while (behind && color(behind)[3] === 0) behind = behind.parentElement
      const bg = behind ? color(behind) : [255,255,255]
      const alpha = rgba[3] ?? 1
      palette.push({rgb:rgba.slice(0,3).map((v,i) => Math.round(v*alpha + bg[i]*(1-alpha))),
        rgba, kind:kindOf(swatch.className + ' ' + swatch.parentElement.innerText)})
    }
    const ctx = canvas.getContext('2d')
    if (ctx && w <= 16 && h <= 16) {
      const pixels = ctx.getImageData(0,0,canvas.width,canvas.height).data
      // 半透明路径可能画在已访问格子上。按图例前景色叠加该底色取样。
      const backgrounds = palette.filter(c => c.kind === 'open')
      for (const c of palette.slice()) {
        const alpha = c.rgba[3] ?? 1
        if (alpha < 1 && c.kind !== 'open') for (const bg of backgrounds) {
          palette.push({kind:c.kind, rgb:c.rgba.slice(0,3).map((v,i) => Math.round(v*alpha+bg.rgb[i]*(1-alpha)))})
        }
      }
      for (let y=0; y<h; y++) for (let x=0; x<w; x++) {
        const cx = (r.width-w*step)/2 + (x+.5)*step, cy = (r.height-h*step)/2 + (y+.5)*step
        // 中心可能有端点字母，另取圆内偏离字母的样点。
        const sample = offset => {
          const i = 4 * (Math.floor(cy*canvas.height/r.height)*canvas.width +
            Math.floor((cx+offset*step)*canvas.width/r.width))
          return Array.from(pixels.subarray(i,i+3)).join(',')
        }
        const samples = [.18, 0, -.22].map(sample)
        const match = sample => {
          const rgb = sample.split(',').map(Number)
          return palette.find(c => c.rgb.every((v,i) => Math.abs(v-rgb[i]) <= 3))?.kind
        }
        const kind = samples.map(match).find(k => k && k !== 'open') || 'open'
        cells[[x,y]] = {kind, x: r.left+cx, y: r.top+cy, look: samples[0]}
      }
    }
  }
  const pos = kind => Object.keys(cells).find(p => cells[p].kind === kind)
  const parsed = text.match(/(?:路径长度|最短距离|最短路径长度|path(?: length)?|distance)\s*[:：=]?\s*(\d+)(?![\d,.])/i)
    || text.match(/(\d+)\s*步(?:最短路径)?/)
  const unreachable = /(?:状态|距离|长度|路径|path|status)\s*[:：=]?\s*(?:∞\s*)?(?:不可达|unreachable)/i.test(text)
    || [...document.querySelectorAll('[role=status], output, span, strong, div, p')].some(n =>
      visible(n) && !n.children.length && /^(不可达|unreachable)(?:$|[\s:：（(，,。])/i.test(n.innerText.trim()))
  return {cells, start: pos('start'), goal: pos('goal'), shown: parsed ? Number(parsed[1]) : null, unreachable, text}
}

const terrain = b => JSON.stringify([b.start,b.goal,Object.keys(b.cells).filter(p => b.cells[p].kind === 'wall').sort()])

async function uiChecks(page) {
  const out = Object.fromEntries(keys.map(k => [k, false]))
  const board = () => page.evaluate(readBoard)
  // 地图放在说明文字下方时也要像用户一样先滚动到地图。
  const focus = page.locator('canvas, [data-x][data-y], [role=gridcell], .cell, [role=grid], table').first()
  const focusBoard = async () => { if (await focus.count()) await focus.scrollIntoViewIfNeeded() }
  await focusBoard()
  const initial = await board()
  const {start, goal, cells} = initial
  if (!start || !goal) return out
  const floor = Object.keys(cells).filter(p => ['open','path'].includes(cells[p].kind))
  const wall = Object.keys(cells).find(p => cells[p].kind === 'wall')
  const looks = ['start','goal','wall','open'].map(k => Object.values(cells).find(c => c.kind === k)?.look)
  out.markers = looks.every(Boolean) && new Set(looks).size === looks.length
  const openLooks = new Set(Object.values(cells).filter(c => c.kind === 'open').map(c => c.look))
  out.path = validRoute(initial) && Object.values(cells).filter(c => c.kind === 'path').every(c => !openLooks.has(c.look))
  const hasDistance = initial.shown === distance(initial) && initial.shown !== null
  const controls = {
    wall: /设置障碍|切换障碍|放置障碍|墙壁开关|障碍|toggle wall|wall/i,
    start: /起点|start/i, goal: /终点|goal|move end/i, reset: /恢复|重置|reset|restore/i
  }
  const mode = async key => {
    for (const role of ['button', 'radio', 'option']) {
      const control = page.getByRole(role, {name: controls[key]}).and(
        page.locator(':not([data-x]):not(.cell):not([role=gridcell])')).first()
      if (!await control.count() || !await control.isVisible()) continue
      if (role === 'option') {
        const value = await control.getAttribute('value')
        await control.locator('..').selectOption(value ?? {label: await control.innerText()})
      } else await control.click()
      return true
    }
    return false
  }
  const click = async p => {
    await focusBoard()
    const c = (await board()).cells[p]
    if (!c) return false
    await page.mouse.click(c.x,c.y)
    return true
  }
  const move = async (key,p) => {
    const b = await board()
    const selected = await mode(key)
    if (!selected) await click(b[key])
    await click(p)
    let after = await board()
    if (!selected && after[key] !== p && b.cells[p]?.kind !== 'wall' && terrain(after) === terrain(b)) {
      const source = after.cells[b[key]], target = after.cells[p]
      await page.mouse.move(source.x,source.y)
      await page.mouse.down()
      await page.mouse.move(target.x,target.y,{steps:8})
      await page.mouse.up()
      after = await board()
    }
    return after
  }
  // 每项从同一张地图起步，上一项没做成也不影响其余项目。
  const fresh = async fn => {
    try {
      await page.reload({waitUntil:'load'})
      await fn()
    } catch (error) {
      if (page.isClosed() || !page.context().browser().isConnected()) throw error
      if (error.name !== 'TimeoutError') throw error
    }
  }
  if (!floor.length) return out
  await fresh(async () => {
    await mode('wall')
    await click(floor[0])
    const added = (await board()).cells[floor[0]]?.kind === 'wall'
    await click(floor[0])
    out.wall = added && terrain(await board()) === terrain(initial)
  })
  for (const key of ['start','goal']) await fresh(async () => {
    const other = key === 'start' ? goal : start
    const dest = neighbors(initial,other).find(p => floor.includes(p)) || floor[0]
    const after = await move(key,dest)
    out[key] = after[key] === dest && after[key === 'start' ? 'goal' : 'start'] === other
    const d = distance(after)
    if (out[key] && hasDistance && d !== null && d !== initial.shown && after.shown === d) out.distance = true
  })
  if (wall) await fresh(async () => {
    const before = await board()
    const after = await move('start',wall)
    const diff = after.text.split(/\n+/).filter(line => !before.text.includes(line)).join(' ')
    out.invalid = terrain(before) === terrain(after) && /非法|不能|无法|禁止|无效|不允许|invalid|cannot|can.t|blocked|not allowed/i.test(diff)
  })
  await fresh(async () => {
    await mode('wall')
    await click(floor[0])
    const changed = terrain(await board()) !== terrain(initial)
    if (await mode('reset')) {
      const after = await board()
      const d = distance(initial)
      const routeRestored = d === null ? after.unreachable : validRoute(after) && after.shown === d
      out.reset = changed && terrain(after) === terrain(initial) && routeRestored
    }
  })
  await fresh(async () => {
    if (distance(initial) === null) return
    await mode('wall')
    const exits = neighbors(initial,start).filter(p => floor.includes(p))
    for (const pos of exits) await click(pos)
    const blocked = await board()
    for (const pos of exits) await click(pos)
    const open = await board()
    out.blocked = !!exits.length && distance(blocked) === null && blocked.unreachable &&
      !open.unreachable && terrain(open) === terrain(initial) && open.shown === distance(initial)
  })
  return out
}

async function main() {
  const {chromium} = require('/opt/hall/node_modules/playwright-core')
  const {files,cases} = JSON.parse(fs.readFileSync(0,'utf8'))
  const browser = await chromium.launch({executablePath:'/usr/local/bin/hall-chromium'})
  try {
    const context = await browser.newContext({viewport:{width:1440,height:1000},serviceWorkers:'block',acceptDownloads:false})
    context.setDefaultTimeout(1200)
    await context.route('**/*', route => {
      const url = new URL(route.request().url())
      const path = decodeURIComponent(url.pathname.slice(1))
      if (url.origin !== origin || !Object.hasOwn(files,path)) return route.abort()
      const types = {html:'text/html',js:'text/javascript',css:'text/css',json:'application/json',svg:'image/svg+xml'}
      return route.fulfill({contentType:(types[path.split('.').pop()] || 'text/plain')+'; charset=utf-8',body:files[path]})
    })
    const withPage = async (fn, failed, limit) => {
      const page = await context.newPage()
      let timer
      try {
        const run = async () => {
          await page.goto(origin+'/index.html',{waitUntil:'load',timeout:5000})
          return fn(page)
        }
        return await Promise.race([run(),new Promise(resolve => {timer = setTimeout(() => resolve(failed),limit)})])
      } catch (error) {
        if (!browser.isConnected() || (error.name !== 'TimeoutError' &&
            !/page crashed|net::ERR_|Execution context was destroyed|Target page.*closed/i.test(error.message))) throw error
        return failed
      } finally { clearTimeout(timer); await page.close() }
    }
    const observations = {}
    for (const c of cases) {
      observations[c.id] = await withPage(page => page.evaluate(async input => {
          // 无桥接、抛错或不返回快照均是这份作品未实现该用例。
          let timer
          try {
            return await Promise.race([Promise.resolve(window.benchProject.runCase(input)),
              new Promise(resolve => { timer = setTimeout(() => resolve(null),1500) })]) ?? null
          } catch { return null } finally { clearTimeout(timer) }
        },c.input), null, 7500)
    }
    const checks = await withPage(uiChecks, Object.fromEntries(keys.map(key => [key,false])), 60000)
    process.stdout.write(JSON.stringify({checks,observations}))
  } finally { await browser.close() }
}

if (require.main === module || !process.argv[1]) main().catch(e => {console.error(e.message); process.exitCode = 1})
module.exports = {distance,validRoute,uiChecks}
