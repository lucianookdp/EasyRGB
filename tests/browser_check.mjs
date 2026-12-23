// Abre a tela do EasyRGB num Chrome/Edge sem janela e confere: sem erros de JavaScript, sem código
// injetado rodando (XSS), sem rolagem para o lado e com os botões principais funcionando.
// Uso: node tests/browser_check.mjs http://127.0.0.1:PORTA/ http://127.0.0.1:PORTA-DO-CELULAR/   -> imprime um JSON com o resultado
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const url = process.argv[2];
const chrome = [
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
].find(existsSync);
if (!chrome) { console.log(JSON.stringify({ skip: "sem Chrome/Edge" })); process.exit(0); }

const port = 9400 + Math.floor(Math.random() * 400);
const profile = mkdtempSync(join(tmpdir(), "easyrgb-e2e-"));
const proc = spawn(chrome, ["--headless=new", "--disable-gpu", "--no-first-run", `--remote-debugging-port=${port}`,
  `--user-data-dir=${profile}`, "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const out = { errors: [], widths: {}, clicks: 0 };
try {
  let targets;
  for (let i = 0; i < 80 && !targets; i++) {
    try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch { await sleep(250); }
  }
  const ws = new WebSocket(targets.find(t => t.type === "page").webSocketDebuggerUrl);
  await new Promise(r => ws.onopen = r);
  let id = 0; const wait = new Map();
  ws.onmessage = e => {
    const m = JSON.parse(e.data);
    if (wait.has(m.id)) { wait.get(m.id)(m); wait.delete(m.id); }
    if (m.method === "Runtime.exceptionThrown") out.errors.push("EXCEPTION " + (m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text));
    if (m.method === "Runtime.consoleAPICalled" && m.params.type === "error")
      out.errors.push("CONSOLE " + m.params.args.map(a => a.value ?? a.description).join(" "));
    if (m.method === "Page.javascriptDialogOpening") { out.errors.push("DIALOG " + m.params.message); }
  };
  const send = (method, params = {}) => new Promise(r => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
  const evalJs = async expr => {
    const r = (await send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true })).result;
    if (r?.exceptionDetails) out.errors.push("CHECK " + (r.exceptionDetails.exception?.description || r.exceptionDetails.text));
    return r?.result?.value;
  };
  await send("Runtime.enable"); await send("Page.enable");
  // como num navegador comum (sem a marca de teste), em português em qualquer PC, e anotando o que a página pede ao servidor sem ninguém clicar
  await send("Page.addScriptToEvaluateOnNewDocument", { source: `Object.defineProperty(Navigator.prototype, 'webdriver', {get: () => false});
    Object.defineProperty(Navigator.prototype, 'languages', {get: () => ['pt-BR']});
    window.__posts = []; { const f = window.fetch; window.fetch = (u, o) => { if (o?.method === 'POST') window.__posts.push(String(u)); return f(u, o); }; }` });
  for (const w of [1440, 768, 375]) {
    await send("Emulation.setDeviceMetricsOverride", { width: w, height: 900, deviceScaleFactor: 1, mobile: w < 500 });
    await send("Page.navigate", { url });
    for (let i = 0; i < 50 && !await evalJs("document.querySelector('#status')?.classList.contains('on') && !!document.querySelector('#presets .preset')"); i++) await sleep(100);
    await sleep(900);   // o que a página faz sozinha logo depois de abrir também conta
    out.widths[w] = await evalJs(`({scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth,
      xss: !!window.__xss, connected: document.querySelector('#status')?.classList.contains('on'),
      broken: document.querySelector('#brokenBar:not([hidden])')?.textContent ?? '',
      presets: document.querySelectorAll('#presets .preset, #presets button').length, posts: window.__posts,
      open: [...document.querySelectorAll('.wiz')].filter(e => !e.hidden).map(e => e.id), news: document.querySelectorAll('.appver .tag').length})`);
    // cada aba: só ela aparece e nada passa da largura
    out.widths[w].tabs = await evalJs(`(async () => {
      const res = [], sleep = ms => new Promise(r => setTimeout(r, ms));
      for (const t of document.querySelectorAll('[role=tab]')) {
        t.click(); await sleep(120);
        const panels = [...document.querySelectorAll('[role=tabpanel]')].filter(p => p.offsetParent !== null || getComputedStyle(p).display !== 'none');
        const wide = [...document.querySelectorAll('.top, .dock, #scroll, #scroll [role=tabpanel]:not([hidden]), .mix, .side')].filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.id || e.className);
        const uneven = [...document.querySelectorAll('.cards')].filter(c => c.offsetParent).flatMap(c => { const rows = {};
          for (const p of c.children) { const b = p.getBoundingClientRect(); (rows[Math.round(b.top)] ||= new Set()).add(Math.round(b.height)); }
          return Object.values(rows).filter(h => h.size > 1).map(h => [...h].join()); });
        // títulos: o primeiro começa no topo da aba e os outros ficam longe do bloco de cima
        const box = e => e.getBoundingClientRect(), pg = panels[0], shown = s => [...pg.querySelectorAll(s)].filter(e => e.offsetParent), ends = shown('.cards, .games, .panel, .alert').map(e => box(e).bottom);
        const titles = shown('.ph').filter(p => { const y = box(p).top, up = ends.filter(b => b <= y + 1);
          return up.length ? y - Math.max(...up) < 20 : y - box(pg).top - parseFloat(getComputedStyle(pg).paddingTop) > 1; }).map(p => p.textContent.trim().slice(0, 30));
        res.push({tab: t.id, selected: t.getAttribute('aria-selected'), panels: panels.map(p => p.id), controls: t.getAttribute('aria-controls'), wide, uneven, titles});
      }
      return res;
    })()`);
    // menus e janelas: abrem inteiros dentro da tela
    out.widths[w].menus = await evalJs(`(async () => {
      const bad = [], sleep = ms => new Promise(r => setTimeout(r, ms)); openTab('cores');
      for (const m of document.querySelectorAll('.menu')) {
        const b = document.querySelector('[popovertarget="' + m.id + '"]'); b.scrollIntoView({block: 'center'}); await sleep(80); b.click(); await sleep(80);
        const r = m.getBoundingClientRect(), items = [...m.querySelectorAll('button:not([hidden])')];
        if (!m.matches(':popover-open') || r.left < 0 || r.top < 0 || r.right > innerWidth || r.bottom > innerHeight || m.scrollWidth > m.clientWidth || items.length < 2) bad.push(m.id + ' ' + JSON.stringify(r));
        m.hidePopover();
      }
      return bad;
    })()`);
    out.widths[w].windows = await evalJs(`(async () => {
      const bad = [], sleep = ms => new Promise(r => setTimeout(r, ms));
      for (const id of Object.keys(WIN).filter(id => id !== 'news')) {   // abrir as novidades apaga a etiqueta, que é conferida mais abaixo
        document.querySelector('[data-open="' + id + '"]').click(); await sleep(250);
        for (const e of document.querySelectorAll('#' + id + ' :is(.wbox, .found, .steps, .golist, .phoff)')) if (e.scrollWidth > e.clientWidth + 1) bad.push(id + ' ' + e.className);
        shutWin(); await sleep(30);
      }
      return bad;
    })()`);
  }
  // as abas também andam pelo teclado
  out.keys = await evalJs(`(() => {
    const seen = [], el = document.querySelector('#tab-cores'); el.click(); el.focus();
    for (const key of ['ArrowRight', 'End', 'ArrowRight', 'ArrowLeft', 'Home']) {
      document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key, bubbles: true, cancelable: true}));
      seen.push(document.activeElement.id + ':' + document.activeElement.getAttribute('aria-selected'));
    }
    return seen;
  })()`);
  // desfazer: um arrasto conta como um passo, atualizar a tela não conta, e num campo de texto o Ctrl+Z é do campo
  out.undo = await evalJs(`(async () => {
    const el = s => document.querySelector(s), tap = () => document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}));
    const key = (k, o = {}, on = document.body) => on.dispatchEvent(new KeyboardEvent('keydown', {key: k, ctrlKey: true, bubbles: true, cancelable: true, ...o}));
    for (let i = 0; i < 3; i++) await loadState(true);
    const r = {fresh: el('#undoLook').hidden}, start = snap();
    tap(); for (const c of ['#100000', '#200000', '#300000']) { S.colors = [c]; changed(); }
    tap(); S.bri = 40; changed(); await loadState(false);
    key('z'); r.one = [S.colors[0], S.bri];
    key('z'); r.start = snap() === start; r.end = el('#undoLook').disabled; r.clean = !el('#dirty').classList.contains('show');
    key('z'); r.still = snap() === start;
    key('y'); key('Z', {shiftKey: true}); r.redo = [S.colors[0], S.bri];
    el('#hex').focus(); key('z', {}, el('#hex')); r.text = S.bri; el('#hex').blur();
    el('#helpBtn').click(); await new Promise(r => setTimeout(r, 50)); key('z'); r.window = S.bri; el('#helpClose').click(); await new Promise(r => setTimeout(r, 50));
    el('#undoLook').click(); r.button = S.bri; key('z');
    return r;
  })()`);
  // preset com o visual inteiro: volta o efeito, o brilho e a cor de cada zona, também depois de mexer neles
  out.whole = await evalJs(`(async () => {
    const el = s => document.querySelector(s), sleep = ms => new Promise(r => setTimeout(r, ms));
    const chip = n => [...document.querySelectorAll('#presets .preset')].find(b => b.textContent === n);
    Object.assign(S, {colors: ['#0000FF', '#00FFFF'], fx: 'respirar', speed: 7, bri: 60, overrides: {0: {2: '#FFFFFF'}}}); changed();
    el('#pname').value = 'Festa'; el('#savePreset').click(); await sleep(600);
    const r = {title: chip('Festa').title, icon: !!chip('Festa').querySelector('svg'), plain: !!chip('Fogo').querySelector('svg')}, now = () => [S.colors[0], S.fx, S.speed, S.bri, S.overrides[0]?.[2], S.preset];
    Object.assign(S, {fx: 'static', bri: 100, overrides: {}}); changed();
    chip('Fogo').click(); r.colors = [S.fx, S.bri];
    chip('Festa').click(); r.first = now();
    S.overrides[0][2] = '#111111'; changed(); chip('Festa').click(); r.again = now();
    return r;
  })()`);
  // efeito por jogo: a escolha vai para as automações e a primeira opção diz de onde vem o efeito
  out.game = await evalJs(`(async () => {
    const sleep = ms => new Promise(r => setTimeout(r, ms)), sel = () => document.querySelector('[data-gf]');
    const pick = async (s, v) => { s.value = v; s.dispatchEvent(new Event('change')); await sleep(900); };
    openTab('automacao'); A.auto = {...A.auto, games: [{process: 'jogo.exe', preset: 'Fogo', enabled: true}]}; renderAuto();
    const r = {first: sel().options[0].textContent, all: [...sel().options].map(o => o.value).join()};
    await pick(sel(), 'estrelas'); r.saved = (await (await fetch('/api/auto')).json()).auto.games[0].effect; r.shown = sel().value;
    await pick(document.querySelector('[data-gp]'), 'Festa'); r.whole = sel().options[0].textContent;
    await pick(sel(), ''); r.none = (await (await fetch('/api/auto')).json()).auto.games[0].effect ?? null;
    return r;
  })()`);
  // nome de um preset: avisa que vai trocar o que já existe, e o lápis muda o nome em tudo que usa o preset
  out.names = await evalJs(`(async () => {
    const el = s => document.querySelector(s), sleep = ms => new Promise(r => setTimeout(r, ms)), all = () => [...document.querySelectorAll('#presets .preset')];
    const chip = n => all().find(b => b.dataset.name === n), label = v => { el('#pname').value = v; el('#pname').dispatchEvent(new Event('input')); return el('#savePreset').textContent; };
    const type = async (n, v, key) => { chip(n).parentElement.querySelector('.edit').click(); el('.ren').value = v; el('.ren').dispatchEvent(new KeyboardEvent('keydown', {key, bubbles: true, cancelable: true})); await sleep(700);
      return [chip(v)?.dataset.name ?? chip(n)?.dataset.name, document.activeElement.dataset.name]; };
    openTab('cores'); el('#saveBtn').click();
    const r = {button: [label('Festa nova'), label(' Festa ')]}; el('#savePreset').click(); await sleep(500); r.once = all().filter(b => b.dataset.name === 'Festa').length;
    A.auto.games[0].preset = 'Festa'; await api('/api/auto', A.auto);
    r.esc = await type('Festa', 'desisti', 'Escape'); r.new = await type('Festa', 'Meu quarto', 'Enter');
    r.game = (await (await fetch('/api/auto')).json()).auto.games[0].preset;
    await api('/api/preset', {name: 'Outro', colors: ['#FFFFFF']}); await type('Meu quarto', 'Outro', 'Enter');
    r.taken = el('#tmsg').textContent; r.kept = !!chip('Meu quarto');
    return r;
  })()`);
  // efeito por peça: a placa-mãe com um, a RAM com outro (também um do próprio chip), e de volta ao de todos
  out.parts = await evalJs(`(async () => {
    const all = () => [...document.querySelectorAll('#devsPc [data-fx]')], sleep = ms => new Promise(r => setTimeout(r, ms));
    const pick = async (i, v) => { const s = all()[i]; s.value = v; s.dispatchEvent(new Event('change')); await sleep(450); };
    Object.assign(S, {fx: 'static', pfx: {}, hw: {}}); changed(); openTab('aparelhos'); await pick(0, 'respirar'); await pick(1, 'ciclo');
    const r = {mine: payload().ui.pfx, shown: all().map(s => s.value), now: document.querySelector('#npFx').textContent}; await commit(false);
    r.saved = JSON.stringify((await (await fetch('/api/state')).json()).last.ui.pfx) === JSON.stringify(r.mine);
    await pick(1, 'hw:Chase'); r.chip = [all()[1].value, Object.fromEntries(Object.entries(S.hw).map(([k, v]) => [k, v.mode])), payload().ui.pfx];
    await pick(0, ''); await pick(1, ''); r.none = [payload().ui.pfx, S.hw]; await commit(false);
    return r;
  })()`);
  // janelas: o teclado entra nelas, Esc e um clique fora fecham, e um atalho para outra aba leva o foco junto
  out.windows = await evalJs(`(async () => {
    const el = s => document.querySelector(s), sleep = () => new Promise(r => setTimeout(r, 60)), r = {}; openTab('cores');
    el('#helpBtn').click(); await sleep(); const first = [...document.querySelectorAll('.wiz')].filter(w => !w.hidden).map(w => w.id).join(); el('#help [data-tab=automacao]').click(); await sleep();
    r.tab = [first, el('[role=tabpanel]:not([hidden])').id, document.activeElement.id, el('#help').hidden && !el('#app').inert];
    el('#helpBtn').click(); await sleep(); el('#help .wbox').click(); await sleep(); r.inside = !el('#help').hidden;
    document.body.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); await sleep(); r.esc = el('#help').hidden;
    el('#phoneBtn').click(); await sleep(); el('#phone').click(); await sleep(); r.outside = el('#phone').hidden;
    return r;
  })()`);
  // adicionar jogo: os programas abertos, os jogos instalados ou um nome digitado
  out.games = await evalJs(`(async () => {
    const el = s => document.querySelector(s), sleep = (ms = 60) => new Promise(r => setTimeout(r, ms)), names = () => [...document.querySelectorAll('#foundGames b')].map(b => b.textContent);
    const type = v => { el('#gameExe').value = v; el('#gameExe').dispatchEvent(new Event('input')); }, enter = () => el('#gameExe').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
    openTab('automacao'); el('.gadd').focus(); el('.gadd').click(); await sleep(700);
    const r = {focus: document.activeElement.id, open: names()};
    type('outro'); r.typed = names(); enter(); r.enter = A.auto.games.at(-1).process;
    type('zel'); r.found = names().length; enter(); await sleep(900);
    const saved = (await (await fetch('/api/auto')).json()).auto.games; r.list = saved.map(g => g.process); r.names = saved.map(g => g.name ?? null);
    document.body.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})); await sleep(); r.back = document.activeElement.dataset.open;
    return r;
  })()`);
  // com um jogo aberto, a barra de baixo diz de quem são as cores que estão nas luzes
  await send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 860, deviceScaleFactor: 1, mobile: false });
  out.ingame = await evalJs(`(() => {
    const now = () => [document.querySelector('#gameNote').hidden, document.querySelector('.okstate').offsetParent !== null], r = {off: now()};
    A.game = {process: 'portal.exe', name: 'Portal', preset: 'Fogo', look: {palette: ['#FF0000']}}; renderGame(); r.text = document.querySelector('#gameNote').textContent; r.on = now();
    const dirty = document.querySelector('#dirty').classList; dirty.add('show'); r.testing = document.querySelector('#gameNote').offsetParent !== null; dirty.remove('show');
    A.game = null; renderGame(); return r;
  })()`);
  // saídas da placa: dar nome, esconder e trazer de volta, sem mexer nas luzes
  out.zones = await evalJs(`(async () => {
    const el = s => document.querySelector(s), sleep = ms => new Promise(r => setTimeout(r, ms)), bad = '<img src=x onerror="window.__xss=1">';
    const zones = () => [...document.querySelectorAll('#devsPc .unit')][0].querySelectorAll('.zone'), list = () => [...zones()].map(z => z.querySelector('.zn').textContent);
    const leds = () => el('#devsPc .phd small').textContent.match(/(\\d+) LED/)[1], dots = () => el('#devsPc .leds').querySelectorAll('i').length;
    const open = n => [...zones()].find(z => z.querySelector('.zn').textContent === n).click();
    const type = async (v, key = 'Enter') => { el('#zname').value = v; el('#zname').dispatchEvent(new KeyboardEvent('keydown', {key, bubbles: true})); await sleep(500); };
    openTab('aparelhos'); await loadState(true); const look = snap();
    const r = {before: list(), leds: [leds(), dots()]};
    open('ARGB'); await type(bad); r.named = list()[5] === bad;
    open(bad); await type('desisti', 'Escape'); r.esc = list()[5] === bad;
    open(bad); el('#zhide').click(); await sleep(500); r.hidden = list(); r.fewer = [leds(), dots()];
    el('[data-hid]').click(); r.more = [el('[data-hid]').getAttribute('aria-expanded'), list().length];
    open(bad); el('#zhide').click(); await sleep(500); r.back = [list()[5] === bad, !!el('[data-hid]')];
    open(bad); await type(''); r.original = list()[5]; r.same = snap() === look;
    open('PCH'); el('#zname').value = 'Chipset'; open('Audio'); await sleep(500); r.other = list()[2];   // clicou direto em outra zona: o nome fica
    closePicker(); await api('/api/zone', {device: 0, zone: 2, name: ''}); await loadState(false);
    return r;
  })()`);
  // pelo teclado, com teclas de verdade: o foco entra no seletor de cor, o Esc volta para a zona e o Enter do nome não abre o seletor de novo
  const press = async (key, vk, text) => {
    for (const type of [text ? "keyDown" : "rawKeyDown", "keyUp"])
      await send("Input.dispatchKeyEvent", { type, key, code: key, windowsVirtualKeyCode: vk, ...(text && type === "keyDown" ? { text } : {}) });
    await sleep(120);
  };
  const at = () => evalJs("({id: document.activeElement.id, zone: document.activeElement.querySelector('.zn')?.textContent, open: !!picking})");
  out.keyboard = [];
  await evalJs("document.querySelector('#devsPc .zone').focus()");
  await press("Enter", 13, "\r"); out.keyboard.push(await at());
  await press("Escape", 27); out.keyboard.push(await at());
  await press("Enter", 13, "\r"); await evalJs("document.querySelector('#zname').focus(); document.querySelector('#zname').value = 'Topo'");
  await press("Enter", 13, "\r"); await sleep(500); out.keyboard.push(await at());
  await evalJs("api('/api/zone', {device: 0, zone: 0, name: ''}).then(() => loadState(false))");
  // novidades: a etiqueta some quando a pessoa abre a janela, e não volta
  out.news = await evalJs(`(async () => {
    const el = s => document.querySelector(s), tags = () => document.querySelectorAll('.appver .tag').length;
    openTab('ajustes'); el('#pg-ajustes .appver').click(); await new Promise(r => setTimeout(r, 600));
    const r = {open: !el('#news').hidden, tags: tags()}; el('#newsClose').click(); await loadState(true); r.after = tags(); openTab('cores');
    return r;
  })()`);
  // clica nos botões principais: efeitos, presets e pílulas dos periféricos
  out.clicks = await evalJs(`(async () => {
    let n = 0; const sleep = ms => new Promise(r => setTimeout(r, ms));
    for (const sel of ['#fxseg button', '#presets .preset', '[data-pe]', '#mode button']) {
      for (const b of [...document.querySelectorAll(sel)].slice(0, 12)) { b.click(); n++; await sleep(60); }
    }
    return n;
  })()`);
  await sleep(1500);
  out.xss_after_clicks = await evalJs("!!window.__xss");
  // imagem arrastada: PNG vira paleta, SVG é recusado e soltar fora do cartão não abre o arquivo
  out.image = await evalJs(`(async () => {
    const sleep = ms => new Promise(r => setTimeout(r, ms));
    const c = document.createElement('canvas'); c.width = c.height = 40;
    const x = c.getContext('2d'); x.fillStyle = '#00c853'; x.fillRect(0, 0, 40, 40);
    const png = new File([await new Promise(r => c.toBlob(r))], 'g.png', {type: 'image/png'});
    const drop = async (sel, file) => { const dt = new DataTransfer(); dt.items.add(file);
      const ev = new DragEvent('drop', {bubbles: true, cancelable: true, dataTransfer: dt});
      document.querySelector(sel).dispatchEvent(ev); await sleep(1500); return ev.defaultPrevented; };
    S.colors = ['#FF0000'];
    await drop('#palCard h2', png); const png_colors = [...S.colors];
    await drop('#palCard h2', new File(['<svg/>'], 'a.svg', {type: 'image/svg+xml'})); const after_svg = [...S.colors];
    const outside = await drop('header', png);
    return {png_colors, after_svg, outside};
  })()`);
  // digitar uma paleta muda na hora a prévia das luzes e o nome lá embaixo; salvar sem nome não some com o campo
  out.typed = await evalJs(`(async () => {
    const sleep = ms => new Promise(r => setTimeout(r, ms)), hex = document.querySelector('#hex');
    document.querySelector('#fxseg [data-v=arcoiris]').click(); const way = !document.querySelector('#wdirRow').hidden;   // o arco-íris também tem direção
    document.querySelector('#fxseg [data-v=static]').click(); document.querySelector('#presets .preset').click(); await sleep(500);
    const sent = payload().ui.preset;   // o nome do preset vai junto: Recentes, a bandeja e o atalho de próximo preset usam
    hex.value = '#00FF00'; hex.dispatchEvent(new Event('input', {bubbles: true})); await sleep(60);
    const cv = document.querySelector('#leds'), led = [...cv.getContext('2d').getImageData(7 * devicePixelRatio, cv.height / 2, 1, 1).data].slice(0, 3); await sleep(640);
    const r = {way, led, name: document.querySelector('#npName').textContent, kept: hex.value, sent, then: payload().ui.preset};
    document.querySelector('#saveBtn').click(); document.querySelector('#pname').value = ''; document.querySelector('#savePreset').click(); await sleep(100);
    r.row = !document.querySelector('#saveRow').hidden; document.querySelector('#saveBtn').click();
    return r;
  })()`);
  // jogo ligado a um preset que foi apagado: a lista mostra o nome dele, não o primeiro da lista como se fosse o escolhido
  out.gone = await evalJs(`(() => { const s = document.createElement('select'); s.innerHTML = presetOptions('Apagado'); return s.value; })()`);
  // nenhum aparelho encontrado: a tela diz o que fazer, na aba Aparelhos e no assistente
  out.none = await evalJs(`(async () => {
    const sleep = ms => new Promise(r => setTimeout(r, ms)), app = document.querySelector('#app'), wiz = document.querySelector('#wiz');
    S.devices = []; S.connected = true; render(); openTab('aparelhos'); WIZ.shown = false; openWizard(); await sleep(50);
    const read = el => ({steps: el.querySelectorAll('li').length, buttons: [...el.querySelectorAll('button')].filter(b => b.offsetParent).length,
      link: el.querySelector('a[href="https://openrgb.org/devices.html"]') !== null});
    const r = {page: read(document.querySelector('#devsPc')), wizard: read(document.querySelector('#wizDevs'))};
    r.held = app.inert && wiz.contains(document.activeElement);   // com a janela aberta, o teclado não passeia atrás dela
    document.querySelector('#wizSkip').click(); await sleep(50); r.closed = wiz.hidden; r.freed = !app.inert;
    return r;
  })()`);
  out.xss_after_clicks ||= await evalJs("!!window.__xss");
  // leitor de tela: todo controle tem um nome, em todas as abas e janelas
  await evalJs("A.auto = {...A.auto, games: [{process: 'jogo.exe', preset: 'Fogo'}], schedule: [{time: '18:00', action: 'preset', value: 'Fogo'}, {time: '23:00', action: 'brightness', value: 20}]}; renderAuto()");
  await send("Accessibility.enable"); out.nameless = [];
  for (const [where, open] of [...["cores", "aparelhos", "automacao", "ajustes"].map(t => [t, `openTab('${t}')`]), ...(await evalJs("Object.keys(WIN)")).map(w => [w, `document.querySelector('[data-open="${w}"]').click()`])]) {
    await evalJs(open); await sleep(150);
    for (const n of (await send("Accessibility.getFullAXTree")).result.nodes)
      if (!n.ignored && /^(button|checkbox|textbox|combobox|slider|spinbutton|link|tab|dialog|InputTime)$/.test(n.role?.value) && !n.name?.value.trim()) out.nameless.push(where + " " + n.role.value);
    await evalJs("shutWin()");
  }
  await send("Accessibility.disable");
  // a janela fechou com uma cor testada: ao abrir de novo, ela continua por aplicar, e Descartar volta ao visual salvo
  await send("Page.navigate", { url }); await sleep(1500);
  await evalJs(`(async () => { const sleep = ms => new Promise(r => setTimeout(r, ms)); Object.assign(S, {colors: ['#0000FF'], fx: 'static', pfx: {}, hw: {}, overrides: {}}); changed(); await sleep(200); await commit(false);
    S.colors = ['#123456']; changed(); await sleep(400); })()`);
  await send("Page.navigate", { url }); await sleep(1500);
  out.reopened = await evalJs(`(async () => {
    const r = {color: S.colors[0], dirty: document.querySelector('#dirty').classList.contains('show'), applied: JSON.parse(S.applied).c};
    document.querySelector('#discard').click(); await new Promise(r => setTimeout(r, 500));
    r.discarded = [S.colors, (await (await fetch('/api/state')).json()).preview, document.querySelector('#dirty').classList.contains('show')];
    return r;
  })()`);
  // em espanhol muitos textos são iguais ao original: a tradução não pode se repetir para sempre (a página travava)
  await send("Page.navigate", { url: url + "?lang=es" });
  await sleep(2500);
  out.es = await Promise.race([evalJs("document.documentElement.lang"), sleep(8000).then(() => "travou")]);
  await evalJs("document.body.innerHTML = ''; toast('x')");   // depois do "Desfazer tudo" só sobra a despedida: um aviso atrasado não pode dar erro
  await send("Page.navigate", { url: process.argv[3] }); await sleep(1500);
  out.phone = await evalJs("({xss: !!window.__xss, presets: [...document.querySelectorAll('.preset span')].map(s => s.textContent)})");
  await send("Emulation.setDeviceMetricsOverride", { width: 320, height: 640, deviceScaleFactor: 1, mobile: true });   // celular estreito, com o texto mais comprido (espanhol)
  out.phone.narrow = await evalJs("BOOT.t['Acesas'] = 'Encendidas'; render(); document.documentElement.scrollWidth");
  ws.close();
} catch (e) {
  out.errors.push("SCRIPT " + e);
} finally {
  proc.kill();
  await sleep(500);
  try { rmSync(profile, { recursive: true, force: true }); } catch {}
}
console.log(JSON.stringify(out));
process.exit(0);
