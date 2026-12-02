export default function (component) {
  const { parentElement, data, setTriggerValue } = component;
  const root = parentElement;
  const $ = (selector) => root.querySelector(selector);
  const $$ = (selector) => [...root.querySelectorAll(selector)];
  const controller = new AbortController();
  const on = (el, event, fn) => el?.addEventListener(event, fn, { signal: controller.signal });
  const icons = {
    forge: '<path d="M5 25V7l11-4 11 4v18l-11 5z"/><path d="M5 7l11 5 11-5M16 12v18M10 17l6 3 6-3M10 22l6 3 6-3"/>',
    'arrow-right': '<path d="M4 12h16m-6-6 6 6-6 6"/>',
    'arrow-up-right': '<path d="M6 18 18 6M6 6h12v12"/>',
    'chevron-right': '<path d="m9 5 7 7-7 7"/>',
    compare: '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M12 4v16M6.5 8v8m11-8v8"/>',
    moon: '<path d="M20.5 14A9 9 0 0 1 10 3.5 9 9 0 1 0 20.5 14Z"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/>',
    menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
    shield: '<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6z"/><path d="m8 12 3 3 5-6"/>',
    scan: '<path d="M8 3H5a2 2 0 0 0-2 2v3m13-5h3a2 2 0 0 1 2 2v3M3 16v3a2 2 0 0 0 2 2h3m8 0h3a2 2 0 0 0 2-2v-3M3 12h18"/><path d="m8 16 3 2 5-3"/>',
    sliders: '<path d="M4 6h4m4 0h8M4 12h10m4 0h2M4 18h4m4 0h8"/><circle cx="10" cy="6" r="2"/><circle cx="16" cy="12" r="2"/><circle cx="10" cy="18" r="2"/>',
    drawing: '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/><circle cx="11" cy="14" r="3"/><path d="M7 18h9"/>',
    'check-circle': '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
    'x-circle': '<circle cx="12" cy="12" r="9"/><path d="m9 9 6 6m0-6-6 6"/>',
    alert: '<path d="m10.3 4-8 14a2 2 0 0 0 1.7 3h16a2 2 0 0 0 1.7-3l-8-14a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4m0 4h.01"/>',
    check: '<path d="m5 12 4 4L19 6"/>',
    expand: '<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/>',
    rotate: '<path d="M3 11a9 9 0 1 1 2 7M3 4v7h7"/>',
    more: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
    star: '<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-3-5.6 3 1.1-6.2L3 9.6l6.2-.9z"/>',
    download: '<path d="M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5"/>',
    layers: '<path d="m12 3 10 6-10 6L2 9zM2 13l10 6 10-6M2 17l10 6 10-6"/>',
    sparkles: '<path d="m12 3 2.7 6.3L21 12l-6.3 2.7L12 21l-2.7-6.3L3 12l6.3-2.7zM20 2v4m-2-2h4"/>',
    x: '<path d="m6 6 12 12M18 6 6 18"/>',
    settings: '<path d="m9 3-.6 3-2 1.2-2.9-1-3 5.2L3 13v2.3l-2.5 1.6 3 5.2 2.9-1 2 1.2.6 3h6l.6-3 2-1.2 2.9 1 3-5.2L21 15.3V13l2.5-1.6-3-5.2-2.9 1-2-1.2-.6-3Z" transform="translate(2 -1) scale(.83)"/><circle cx="12" cy="12" r="3"/>',
  };
  function icon(name) {
    return `<svg class="icon" viewBox="0 0 ${name === 'forge' ? '32 32' : '24 24'}" aria-hidden="true" focusable="false">${icons[name] || icons.drawing}</svg>`;
  }
  $$('[data-icon]').forEach((el) => { el.innerHTML = icon(el.dataset.icon); });
  function readSetting(name, fallback) {
    try { return localStorage.getItem(name) || fallback; } catch { return fallback; }
  }
  function saveSetting(name, value) {
    try { localStorage.setItem(name, value); } catch { /* Storage can be unavailable in embedded browsers. */ }
  }
  const media = matchMedia('(prefers-color-scheme: dark)');
  function appearance() {
    const pref = readSetting('forge-appearance', 'system');
    return pref === 'system' ? (media.matches ? 'dark' : 'light') : pref;
  }
  function setAppearance(pref) {
    saveSetting('forge-appearance', pref);
    document.documentElement.dataset.forgeTheme = appearance();
    window.dispatchEvent(new CustomEvent('forge-appearance'));
  }
  function syncAppearance() {
    const dark = appearance() === 'dark';
    document.documentElement.dataset.forgeTheme = dark ? 'dark' : 'light';
    if (data.settings && data.mode !== 'before') {
      const accents = {
        blue: {light:['#0066cc','#0057b0'],dark:['#73b7ff','#9accff']},
        indigo: {light:['#5146b8','#40358f'],dark:['#b6aaff','#cbbfff']},
        teal: {light:['#08736d','#065c57'],dark:['#69d2c6','#90e4da']},
      };
      const pair = accents[data.settings.accent][dark ? 'dark' : 'light'];
      document.documentElement.style.setProperty('--accent',pair[0]);
      document.documentElement.style.setProperty('--accent-hover',pair[1]);
      document.documentElement.style.setProperty('--focus',pair[0]);
      document.documentElement.style.setProperty('--forge-ui-font',data.settings.font === 'mono'
        ? 'ui-monospace,Consolas,"Forge CJK",monospace'
        : '-apple-system,BlinkMacSystemFont,"Segoe UI","Forge CJK",sans-serif');
      document.documentElement.style.fontSize=`calc(100% * ${data.settings.scale})`;
    }
    const theme = $('#theme-button');
    if (theme) { theme.innerHTML = icon(dark ? 'sun' : 'moon'); theme.setAttribute('aria-label', dark ? '切换到浅色模式' : '切换到深色模式'); }
    $('#dark-switch')?.setAttribute('aria-checked', String(dark));
    $('#system-switch')?.setAttribute('aria-checked', String(readSetting('forge-appearance', 'system') === 'system'));
    $$('[data-token]').forEach((el) => {
      const value = getComputedStyle(document.documentElement).getPropertyValue(`--${el.dataset.token}`).trim();
      el.querySelector('small').textContent = value.toUpperCase();
      el.setAttribute('aria-label', `复制${el.querySelector('strong').textContent} ${value}`);
    });
  }
  on(window, 'forge-appearance', syncAppearance);
  on(media, 'change', () => { if (readSetting('forge-appearance', 'system') === 'system') setAppearance('system'); });
  if (data.settings) saveSetting('forge-appearance',data.settings.appearance);
  syncAppearance();
  function toggleTheme() { setAppearance(appearance() === 'dark' ? 'light' : 'dark'); }
  on($('#theme-button'), 'click', toggleTheme);
  on($('#dark-switch'), 'click', () => { toggleTheme(); complete('appearance'); });
  on($('#system-switch'), 'click', () => {
    setAppearance(readSetting('forge-appearance', 'system') === 'system' ? appearance() : 'system');
    complete('appearance');
  });
  function setSolid(value) {
    document.documentElement.dataset.forgeSolid = String(value);
    $('#solid-switch')?.setAttribute('aria-checked', String(value));
    saveSetting('forge-solid', String(value));
  }
  setSolid(data.settings ? data.settings.solid : readSetting('forge-solid', 'false') === 'true');
  on($('#solid-switch'), 'click', (event) => { setSolid(event.currentTarget.getAttribute('aria-checked') !== 'true'); complete('appearance'); });
  const reduceMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  function scrollToSection(id) {
    const target = root.querySelector(`#${id}`) || document.getElementById(id);
    if (target) target.scrollIntoView({ behavior: reduceMotion() ? 'instant' : 'smooth', block: 'start' });
    const mobileMenu = $('#mobile-menu');
    if (mobileMenu) { mobileMenu.hidden = true; $('#mobile-menu-button').setAttribute('aria-expanded', 'false'); }
  }
  $$('[data-scroll],[data-local]').forEach((el) => on(el, 'click', (event) => { event.preventDefault(); scrollToSection(el.dataset.scroll || el.dataset.local); }));
  $$('[data-workflow]').forEach((el) => on(el, 'click', () => {
    const tab=[...document.querySelectorAll('.stTabs [role="tab"]')].find((tab)=>tab.textContent.trim()===el.dataset.workflow);
    tab?.click();
    scrollToSection('workspace');
  }));
  on($('#settings-button'),'click',()=>{
    const sidebar = document.querySelector('[data-testid="stSidebar"]');
    if (sidebar?.dataset.collapsed === 'false') {
      sidebar.querySelector('input,select')?.focus();
      return;
    }
    const expand=document.querySelector('[data-testid="stSidebarCollapsedControl"] button, [data-testid="stExpandSidebarButton"], [data-testid="collapsedControl"] button');
    expand?.click();
  });
  on($('#mobile-menu-button'), 'click', () => {
    const menu = $('#mobile-menu'); menu.hidden = !menu.hidden;
    $('#mobile-menu-button').setAttribute('aria-expanded', String(!menu.hidden));
  });
  on(root, 'keydown', (event) => {
    if (event.key === 'Escape' && $('#mobile-menu') && !$('#mobile-menu').hidden) {
      $('#mobile-menu').hidden = true; $('#mobile-menu-button').setAttribute('aria-expanded', 'false'); $('#mobile-menu-button').focus();
    }
  });
  if ($('.forge-shell')) {
    const before = data.mode === 'before';
    document.documentElement.dataset.forgeDesign = before ? 'before' : 'after';
    $('.landing').hidden = before;
    $('#legacy-notice').hidden = !before;
    $('#compare-label').textContent = before ? '返回新设计' : '查看优化前';
    $('#compare').setAttribute('aria-pressed', String(before));
    $('#compare').hidden = !data.showcase;
    $('.header-separator').hidden = !data.showcase || before;
    // The old layout has no landing sections; keep only working destinations visible.
    $$('[data-local]').forEach((el) => { el.hidden = before; });
    $$('[data-showcase]').forEach((el) => { el.hidden = !data.showcase || (before && el.id !== 'compare'); });
    on($('#compare'), 'click', () => {
      saveSetting('forge-return', 'comparison');
      setTriggerValue('mode', before ? 'after' : 'before');
    });
    let selectedPart = data.part || 'flange';
    const names = { flange: '法兰', plate: '安装底板', bracket: 'L 形支架' };
    function drawing(part) {
      const m = data.examples[part];
      const x = (n) => Number(n.toFixed(2));
      const grid = Array.from({length:19}, (_,i) => `<path class="grid-line" d="M${i*20} 0v280M0 ${i*20}h360"/>`).join('');
      let shapes = '', dims = '';
      if (part === 'flange') {
        const scale = 180 / m.od, r = m.od*scale/2, pcd = m.pcd*scale/2;
        shapes = `<circle class="part-outline" cx="180" cy="140" r="${r}"/><circle class="hole" cx="180" cy="140" r="${m.id*scale/2}"/><circle class="center-line" cx="180" cy="140" r="${pcd}"/>`;
        for (let i=0; i<m.hole_n; i++) {
          const a=i*2*Math.PI/m.hole_n;
          shapes += `<circle class="hole" cx="${x(180+Math.cos(a)*pcd)}" cy="${x(140-Math.sin(a)*pcd)}" r="${m.hole_d*scale/2}"/>`;
        }
        dims = `<path class="dimension-line" d="M90 45V21m180 24V21M90 27h180m-183-3 6 6m174-6 6 6M278 140h45m-10-3 6 6"/><text class="dimension" x="180" y="19" text-anchor="middle">Ø${m.od}</text><text class="dimension" x="180" y="263" text-anchor="middle">${m.hole_n} × Ø${m.hole_d} · PCD Ø${m.pcd}</text><text class="dimension" x="187" y="144">Ø${m.id}</text>`;
      } else {
        const scale = Math.min(230/m.length,150/m.width), w=m.length*scale, h=m.width*scale;
        const left=180-w/2, top=140-h/2;
        if (part === 'plate') shapes = `<rect class="part-outline" x="${left}" y="${top}" width="${w}" height="${h}"/>`;
        else { const leg=m.leg*scale; shapes = `<path class="part-outline" d="M${left} ${top}h${leg}v${h-leg}h${w-leg}v${leg}H${left}Z"/>`; }
        for (const hole of m.holes) shapes += `<circle class="hole" cx="${x(180+hole.x*scale)}" cy="${x(140-hole.y*scale)}" r="${x(hole.d*scale/2)}"/>`;
        dims = `<path class="dimension-line" d="M${left} ${top-8}V32m${w} ${top-32}V32M${left} 38h${w}M${left+w+8} ${top}h20m-20 ${h}h20M${left+w+22} ${top}v${h}"/><text class="dimension" x="180" y="29" text-anchor="middle">${m.length}</text><text class="dimension" x="${left+w+26}" y="144">${m.width}</text><text class="dimension" x="180" y="255" text-anchor="middle">${m.holes.length} × Ø${m.holes[0].d} · t = ${m.thickness}</text>`;
      }
      return `<svg class="drawing-svg" viewBox="0 0 360 280" role="img" aria-label="${names[part]}参数示意，单位毫米">${grid}<path class="center-line" d="M30 140h300M180 10v260"/>${shapes}${dims}</svg>`;
    }
    $$('[data-drawing]').forEach((el) => { el.innerHTML = drawing(el.dataset.drawing); });
    function selectPart(part) {
      selectedPart = part;
      const m=data.examples[part];
      $('#hero-drawing').innerHTML = drawing(part);
      $('#paper-source').textContent = data.sources[part];
      $('#paper-part').textContent = names[part];
      $('#paper-material').textContent = `${m.material} · ${m.thickness} mm`;
      $('#template-description').textContent = `已选择${names[part]}，可在工作台调整尺寸。`;
      $$('[data-part]').forEach((el) => { el.classList.toggle('selected',el.dataset.part === part); el.setAttribute('aria-pressed',String(el.dataset.part === part)); });
    }
    selectPart(selectedPart);
    $$('[data-part]').forEach((el) => on(el, 'click', () => selectPart(el.dataset.part)));
    on($('#use-template'), 'click', () => { saveSetting('forge-return','workspace'); setTriggerValue('template', selectedPart); });
    const returnTo = readSetting('forge-return','none');
    if (returnTo !== 'none') {
      try { localStorage.removeItem('forge-return'); } catch { /* Optional navigation hint. */ }
      requestAnimationFrame(() => {
        const target=returnTo === 'workspace' ? document.getElementById('workspace') : root.host || root;
        target?.scrollIntoView({behavior:'instant',block:'start'});
      });
    }
  }
  // The design system uses real DOM controls. Its data is local demonstration state.
  const completed = new Set();
  function complete(name) {
    completed.add(name);
    if ($('#demo-progress')) { $('#demo-progress').value=completed.size; $('#progress-value').textContent=`${completed.size} / 4`; }
  }
  const feedback = (message) => { if ($('#button-feedback')) $('#button-feedback').textContent = message; };
  function applyCard(name, material, quantity) {
    $('#preview-name').textContent=name;
    $('#details-name').textContent=name;
    $('#preview-meta').textContent=`${material} · 数量 ${quantity} · 交互演示`;
    $('#demo-name').value=name;
  }
  on($('#save-demo'), 'click', () => { feedback('设置已保存。本次操作仅作用于组件演示。'); $('#save-demo').innerHTML=icon('check')+'已保存'; complete('save'); });
  on($('#demo-form'), 'submit', (event) => {
    event.preventDefault(); const name=$('#demo-name').value.trim();
    if (!name) { $('#name-error').textContent='请输入零件名称。'; $('#demo-name').setAttribute('aria-invalid','true'); $('#demo-name').focus(); return; }
    $('#name-error').textContent=''; $('#demo-name').removeAttribute('aria-invalid');
    applyCard(name,$('#demo-material').value,$('#demo-quantity').value); feedback(`演示卡片已更新：${name}。`); complete('input');
  });
  on($('#demo-name'), 'input', () => { $('#name-error').textContent=''; $('#demo-name').removeAttribute('aria-invalid'); });
  const dialog=$('#demo-dialog');
  on($('#preview-dialog'), 'click', () => { $('#dialog-name').value=$('#demo-name').value; dialog.showModal(); $('#dialog-name').focus(); complete('dialog'); });
  on(dialog, 'keydown', (event) => {
    if (event.key !== 'Tab') return;
    const fields = [...dialog.querySelectorAll('button:not(:disabled),input:not(:disabled)')];
    const first = fields[0], last = fields[fields.length - 1];
    const active = root.activeElement;
    if (event.shiftKey && active === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && active === last) { event.preventDefault(); first.focus(); }
  });
  on($('#close-dialog'), 'click', () => dialog.close());
  on($('#cancel-dialog'), 'click', () => dialog.close());
  on(dialog, 'click', (event) => { if (event.target===dialog) { const r=dialog.getBoundingClientRect(); if (event.clientX<r.left || event.clientX>r.right || event.clientY<r.top || event.clientY>r.bottom) dialog.close(); } });
  on($('#dialog-form'), 'submit', (event) => {
    event.preventDefault(); const name=$('#dialog-name').value.trim();
    if (!name) { $('#dialog-name').setCustomValidity('请输入名称。'); $('#dialog-name').reportValidity(); return; }
    applyCard(name,$('#demo-material').value,$('#demo-quantity').value); dialog.close(); feedback(`名称已保存：${name}。`); complete('input');
  });
  on($('#dialog-name'), 'input', () => $('#dialog-name').setCustomValidity(''));
  const menu=$('#action-menu');
  function closeMenu(returnFocus=false) { if (menu) { menu.hidden=true; $('#more-menu').setAttribute('aria-expanded','false'); if (returnFocus) $('#more-menu').focus(); } }
  on($('#more-menu'), 'click', () => { menu.hidden=!menu.hidden; $('#more-menu').setAttribute('aria-expanded',String(!menu.hidden)); if (!menu.hidden) menu.querySelector('button').focus(); });
  on($('#fill-example'), 'click', () => { $('#demo-name').value='法兰'; $('#demo-material').value='Q235B'; $('#demo-quantity').value='1'; closeMenu(true); });
  on($('#clear-input'), 'click', () => { $('#demo-form').reset(); closeMenu(); $('#demo-name').focus(); });
  on(document, 'pointerdown', (event) => { if (menu && !event.composedPath().some((el)=>el?.classList?.contains('menu-wrap'))) closeMenu(); });
  on(root, 'keydown', (event) => {
    if (!menu || menu.hidden) return;
    const items=[...menu.querySelectorAll('button')];
    if (event.key==='Escape') { event.preventDefault(); closeMenu(true); }
    if (['ArrowDown','ArrowUp','Home','End'].includes(event.key)) {
      event.preventDefault(); let index=items.indexOf(root.activeElement);
      if (event.key==='Home') index=0; else if (event.key==='End') index=items.length-1; else index=(index+(event.key==='ArrowDown'?1:-1)+items.length)%items.length;
      items[index].focus();
    }
  });
  on($('#density-range'), 'input', (event) => { const value=event.currentTarget.value; $('#density-value').textContent=`${value} px`; $('#demo-preview').style.setProperty('--demo-padding',`${value}px`); });
  function selectView(view) {
    $$('[data-card-view]').forEach((el) => { const active=el.dataset.cardView===view; el.setAttribute('aria-selected',String(active)); el.tabIndex=active?0:-1; });
    $('#demo-preview').hidden=view!=='card'; $('#demo-details').hidden=view!=='details'; $('#demo-card-panel').setAttribute('aria-labelledby',view==='card'?'tab-card':'tab-details');
  }
  $$('[data-card-view]').forEach((el) => {
    on(el,'click',()=>selectView(el.dataset.cardView));
    on(el,'keydown',(event)=>{ if (['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) { event.preventDefault(); const view=event.key==='Home'?'card':event.key==='End'?'details':el.dataset.cardView==='card'?'details':'card'; selectView(view); $(`[data-card-view="${view}"]`).focus(); } });
  });
  on($('#favorite-demo'),'click',()=>{const el=$('#favorite-demo');const value=el.getAttribute('aria-pressed')!=='true';el.setAttribute('aria-pressed',String(value));el.setAttribute('aria-label',value?'取消收藏演示卡片':'收藏演示卡片');$('#symbol-feedback').textContent=value?'演示卡片已收藏。':'已取消收藏。';});
  $$('[data-symbol]').forEach((el)=>on(el,'click',()=>{$('#symbol-feedback').textContent=`已选择「${el.getAttribute('aria-label')}」图标。`;}));
  $$('[data-token]').forEach((el)=>on(el,'click',async()=>{
    const value=getComputedStyle(document.documentElement).getPropertyValue(`--${el.dataset.token}`).trim();
    const detail=$('.color-detail');
    try { await navigator.clipboard.writeText(value); detail.textContent=`已复制 ${value.toUpperCase()}`; }
    catch { detail.textContent=`颜色值 ${value.toUpperCase()}，当前浏览器未开放剪贴板权限，可手动复制。`; }
  }));
  on($('#reset-demo'),'click',()=>{
    completed.clear(); $('#demo-progress').value=0; $('#progress-value').textContent='0 / 4';
    $('#demo-form').reset(); $('#dialog-form').reset(); $('#dialog-name').setCustomValidity('');
    applyCard('未命名零件','Q235B','1'); $('#demo-name').value='';
    $('#name-error').textContent=''; $('#demo-name').removeAttribute('aria-invalid');
    $('#save-demo').innerHTML=icon('check')+'保存设置';
    $('#favorite-demo').setAttribute('aria-pressed','false'); $('#favorite-demo').setAttribute('aria-label','收藏演示卡片');
    $('#density-range').value='24'; $('#density-value').textContent='24 px'; $('#demo-preview').style.removeProperty('--demo-padding');
    selectView('card'); closeMenu(); setSolid(false); setAppearance('system'); completed.clear();
    $('.color-detail').textContent='点击色块，查看并复制颜色值'; $('#symbol-feedback').textContent='统一线宽的矢量图标，随外观自适应';
    feedback('演示已重置，可重新体验。');
  });
  return () => { controller.abort(); if (dialog?.open) dialog.close(); };
}
