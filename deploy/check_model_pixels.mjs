import { spawn } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
const ROOT = process.cwd();
const PORT = 8795, CDP_PORT = 9338;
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
    return new Promise((res, rej) => { this.pending.set(id, { resolve: res, reject: rej });
      this.ws.send(JSON.stringify({ id, method, params: params || {} })); }); }
  async evaluate(expression) {
    const r = await this.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true, userGesture: true });
    if (r.exceptionDetails) throw new Error('page threw');
    return r.result.value; }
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
const server = spawn(join(ROOT, '.venv', 'Scripts', 'python.exe'), [join('tools','deploy','collision_tuner.py'), '--port', String(PORT)], { stdio: 'ignore' });
const profile = mkdtempSync(join(tmpdir(), 'studio-model-'));
const child = spawn(browser, ['--headless=new','--disable-gpu','--enable-unsafe-swiftshader','--use-angle=swiftshader',
  '--no-first-run','--no-default-browser-check','--disable-extensions','--remote-allow-origins=*',
  '--remote-debugging-port=' + CDP_PORT, '--user-data-dir=' + profile, '--window-size=1600,960',
  '--force-device-scale-factor=1', 'http://127.0.0.1:' + PORT + '/'], { stdio: 'ignore' });
try {
  let cdp = null;
  for (let i = 0; i < 80 && !cdp; i++) { await sleep(300); try { cdp = await connect(); } catch (e) {} }
  for (let i = 0; i < 60; i++) { if ((await cdp.evaluate("document.querySelectorAll('#list .row').length")) > 50) break; await sleep(300); }
  await cdp.evaluate("select('tea_pot', 'facing=north,cup_count=2')");
  await sleep(2000);
  const pixels = await cdp.evaluate("(function(){ const c = document.getElementById('gl'); const g = c.getContext('webgl'); const out = new Uint8Array(c.width*c.height*4); g.readPixels(0,0,c.width,c.height,g.RGBA,g.UNSIGNED_BYTE,out); let nonbg = 0, bright = 0; for (let i=0;i<out.length;i+=4){ const r=out[i],gg=out[i+1],b=out[i+2]; if (r+gg+b > 40) nonbg++; if (r>150&&gg>130&&b>130) bright++; } return { nonbg, bright, w: c.width, h: c.height }; })()");
  console.log('pixels with boxes on:', JSON.stringify(pixels));
  await cdp.evaluate("document.getElementById('btn-boxes').click()");
  await sleep(800);
  const noBoxes = await cdp.evaluate("(function(){ const c = document.getElementById('gl'); const g = c.getContext('webgl'); const out = new Uint8Array(c.width*c.height*4); g.readPixels(0,0,c.width,c.height,g.RGBA,g.UNSIGNED_BYTE,out); let nonbg = 0, bright = 0; for (let i=0;i<out.length;i+=4){ const r=out[i],gg=out[i+1],b=out[i+2]; if (r+gg+b > 40) nonbg++; if (r>150&&gg>130&&b>130) bright++; } return { nonbg, bright }; })()");
  console.log('pixels with boxes off:', JSON.stringify(noBoxes));
  const r = await cdp.send('Page.captureScreenshot', { format: 'png' });
  writeFileSync(join(ROOT, 'build', 'shots', 'studio_tea_pot_model_only.png'), Buffer.from(r.data, 'base64'));
  console.log('shot build/shots/studio_tea_pot_model_only.png');
} finally {
  try { child.kill(); } catch (e) {}
  server.kill(); await sleep(400); try { rmSync(profile, { recursive: true, force: true }); } catch (e) {}
}
