// 验收：把三张截图那一刻的页面事实打印出来（DOM 断言，不靠看截图）
import { spawn } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const ROOT = process.cwd();
const PORT = 8794;
const CDP_PORT = 9337;
const OVERRIDES = join(ROOT, 'artwork', 'overrides', 'collision_overrides.json');
const BROWSERS = [
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
class Cdp {
  constructor(ws) { this.ws = ws; this.seq = 0; this.pending = new Map();
    ws.addEventListener('message', (ev) => { const m = JSON.parse(ev.data);
      if (m.id && this.pending.has(m.id)) { const p = this.pending.get(m.id); this.pending.delete(m.id);
        if (m.error) p.reject(new Error(m.error.message)); else p.resolve(m.result); } }); }
  send(method, params) { const id = ++this.seq;
    return new Promise((resolve, reject) => { this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params: params || {} })); }); }
  async evaluate(expression) {
    const r = await this.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true, userGesture: true });
    if (r.exceptionDetails) throw new Error('page threw: ' + JSON.stringify(r.exceptionDetails.exception && r.exceptionDetails.exception.description));
    return r.result.value;
  }
}
async function connect() {
  const list = await (await fetch('http://127.0.0.1:' + CDP_PORT + '/json/list')).json();
  const page = list.find((t) => t.type === 'page' && t.webSocketDebuggerUrl);
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.addEventListener('open', res); ws.addEventListener('error', () => rej(new Error('ws'))); });
  const cdp = new Cdp(ws);
  await cdp.send('Runtime.enable'); await cdp.send('Page.enable');
  return cdp;
}
const before = (() => { try { return readFileSync(OVERRIDES, 'utf8'); } catch (e) { return null; } })();
const browser = BROWSERS.find((p) => existsSync(p));
const server = spawn(join(ROOT, '.venv', 'Scripts', 'python.exe'),
  [join('tools', 'deploy', 'collision_tuner.py'), '--port', String(PORT)], { stdio: 'ignore' });
const profile = mkdtempSync(join(tmpdir(), 'studio-verify-'));
const child = spawn(browser, ['--headless=new', '--disable-gpu', '--enable-unsafe-swiftshader', '--use-angle=swiftshader',
  '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--remote-allow-origins=*',
  '--remote-debugging-port=' + CDP_PORT, '--user-data-dir=' + profile, '--window-size=1600,960',
  '--force-device-scale-factor=1', 'http://127.0.0.1:' + PORT + '/'], { stdio: 'ignore' });

const facts = {};
try {
  let cdp = null;
  for (let i = 0; i < 80 && !cdp; i++) { await sleep(300); try { cdp = await connect(); } catch (e) {} }
  if (!cdp) throw new Error('no cdp');
  for (let i = 0; i < 60; i++) { if ((await cdp.evaluate("document.querySelectorAll('#list .row').length")) > 50) break; await sleep(300); }

  // 1) 茶壶两杯
  await cdp.evaluate("select('tea_pot', 'facing=north,cup_count=2')");
  await sleep(2200);
  facts.tea = await cdp.evaluate("({ state: S.state, cells: Object.keys(S.cells).length, boxes: Object.values(S.cells).reduce((n,v)=>n+v.length,0), chip: document.getElementById('insp-state').textContent, select: document.getElementById('state').value, rows: document.querySelectorAll('#list .row.sub').length })");

  // 2) 许愿井贴图口径
  await cdp.evaluate("select('wishing_well')");
  await sleep(2200);
  facts.uvBefore = await cdp.evaluate("document.getElementById('uv-panel').textContent");
  await cdp.evaluate("document.querySelector('#uv-panel .uv-row[data-uv]').click()");
  await sleep(1200);
  facts.uv = await cdp.evaluate("(function(){ const w = document.querySelector('#uv-panel .shotwrap'); if (!w) return null; const img = w.querySelector('img'); const m = w.querySelector('.mark'); return { imgW: img.naturalWidth, loaded: img.complete && img.naturalWidth > 0, cap: w.querySelector('.cap').textContent, markLeftPct: m.style.left, markTopPct: m.style.top, thresh: document.getElementById('uv-thresh').value }; })()");

  // 3) 衣帽架：存一格 → 未同步 + Java 指路 → 恢复
  await cdp.evaluate("select('coat_rack')");
  await sleep(1800);
  await cdp.evaluate("(async function(){ const box = S.boxes[0].slice(); box[4] = Math.max(box[1] + 0.0625, box[4] - 2); S.boxes[0] = box; S.dirty = true; await saveCell(); })()");
  await sleep(1500);
  await cdp.evaluate("select('coat_rack')");
  await sleep(1800);
  facts.saved = await cdp.evaluate("({ chip: document.getElementById('insp-state').textContent, diff: (S.payload.gameDiff||[]).length, hint: (function(){ const el = document.querySelector('#insp .java-hint'); return el ? { head: el.querySelector('.hd').textContent, rows: el.querySelectorAll('.row').length } : null; })() })");
  await cdp.evaluate("(function(){ const q = document.querySelector('#q'); q.value = 'coat_rack'; q.dispatchEvent(new Event('input', {bubbles:true})); })()");
  await sleep(400);
  facts.rowMeta = await cdp.evaluate("(document.querySelector('#list .row[data-id=coat_rack] .meta')||{}).textContent");

  await cdp.evaluate("(async function(){ await resetCell(); })()");
  await sleep(1800);
  facts.afterReset = await cdp.evaluate("({ chip: document.getElementById('insp-state').textContent, diff: (S.payload.gameDiff||[]).length, rows: (function(){ const q = document.querySelector('#q'); q.value = 'coat_rack'; q.dispatchEvent(new Event('input', {bubbles:true})); const row = document.querySelector('#list .row[data-id=coat_rack]'); return row ? row.querySelector('.meta').textContent : ''; })() })");
  console.log(JSON.stringify(facts, null, 2));
} finally {
  const after = (() => { try { return readFileSync(OVERRIDES, 'utf8'); } catch (e) { return null; } })();
  console.log('overrides identical to before:', before === after, JSON.stringify(after));
  try { child.kill(); } catch (e) {}
  server.kill();
  await sleep(400);
  try { rmSync(profile, { recursive: true, force: true }); } catch (e) {}
}
