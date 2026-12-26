// 页面里跑的测量脚本：只回报原始数据（每个可见元素的样式和位置），判定都在 item.py 里做。
// C美1 和 C美2 共用。
() => {
  const parse = (s) => {
    const m = String(s).match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const p = m[1].split(/[ ,\/]+/).filter(Boolean).map(Number);
    return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1];
  };
  const over = (top, base) => {
    const a = top[3];
    return [0, 1, 2].map((i) => top[i] * a + base[i] * (1 - a)).concat([1]);
  };
  const effBg = (el) => {
    const layers = [];
    for (let e = el; e; e = e.parentElement) {
      const c = parse(getComputedStyle(e).backgroundColor);
      if (c && c[3] > 0) { layers.push(c); if (c[3] >= 1) break; }
    }
    let base = [255, 255, 255, 1];
    for (let i = layers.length - 1; i >= 0; i--) base = over(layers[i], base);
    return base;
  };
  const textLeft = (el) => {
    for (const n of el.childNodes) {
      if (n.nodeType === 3 && n.textContent.trim()) {
        const r = document.createRange(); r.selectNodeContents(n);
        const rects = r.getClientRects();
        if (rects.length) return rects[0].left;
      }
    }
    return null;
  };
  // 标题里的字可能包在 span 之类的行内元素里：标题按整段文字和整段文字的左边缘算
  const rangeLeft = (el) => {
    const r = document.createRange(); r.selectNodeContents(el);
    const rects = [...r.getClientRects()].filter((x) => x.width > 0 && x.height > 0);
    return rects.length ? Math.min(...rects.map((x) => x.left)) : null;
  };
  const HEAD = ['H1', 'H2', 'H3', 'H4', 'H5', 'H6'];
  const BOXES = ['plan', 'feature', 'qa'];
  const els = [];
  const all = [document.documentElement, document.body, ...document.body.querySelectorAll('*')];
  all.forEach((el, idx) => {
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    if (el !== document.documentElement && el !== document.body) {
      if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0 || r.width === 0 || r.height === 0) return;
      if (['SCRIPT', 'STYLE', 'TEMPLATE', 'BR', 'WBR'].includes(el.tagName)) return;
    }
    const head = HEAD.includes(el.tagName);
    const own = head ? el.textContent.replace(/\s+/g, ' ').trim()
      : [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join('').trim();
    const box = typeof el.className === 'string' && el.className.split(/\s+/).some((c) => BOXES.includes(c));
    const side = ['Top', 'Right', 'Bottom', 'Left'];
    els.push({
      i: idx, tag: el.tagName.toLowerCase(), id: el.id || '', cls: typeof el.className === 'string' ? el.className : '',
      sel: (() => { const a = []; for (let e = el; e && e !== document.documentElement; e = e.parentElement) a.unshift(e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + (typeof e.className === 'string' && e.className ? '.' + e.className.trim().split(/\s+/).join('.') : '')); return a.join('>'); })(),
      text: own.slice(0, 60), textLen: own.length,
      color: parse(cs.color), bg: parse(cs.backgroundColor), bgImage: cs.backgroundImage, effBg: effBg(el),
      borders: side.map((s) => ({ w: parseFloat(cs['border' + s + 'Width']) || 0, style: cs['border' + s + 'Style'], color: parse(cs['border' + s + 'Color']) })),
      radius: ['TopLeft', 'TopRight', 'BottomRight', 'BottomLeft'].map((s) => cs['border' + s + 'Radius']),
      padding: side.map((s) => cs['padding' + s]),
      margin: [cs.marginTop, cs.marginBottom],
      gap: [cs.rowGap, cs.columnGap],
      fontSize: parseFloat(cs.fontSize), fontFamily: cs.fontFamily, fontWeight: cs.fontWeight, lineHeight: cs.lineHeight, textAlign: cs.textAlign,
      rect: { x: r.left, y: r.top + scrollY, w: r.width, h: r.height }, textX: head ? rangeLeft(el) : textLeft(el),
      inner: box ? el.innerText.slice(0, 600) : undefined,
    });
  });
  return {
    vw: innerWidth, scrollWidth: document.documentElement.scrollWidth, bodyScrollWidth: document.body.scrollWidth,
    text: document.body.innerText, els,
    // 浏览器解析后的结构（含看不见的元素）：标签、父元素序号、链接目标
    tree: [...document.body.querySelectorAll('*')].map((el, i, arr) => ({
      tag: el.tagName.toLowerCase(), parent: el.parentElement === document.body ? -1 : arr.indexOf(el.parentElement),
      href: el.getAttribute('href'), id: el.id || '', cls: typeof el.className === 'string' ? el.className.trim() : '',
    })),
  };
}
