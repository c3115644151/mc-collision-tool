// 碰撞箱微调台的前端行为测试：驱动真实页面断言状态，不靠截图猜。
// 零依赖：Node 20+ 加 --experimental-websocket 提供全局 WebSocket，走 Edge/Chrome 的 CDP。
// 用法：node --experimental-websocket tools/deploy/test_collision_tuner_ui.mjs
import { spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const ROOT = process.cwd();
const PORT = 8791;
const URL_BASE = 'http://127.0.0.1:' + PORT + '/';
const CDP_PORT = 9334;
const ARTIFACTS = join(ROOT, 'build', 'collision');
const ARTIFACT = join(ARTIFACTS, '_ui_probe.json');
const MODEL = join(ARTIFACTS, '_ui_probe_model.json');
const OVERRIDES = join(ROOT, 'tools', 'deploy', 'collision_overrides.json');
const BROWSERS = [
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

class Cdp {
  constructor(ws) {
    this.ws = ws; this.seq = 0; this.pending = new Map();
    this.exceptions = []; this.consoleErrors = [];
    ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const p = this.pending.get(msg.id); this.pending.delete(msg.id);
        if (msg.error) p.reject(new Error(msg.error.message)); else p.resolve(msg.result);
        return;
      }
      if (msg.method === 'Runtime.exceptionThrown') {
        const d = msg.params.exceptionDetails;
        this.exceptions.push((d.exception && d.exception.description) || d.text || 'exception');
      } else if (msg.method === 'Runtime.consoleAPICalled' && msg.params.type === 'error') {
        this.consoleErrors.push(msg.params.args.map((a) => (a.value !== undefined ? a.value : a.description)).join(' '));
      }
    });
  }
  send(method, params) {
    const id = ++this.seq;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params: params || {} }));
    });
  }
  async evaluate(expression, opts) {
    const awaitPromise = !opts || opts.awaitPromise !== false;
    const r = await this.send('Runtime.evaluate', { expression, awaitPromise, returnByValue: true, userGesture: true });
    if (r.exceptionDetails) {
      const d = r.exceptionDetails.exception;
      throw new Error('page threw: ' + ((d && d.description) || JSON.stringify(r.exceptionDetails)));
    }
    return r.result.value;
  }
}

async function connect() {
  const list = await (await fetch('http://127.0.0.1:' + CDP_PORT + '/json/list')).json();
  const page = list.find((t) => t.type === 'page' && t.webSocketDebuggerUrl);
  if (!page) throw new Error('no page target');
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((res, rej) => {
    ws.addEventListener('open', res);
    ws.addEventListener('error', () => rej(new Error('ws error')));
  });
  const cdp = new Cdp(ws);
  await cdp.send('Runtime.enable');
  await cdp.send('Page.enable');
  return cdp;
}

const results = [];
function record(name, ok, detail) {
  results.push({ name, ok, detail });
  console.log((ok ? 'PASS  ' : 'FAIL  ') + name + (detail ? '  - ' + detail : ''));
}
async function test(name, fn) {
  try { record(name, true, await fn()); } catch (e) { record(name, false, e.message); }
}
function assert(cond, msg) { if (!cond) throw new Error(msg); }

const FACES = { up: { uv: [0, 0, 16, 16], texture: 0 }, down: { uv: [0, 0, 16, 16], texture: 0 },
  north: { uv: [0, 0, 16, 16], texture: 0 }, south: { uv: [0, 0, 16, 16], texture: 0 },
  east: { uv: [0, 0, 16, 16], texture: 0 }, west: { uv: [0, 0, 16, 16], texture: 0 } };

function writeFixture() {
  writeFileSync(MODEL, JSON.stringify({
    meta: { format_version: '4.9', model_format: 'java_block' },
    elements: [
      { name: 'seat', from: [2, 8, 2], to: [14, 10, 14], faces: FACES },
      { name: 'body', from: [4, 0, 4], to: [12, 8, 12], faces: FACES },
    ],
  }, null, 2) + '\n');
  writeFileSync(ARTIFACT, JSON.stringify({
    model: MODEL, res: 16,
    cells: { '0,0,0': [[2, 8, 2, 14, 10, 14], [4, 0, 4, 12, 8, 12]] },
  }, null, 2) + '\n');
}

const readOverrides = () => { try { return JSON.parse(readFileSync(OVERRIDES, 'utf8')); } catch (e) { return null; } };

