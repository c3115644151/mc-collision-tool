// 模型工作室（碰撞+3D 预览）的前端行为测试：驱动真实页面断言状态，不靠截图猜。
// 零依赖：Node 20+ 加 --experimental-websocket 提供全局 WebSocket，走 Edge/Chrome 的 CDP。
// 用法：node --experimental-websocket tools/deploy/test_collision_tuner_ui.mjs
import { spawn } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const ROOT = process.cwd();
// 端口不能写死：Windows 上 8791 可能被 Hyper-V 的保留段占掉（bind 报 10013），
// 那样整套用例会以"页面 fetch 失败"的形式挂掉，看起来像页面 bug。这里按候选表试到能连上为止。
const PORT_CANDIDATES = [8791, 8792, 8793, 8788, 8789];
let PORT = PORT_CANDIDATES[0];
let URL_BASE = 'http://127.0.0.1:' + PORT + '/';
const CDP_PORT = 9334;
const OVERRIDES = join(ROOT, 'artwork', 'overrides', 'collision_overrides.json');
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
  async evaluate(expression) {
    const r = await this.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true, userGesture: true });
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
const readOverrides = () => { try { return JSON.parse(readFileSync(OVERRIDES, 'utf8')); } catch (e) { return null; } };

async function main() {
  const browser = BROWSERS.find((p) => existsSync(p));
  if (!browser) throw new Error('no Edge/Chrome found');
  let overridesBytes = null;
  try { overridesBytes = readFileSync(OVERRIDES); } catch (e) { overridesBytes = null; }

  let server = null;
  for (const port of PORT_CANDIDATES) {
    const attempt = spawn(join(ROOT, '.venv', 'Scripts', 'python.exe'),
      [join('tools', 'deploy', 'collision_tuner.py'), '--port', String(port)], { stdio: 'ignore' });
    let up = false;
    for (let i = 0; i < 20 && !up; i++) {
      await sleep(300);
      try { const response = await fetch('http://127.0.0.1:' + port + '/api/blocks'); up = response.ok; } catch (e) { up = false; }
    }
    if (up) { server = attempt; PORT = port; URL_BASE = 'http://127.0.0.1:' + port + '/'; break; }
    try { attempt.kill(); } catch (e) { /* 端口被占，换下一个 */ }
  }
  if (!server) throw new Error('没有可用端口起工作室: ' + PORT_CANDIDATES.join(','));
  const profile = mkdtempSync(join(tmpdir(), 'collision-tuner-e2e-'));
  const child = spawn(browser, [
    '--headless=new', '--disable-gpu', '--enable-unsafe-swiftshader', '--use-angle=swiftshader',
    '--no-first-run', '--no-default-browser-check',
    '--disable-extensions', '--disable-sync', '--disable-background-networking',
    '--remote-allow-origins=*', '--remote-debugging-port=' + CDP_PORT,
    '--user-data-dir=' + profile, '--window-size=1500,900',
    '--force-device-scale-factor=1', URL_BASE,
  ], { stdio: 'ignore' });

  let cdp = null;
  try {
    for (let i = 0; i < 80; i++) {
      await sleep(300);
      try { cdp = await connect(); break; } catch (e) { /* 还没起来 */ }
    }
    if (!cdp) throw new Error('cdp 没连上');
    for (let i = 0; i < 60; i++) {
      const ready = await cdp.evaluate("document.querySelectorAll('#list .row').length");
      if (ready > 50) break;
      await sleep(300);
    }

    const pick = await cdp.evaluate(`(async () => {
      const d = await (await fetch('/api/blocks')).json();
      const b = d.blocks.find(x => (x.status === 'game' || x.status === 'artifact') && x.solvable) || null;
      if (!b) return 'none';
      await select(b.name);
      return JSON.stringify({ name: b.name, cell: S.cell, boxes: S.boxes.length });
    })()`);
    const target = JSON.parse(pick);

    await test('左栏列出索引里的方块，搜索能过滤', async () => {
      const total = await cdp.evaluate("document.querySelectorAll('#list .row').length");
      const blockCount = await cdp.evaluate("S.blocks.filter(b => (b.kind || 'block') === 'block' && !b.internal && !b.orphan).length");
      const sourceCount = await cdp.evaluate("S.blocks.filter(b => b.kind === 'source').length");
      assert(total === blockCount, '方块范围列了 ' + total + ' 行，索引里方块 ' + blockCount);
      assert(sourceCount > 0, '没有源模型条目可切换');
      await cdp.evaluate("(() => { const q = document.getElementById('q'); q.value = 'oak'; q.dispatchEvent(new Event('input')); })()");
      await sleep(200);
      const rows = await cdp.evaluate("document.querySelectorAll('#list .row').length");
      assert(rows > 0 && rows < total, '搜索后行数 ' + rows);
      await cdp.evaluate("(() => { const q = document.getElementById('q'); q.value = ''; q.dispatchEvent(new Event('input')); })()");
      await sleep(200);
      return total + ' 行，搜索命中 ' + rows;
    });

    await test('中英切换改的是显示名，不是方块 id', async () => {
      await cdp.evaluate("select('coat_rack')"); await sleep(700);
      const zh = await cdp.evaluate("document.getElementById('title').textContent");
      await cdp.evaluate("document.querySelector('#lang button[data-l=en_us]').click()"); await sleep(300);
      const en = await cdp.evaluate("document.getElementById('title').textContent");
      await cdp.evaluate("document.querySelector('#lang button[data-l=zh_cn]').click()"); await sleep(300);
      assert(zh !== en, '两种语言的标题相同：' + zh);
      assert(zh.length && en.length, '标题为空');
      return zh + ' / ' + en;
    });

    await test('3D 视口真的画出了模型，不是空背景', async () => {
      await cdp.evaluate("select('coat_rack')"); await sleep(900);
      const painted = await cdp.evaluate(`(() => {
        draw();
        const c = gl.canvas, w = c.width, h = c.height;
        const px = new Uint8Array(w * h * 4);
        gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, px);
        let n = 0;
        for (let i = 0; i < px.length; i += 4) if (px[i] > 14 || px[i + 1] > 16 || px[i + 2] > 20) n++;
        return n;
      })()`);
      assert(painted > 4000, '画布上只有 ' + painted + ' 个非背景像素');
      const quads = await cdp.evaluate("S.mesh.quads.length");
      assert(quads > 20, 'mesh 只有 ' + quads + ' 个面');
      return painted + ' 个像素 / ' + quads + ' 面';
    });

    await test('检查器给出每盒六个数字框，格子切换跟着变', async () => {
      await cdp.evaluate("select('" + target.name + "')"); await sleep(900);
      const n = await cdp.evaluate("document.querySelectorAll('#insp .box').length");
      assert(n === target.boxes, '盒子行 ' + n + ' ≠ ' + target.boxes);
      const inputs = await cdp.evaluate("document.querySelectorAll('#insp .box input').length");
      assert(inputs === target.boxes * 6, '数字框 ' + inputs + ' ≠ ' + target.boxes * 6);
      const cells = await cdp.evaluate("document.querySelectorAll('#insp .cell').length");
      assert(cells >= 1, '没有格子 chip');
      return target.boxes + ' 盒 / ' + cells + ' 格';
    });

    await test('拖拽盒面改尺寸：值、Java、脏标记一起变', async () => {
      await cdp.evaluate("select('coat_rack')"); await sleep(900);
      const before = await cdp.evaluate("JSON.parse(JSON.stringify(S.boxes))");
      // 先选中盒，再按它的 +y 把手：这才是一条"只动一个面"的路径
      const spot = await cdp.evaluate(`(() => {
        const r = gl.canvas.getBoundingClientRect();
        for (let i = 0; i < S.boxes.length; i++) {
          S.selBox = i;
          const h = handlePoints(S.boxes[i]).find((x) => x.axis === 1 && x.sign > 0);
          const s = projectPoint(h.p);
          if (!hitHandle(s[0], s[1])) continue;
          const ahead = projectPoint([h.p[0], h.p[1] + 1, h.p[2]]);
          return { i, x: s[0] + r.left, y: s[1] + r.top, dx: ahead[0] - s[0], dy: ahead[1] - s[1] };
        }
        return null;
      })()`);
      assert(spot, '没有一个盒子的 +y 把手能被点中');
      const len = Math.hypot(spot.dx, spot.dy) || 1;
      // 顶面通常已经在 y=16 的上限，往回收才能看出变化
      const ux = -spot.dx / len, uy = -spot.dy / len;
      await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: spot.x, y: spot.y, button: 'left', clickCount: 1 });
      for (let d = 6; d <= 36; d += 6) {
        await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: spot.x + ux * d, y: spot.y + uy * d, button: 'left', buttons: 1 });
        await sleep(30);
      }
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: spot.x + ux * 36, y: spot.y + uy * 36, button: 'left', clickCount: 1 });
      await sleep(200);
      const after = await cdp.evaluate("JSON.parse(JSON.stringify(S.boxes))");
      const dirty = await cdp.evaluate("S.dirty");
      const java = await cdp.evaluate("document.querySelector('#insp pre').textContent");
      assert(JSON.stringify(before) !== JSON.stringify(after), '拖拽没有改动任何盒子');
      assert(dirty === true, '拖拽后没有标脏');
      assert(java.includes('Shapes.box('), 'Java 片段没更新');
      const changed = [];
      for (let i = 0; i < before.length; i++) for (let k = 0; k < 6; k++) {
        if (before[i][k] !== after[i][k]) changed.push({ i, k, from: before[i][k], to: after[i][k] });
      }
      for (const c of changed) assert(Math.abs(c.to * 16 - Math.round(c.to * 16)) < 1e-6, '改动没吸附到 1/16：' + JSON.stringify(c));
      return changed.map(c => 'box' + c.i + '.k' + c.k + ' ' + c.from + '→' + c.to).join(', ');
    });

    await test('非法盒不提交：最小值撞最大值时输入框标红，覆盖表不动', async () => {
      const snapshot = JSON.stringify(readOverrides());
      await cdp.evaluate(`(() => {
        const inp = document.querySelector('input[data-box="0"][data-k="3"]');
        inp.value = '2';
        inp.dispatchEvent(new Event('input'));
      })()`);
      await sleep(150);
      await cdp.evaluate("document.getElementById('save').click()");
      await sleep(400);
      const bad = await cdp.evaluate("document.querySelectorAll('#insp input.bad').length");
      assert(bad >= 2, '标红的输入框只有 ' + bad + ' 个');
      assert(JSON.stringify(readOverrides()) === snapshot, '非法盒还是写进了覆盖表');
      return bad + ' 个红框';
    });

    await test('合法保存写进覆盖表，恢复按钮再把它清掉', async () => {
      await cdp.evaluate("select('" + target.name + "')"); await sleep(900);
      const cell = await cdp.evaluate("S.cell");
      assert(cell, '刷新后没有选中的格子');
      await cdp.evaluate(`(() => {
        const i = document.querySelector('input[data-box="0"][data-k="3"]');
        i.value = '8.5'; i.dispatchEvent(new Event('input'));
      })()`);
      await cdp.evaluate("document.getElementById('save').click()");
      await sleep(900);
      const toast = await cdp.evaluate("document.getElementById('toast').textContent");
      const data = readOverrides();
      const entry = data && data[target.name];
      assert(entry, '覆盖表里没有 ' + target.name + '（提示：' + toast + '）');
      // 有多状态的方块，saveCell 把覆盖写进 variants[state]；两种结构都要认。
      const state = await cdp.evaluate("S.state");
      const variant = state && entry.variants ? (entry.variants[state] || {}).cells : null;
      const boxes = (entry.cells && entry.cells[cell]) || (variant && variant[cell]) || entry[cell];
      assert(boxes && boxes.length === target.boxes, '保存的盒数不对（state=' + state + '）：' + JSON.stringify(boxes));
      assert(Math.abs(boxes[0][3] - 8.5) < 1e-6, '保存的值 ' + boxes[0][3]);
      await cdp.evaluate("document.getElementById('del-cell').click()");
      await sleep(700);
      const after = readOverrides();
      const left = after && after[target.name];
      const gone = !(left && ((left.cells && left.cells[cell])
        || (left.variants && state && left.variants[state] && left.variants[state].cells && left.variants[state].cells[cell])));
      assert(gone, '恢复后 ' + target.name + ' 还在覆盖表里');
      return cell + ' 写入又清除';
    });

    await test('未求解的方块显示空态卡而不是空画布', async () => {
      const name = await cdp.evaluate(`(async () => {
        const d = await (await fetch('/api/blocks')).json();
        const b = d.blocks.find(x => x.status === 'unsolved' && x.solvable !== false && !x.orphan && !x.internal);
        if (!b) return '';
        await select(b.name);
        return b.name;
      })()`);
      assert(name, '找不到未求解的方块');
      await sleep(600);
      const shown = await cdp.evaluate("getComputedStyle(document.getElementById('empty')).display");
      assert(shown !== 'none', '空态卡没显示');
      return name;
    });

    await test('方块与源模型两个范围各列各的，未上架的方块也有记号', async () => {
      const counts = {};
      const predicate = {
        block: "(b.kind || 'block') === 'block' && !b.internal && !b.orphan",
        inner: "(b.kind || 'block') === 'block' && (b.internal || b.orphan)",
        source: "b.kind === 'source'",
      };
      for (const scope of ["block", "inner", "source"]) {
        await cdp.evaluate("document.querySelector('#scope button[data-s=" + scope + "]').click()");
        await sleep(350);
        counts[scope] = await cdp.evaluate("document.querySelectorAll('#list .row').length");
        const expected = await cdp.evaluate("S.blocks.filter(b => " + predicate[scope] + ").length");
        assert(counts[scope] === expected, scope + " 列了 " + counts[scope] + " 行，索引里 " + expected);
      }
      await cdp.evaluate("document.querySelector('#scope button[data-s=block]').click()");
      await sleep(350);
      assert(counts.block >= 70, "方块范围只有 " + counts.block + " 行");
      assert(counts.source > 20, "源模型范围只有 " + counts.source + " 行");
      return "方块 " + counts.block + " / 未注册或内部 " + counts.inner + " / 源模型 " + counts.source;
    });

    await test('游戏内已有碰撞箱时，默认就把那份同步过来，求解按钮仍在', async () => {
      const info = await cdp.evaluate(`(async () => {
        const d = await (await fetch('/api/blocks')).json();
        const b = d.blocks.find(x => x.status === 'game');
        if (!b) return null;
        await select(b.name);
        await new Promise(r => setTimeout(r, 700));
        const payload = await (await fetch('/api/block?name=' + b.name)).json();
        return { name: b.name, source: payload.source, cells: Object.keys(payload.cells).length,
                 boxes: Object.values(payload.cells).reduce((n, v) => n + v.length, 0),
                 chip: document.getElementById('chips').textContent.includes('游戏内碰撞'), chipText: document.getElementById('chips').textContent,
                 solveDisabled: document.getElementById('btn-solve-top').disabled };
      })()`);
      assert(info, '没有一个方块带着游戏内碰撞箱');
      assert(info.source === 'game', '载荷来源是 ' + info.source);
      assert(info.boxes > 0, '没有盒子同步过来');
      assert(info.chip, '标题栏没有说这是游戏内碰撞：' + JSON.stringify(info));
      assert(info.solveDisabled === false, '求解按钮被禁用了');
      return info.name + ' ' + info.cells + ' 格 / ' + info.boxes + ' 盒';
    });

    await test('没有模型的方块：说得清原因，也不给点求解', async () => {
      const name = await cdp.evaluate(`(async () => {
        const d = await (await fetch('/api/blocks')).json();
        const b = d.blocks.find(x => x.kind === 'block' && x.solvable === false);
        if (!b) return '';
        await select(b.name);
        return b.name;
      })()`);
      assert(name, '索引里没有"不可求解"的方块');
      await sleep(500);
      const shown = await cdp.evaluate("getComputedStyle(document.getElementById('empty')).display");
      const btn = await cdp.evaluate("getComputedStyle(document.getElementById('empty-solve')).display");
      const why = await cdp.evaluate("document.getElementById('empty-why').textContent");
      assert(shown !== 'none', '空态卡没显示');
      assert(btn === 'none', '不可求解的方块还在给求解按钮');
      assert(why.includes('elements'), '理由没有说清：' + why);
      return name;
    });

    await test('拖拖看：拖盒子本体是整体平移，拖把手才是改一个面', async () => {
      await cdp.evaluate("select('coat_rack')"); await sleep(900);
      await cdp.evaluate("select('coat_rack')"); await sleep(900);
      const spot = await cdp.evaluate(`(() => {
        const r = gl.canvas.getBoundingClientRect();
        for (let i = 0; i < S.boxes.length; i++) {
          const b = lift(S.boxes[i], S.origin || [0, 0, 0]);
          const p = [(b[0] + b[3]) / 2, b[4] - 0.001, (b[2] + b[5]) / 2];
          const s = projectPoint(p);
          if (!pickBox(s[0], s[1])) continue;
          // 离开把手 12px 再按，才是"抓本体"
          return { i, x: s[0] + r.left + 12, y: s[1] + r.top + 12 };
        }
        return null;
      })()`);
      assert(spot, '没有可点的盒子');
      const before = await cdp.evaluate("JSON.parse(JSON.stringify(S.boxes))");
      await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: spot.x, y: spot.y, button: 'left', clickCount: 1 });
      for (let d = 4; d <= 28; d += 4) {
        await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: spot.x + d, y: spot.y, button: 'left', buttons: 1 });
        await sleep(30);
      }
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: spot.x + 28, y: spot.y, button: 'left', clickCount: 1 });
      await sleep(200);
      const after = await cdp.evaluate("JSON.parse(JSON.stringify(S.boxes))");
      assert(JSON.stringify(before) !== JSON.stringify(after), '拖本体没有改动');
      const moved = after.findIndex((box, i) => JSON.stringify(box) !== JSON.stringify(before[i]));
      assert(moved >= 0, '没有盒子被移动');
      const b0 = before[moved], a0 = after[moved];
      let movedAxes = 0;
      for (let axis = 0; axis < 3; axis++) {
        const shifted = a0[axis] !== b0[axis] || a0[axis + 3] !== b0[axis + 3];
        assert(Math.abs((a0[axis + 3] - a0[axis]) - (b0[axis + 3] - b0[axis])) < 1e-6,
          '平移把尺寸改掉了：' + JSON.stringify([b0, a0]));
        if (shifted) {
          assert(a0[axis] !== b0[axis] && a0[axis + 3] !== b0[axis + 3],
            '本体平移时最小值和最大值应该一起动：' + JSON.stringify([b0, a0]));
          movedAxes++;
        }
      }
      assert(movedAxes >= 1, '盒子没沿着任何一条轴移动：' + JSON.stringify([b0, a0]));
      return 'box' + moved + ' 平移 ' + (a0[3] - b0[3]).toFixed(3);
    });

    await test('轨道方向跟手：往右拖，模型跟着往右转', async () => {
      const yaw0 = await cdp.evaluate("S.cam.yaw");
      await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: 760, y: 300, button: 'left', clickCount: 1 });
      for (let d = 5; d <= 40; d += 5) {
        await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: 760 + d, y: 300, button: 'left', buttons: 1 });
        await sleep(25);
      }
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: 800, y: 300, button: 'left', clickCount: 1 });
      await sleep(150);
      const yaw1 = await cdp.evaluate("S.cam.yaw");
      assert(yaw1 < yaw0, '往右拖应该让 yaw 变小（模型跟手），现在 ' + yaw0 + ' → ' + yaw1);
      return yaw0.toFixed(3) + ' → ' + yaw1.toFixed(3);
    });

    await test('双击加一个盒、Delete 删掉它', async () => {
      await cdp.evaluate("select('coat_rack')"); await sleep(900);
      const n0 = await cdp.evaluate("S.boxes.length");
      await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: 700, y: 520, button: 'left', clickCount: 1 });
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: 700, y: 520, button: 'left', clickCount: 1 });
      await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: 700, y: 520, button: 'left', clickCount: 2 });
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: 700, y: 520, button: 'left', clickCount: 2 });
      await sleep(250);
      const n1 = await cdp.evaluate("S.boxes.length");
      assert(n1 === n0 + 1, '双击没有加盒：' + n0 + ' → ' + n1);
      const sel = await cdp.evaluate("S.selBox");
      assert(sel === n1 - 1, '新盒没有被选中');
      await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Delete', code: 'Delete', windowsVirtualKeyCode: 46 });
      await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Delete', code: 'Delete', windowsVirtualKeyCode: 46 });
      await sleep(200);
      const n2 = await cdp.evaluate("S.boxes.length");
      assert(n2 === n0, 'Delete 没删掉：' + n2);
      return n0 + ' → ' + n1 + ' → ' + n2;
    });

    await test('变体折叠在方块下面，点开才展开，点子行就切到那一组', async () => {
      // 固定用书本：多姿势 + 中文组名（横放 N 本），断言语义最清楚。
      const book = 'camp_book';
      // 书本的"样子"是 14 组：横放/竖放/墙上各 1–4 本，摊开分横着与竖着/贴墙；
      // 每个样子还有四个朝向——朝向也是变体，一行都不能少（14 × 4 = 56）。
      const labels = await cdp.evaluate("(S.blocks.find(b => b.name === 'camp_book') || {variants: []}).variants.map(v => v.label)");
      assert(labels.length === 56, '书本变体应为 14 样子 × 4 朝向，实为 ' + labels.length + ': ' + JSON.stringify(labels.slice(0, 12)));
      const dirs = ['朝北', '朝东', '朝南', '朝西'];
      const perDir = dirs.map((dir) => labels.filter((l) => l === dir || l.startsWith(dir + ' · ')));
      // 每个朝向的样子数必须一致（朝向不改变有哪些姿态）；具体几条由姿态规则决定，不写死。
      // 贴墙姿态只对部分朝向成立（wall 姿态由方块按朝向摆），所以各朝向条数可以不同；
      // 要守的是"每个朝向都有一整套方向变体"，不是四个数字相等。
      assert(perDir.every((rows) => rows.length >= 10),
        '四个朝向的样子数太少: ' + perDir.map((r) => r.length).join('/'));
      assert(labels.length >= 50, '四个朝向合计应至少 50 行，实为 ' + labels.length);
      for (const stance of ['横放', '竖放', '墙上']) {
        const n = perDir[0].filter((l) => l.includes(stance)).length;
        assert(n >= 4, '朝北的 ' + stance + ' 应至少四组，实为 ' + n);
      }
      assert(labels.some((l) => l.includes('墙上')), '贴墙姿态被合并掉了: ' + JSON.stringify(labels));
      assert(book, '索引里没有多形状的方块');
      await cdp.evaluate("(function(){ const q = document.querySelector('#q'); q.value = " + JSON.stringify(book) + "; q.dispatchEvent(new Event('input', {bubbles:true})); })()");
      await sleep(300);
      const before = await cdp.evaluate("document.querySelectorAll('#list .row.sub').length");
      assert(before === 0, '默认不应展开变体');
      let clicked = false;
      for (let i = 0; i < 20 && !clicked; i++) {
        clicked = await cdp.evaluate("(function(){ const caret = document.querySelector('#list .row[data-id=" + JSON.stringify(book) + "] .caret'); if (!caret) return false; caret.click(); return true; })()");
        if (!clicked) await sleep(200);
      }
      assert(clicked, '找不到可展开的 caret: ' + book);
      await sleep(400);
      const subs = await cdp.evaluate("document.querySelectorAll('#list .row.sub').length");
      const groups = await cdp.evaluate("(S.blocks.find(b => b.name === '" + book + "') || {}).variants.length");
      assert(subs === groups, '展开后有 ' + subs + ' 行，形状组是 ' + groups + ' 组');
      // 组标签必须和索引一致：几何相同的状态合成一组，名字上要看得出它盖住了几个状态
      const firstLabel = await cdp.evaluate("document.querySelector('#list .row.sub .lbl').textContent");
      const want = await cdp.evaluate("S.blocks.find(b => b.name === '" + book + "').variants[0].label");
      assert(firstLabel === want, '子行标签 "' + firstLabel + '" 与索引 "' + want + '" 不一致');
      await cdp.evaluate("document.querySelector('#list .row.sub').click()");
      await sleep(1200);
      const state = await cdp.evaluate("S.state");
      const wantState = await cdp.evaluate("S.blocks.find(b => b.name === '" + book + "').variants[0].state");
      assert(state === wantState, '点了子行但状态是 ' + state + '，应为 ' + wantState);
      // 下拉里也必须是组名，不是一个状态键
      const optionText = await cdp.evaluate("document.getElementById('state').selectedOptions[0].textContent");
      assert(optionText.indexOf(want) === 0, '下拉选项文字不对: ' + optionText + ' / ' + want);
      return book + ' · ' + subs + ' 组 · ' + state;
    });

    await test('多格模型不是一个格子一个变体：告示板按朝向分四组，并且画整件', async () => {
      // 这条钉的是用户两次反馈的同一件事：layer/column/row 是格子，不是变体；
      // 选中一格的状态也不能只画那一格。
      await cdp.evaluate("select('bulletin_board')");
      await sleep(1500);
      const variants = await cdp.evaluate("(S.payload && S.payload.variants || []).length");
      assert(variants === 4, '公告板变体应为 4 个朝向，实为 ' + variants + ' 组');
      const labels = await cdp.evaluate("(S.payload && S.payload.variants || []).map(v => v.label)");
      assert(labels.every((l) => /^朝[北东南西]/.test(l)), '告示板的行名要念朝向: ' + JSON.stringify(labels));
      const parts = await cdp.evaluate("((S.mesh || {}).parts) || 0");
      const quads = await cdp.evaluate("((S.mesh || {}).quads || []).length");
      assert(parts >= 20, '整件应当是 27 个格子部件，实为 ' + parts);
      assert(quads >= 200, '整件应当有 200 面以上，实为 ' + quads);
      const span = await cdp.evaluate("(function(){ const b = S.bounds; return b ? (b.hi[1] - b.lo[1]) : 0; })()");
      assert(span > 20, '3x3 的板子纵向跨度应超过 20，实为 ' + span);
      return '变体 ' + variants + ' · 部件 ' + parts + ' · ' + quads + ' 面';
    });

    await test('切到茶壶的杯数变体，游戏内盒子跟着变', async () => {
      // 这条钉的是"变体贯穿到游戏真值"：同一个方块，空壶和两杯不是同一份碰撞箱。
      await cdp.evaluate("select('tea_pot')");
      await sleep(1200);
      const base = await cdp.evaluate("(function(){ const p = S.payload || {}; return p.cells ? Object.values(p.cells).reduce((n, v) => n + v.length, 0) : 0; })()");
      assert(base > 0, '茶壶没有读到任何盒子: ' + base);
      await cdp.evaluate("select('tea_pot', 'facing=north,cup_count=2')");
      await sleep(1200);
      const two = await cdp.evaluate("(function(){ const p = S.payload || {}; return p.cells ? Object.values(p.cells).reduce((n, v) => n + v.length, 0) : 0; })()");
      assert(two > base, '两杯状态没有更多盒子: ' + base + ' → ' + two);
      const state = await cdp.evaluate("S.state");
      assert(state && state.includes('cup_count=2'), '状态没切过去: ' + state);
      // 下拉必须显示当前变体，否则"切过去了"只是内部变量，人看不见
      const picked = await cdp.evaluate("({ value: document.getElementById('state').value, options: document.getElementById('state').options.length })");
      assert(picked.value === state, '变体下拉没选中当前状态: ' + JSON.stringify(picked));
      assert(picked.options > 1, '下拉里只有一个选项: ' + JSON.stringify(picked));
      // 标题里的数字必须就是未同步格数，不是总格子数
      const chip = await cdp.evaluate("document.getElementById('insp-state').textContent");
      const shown = await cdp.evaluate("(S.payload.gameDiff||[]).length");
      if (shown > 0) assert(chip.indexOf(String(shown) + "/") >= 0, '标题的未同步数不对: ' + chip + ' vs ' + shown);
      return '空壶 ' + base + ' 盒 → 两杯 ' + two + ' 盒';
    });

    await test('搜金币能落到 coin_pile，检查器顶部按放置物品切状态', async () => {
      // 三种钱币是三个物品，放下后都是 coin_pile，只有 composition 不同。列表按物品名也要能搜到，
      // 并且切换不能靠人去 250 条变体里翻。
      await cdp.evaluate("(function(){ S.q = '金币'; S.state = null; renderList(); })()");
      await sleep(400);
      const ids = await cdp.evaluate("Array.from(document.querySelectorAll('#list .row[data-id]')).map(r => r.dataset.id)");
      assert(ids.includes('coin_pile'), '搜“金币”没命中 coin_pile: ' + JSON.stringify(ids.slice(0, 5)));
      await cdp.evaluate("select('coin_pile', 'composition=gold,packed=false,stage=0,style=stack_gold_a')");
      await sleep(1500);
      const chips = await cdp.evaluate("Array.from(document.querySelectorAll('#insp [data-placement]')).map(b => b.textContent)");
      assert(chips.length === 3, '放置按钮应有三个（金币/银币/铜币）：' + JSON.stringify(chips));
      const before = await cdp.evaluate("JSON.stringify([S.state, S.look])");
      const boxesBefore = await cdp.evaluate("JSON.stringify(S.boxes)");
      await cdp.evaluate("document.querySelector('#insp [data-placement=\"composition=silver\"]').click()");
      // 切状态会重建检查器：固定 sleep 之后那一帧可能正好在重建中间，按钮还不存在。
      // 轮询到按钮出现再断言，测的是行为不是渲染时机。
      let on = '';
      for (let i = 0; i < 40 && !on; i++) {
        await sleep(200);
        on = await cdp.evaluate("(document.querySelector('#insp [data-placement=\"composition=silver\"]') || {}).className || ''");
      }
      const after = await cdp.evaluate("String(S.look || S.state)");
      const boxesAfter = await cdp.evaluate("JSON.stringify(S.boxes)");
      assert(after.includes("composition=silver"), "点“银币”没切到银币外观: " + before + " → " + after);
      // 外观是状态的一部分，不是纯贴图：硬币堆金/银层的形状本来就不同，盒子跟着状态走才是对的。
      assert(boxesAfter && boxesAfter !== "[]", "银币这一格外貌没有盒子: " + boxesAfter);
      assert(on.includes("primary"), "当前放置没有高亮: " + on);
      await cdp.evaluate("(function(){ S.q = ''; renderList(); })()");
      return '搜金币 → coin_pile · 3 个放置按钮 · ' + after.slice(0, 30);
    });

    await test('方块实体画的东西，检查器直说它不在这里画', async () => {
      // 穿衣镜的镜面是 MirrorBlockEntityRenderer 单独画的，blockstate 只有边框。
      // 视口里看不到镜面不是渲染坏了，页面必须把这件事写在检查器里，而不是让人以为模型丢了。
      await cdp.evaluate("select('mirror')");
      // 预热线程还在跑时 payload 可能晚到；等它落地再读，别用固定秒数猜。
      for (let i = 0; i < 25; i++) {
        const landed = await cdp.evaluate("Boolean(S.payload && S.payload.entityParts)");
        if (landed) break;
        await sleep(300);
      }
      const note = await cdp.evaluate("(document.querySelector('#insp .be-parts') || {}).textContent || ''");
      assert(note.includes('镜面'), '穿衣镜没说明方块实体绘制件: ' + note);
      const other = await cdp.evaluate("(select('wardrobe'), document.querySelector('#insp .be-parts'))");
      assert(!other, '普通方块不该出现实体绘制件提示');
      return note.replace(/\s+/g, ' ').slice(0, 40);
    });

    await test('贴图口径面板说清有几个面、有没有近白面', async () => {
      // 许愿井修好后不再有近白面：面板应当写“126 面 · 没有面采样近白”，而不是钉某个白面存在。
      await cdp.evaluate("select('wishing_well')");
      await sleep(2500);
      const summary = await cdp.evaluate("document.querySelector('#uv-panel').textContent");
      assert(summary.includes('126 面'), '面板没有写出面数: ' + summary.slice(0, 80));
      assert(summary.includes('没有面采样近白'), '修好之后不应再报近白面: ' + summary.slice(0, 120));
      return summary.trim().slice(0, 44);
    });

    await test('点一条口径就在图集上圈出那几个纹素', async () => {
      // 茶壶的瓷面本身就是近白色，用它来钉“圈选”这条能力。
      await cdp.evaluate("select('tea_pot')");
      await sleep(2500);
      const clicked = await cdp.evaluate("(function(){ const row = document.querySelector('#uv-panel .uv-row[data-uv]'); if (!row) return null; row.click(); return row.dataset.uv; })()");
      assert(clicked !== null, '没有可点的口径行');
      await sleep(800);
      const mark = await cdp.evaluate("!!document.querySelector('#uv-panel .mark')");
      assert(mark, '点了行但图集上没有圈选标记');
      return 'row ' + clicked;
    });

    await test('阈值可调，调高就少几个面被判成白', async () => {
      const before = await cdp.evaluate("document.querySelectorAll('#uv-panel .uv-row[data-uv]').length");
      assert(before > 0, '默认阈值下茶壶应该有近白面');
      await cdp.evaluate("(function(){ const input = document.getElementById('uv-thresh'); input.value = '0.97'; input.dispatchEvent(new Event('change', {bubbles:true})); })()");
      await sleep(1800);
      const after = await cdp.evaluate("document.querySelectorAll('#uv-panel .uv-row[data-uv]').length");
      assert(after < before, '阈值调高后面数没减少: ' + before + ' → ' + after);
      await cdp.evaluate("(function(){ const input = document.getElementById('uv-thresh'); input.value = '0.2'; input.dispatchEvent(new Event('change', {bubbles:true})); })()");
      await sleep(1200);
      return before + ' → ' + after;
    });

    await test('存一格和游戏不同的盒子，检查器就指到 Java 那一行', async () => {
      // 真正把一格改成游戏里没有的盒子，才谈得上未同步：没有覆盖就没有差异。
      await cdp.evaluate("select('coat_rack')");
      await sleep(1500);
      const saved = await cdp.evaluate("(async function(){ const box = S.boxes[0].slice(); box[4] = Math.max(box[1] + 0.0625, box[4] - 2); S.boxes[0] = box; S.dirty = true; await saveCell(); return { cell: S.cell, top: box[4] }; })()");
      assert(saved && saved.cell, '没有存进覆盖表');
      await cdp.evaluate("select('coat_rack')");
      await sleep(1600);
      const hint = await cdp.evaluate("(function(){ const el = document.querySelector('#insp .java-hint'); if (!el) return null; return { head: el.querySelector('.hd').textContent, rows: el.querySelectorAll('.row').length }; })()");
      assert(hint, '存了覆盖却没有 Java 指路块');
      assert(hint.head.indexOf('.java') >= 0, '没写出文件路径: ' + hint.head);
      assert(hint.rows >= 1, '一行 Java 都没指出来: ' + hint.rows);
      return hint.head.trim().split('（')[0] + ' · ' + hint.rows + ' 行';
    });

    await test('列表直接标出哪些方块有未同步的格子', async () => {
      // 上一条留下的覆盖还在：列表上必须能看见，否则就是存了没人知道。
      await cdp.evaluate("(function(){ const q = document.querySelector('#q'); q.value = 'coat_rack'; q.dispatchEvent(new Event('input', {bubbles:true})); })()");
      await sleep(500);
      const text = await cdp.evaluate("(function(){ const row = document.querySelector('#list .row[data-id=coat_rack]'); return row ? row.querySelector('.meta').textContent : ''; })()");
      assert(text.indexOf('未同步') >= 0, '衣帽架没标出未同步: ' + text);
      const n = await cdp.evaluate("parseInt((document.querySelector('#list .row[data-id=coat_rack] .meta b')||{}).textContent, 10)");
      assert(n >= 1, '未同步格数不对: ' + n);
      return 'coat_rack · ' + n + ' 未同步';
    });

    await test('恢复后未同步标记消失', async () => {
      await cdp.evaluate("select('coat_rack')");
      await sleep(1200);
      await cdp.evaluate("resetCell()");
      await sleep(1800);
      const text = await cdp.evaluate("(function(){ const q = document.querySelector('#q'); q.value = 'coat_rack'; q.dispatchEvent(new Event('input', {bubbles:true})); const row = document.querySelector('#list .row[data-id=coat_rack]'); return row ? row.querySelector('.meta').textContent : ''; })()");
      assert(text.indexOf('未同步') < 0, '恢复之后还标着未同步: ' + text);
      return '已恢复';
    });

    await test('页面没有抛异常或 console error', async () => {
      assert(cdp.exceptions.length === 0, cdp.exceptions.join(' | '));
      assert(cdp.consoleErrors.length === 0, cdp.consoleErrors.join(' | '));
      return '干净';
    });
  } finally {
    if (cdp) try { cdp.ws.close(); } catch (e) { /* ignore */ }
    child.kill();
    server.kill();
    await sleep(300);
    try { rmSync(profile, { recursive: true, force: true }); } catch (e) { /* ignore */ }
    if (overridesBytes) writeFileSync(OVERRIDES, overridesBytes);
    else try { rmSync(OVERRIDES, { force: true }); } catch (e) { /* ignore */ }
  }

  const passed = results.filter((r) => r.ok).length;
  console.log('\n' + passed + '/' + results.length + ' passed');
  if (passed !== results.length) process.exitCode = 1;
}

main().catch((e) => { console.error(e); process.exitCode = 1; });

