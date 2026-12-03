// <eu-nixie-menu current="blog"></eu-nixie-menu>
// error.moe 全站统一的页头右侧组件：辉光管时钟（本地 HH:MM），点击展开站点菜单。
// 时钟没有独立底色：管壳取 --eu-nixie-tube，浅色页面是浅灰管加品牌橙数字，暗色页面是深管加暖橙辉光。
// 原生 Web Component，无依赖；Astro、Vite、静态 HTML 用 <script type="module" src="nixie-menu.js"> 引入。
// 颜色读 tokens.css 的 --eu-* 变量，未加载 tokens.css 时用括号里的默认值。站点清单改这里的 SITES，然后跑 scripts/sync-error-ui.sh。

const SITES = [
  { sub: 'blog', name: '博客' },
  { sub: 'vps', name: 'VPS 测评补货' },
  { sub: 'wiki', name: 'MJJ 知识库' },
  { sub: 'shop', name: '服务器' },
  { sub: 'games', name: 'PipPlay' },
  { sub: 'komari', name: '探针' },
];

// 站点标尺的分格顺序：入口页在最左，其后与菜单同序
const RAIL = ['portal', ...SITES.map((s) => s.sub)];

// 站点标尺样式（挂在页面上，非 shadow DOM）
const RAIL_CSS = `
.eu-rail { position: absolute; left: 0; right: 0; bottom: -1px; height: 3px; pointer-events: none; z-index: 1;
  background:
    linear-gradient(var(--eu-accent, #c94a0c), var(--eu-accent, #c94a0c)) calc(var(--i, 0) * 100% / (var(--n, 7) - 1)) 100% / calc(100% / var(--n, 7)) 2px no-repeat,
    repeating-linear-gradient(to right, var(--eu-line-2, #cdc8c1) 0 1px, transparent 1px calc(100% / var(--n, 7))) 0 0 / 100% 3px no-repeat; }
.eu-rail.is-off { background: repeating-linear-gradient(to right, var(--eu-line-2, #cdc8c1) 0 1px, transparent 1px calc(100% / var(--n, 7))) 0 0 / 100% 3px no-repeat; }
`;

const CSS = `
:host { position: relative; display: inline-block; font-family: var(--eu-font, system-ui, sans-serif); }
button.clock { display: inline-flex; align-items: center; gap: 2px; height: 34px; padding: 0 6px; border: 0; border-radius: var(--eu-radius, 4px); cursor: pointer;
  background: transparent; transition: background-color .15s ease, transform .12s ease; }
button.clock:hover, button.clock[aria-expanded="true"] { background: var(--eu-sunken, #f0eeeb); }
button.clock:active { transform: scale(.96); }
button.clock:focus-visible { outline: 2px solid var(--eu-ring, #c94a0c); outline-offset: 2px; }
.tube { position: relative; display: grid; place-items: center; width: 17px; height: 24px; border-radius: 2px;
  background: var(--eu-nixie-tube, #ebe8e3); box-shadow: inset 0 0 0 1px var(--eu-line, #e7e4df); }
.tube::before { content: "8"; position: absolute; font: 600 17px/1 var(--eu-mono, ui-monospace, monospace); color: var(--eu-nixie-ghost, rgb(29 27 25 / 7%)); }
.tube b { position: relative; font: 600 17px/1 var(--eu-mono, ui-monospace, monospace); color: var(--eu-nixie, #c94a0c);
  text-shadow: 0 0 3px var(--eu-nixie-glow, rgb(232 100 31 / 28%)), 0 0 8px var(--eu-nixie-glow, rgb(232 100 31 / 28%)); }
.colon { width: 6px; text-align: center; font: 600 15px/1 var(--eu-mono, ui-monospace, monospace); color: var(--eu-nixie, #ff9f5a); opacity: .85; }
@media (prefers-reduced-motion: no-preference) {
  .colon { animation: blink 2s steps(1) infinite; }
  .tube b.flip { animation: flip .32s ease-out; }
}
@keyframes blink { 50% { opacity: .2; } }
@keyframes flip { 0% { opacity: .15; transform: translateY(-2px); } 60% { opacity: 1; transform: none; } }
.menu { position: absolute; right: 0; top: calc(100% + 8px); z-index: 50; min-width: 220px; margin: 0; padding: 6px; list-style: none;
  background: var(--eu-overlay, #fff); color: var(--eu-ink, #1d1b19); border: 0; border-radius: var(--eu-radius-card, 6px);
  box-shadow: var(--eu-shadow-pop, 0 0 0 1px #e7e4df, 0 4px 12px -2px rgb(40 20 0 / 12%)); }
.menu[hidden] { display: none; }
@media (prefers-reduced-motion: no-preference) { .menu:not([hidden]) { animation: pop .16s var(--eu-ease, ease-out); transform-origin: top right; } }
@keyframes pop { from { opacity: 0; transform: translateY(-4px) scale(.98); } }
a { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 8px 10px; border-radius: var(--eu-radius, 4px);
  color: inherit; text-decoration: none; font-size: 14px; }
a span { font: 12px var(--eu-mono, ui-monospace, monospace); color: var(--eu-ink-3, #8c8680); }
a { transition: background-color var(--eu-dur-1, 100ms) ease; }
a:hover, a:focus-visible { background: var(--eu-sunken, #f0eeeb); outline: none; }
a:focus-visible { box-shadow: inset 0 0 0 2px var(--eu-ring, #c94a0c); }
a[aria-current="page"] { background: var(--eu-accent-soft, #fdeee4); color: var(--eu-accent-soft-ink, #8a3208); font-weight: 600; }
hr { margin: 6px 4px; border: 0; border-top: 1px solid var(--eu-line, #e7e4df); }
.home { color: var(--eu-accent-text, #b03f08); font-weight: 600; }
`;