async function main() {
  const browser = BROWSERS.find((p) => existsSync(p));
  if (!browser) throw new Error('no Edge/Chrome found');
  writeFixture();
  let overridesBytes = null;
  try { overridesBytes = readFileSync(OVERRIDES); } catch (e) { overridesBytes = null; }

  const server = spawn(join(ROOT, '.venv', 'Scripts', 'python.exe'),
    [join('tools', 'deploy', 'collision_tuner.py'), '--port', String(PORT)], { stdio: 'ignore' });
  const profile = mkdtempSync(join(tmpdir(), 'collision-tuner-e2e-'));
  const child = spawn(browser, [
    '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    '--disable-extensions', '--disable-sync', '--disable-background-networking',
    '--remote-allow-origins=*', '--remote-debugging-port=' + CDP_PORT,
    '--user-data-dir=' + profile, '--window-size=1500,900',
    '--force-device-scale-factor=1', URL_BASE,
  ], { stdio: 'ignore' });

  let cdp = null;
  try {
    for (let i = 0; i < 60; i++) {
      await sleep(300);
      try { cdp = await connect(); break; } catch (e) { /* 还没起来 */ }
    }
    if (!cdp) throw new Error('CDP never came up on port ' + CDP_PORT);
    const ev = (expr, opts) => cdp.evaluate(expr, opts);
    const waitFor = async (expr, timeoutMs) => {
      const end = Date.now() + (timeoutMs || 15000);
      while (Date.now() < end) { if (await ev(expr)) return true; await sleep(150); }
      return false;
    };

    const ready = await waitFor("document.querySelectorAll('#list .row').length>0 && !!document.querySelector('.cell')");
    assert(ready, '页面没渲染出工件列表或格子');

    await test('左栏列出工件并默认选中第一个', async () => {
      const names = await ev("[...document.querySelectorAll('#list .row .nm')].map(n=>n.textContent)");
      assert(names.includes('_ui_probe'), '列表里没有 _ui_probe：' + names.join(','));
      const title = await ev("document.getElementById('title').textContent");
      assert(title === '_ui_probe', '默认选中 ' + title);
      return names.length + ' 个工件，选中 ' + title;
    });

    await test('三视图是画出来的图，不是字符画', async () => {
      const ok = await waitFor("(function(){var is=[...document.querySelectorAll('.planes img')];return is.length===3&&is.every(function(i){return i.complete&&i.naturalWidth>100})})()", 15000);
      assert(ok, '三张视图没加载出来');
      const info = await ev("(function(){var is=[...document.querySelectorAll('.planes img')];return is.map(function(i){return {w:i.naturalWidth,h:i.naturalHeight,label:i.alt}})})()");
      const legend = await ev("document.querySelectorAll('.legend span').length");
      assert(legend >= 3, '图例缺失 ' + legend);
      return info.map((i) => i.label + ' ' + i.w + '×' + i.h).join(' / ');
    });

    // 视图里的红色像素 = 碰撞箱描边与填充。用它证明叠加层来自 cells，而不是一张模型底图。
    const redCount = (index) => ev("(function(){var img=document.querySelectorAll('.planes img')[" + index + "];" +
      "return fetch(img.src,{cache:'no-store'}).then(function(r){return r.blob()}).then(function(b){return createImageBitmap(b)})" +
      ".then(function(bmp){var c=document.createElement('canvas');c.width=bmp.width;c.height=bmp.height;" +
      "var ctx=c.getContext('2d');ctx.drawImage(bmp,0,0);var d=ctx.getImageData(0,0,c.width,c.height).data;var n=0;" +
      "for(var i=0;i<d.length;i+=4){if(d[i]>200&&d[i+1]<150)n++}return n})})()");

    await test('每格六个数字框，行数等于盒数', async () => {
      const r = await ev("(function(){var rows=[...document.querySelectorAll('.cell tbody tr')];return {rows:rows.length,inputs:rows[0].querySelectorAll('input').length,key:document.querySelector('.cell header .key').textContent}})()");
      assert(r.rows === 2, '行数 ' + r.rows);
      assert(r.inputs === 6, '输入框 ' + r.inputs);
      return r.key + ' · ' + r.rows + ' 行';
    });

    await test('越界的盒不提交，输入框标红', async () => {
      await ev("(function(){var i=document.querySelector('.cell tbody tr input[data-axis=\"4\"]');i.value=20;i.dispatchEvent(new Event('input'));return 1})()");
      await ev("document.querySelector('.cell header .primary').click()");
      await sleep(600);
      const bad = await ev("document.querySelectorAll('.cell tbody tr input.bad').length");
      assert(bad > 0, '没有输入框被标红');
      const saved = readOverrides();
      assert(!saved || !saved._ui_probe, '越界值被写进了 override 文件');
      return bad + ' 个输入框标红，文件未写';
    });

    await test('合法保存改变盒子、Java 与叠加图', async () => {
      const redBefore = await redCount(0);
      await ev("(function(){var rows=[...document.querySelectorAll('.cell tbody tr')];rows[1].remove();var i=document.querySelector('.cell tbody tr input[data-axis=\"4\"]');i.value=10;i.dispatchEvent(new Event('input'));return 1})()");
      const before = await ev("document.querySelector('.java pre').textContent");
      await ev("document.querySelector('.cell header .primary').click()");
      await waitFor("document.querySelector('.cell header .tag').textContent.indexOf('1 盒')>=0", 8000);
      const after = await ev("document.querySelector('.java pre').textContent");
      assert(after !== before, 'Java 没变');
      assert((after.match(/Shapes\.box/g) || []).length === 1, 'Java 盒数 ' + (after.match(/Shapes\.box/g) || []).length);
      const saved = readOverrides();
      assert(saved && saved._ui_probe && saved._ui_probe.cells['0,0,0'], 'override 文件里没有这一格');
      await waitFor("document.querySelectorAll('.planes img')[1].complete && document.querySelectorAll('.planes img')[1].naturalWidth>100", 8000);
      await waitFor("document.querySelectorAll('.planes img')[0].complete && document.querySelectorAll('.planes img')[0].naturalWidth>100", 8000);
      const redAfter = await redCount(0);
      assert(redAfter > 0, '改完盒子视图里没有红色');
      assert(redAfter < redBefore, '少了一个盒子，红像素反而没少：' + redBefore + ' -> ' + redAfter);
      return 'Java 1 盒，视图红像素 ' + redBefore + ' -> ' + redAfter;
    });

    await test('恢复本格默认：文件与 Java 回到求解结果', async () => {
      await ev("(function(){var bs=[...document.querySelectorAll('.cell header button')];bs[bs.length-1].click()})()");
      await waitFor("document.querySelector('.cell header .tag').textContent.indexOf('2 盒')>=0", 8000);
      const saved = readOverrides();
      assert(!saved || !saved._ui_probe, '恢复后 override 里还有这一块');
      const java = await ev("document.querySelector('.java pre').textContent");
      assert((java.match(/Shapes\.box/g) || []).length === 2, 'Java 盒数 ' + (java.match(/Shapes\.box/g) || []).length);
      return 'override 已清，Java 2 盒';
    });

    await test('整块恢复默认按钮同样生效', async () => {
      await ev("(function(){var rows=[...document.querySelectorAll('.cell tbody tr')];rows[0].remove();document.querySelector('.cell header .primary').click();return 1})()");
      await waitFor("document.querySelector('.cell header .tag').textContent.indexOf('1 盒')>=0", 8000);
      assert(readOverrides()._ui_probe, '先要真的写进去');
      await ev("document.getElementById('resetBlock').click()");
      await waitFor("document.querySelector('.cell header .tag').textContent.indexOf('2 盒')>=0", 8000);
      const saved = readOverrides();
      assert(!saved || !saved._ui_probe, '整块恢复后 override 里还有这一块');
      return '整块回默认';
    });

    await test('页面没有抛异常或 console error', async () => {
      assert(cdp.exceptions.length === 0, '异常：' + cdp.exceptions.join(' | '));
      assert(cdp.consoleErrors.length === 0, 'console error：' + cdp.consoleErrors.join(' | '));
      return '干净';
    });
  } finally {
    try { child.kill(); } catch (e) { /* ignore */ }
    try { server.kill(); } catch (e) { /* ignore */ }
    if (overridesBytes) writeFileSync(OVERRIDES, overridesBytes);
    else { try { rmSync(OVERRIDES, { force: true }); } catch (e) { /* ignore */ } }
    for (const path of [ARTIFACT, MODEL]) { try { rmSync(path, { force: true }); } catch (e) { /* ignore */ } }
    try { rmSync(profile, { recursive: true, force: true }); } catch (e) { /* ignore */ }
  }
  const failed = results.filter((r) => !r.ok);
  console.log('\n' + (results.length - failed.length) + '/' + results.length + ' passed');
  if (failed.length) process.exitCode = 1;
}

main().catch((e) => { console.error('FATAL: ' + e.message); process.exitCode = 1; });
