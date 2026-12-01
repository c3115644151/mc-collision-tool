// 截图：工作室现在的样子（不是测试，只产出图）
import { spawn } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const ROOT = process.cwd();
const PORT = 8793;
const CDP_PORT = 9336;
const OUT = join(ROOT, 'build', 'shots');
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
    if (r.exceptionDetails) throw new Error('page threw');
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

const browser = BROWSERS.find((p) => existsSync(p));
const server = spawn(join(ROOT, '.venv', 'Scripts', 'python.exe'),
  [join('tools', 'deploy', 'collision_tuner.py'), '--port', String(PORT)], { stdio: 'ignore' });
const profile = mkdtempSync(join(tmpdir(), 'studio-shot-'));
const child = spawn(browser, ['--headless=new', '--disable-gpu', '--enable-unsafe-swiftshader', '--use-angle=swiftshader',
  '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--remote-allow-origins=*',
  '--remote-debugging-port=' + CDP_PORT, '--user-data-dir=' + profile, '--window-size=1600,960',
  '--force-device-scale-factor=1', 'http://127.0.0.1:' + PORT + '/'], { stdio: 'ignore' });

async function shot(cdp, name) {
  const r = await cdp.send('Page.captureScreenshot', { format: 'png' });
  const path = join(OUT, name + '.png');
  writeFileSync(path, Buffer.from(r.data, 'base64'));
  console.log('shot', path);
}

try {
  let cdp = null;
  for (let i = 0; i < 80 && !cdp; i++) { await sleep(300); try { cdp = await connect(); } catch (e) {} }
  if (!cdp) throw new Error('no cdp');
  for (let i = 0; i < 60; i++) { if ((await cdp.evaluate("document.querySelectorAll('#list .row').length")) > 50) break; await sleep(300); }

  await cdp.evaluate("select('camp_book')");
  await sleep(1600);
  await cdp.evaluate("document.querySelector('#list .row[data-id=camp_book] .caret') && document.querySelector('#list .row[data-id=camp_book] .caret').click()");
  await sleep(700);
  await shot(cdp, 'studio_camp_book_groups');
  await cdp.evaluate("select('tea_pot', 'facing=north,cup_count=2')");
  await sleep(2000);
  await shot(cdp, 'studio_tea_pot_variant');

  await cdp.evaluate("select('wishing_well')");
  await sleep(2000);
  await cdp.evaluate("document.querySelector('#uv-panel .uv-row[data-uv]') && document.querySelector('#uv-panel .uv-row[data-uv]').click()");
  await sleep(1500);
  await shot(cdp, 'studio_uv_highlight');

  await cdp.evaluate("select('coat_rack')");
  await sleep(1800);
  await cdp.evaluate("(async function(){ const box = S.boxes[0].slice(); box[4] = Math.max(box[1] + 0.0625, box[4] - 2); S.boxes[0] = box; S.dirty = true; await saveCell(); })()");
  await sleep(1600);
  await cdp.evaluate("select('coat_rack')");
  await sleep(1800);
  await shot(cdp, 'studio_unsynced_java_hint');
  await cdp.evaluate("(async function(){ await resetCell(); })()");
  await sleep(1200);
  await cdp.evaluate("select('bulletin_board')");
  await sleep(2000);
  await shot(cdp, 'studio_bulletin_whole');
  console.log('done');
} finally {
  try { child.kill(); } catch (e) {}
  server.kill();
  await sleep(400);
  try { rmSync(profile, { recursive: true, force: true }); } catch (e) {}
}