class EuNixieMenu extends HTMLElement {
  connectedCallback() {
    if (this.shadowRoot) return;
    const root = this.attachShadow({ mode: 'open' });
    const current = this.getAttribute('current') || '';
    const items = SITES.map(
      (s) => `<li role="none"><a role="menuitem" href="https://${s.sub}.error.moe/"${s.sub === current ? ' aria-current="page"' : ''}>${s.name}<span>${s.sub}</span></a></li>`,
    ).join('');
    // 样式用可构造样式表挂上：不受 CSP style-src 'self' 拦截（games 站有这条策略）；旧浏览器退回 <style>
    let sheet = null;
    try { sheet = new CSSStyleSheet(); sheet.replaceSync(CSS); root.adoptedStyleSheets = [sheet]; } catch { sheet = null; }
    root.innerHTML = `${sheet ? '' : `<style>${CSS}</style>`}
      <button class="clock" type="button" aria-haspopup="menu" aria-expanded="false" aria-controls="m">
        <span class="tube"><b></b></span><span class="tube"><b></b></span><span class="colon">:</span><span class="tube"><b></b></span><span class="tube"><b></b></span>
      </button>
      <ul class="menu" id="m" role="menu" aria-label="error.moe 站点" hidden>${items}
        <li role="none"><hr></li>
        <li role="none"><a role="menuitem" class="home" href="https://error.moe/">回到 error.moe</a></li>
      </ul>`;
    this.btn = root.querySelector('button');
    this.menu = root.querySelector('.menu');
    this.digits = [...root.querySelectorAll('.tube b')];
    this.btn.addEventListener('click', () => this.toggle());
    this.menu.addEventListener('keydown', (e) => this.onMenuKey(e));
    this.btn.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown') { e.preventDefault(); this.toggle(true); }
    });
    this.onDocDown = (e) => { if (!e.composedPath().includes(this)) this.toggle(false, false); };
    this.onDocKey = (e) => { if (e.key === 'Escape' && this.isOpen) this.toggle(false); };
    document.addEventListener('pointerdown', this.onDocDown);
    document.addEventListener('keydown', this.onDocKey);
    this.tick();
    this.mountRail(current);
  }

  // 站点标尺：页头（或顶栏 nav）底边按 RAIL 分格，当前站那一格画橙线。样式由本文件注入页面，不依赖 components.css
  mountRail(current) {
    if (!document.__euRailCss) {
      document.__euRailCss = true;
      try { const s = new CSSStyleSheet(); s.replaceSync(RAIL_CSS); document.adoptedStyleSheets = [...document.adoptedStyleSheets, s]; }
      catch { const st = document.createElement('style'); st.textContent = RAIL_CSS; document.head.append(st); }
    }
    const head = this.closest('header') || this.closest('nav'); // 游戏页等没有 header 时挂到顶栏 nav
    if (!head || head.querySelector(':scope > .eu-rail')) return;
    const rail = document.createElement('div');
    rail.className = 'eu-rail';
    rail.setAttribute('aria-hidden', 'true');
    const i = RAIL.indexOf(current);
    rail.style.setProperty('--n', RAIL.length);
    if (i >= 0) rail.style.setProperty('--i', i); else rail.classList.add('is-off');
    if (getComputedStyle(head).position === 'static') head.style.position = 'relative';
    head.append(rail);
  }

  disconnectedCallback() {
    clearTimeout(this.timer);
    document.removeEventListener('pointerdown', this.onDocDown);
    document.removeEventListener('keydown', this.onDocKey);
  }

  get isOpen() { return !this.menu.hidden; }
  get links() { return [...this.menu.querySelectorAll('a')]; }

  toggle(open = !this.isOpen, focusButton = true) {
    if (open === this.isOpen) return;
    this.menu.hidden = !open;
    this.btn.setAttribute('aria-expanded', String(open));
    if (open) (this.links.find((a) => a.hasAttribute('aria-current')) || this.links[0]).focus();
    else if (focusButton) this.btn.focus();
  }

  onMenuKey(e) {
    const links = this.links;
    const i = links.indexOf(this.shadowRoot.activeElement);
    const go = (n) => { e.preventDefault(); links[(n + links.length) % links.length].focus(); };
    if (e.key === 'ArrowDown') go(i + 1);
    else if (e.key === 'ArrowUp') go(i - 1);
    else if (e.key === 'Home') go(0);
    else if (e.key === 'End') go(links.length - 1);
    else if (e.key === 'Tab') this.toggle(false, false);
  }

  tick() {
    const d = new Date();
    const text = `${String(d.getHours()).padStart(2, '0')}${String(d.getMinutes()).padStart(2, '0')}`;
    if (text !== this.shown) {
      this.digits.forEach((el, k) => {
        if (el.textContent === text[k]) return;
        el.textContent = text[k];
        if (this.shown) { el.classList.remove('flip'); void el.offsetWidth; el.classList.add('flip'); }
      });
      this.shown = text;
      this.btn.setAttribute('aria-label', `${text.slice(0, 2)}:${text.slice(2)}，打开站点菜单`);
    }
    // 对齐到下一分钟的整点
    this.timer = setTimeout(() => this.tick(), 60000 - (d.getSeconds() * 1000 + d.getMilliseconds()) + 20);
  }
}

if (!customElements.get('eu-nixie-menu')) customElements.define('eu-nixie-menu', EuNixieMenu);
