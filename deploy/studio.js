const S = {
  lang: "zh_cn", scope: "block", q: "", blocks: [], sel: null,
  payload: null, mesh: null, cells: {}, cell: null, boxes: [], origin: [0, 0, 0], selBox: null, dirty: false,
  open: new Set(),
  cam: {yaw: 0.785, pitch: 0.52, dist: 42, ortho: false, grid: true, boxes: true, cull: true},
};
const $ = (id) => document.getElementById(id);
const nameOf = (b) => (b.names && (b.names[S.lang] || b.names.zh_cn || b.names.en_us)) || b.name;

async function api(path, opts) {
  const r = await fetch(path, opts);
  const t = await r.text();
  let data = null;
  try { data = t ? JSON.parse(t) : null; } catch { data = { raw: t }; }
  if (!r.ok) throw new Error((data && data.error) || ("HTTP " + r.status));
  return data;
}
function toast(msg, err) {
  const el = $("toast"); el.textContent = msg; el.className = "toast on" + (err ? " err" : "");
  clearTimeout(toast._t); toast._t = setTimeout(() => el.className = "toast", 2200);
}

/* ── list ── */
function visible() {
  const q = S.q.trim().toLowerCase();
  let rows = S.blocks.filter((b) => {
    const kind = b.kind || "block";
    if (S.scope === "source") return kind === "source";
    if (S.scope === "inner") return kind === "block" && (b.internal === true || b.orphan === true);
    return kind === "block" && b.internal !== true && b.orphan !== true;
  });
  if (q) rows = rows.filter(b => b.name.toLowerCase().includes(q) || nameOf(b).toLowerCase().includes(q)
    || (b.placements || []).some(p => (p.item || "").toLowerCase().includes(q)
      || Object.values(p.names || {}).some(n => String(n).toLowerCase().includes(q))));
  return rows;
}
function renderList() {
  const rows = visible();
  const frag = document.createDocumentFragment();
  for (const b of rows) {
    const el = document.createElement("div");
    el.className = "row" + (S.sel === b.name ? " on" : "") + ((b.states || []).length > 1 ? " has-caret" : "");
    el.dataset.id = b.name;
    const state = b.status === "unsolved" ? (b.solvable === false || b.playerFacing === false ? "uns" : "uns")
      : (b.overridden ? "ovr" : (b.status === "game" ? "game" : "art"));
    el.innerHTML =
      '<div class="thumb">' + (b.icon
        ? '<img loading="lazy" src="/api/thumb?id=' + encodeURIComponent(b.name) + '">'
        : '<span class="mono">' + esc((nameOf(b) || b.name).slice(0, 1)) + "</span>") + "</div>" +
      '<div><div class="name">' + esc(nameOf(b)) + '</div><div class="id">' + esc(b.name) + "</div></div>" +
      '<div class="meta"><span class="dot ' + state + '"></span>' + (b.status === "game"
        ? "游戏内 " + (b.shipped ? b.shipped.boxes : 0) + " 盒"
        : b.status === "artifact"
          ? (b.boxes ? b.cells + "格·" + b.boxes + "盒" : "空盒")
          : b.orphan ? "未注册"
        : b.internal ? "内部件"
        : (b.solvable === false ? "无模型" : (b.playerFacing === false ? "未上架" : "未求解")))
        + (b.unsynced ? " · <b title='这些格子还没进方块类'>" + b.unsynced + " 未同步</b>" : "")
        + ((b.placements || []).length > 1
          ? " · <span title='一个方块，多种物品放置（按状态区分）'>"
            + esc((b.placements || []).map(p => (p.names && (p.names.zh_cn || p.names.en_us)) || p.item).join("/"))
            + "</span>"
          : "") + "</div>";
    // 变体按"形状组"列：换贴图、加一本书不算新变体（服务端已合并），这里只画组。
    const variants = (b.variants && b.variants.length ? b.variants : (b.states || []).map((s) => ({ label: s, state: s, count: 1 })));
    const foldable = b.kind === "block" && variants.length > 1;
    let caret = null;
    if (foldable) {
      caret = document.createElement("button");
      caret.className = "caret";
      caret.textContent = S.open.has(b.name) ? "\u25be" : "\u25b8";
      caret.title = variants.length + " 种形状";
      caret.onclick = (ev) => {
        ev.stopPropagation();
        if (S.open.has(b.name)) S.open.delete(b.name); else S.open.add(b.name);
        renderList();
      };
      el.appendChild(caret);
    }
    el.onclick = () => select(b.name);
    frag.appendChild(el);
    if (foldable && S.open.has(b.name)) {
      const box = document.createElement("div");
      box.className = "states";
      for (const variant of variants) {
        const sub = document.createElement("div");
        sub.className = "row sub" + (S.sel === b.name && S.state === variant.state ? " on" : "");
        sub.innerHTML = '<span class="lbl">' + esc(variant.label) + "</span>"
          + (variant.item && variant.label.indexOf(variant.item.replace("币", "")) !== 0
            ? '<span class="cnt">' + esc(variant.item) + "</span>" : "")
          + (variant.count > 1 ? '<span class="cnt">' + variant.count + " 状态</span>" : "");
        sub.onclick = (ev) => { ev.stopPropagation(); select(b.name, variant.state); };
        box.appendChild(sub);
      }
      frag.appendChild(box);
    }
  }
  const list = $("list"); list.textContent = ""; list.appendChild(frag);
  const on = list.querySelector(".row.on");
  if (on && S._scroll) {
    S._scroll = false;
    requestAnimationFrame(() => { list.scrollTop = on.offsetTop - list.clientHeight / 2 + on.offsetHeight / 2; });
  }
  if (!rows.length) list.innerHTML = '<div style="padding:18px;color:var(--faint);text-align:center">没有匹配的方块</div>';
  $("count").textContent = rows.length + " / " + S.blocks.length;
}
const esc = (s) => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

S.assemble = true;
S.options = {};
const queryFor = (state) => (state ? "&state=" + encodeURIComponent(state) : "") + (S.assemble ? "&assemble=1" : "") +
  Object.entries(S.options).map(([k, v]) => "&opt." + encodeURIComponent(k) + "=" + encodeURIComponent(v)).join("");
// 画哪张外观是渲染问题；盒子按形状（S.state，行代表）存，两种外观共用一份。
const meshQuery = () => queryFor(S.look || S.state);
const stateQuery = () => queryFor(S.state);
function renderStates(p) {
  const sel = $("state");
  const lookSel = $("look");
  const states = (p && p.states) || S.states || [];
  // 下拉按形状组给选项：同一个几何的好几个状态合成一个名字，选它就代表那一组。
  const variants = (p && p.variants && p.variants.length) ? p.variants : states.map((s) => ({ label: s, state: s, count: 1 }));
  if (!S.state && states.length) S.state = (p && p.state) || states[0];
  // 传进来的是局部状态（facing=east）时，服务端会补全成真实状态；行匹配必须用补全后的那个，
  // 否则选项里找不到匹配值，下拉会跳回第一行（朝北），看起来就像"切了方向但没生效"。
  const current = (p && p.state) || S.state;
  if (p && p.state && !S.look) S.state = p.state;
  // 行代表 = 形状组的代表态；外观只决定画哪张贴图，不改这一行。
  const inRow = (v) => v.state === current || (v.states || []).includes(current)
    || (v.looks || []).some((l) => l.state === current || (l.states || []).includes(current));
  const row = variants.find(inRow) || variants[0] || null;
  sel.innerHTML = variants.map((v) => '<option value="' + esc(v.state) + '"' + (v === row ? " selected" : "") + '>' + esc(v.label + (v.count > 1 ? "  (" + v.count + " 个状态)" : "")) + "</option>").join("");
  sel.style.display = variants.length > 1 ? "" : "none";
  const looks = (row && row.looks) || [];
  // 直接点"银币"这类放置在传的是外观态：映射到所在行，并把它选成当前外观。
  // 状态本身就是"这一行里的哪种外观"：点放置按钮传来的就是一个具体状态，不要把它改写成行代表，
  // 否则检查器高亮、盒子归属都会跟着漂。
  if (looks.some((l) => l.state === S.state || (l.states || []).includes(S.state))) S.look = S.state;
  else if (looks.length > 1 && !looks.some((l) => l.state === S.look)) S.look = looks[0].state;
  else if (!looks.length) S.look = null;
  lookSel.innerHTML = looks.map((l) => '<option value="' + esc(l.state) + '"' + (l.state === S.look ? " selected" : "") + '>' + esc(l.label) + "</option>").join("");
  lookSel.style.display = looks.length > 1 ? "" : "none";
  wireAssemble();
  wireCull();
  sel.onchange = async () => {
    const seq = (S.loadSeq = (S.loadSeq || 0) + 1);
    S.state = sel.value;
    S.look = null;
    // 旧朝向的盒子立刻撤掉：等新响应回来的那半秒里留着上一副盒子，会被读成"盒子没跟上模型"。
    S.cells = {}; S.boxes = []; S.cell = null; buildBoxes(); draw();
    const name = S.sel;
    if (!name) return;
    // 与 #look 同一条规则：两次往返都按序号校验，过期响应直接丢；否则连点变体会让旧模型和
    // 新盒子同时留在画面上（"碰撞箱跟不上/变成一团糟"就是这么来的）。
    const mesh = await api("/api/mesh?name=" + encodeURIComponent(name) + meshQuery());
    if (seq !== S.loadSeq) return;
    S.mesh = mesh;
    buildGeometry();
    const payload = await api("/api/block?name=" + encodeURIComponent(name) + stateQuery());
    if (seq !== S.loadSeq) return;
    loadPayload(payload);
    fitView();
  };
  // 外观就是那个状态本身：骨架一样，游戏给的盒子仍可能不同（硬币堆的金/银层高不一样），
  // 所以换外观按换状态走——重新读 mesh 和盒子，而不是假设"同一副骨架同一份盒子"。
  // 换变体是两次网络往返（mesh + 盒子），中途再切一次就会有两个响应在路上互相覆盖：先到的
  // 那一份把后到的模型/盒子盖掉，画面就成了"盒子跟模型对不上"。用序号丢弃过期响应。
  lookSel.onchange = async () => {
    const seq = (S.loadSeq = (S.loadSeq || 0) + 1);
    S.state = lookSel.value;
    S.look = null;
    S.cells = {}; S.boxes = []; S.cell = null; buildBoxes(); draw();
    const name = S.sel;
    if (!name) return;
    const mesh = await api("/api/mesh?name=" + encodeURIComponent(name) + meshQuery());
    if (seq !== S.loadSeq) return;
    S.mesh = mesh;
    buildGeometry();
    const payload = await api("/api/block?name=" + encodeURIComponent(name) + stateQuery());
    if (seq !== S.loadSeq) return;
    loadPayload(payload);
    fitView();
  };
}

function wireCull() {
  const box = $("cull");
  if (!box || box._wired) return;
  box._wired = true;
  box.checked = S.cam.cull !== false;
  box.onchange = () => { S.cam.cull = box.checked; draw(); };
}

function wireAssemble() {
  const box = $("assemble");
  if (!box || box._wired) return;
  box._wired = true;
  box.onchange = async () => {
    S.assemble = box.checked;
    const name = S.sel;
    if (!name) return;
    S.mesh = await api("/api/mesh?name=" + encodeURIComponent(name) + meshQuery());
    buildGeometry();
    fitView();
  };

}

function renderChips(b) {
  const shipped = b.shipped || null;
  const shapeLabel = shipped && { layers: "按层", const: "常量", approx: "近似", default: "整块", unresolved: "读不出" }[shipped.kind];
  $("chips").innerHTML = '<span class="chip">' + (b.status === "game" ? "<b>游戏内碰撞</b>"
      : b.status === "artifact" ? "<b>工件</b>" : "<b>未求解</b>") + "</span>" +
    (shipped && shipped.boxes ? '<span class="chip">' + shipped.boxes + " 盒" + (shapeLabel ? " · " + shapeLabel : "") + "</span>" : "") +
    (b.status === "artifact" ? '<span class="chip">' + b.cells + " 格 · " + b.boxes + " 盒</span>" : "") +
    (b.overridden ? '<span class="chip"><span class="dot ovr"></span> ' + b.overridden + " 格有覆盖</span>" : "") +
    (b.artifactModel && b.status === "artifact" ? '<span class="chip" title="工件是用这份美术源解出来的；它的格子原点和方块模型不一定同空间"><span class="dot ovr"></span> 盒子来自 ' + esc(b.artifactModel) + "</span>" : "");
}

/* ── select ── */
async function select(name, state) {
  S.sel = name; S._scroll = true; S.state = state || null; S.look = null;
  renderList();
  const b = S.blocks.find(x => x.name === name);
  $("title").textContent = nameOf(b);
  $("path").textContent = (b.models && b.models[0]) || "";
  S.artifactModel = b.artifactModel || null;
  const shipped = b.shipped || null;
  renderChips(b);
  // "这份调参游戏里还没有"必须出现在检查器里：工具改的是盒子，游戏认的是方块类里的常量。

  $("empty").style.display = b.status === "unsolved" ? "grid" : "none";
  $("empty-err").classList.remove("on"); $("empty-err").textContent = "";
  const canSolve = b.solvable !== false;
  $("empty-solve").style.display = canSolve ? "" : "none";
  $("btn-solve-top").disabled = !canSolve;
  $("empty-title").textContent = canSolve ? "这个方块还没有碰撞盒" : "这个方块没有自己的模型";
  $("empty-why").textContent = canSolve
    ? (shipped && shipped.kind === "unresolved"
      ? "它在 Java 里用方法算碰撞箱，源码里读不出常量；先求解一份，或直接看游戏内表现。"
      : "它的 Java 源码和工件里都没有盒子。求解一份，之后可以在这里逐格拖拽微调。")
    : "它的 blockstate 指向的模型都继承原版几何，磁盘上没有 elements，求解器没有东西可解。切到「源模型」可以调它对应的美术源，或换一个方块。";
  const seq = (S.loadSeq = (S.loadSeq || 0) + 1);
  S.payload = null; S.mesh = null; S.cells = {}; S.cell = null; S.boxes = []; S.origin = [0, 0, 0]; S.piece = []; S.cellStates = {};
  S.states = []; S.state = S.state || null;
  S.selBox = null; S.hi = null; S.dirty = false;
  renderInspector();
  const wantsCollision = b.status === "artifact" || b.status === "game";
  const withState = (path) => path + meshQuery();
  // 首屏的朝向要和列表里选中的那一行是同一个状态：先问方块自己。之前网格用 blockstate
  // 第一条（朝北）、列表用第一组（朝东），于是"刚打开看着是南北，切一下再切回来就对了"。
  if (!state && wantsCollision) {
    try {
      const first = await api("/api/block?name=" + encodeURIComponent(name));
      if (seq !== S.loadSeq) return;
      if (first.state) S.state = first.state;
    } catch (e) { /* 问不到就退回服务端默认状态 */ }
  }
  // 网格与盒子是两份互不依赖的答案：串行等待会把两次往返叠成两倍延迟，
  // 而人看到的现象就是"模型已经换了，红框还没来"。
  const meshReq = api("/api/mesh?name=" + encodeURIComponent(name) + meshQuery())
    .catch((e) => ({ __error: "模型加载失败：" + e.message }));
  const blockReq = wantsCollision
    ? api("/api/block?name=" + encodeURIComponent(name) + stateQuery())
        .catch((e) => ({ __error: "工件读取失败：" + e.message }))
    : Promise.resolve(null);
  const [mesh, payload] = await Promise.all([meshReq, blockReq]);
  if (seq !== S.loadSeq) return;
  if (mesh && mesh.__error) { toast(mesh.__error, true); }
  else if (mesh) {
    S.mesh = mesh;
    // OBJ 现在能解析了：几何画出来时只留一行说明，只有解析不出面时才盖卡片。
    $("objnote").style.display = S.mesh && (S.mesh.obj || []).length && !(S.mesh.quads || []).length ? "grid" : "none";
    buildGeometry();
    fitView();
  }
  if (payload && payload.__error) { toast(payload.__error, true); }
  else if (payload) { loadPayload(payload); }
  updateHud();
}
function loadPayload(p) {
  S.payload = p;
  renderStates(p);
  S.piece = p.piece || [];
  S.cellStates = p.cellStates || {};
  S.matrix = p.matrix || null;
  S.anchor = p.anchor || [0, 0, 0];
  S.cellOffsets = p.cellOffsets || {};
  S.cellDrawn = p.cellDrawn || {};
  S.cells = {};
  for (const [k, v] of Object.entries(p.cells || {})) S.cells[k] = v.map(bx => bx.slice());
  // 落在当前状态自己那一格：多格家具的每一格都有自己的状态与入口。
  S.cell = Object.keys(S.cellStates).find((key) => S.cellStates[key] === p.state)
    || Object.keys(S.cells)[0] || null;
  S.boxes = S.cell ? S.cells[S.cell].map(bx => bx.slice()) : [];
  S.origin = S.cell ? cellOrigin(S.cell) : [0, 0, 0];
  fitView();
  renderInspector(); buildBoxes();
  draw();
}
async function loadUv(name, threshold) {
  const host = $("uv-panel");
  if (!host) return;
  if (!name) { host.textContent = ""; return; }
  const token = (S.uvToken = (S.uvToken || 0) + 1);
  host.textContent = "贴图口径：读取中…";
  try {
    const th = Number(threshold || (S.uvThreshold ?? 0.2));
    S.uvThreshold = th;
    const report = await fetch("/api/uv?name=" + encodeURIComponent(name) + "&threshold=" + th).then((r) => r.json());
    if (token !== S.uvToken) return;
    if (report.error) { host.textContent = "贴图口径：" + report.error; return; }
    const pale = report.pale || [];
    const lines = ["<div class='h'><input class='thresh' id='uv-thresh' type='number' min='0' max='1' step='0.05' value='" + th + "' title='近白阈值：三通道都 ≥ 255×这个值才算白'>贴图口径 · " + (report.faces || []).length + " 面" +
      (pale.length ? " · <b>" + pale.length + " 个面采样近白" : " · 没有面采样近白") + "</div>"];
    // 模型特殊情况：负尺寸 / 帧内贴图 / 多变体。三者单看都不报错，叠在一起才让模型"画不像"，
    // 所以先把它们列出来，再谈哪一面采样近白。
    const q = report.quirks || {};
    if (q.multi_variant) {
      const names = (q.models || []).map((m) => String(m).split("/").pop()).join(" / ");
      lines.push("<div class='uv-row'>多变体 · " + (q.models || []).length + " 个模型：" + names +
        " —— 视图按当前状态取其中一个，不能代表另一个</div>");
    }
    for (const neg of (q.negative || []).slice(0, 6)) {
      lines.push("<div class='uv-row'>负尺寸元素 · " + String(neg.model).split("/").pop() + " element " + neg.element +
        " · " + neg.axes.join(",") + " · from " + JSON.stringify(neg.from) + " to " + JSON.stringify(neg.to) +
        " —— 端点按原样烘焙，不归一</div>");
    }
    for (const tex of (q.textures || []).filter((t) => t.frame_sheet).slice(0, 6)) {
      lines.push("<div class='uv-row'>帧内贴图 · " + String(tex.ref).split("/").pop() + " " + tex.size[0] + "×" + tex.size[1] +
        " · 面窗口 v 取 " + tex.v_rows + " 行（整张 " + tex.size[1] + " 行）—— uv 属于 uv 空间，不属于图片高度</div>");
    }
    for (const row of pale.slice(0, 12)) {
      // JSON 里 pale 和 faces 是两份对象，indexOf 永远是 -1；按 element+face 对齐。
      const index = report.faces.findIndex((f) => f.element === row.element && f.face === row.face);
      lines.push("<div class='uv-row' data-uv='" + index + "'>element " + row.element + " " + row.face +
        " · uv " + JSON.stringify(row.uv) + " · 图集 px " + JSON.stringify(row.rect) +
        " · <b>" + Math.round(row.pale * 100) + "%</b></div>");
    }
    // 点一行就在图集上圈出它实际采样的矩形：白不是"某处"，是这几个纹素。
    host.onclick = (ev) => {
      const rowEl = ev.target.closest ? ev.target.closest(".uv-row") : null;
      if (!rowEl || !rowEl.dataset.uv) return;
      const row = report.faces[Number(rowEl.dataset.uv)];
      if (!row) return;
      const old = host.querySelector(".shotwrap");
      if (old) old.remove();
      if (rowEl.dataset.open === "1") { rowEl.dataset.open = "0"; return; }
      const [aw, ah] = report.atlas || [256, 256];
      const [x0, y0, x1, y1] = row.rect;
      const wrap = document.createElement("div");
      wrap.className = "shotwrap";
      wrap.innerHTML = "<img src='/api/atlas?name=" + encodeURIComponent(name) + "' alt='atlas'>" +
        "<span class='mark' style='left:" + (x0 / aw * 100) + "%;top:" + (y0 / ah * 100) +
        "%;width:" + ((x1 - x0) / aw * 100) + "%;height:" + ((y1 - y0) / ah * 100) + "%'></span>" +
        "<span class='cap'>element " + row.element + " " + row.face + " · px " + JSON.stringify(row.rect) + "</span>";
      rowEl.after(wrap);
      rowEl.dataset.open = "1";
    };
    if (!pale.length) lines.push("<div class='uv-row'>没有面落在近白纹素上——白色若还在，问题在渲染或光照。</div>");
    host.innerHTML = lines.join("");
    const thresh = $("uv-thresh");
    if (thresh) thresh.onchange = () => { S.uvThreshold = Number(thresh.value) || 0.2; loadUv(name, S.uvThreshold); };
  } catch (error) {
    if (token === S.uvToken) host.textContent = "贴图口径：读取失败 " + error;
  }
}

async function loadJava(name) {
  const host = $("insp");
  if (!host) return;
  const old = host.querySelector(".java-hint");
  if (old) old.remove();
  const p = S.payload;
  if (!p || !(p.gameDiff || []).length) return;   // 只有"调参没进方块类"时才需要指路
  try {
    const info = await fetch("/api/java?name=" + encodeURIComponent(name)).then((r) => r.json());
    if (!info || !info.file) return;
    const el = document.createElement("div");
    el.className = "java-hint";
    el.innerHTML = "<div class='hd'>游戏里的形状在 <code>" + esc(info.file) + "</code>（点一行复制路径:行号）</div>" +
      (info.lines || []).slice(0, 8).map((l) => "<div class='row' data-copy='" + l.line + "'><b>" + l.line +
        "</b><span>" + esc(l.name) + "</span><span>" + esc(l.text) + "</span></div>").join("");
    el.onclick = (ev) => {
      const row = ev.target.closest ? ev.target.closest(".row") : null;
      if (!row) return;
      const target = info.file + ":" + row.dataset.copy;
      navigator.clipboard ? navigator.clipboard.writeText(target).catch(() => {}) : null;
      toast("已复制 " + target);
    };
    host.appendChild(el);
  } catch (error) { /* 指路失败不该拦住检查器 */ }
}

function renderInspector() {
  const p = S.payload;
  if (!p) {
    $("insp-state").textContent = "未求解";
    $("insp").innerHTML = '<div style="color:var(--faint);line-height:1.7">求解后这里出现：格子、每格的盒子、以及可直接粘进 Java 的 <code>Shapes.or(...)</code> 片段。<br><br>求解用的是这个方块自己的模型，不需要先有 .bbmodel。</div>';
    return;
  }
  loadUv(S.sel);
  loadJava(S.sel);
  // 盒子数是工具里的数，游戏里认的是方块类常量；两者不一致时这里必须说出来。
  const gameDiffLines = (S.payload && S.payload.gameDiff) || [];
  const gameKnown = !S.payload || S.payload.gameKnown !== false;
  const cellCount = Object.keys(S.cells).length;
  $("insp-state").textContent = gameDiffLines.length
    ? "未同步到游戏 · " + gameDiffLines.length + "/" + cellCount + " 格"
    : (gameKnown ? "" : "游戏内无读数 · ") + cellCount + " 格";
  $("insp-state").title = gameDiffLines.join(" | ");
  $("insp-state").style.borderColor = gameDiffLines.length ? "#6b3a1f" : "";
  const cells = Object.keys(S.cells);
  let html = "";
  // 一个 rig 被多种物品放下（同一个方块、不同物品）：变体几百条里翻不到自己要的那个，
  // 所以在检查器顶部直接给"放下它的是谁"的入口，点了就把状态切到那件物品的默认组合。
  // 镜面、井水面这类部件由方块实体渲染器画，blockstate 里根本没有——视口画不出来不是缺陷，
  // 但不说清楚就会被当成"模型坏了"。
  if (p.entityParts) {
    const fromParts = Boolean(S.mesh && S.mesh.partsSource);
    const onlyParts = !(S.mesh && (S.mesh.quads || []).length) && !(S.mesh && (S.mesh.obj || []).length);
    html += '<div class="be-parts">' + (onlyParts ? '整个模型由方块实体渲染：' : '另有方块实体绘制件：') +
      '<b>' + esc(p.entityParts) + '</b>　' +
      (fromParts
        ? '视口按 Java 的 lanes/parts 表拼（连接件会伸出格子），与碰撞盒同一坐标系。'
        : onlyParts
          ? 'blockstate 里只有一个物品图标占位，视口不画它——画出来会把本体和两侧延伸挤成一格。碰撞箱仍可编辑。'
          : '这部分由渲染器单独绘制，此处只画 blockstate 模型。') + '</div>';
  }
  const placements = (p.placements || []);
  if (placements.length > 1) {
    html += '<div class="placements"><span class="hd">放置为</span>' + placements.map((pl) => {
      const name = (pl.names && (pl.names.zh_cn || pl.names.en_us)) || pl.item;
      const wanted = Object.fromEntries(String(pl.state || "").split(",").filter(Boolean).map((kv) => kv.split("=")));
      const cur = Object.fromEntries(String(S.look || S.state || "").split(",").filter(Boolean).map((kv) => kv.split("=")));
      const on = Object.keys(wanted).every((k) => cur[k] === wanted[k]);
      return '<button class="btn' + (on ? " primary" : " ghost") + '" data-placement="' + esc(pl.state) +
        '" title="' + esc(pl.item) + ' · ' + esc(pl.state) + '">' + esc(name) + "</button>";
    }).join("") + "</div>";
  }
  const piece = (p.piece || []);
  if (piece.length) {
    html += '<div class="placements"><span class="hd">这一件还有一格</span>' + piece.map((part) =>
      '<button class="btn ghost" data-piece="' + esc(part.state) + '" title="按这个状态看它自己的碰撞盒">' +
      esc(part.prop + "=" + part.value) + " · " + part.boxes.length + " 盒 · 只读</button>").join("") + "</div>";
  }
  // 纯碰撞格（模型不在这格画东西）单独标出来：让用户知道这格的盒子是给碰撞用的，
  // 改它不会在视口里看到任何变化。
  html += '<div class="cells">' + cells.map(c => {
    const blank = S.cellDrawn && S.cellDrawn[c] === false;
    return '<button class="cell' + (c === S.cell ? " on" : "") + (blank ? " blank" : "") +
      '" data-cell="' + esc(c) + '" title="' + (blank ? "这一格没有模型，只有碰撞" : "模型与碰撞都在这一格") +
      '">cell ' + esc(c) + " · " + S.cells[c].length + (blank ? " · 无模型" : "") + "</button>";
  }).join("") + "</div>";
  html += '<div class="boxes">';
  S.boxes.forEach((b, i) => {
    html += '<div class="box' + ((i === S.hi || i === S.selBox) ? " on" : "") + '" data-box="' + i + '">' +
      '<div class="hd"><span>box ' + String(i + 1).padStart(2, "0") + "</span><button data-del=\"" + i + "\" style=\"color:var(--faint)\">删除</button></div>" +
      '<div class="grid6">' + b.map((v, k) => {
        const axis = ["x", "y", "z"][k % 3], minmax = k < 3 ? "min" : "max";
        return '<label class="n ' + axis + '"><span>' + axis + (minmax === "min" ? "₀" : "₁") + '</span><input data-box="' + i + '" data-k="' + k + '" value="' + (+v.toFixed(3)) + '"></label>';
      }).join("") + "</div></div>";
  });
  html += "</div>";
  html += '<div class="actions"><button class="btn" id="add-box">加一行</button><button class="btn" id="del-cell">清空本格覆盖</button></div>';
  html += '<div class="java"><div class="hd"><span>Shapes.or(...)</span><button class="btn ghost" id="copy-java">复制</button></div><pre>' + esc(javaFor(S.boxes)) + "</pre></div>";
  html += '<div class="note"><input id="note" placeholder="这一格的备注" value="' + esc(p.note || "") + '">' +
    '<button class="btn primary" id="save">保存本格</button></div>';
  $("insp").innerHTML = html;
  $("insp").querySelectorAll("[data-piece]").forEach(el => el.onclick = () => {
    select(S.sel, el.dataset.piece || null);
  });
  $("insp").querySelectorAll("[data-placement]").forEach(el => el.onclick = () => {
    select(S.sel, el.dataset.placement || null);
  });
  $("insp").querySelectorAll("[data-cell]").forEach(el => el.onclick = () => {
    S.cell = el.dataset.cell; S.boxes = S.cells[S.cell].map(b => b.slice()); S.origin = cellOrigin(S.cell);
  const owner = S.cellStates[S.cell];
  if (owner && owner !== S.state) {
    S.state = owner; S.look = null;
    api("/api/mesh?name=" + encodeURIComponent(S.sel) + meshQuery()).then((mesh) => { S.mesh = mesh; buildGeometry(); }).catch(() => {});
  }
    S.dirty = false; S.hi = null; S.selBox = null;
    renderInspector(); buildBoxes();
  });
  $("insp").querySelectorAll("[data-box]").forEach(inp => {
    if (inp.tagName !== "INPUT") return;
    inp.oninput = () => {
      const i = +inp.dataset.box, k = +inp.dataset.k;
      const v = parseFloat(inp.value); if (Number.isFinite(v)) { S.boxes[i][k] = v; S.dirty = true; }
      $("insp").querySelector("pre").textContent = javaFor(S.boxes); buildBoxes();
    };
  });
  $("insp").querySelectorAll(".box").forEach(el => {
    el.addEventListener("pointerdown", (ev) => {
      if (ev.target.tagName === "INPUT") return;
      S.selBox = +el.dataset.box; highlightSelection(); buildBoxes();
    });
  });
  $("insp").querySelectorAll(".box").forEach(el => {
    el.addEventListener("mouseenter", () => { S.hi = +el.dataset.box; buildBoxes(); });
    el.addEventListener("mouseleave", () => { S.hi = null; buildBoxes(); });
  });
  $("insp").querySelectorAll("[data-del]").forEach(btn => btn.onclick = () => {
    S.boxes.splice(+btn.dataset.del, 1); S.dirty = true; renderInspector(); buildBoxes();
  });
  const add = $("add-box");
  if (add) add.onclick = () => {
    S.boxes.push([4, 0, 4, 12, 8, 12]);
    S.selBox = S.boxes.length - 1; S.dirty = true;
    renderInspector(); buildBoxes();
  };
  const sv = $("save");
  if (sv) sv.onclick = saveCell;
  const cp = $("copy-java");
  if (cp) cp.onclick = async () => {
    try { await navigator.clipboard.writeText(javaFor(S.boxes)); toast("Java 片段已复制"); }
    catch { toast("复制失败（浏览器权限）", true); }
  };
  const dc = $("del-cell");
  if (dc) dc.onclick = () => resetCell();
  if (S.selBox !== null && S.selBox >= S.boxes.length) S.selBox = null;
  highlightSelection();
}
function validateBoxes(boxes) {
  const bad = [];
  boxes.forEach((b, i) => {
    const errs = [];
    for (let k = 0; k < 3; k++) if (!(b[k] < b[k + 3])) errs.push(k);
    if (b.some(v => !Number.isFinite(v) || v < 0 || v > 16)) errs.push(0, 1, 2);
    if (errs.length) bad.push({ i, ks: [...new Set(errs.flatMap(k => [k, k + 3]))] });
  });
  return bad;
}
async function saveCell() {
  if (!S.cell) return;
  $("insp").querySelectorAll("input.bad").forEach(el => el.classList.remove("bad"));
  const bad = validateBoxes(S.boxes);
  if (bad.length) {
    for (const { i, ks } of bad) for (const k of ks) {
      const el = $("insp").querySelector('input[data-box="' + i + '"][data-k="' + k + '"]');
      if (el) el.classList.add("bad");
    }
    toast("盒 " + (bad[0].i + 1) + "：最小值要小于最大值，且都在 0..16 内", true);
    return;
  }
  try {
    await api("/api/cell", { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ block: S.sel, cell: S.cell, boxes: S.boxes, note: $("note").value, state: S.cellStates[S.cell] || S.state }) });
    S.cells[S.cell] = S.boxes.map(b => b.slice()); S.dirty = false;
    const fresh = (await api("/api/blocks")).blocks || [];
    if (fresh.length) S.blocks = fresh;
    const b = S.blocks.find(x => x.name === S.sel);
    if (b) renderChips(b);
    renderList(); toast("已写入覆盖表");
  } catch (e) { toast("保存失败：" + e.message, true); }
}
async function resetCell() {
  try {
    await api("/api/reset", { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ block: S.sel, cell: S.cell, state: S.cellStates[S.cell] || S.state }) });
    loadPayload(await api("/api/block?name=" + encodeURIComponent(S.sel) + stateQuery()));
    // 列表上的"未同步"跟着覆盖走：恢复之后必须立刻刷新，否则标记会一直挂着。
    try {
      const fresh = (await api("/api/blocks")).blocks || [];
      if (fresh.length) S.blocks = fresh;
      renderList();
    } catch (err) { /* 刷新失败不该挡住恢复本身 */ }
    toast("本格已恢复默认");
  } catch (e) { toast("恢复失败：" + e.message, true); }
}
function javaFor(boxes) {
  if (!boxes.length) return "// 没有盒子";
  const rows = boxes.map(b => "    Shapes.box(" + b.map(v => (+v / 16).toFixed(4)).join(", ") + ")");
  return "Shapes.or(\n" + rows.join(",\n") + "\n)";
}

/* ── solve ── */
function solveFailed(message) {
  const log = $("log"); log.classList.add("on"); log.textContent = message;
  const err = $("empty-err"); err.textContent = message; err.classList.add("on");
  toast("求解失败：" + message, true);
}
async function solve() {
  if (!S.sel) return;
  const log = $("log"); log.classList.add("on"); log.textContent = "求解中…";
  $("empty-err").classList.remove("on");
  try {
    const r = await api("/api/solve", { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ block: S.sel, mode: "fast" }) });
    if (r.error && !r.job) return solveFailed(r.error);
    pollJob(r.job);
  } catch (e) { solveFailed(e.message); }
}
async function pollJob(id, tries = 0) {
  let jobs;
  try { jobs = await api("/api/jobs"); } catch (e) { return solveFailed("读不到任务状态：" + e.message); }
  const job = (jobs.jobs || []).find(x => x.id === id);
  if (!job) return solveFailed("求解任务不见了（服务重启过？）");
  $("log").textContent = (job.tail || job.log || "").slice(-4000) || "求解中…";
  if (job.done) {
    if (job.status !== "done") return solveFailed((job.tail || "").slice(-600) || "求解器返回失败");
    const fresh = (await api("/api/blocks")).blocks || [];
    S.blocks = fresh; renderList();
    $("log").classList.remove("on");
    select(S.sel);
    toast("求解完成");
    return;
  }
  if (tries > 240) return solveFailed("求解超过 4 分钟没有结束");
  setTimeout(() => pollJob(id, tries + 1), 700);
}
$("empty-solve").onclick = solve;
$("btn-solve-top").onclick = solve;
$("empty-close").onclick = () => { $("empty").style.display = "none"; };

/* ── WebGL ── */
// 创建上下文本身也可能失败（老显卡、驱动被禁、远程桌面）。这一步失败不该让整个页面跟着死：
// 拿不到就把 gl 置空，画布什么都不画，界面上说明一句，其余功能照常。
let gl = null;
try {
  gl = $("gl").getContext("webgl", { antialias: true, alpha: false });
} catch (e) {
  gl = null;
}
if (!gl) {
  window.showNoGL = true;
}
let prog, meshBuf, tex, quadCount = 0, boxBuf = null, boxCount = 0, boxFaceBuf = null, boxFaceCount = 0,
  gridBuf = null, gridCount = 0, compassBuf = null, compassCount = 0, hoverBuf = null, hoverCount = 0, dimBuf = null, dimCount = 0,
  handleBuf = null, handleCount = 0;
function initGL() {
  if (!gl) return;
  const vs = gl.createShader(gl.VERTEX_SHADER);
  gl.shaderSource(vs, "attribute vec3 aPos; attribute vec2 aUV; attribute float aShade; uniform mat4 uMVP; varying vec2 vUV; varying float vShade; void main(){ vUV=aUV; vShade=aShade; gl_Position=uMVP*vec4(aPos,1.0); }");
  gl.compileShader(vs);
  const fs = gl.createShader(gl.FRAGMENT_SHADER);
  // 贴图按「切边」处理：alpha 不到一半的像素直接丢弃，其余不透明。半透明像素跟着深度写入会
  // 把后画的东西挡住，看上去就是模型里凭空多出一块深色板 —— 那是排序问题，不是几何错。预览要
  // 看清结构，先按原版 cutout 的口径画；真正的水/玻璃留给单独的透明模式。
  gl.shaderSource(fs, "precision mediump float; uniform sampler2D uTex; uniform float uBox; uniform float uMode; uniform float uAlpha; uniform vec3 uColor; varying vec2 vUV; varying float vShade; void main(){ if(uMode>0.5){ gl_FragColor=vec4(uColor*uBox,uAlpha); return; } vec4 c=texture2D(uTex,vUV); if(c.a<0.5) discard; gl_FragColor=vec4(c.rgb*vShade*uBox,1.0); }");
  gl.compileShader(fs);
  prog = gl.createProgram(); gl.attachShader(prog, vs); gl.attachShader(prog, fs); gl.linkProgram(prog);
  prog.aPos = gl.getAttribLocation(prog, "aPos"); prog.aUV = gl.getAttribLocation(prog, "aUV");
  prog.aShade = gl.getAttribLocation(prog, "aShade"); prog.uMVP = gl.getUniformLocation(prog, "uMVP");
  prog.uTex = gl.getUniformLocation(prog, "uTex"); prog.uBox = gl.getUniformLocation(prog, "uBox");
  prog.uMode = gl.getUniformLocation(prog, "uMode"); prog.uColor = gl.getUniformLocation(prog, "uColor"); prog.uAlpha = gl.getUniformLocation(prog, "uAlpha");
  gl.enable(gl.DEPTH_TEST); gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
  gl.enable(gl.CULL_FACE); gl.cullFace(gl.BACK);
// 投影把 y 翻转，屏幕绕序相对原版是反的：正面必须是 CW。quad-parity 已证明顶点绕序与游戏

// 逐位一致，翻转只能发生在这一层；否则剔背面会把每个盒子的外表面剔掉，只剩内壁。
gl.frontFace(gl.CW);
  tex = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, tex);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  meshBuf = gl.createBuffer(); boxBuf = gl.createBuffer(); boxFaceBuf = gl.createBuffer();
  gridBuf = gl.createBuffer(); compassBuf = gl.createBuffer(); hoverBuf = gl.createBuffer(); dimBuf = gl.createBuffer();
  handleBuf = gl.createBuffer();
  buildGrid();
}
function highlightSelection() {
  document.querySelectorAll("#insp .box").forEach(el => {
    if (el.dataset.box === undefined) return;
    el.classList.toggle("on", S.selBox !== null && +el.dataset.box === S.selBox);
  });
}
// 视口选项由几何插件声明（/api/mesh 的 options），页面不认识任何具体方块的概念：
// 每个选项渲染成一个下拉，改动后把 opt.<key>=<value> 带回服务端重新取网格。
function renderOptions(mesh) {
  const box = $("opts");
  if (!box) return;
  const opts = (mesh && mesh.options) || [];
  const sig = opts.map((o) => o.key + "=" + (S.options[o.key] || o.default || "")).join("|");
  if (box._sig === sig) return;
  box._sig = sig;
  box.innerHTML = "";
  for (const o of opts) {
    const label = document.createElement("label");
    label.className = "asm";
    label.title = o.title || o.label || "";
    const sel = document.createElement("select");
    for (const v of o.values || []) {
      const op = document.createElement("option");
      op.value = v.value;
      op.textContent = v.label;
      sel.appendChild(op);
    }
    S.options[o.key] = S.options[o.key] || o.default || ((o.values || [{}])[0] || {}).value;
    sel.value = S.options[o.key];
    sel.onchange = async () => {
      S.options[o.key] = sel.value;
      if (!S.sel) return;
      S.mesh = await api("/api/mesh?name=" + encodeURIComponent(S.sel) + meshQuery());
      buildGeometry();
      fitView();
    };
    label.appendChild(sel);
    label.appendChild(document.createTextNode(" " + (o.label || o.key)));
    box.appendChild(label);
  }
}

async function buildGeometry() {
  renderOptions(S.mesh);
  if (!gl) return;
  const m = S.mesh || { quads: [] };
  const verts = [];
  for (const q of m.quads) {
    // OBJ 的面可以是三角形（.obj 允许 3 或更多边），只按四边形展开会读到 undefined。
    const idx = q.pos.length === 3 ? [0, 1, 2] : [0, 1, 2, 0, 2, 3];
    for (const i of idx) { verts.push(q.pos[i][0], q.pos[i][1], q.pos[i][2], q.uv[i][0], q.uv[i][1], q.shade); }
  }
  quadCount = verts.length / 6;
  const lo = [1e9, 1e9, 1e9], hi = [-1e9, -1e9, -1e9];
  for (const q of m.quads) for (const p of q.pos) for (let i = 0; i < 3; i++) { lo[i] = Math.min(lo[i], p[i]); hi[i] = Math.max(hi[i], p[i]); }
  if (m.quads.length) { S.bounds = { lo, hi }; } else { S.bounds = null; }
  gl.bindBuffer(gl.ARRAY_BUFFER, meshBuf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(verts), gl.STATIC_DRAW);
  if (m.atlas) await loadAtlas(m.atlas);
  draw();
  // 首次绘制常发生在版式还没算出画布尺寸的时候（画布 clientWidth=0，画完是黑的）。
  // 下一帧再画一次，并让尺寸变化自己触发重绘。
  requestAnimationFrame(draw);
  if (!window.__canvasWatch) {
    window.__canvasWatch = true;
    new ResizeObserver(() => draw()).observe($("gl"));
  }
}
function loadAtlas(url) {
  return new Promise((res) => {
    const img = new Image();
    img.onload = () => {
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
      res();
    };
    img.onerror = () => res();
    img.src = url;
  });
}
function buildGrid() {
  const v = [];
  const T = 16.02;
  for (const a of [0, 16]) {
    v.push(0, 0, a, T, 0, a,  a, 0, 0, a, 0, T);
  }
  gridCount = v.length / 3;
  gl.bindBuffer(gl.ARRAY_BUFFER, gridBuf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(v), gl.STATIC_DRAW);

  // 地面方位标：蓝箭头 = 北（−Z），红箭头 = 东（+X）。预览里没有固定坐标系时，对称的模型
  // （多格件、床）转了 90° 也看不出来，换朝向会被读成"什么都没发生"。
  const compass = [
    8, 0.06, 8, 8, 0.06, 0.5,
    8, 0.06, 8, 7.2, 0.06, 1.6,
    8, 0.06, 8, 8.8, 0.06, 1.6,
    8, 0.06, 8, 15.5, 0.06, 8,
    8, 0.06, 8, 14.4, 0.06, 7.2,
    8, 0.06, 8, 14.4, 0.06, 8.8,
  ];
  compassCount = compass.length / 3;
  gl.bindBuffer(gl.ARRAY_BUFFER, compassBuf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(compass), gl.STATIC_DRAW);
}
// cells 的键是 "layer,column,row"，而轴是 layer→y / column→x / row→z（DecorativeStructureBlock 约定）。
// 格位移要减锚点：方块的 column/row 是从锚点量起的（床的锚点是 column 0、row 1），
// 直接用属性值乘 16 会把每一格都朝一个方向挪一格——床的高的一端碰撞就是这么跑到床尾的。
// 服务端按"锚点 + 变体旋转"算好每一格的位移（cellOffsets）；页面不再自己推。
const cellOrigin = (cell) => {
  const table = S.cellOffsets || {};
  if (table[cell]) return table[cell];
  const [l, c, r] = String(cell).split(",").map(Number);
  const [al, ac, ar] = (S.anchor || [0, 0, 0]);
  return [Number.isFinite(c) ? (c - ac) * 16 : 0, Number.isFinite(l) ? (l - al) * 16 : 0,
          Number.isFinite(r) ? (r - ar) * 16 : 0];
};
// 世界系 = 矩阵 · (格偏移 + 本地盒)。旋转只发生在整件原点（锚点）上，格子本身不各自转。
const rotateBox = (b, m) => {
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (const x of [b[0], b[3]]) for (const y of [b[1], b[4]]) for (const z of [b[2], b[5]]) {
    const p = [m[0][0] * x + m[0][1] * y + m[0][2] * z,
               m[1][0] * x + m[1][1] * y + m[1][2] * z,
               m[2][0] * x + m[2][1] * y + m[2][2] * z];
    for (let i = 0; i < 3; i++) { lo[i] = Math.min(lo[i], p[i]); hi[i] = Math.max(hi[i], p[i]); }
  }
  const r = (v) => Math.round(v * 1e6) / 1e6;
  return [r(lo[0]), r(lo[1]), r(lo[2]), r(hi[0]), r(hi[1]), r(hi[2])];
};
// 盒子本身已经是"转过的那一格"的本地坐标（Java 的 getShape 会 Shapes.rotate），
// 服务端的格偏移也已经转好了：这里只做加法。再乘一次矩阵就是转两遍。
const lift = (b, o) => [b[0] + o[0], b[1] + o[1], b[2] + o[2], b[3] + o[0], b[4] + o[1], b[5] + o[2]];
function boxEdges(b) {
  const [x0, y0, z0, x1, y1, z1] = b;
  const p = [[x0,y0,z0],[x1,y0,z0],[x1,y0,z1],[x0,y0,z1],[x0,y1,z0],[x1,y1,z0],[x1,y1,z1],[x0,y1,z1]];
  const e = [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]];
  const out = [];
  for (const [a, b2] of e) out.push(...p[a], ...p[b2]);
  return out;
}
function buildBoxes() {
  if (!gl) return;
  const v = [], f = [], dim = [];
  const origin = S.origin || [0, 0, 0];
  for (const [key, boxes] of Object.entries(S.cells)) {
    if (key === S.cell) continue;
    const o = cellOrigin(key);
    for (const b of boxes) dim.push(...boxEdges(lift(b, o)));
  }
  // 一件跨两格的东西（不对称件的上/下半）：另一格的盒子按游戏给它的形状画出来，
  // 只读，不会并进当前状态的保存里。
  for (const part of (S.piece || [])) {
    for (const b of part.boxes) dim.push(...boxEdges(lift(b, part.offset)));
  }
  dimCount = dim.length / 3;
  gl.bindBuffer(gl.ARRAY_BUFFER, dimBuf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(dim), gl.DYNAMIC_DRAW);
  for (const b of S.boxes) {
    const [x0, y0, z0, x1, y1, z1] = b;
    const p = [[x0,y0,z0],[x1,y0,z0],[x1,y0,z1],[x0,y0,z1],[x0,y1,z0],[x1,y1,z0],[x1,y1,z1],[x0,y1,z1]];
    const wb = lift(b, origin);
    v.push(...boxEdges(wb));
    const [wx0, wy0, wz0, wx1, wy1, wz1] = wb;
    p[0] = [wx0, wy0, wz0]; p[1] = [wx1, wy0, wz0]; p[2] = [wx1, wy0, wz1]; p[3] = [wx0, wy0, wz1];
    p[4] = [wx0, wy1, wz0]; p[5] = [wx1, wy1, wz0]; p[6] = [wx1, wy1, wz1]; p[7] = [wx0, wy1, wz1];
    const faces = [[0,1,2,3],[5,4,7,6],[4,0,3,7],[1,5,6,2],[3,2,6,7],[4,5,1,0]];
    for (const q of faces) { for (const i of [0,1,2,0,2,3]) f.push(...p[q[i]]); }
  }
  boxCount = v.length / 3; boxFaceCount = f.length / 3;
  hoverCount = 0;
  const focus = S.hi !== undefined && S.hi !== null ? S.hi : S.selBox;
  if (focus !== null && focus !== undefined && S.boxes[focus]) {
    const hb = lift(S.boxes[focus], origin), p = [[hb[0],hb[1],hb[2]],[hb[3],hb[1],hb[2]],[hb[3],hb[1],hb[5]],[hb[0],hb[1],hb[5]],
      [hb[0],hb[4],hb[2]],[hb[3],hb[4],hb[2]],[hb[3],hb[4],hb[5]],[hb[0],hb[4],hb[5]]];
    const e = [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]], hv = [];
    for (const [a2, b2] of e) hv.push(...p[a2], ...p[b2]);
    hoverCount = hv.length / 3;
    gl.bindBuffer(gl.ARRAY_BUFFER, hoverBuf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(hv), gl.DYNAMIC_DRAW);
  }
  const handles = [];
  if (S.selBox !== null && S.boxes[S.selBox]) {
    for (const h of handlePoints(S.boxes[S.selBox])) {
      const r = 0.75, q = [h.p[0] - r, h.p[1] - r, h.p[2] - r, h.p[0] + r, h.p[1] + r, h.p[2] + r];
      handles.push(...boxEdges(q));
    }
  }
  handleCount = handles.length / 3;
  gl.bindBuffer(gl.ARRAY_BUFFER, handleBuf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(handles), gl.DYNAMIC_DRAW);
  gl.bindBuffer(gl.ARRAY_BUFFER, boxBuf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(v), gl.DYNAMIC_DRAW);
  gl.bindBuffer(gl.ARRAY_BUFFER, boxFaceBuf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(f), gl.DYNAMIC_DRAW);
  draw();
}
const TARGET = [8, 8, 8];
function camBasis() {
  const { yaw, pitch, dist, ortho } = S.cam;
  const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
  const dir = [cp * sy, sp, cp * cy];
  const eye = [TARGET[0] + dir[0] * dist, TARGET[1] + dir[1] * dist, TARGET[2] + dir[2] * dist];
  const z = norm(sub(eye, TARGET)), x = norm(cross([0, 1, 0], z)), y = cross(z, x);
  return { eye, x, y, z, f: ortho ? 1 / (dist * 0.52) : 1 / Math.tan(0.42) };
}
const mul = (a, b) => {
  const o = new Float32Array(16);
  for (let r = 0; r < 4; r++) for (let c = 0; c < 4; c++) {
    let s = 0; for (let k = 0; k < 4; k++) s += a[r * 4 + k] * b[k * 4 + c];
    o[r * 4 + c] = s;
  }
  return o;
};
function projection(w, h) {
  const aspect = Math.max(0.2, w / Math.max(1, h));
  const near = 0.5, far = Math.max(600, S.cam.dist * 6);
  if (S.cam.ortho) {
    const hh = S.cam.dist * 0.52, hw = hh * aspect;
    return new Float32Array([1 / hw, 0, 0, 0, 0, 1 / hh, 0, 0, 0, 0, -2 / (far - near), -(far + near) / (far - near), 0, 0, 0, 1]);
  }
  const f = 1 / Math.tan(0.42);
  return new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) / (near - far), (2 * far * near) / (near - far), 0, 0, -1, 0]);
}
function mat4() {
  const { eye, x, y, z } = camBasis();
  const V = new Float32Array([
    x[0], x[1], x[2], -dot(x, eye),
    y[0], y[1], y[2], -dot(y, eye),
    z[0], z[1], z[2], -dot(z, eye),
    0, 0, 0, 1]);
  const c = $("gl");
  return mul(projection(c.width, c.height), V);
}
const toCol = (m) => {
  const o = new Float32Array(16);
  for (let r = 0; r < 4; r++) for (let c = 0; c < 4; c++) o[c * 4 + r] = m[r * 4 + c];
  return o;
};
function screenRay(cx, cy) {
  const { near, far } = unproject(cx, cy);
  return { eye: near, dir: norm(sub(far, near)) };
}
function fitView() {
  // 取景以模型为准：多格方块的一整件模型才是"这块长什么样"，盒子只在本格附近，不能把镜头拉跑。
  // 只有在没有模型（OBJ、或无 elements）时才退回用盒子取景。
  let lo, hi;
  if (S.bounds) { lo = S.bounds.lo.slice(); hi = S.bounds.hi.slice(); }
  else if (S.boxes.length) {
    lo = [1e9, 1e9, 1e9]; hi = [-1e9, -1e9, -1e9];
    for (const b of S.boxes) for (let i = 0; i < 3; i++) { lo[i] = Math.min(lo[i], b[i]); hi[i] = Math.max(hi[i], b[i + 3]); }
  } else { lo = [0, 0, 0]; hi = [16, 16, 16]; }
  TARGET[0] = (lo[0] + hi[0]) / 2; TARGET[1] = (lo[1] + hi[1]) / 2; TARGET[2] = (lo[2] + hi[2]) / 2;
  // 取景按最大边长而不是对角线：薄片模型（薄框件、薄片件）对角线很小，一缩放就怼到脸上。
  const size = Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 16);
  S.cam.dist = Math.max(28, (size / 2) / Math.tan(0.42) * 1.35);
  draw();
}
const sub = (a, b) => [a[0]-b[0], a[1]-b[1], a[2]-b[2]];
const dot = (a, b) => a[0]*b[0] + a[1]*b[1] + a[2]*b[2];
const cross = (a, b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
const norm = (a) => { const l = Math.hypot(...a) || 1; return [a[0]/l, a[1]/l, a[2]/l]; };

let frame = 0;
function draw() {
  if (!gl) return;
  const c = $("gl");
  const w = c.clientWidth, h = c.clientHeight;
  if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
  gl.viewport(0, 0, w, h);
  gl.clearColor(0.043, 0.055, 0.066, 1);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  // 状态每帧自己收拾：碰撞盒那一遍会关深度测试，不还原的话下一帧模型就画成一层层贴上去。
  gl.enable(gl.DEPTH_TEST); gl.depthMask(true);
  gl.enable(gl.BLEND);
  const mvp = mat4();
  gl.useProgram(prog);
  gl.uniformMatrix4fv(prog.uMVP, false, toCol(mvp));
  gl.uniform1f(prog.uBox, 1.0);
  gl.uniform1f(prog.uMode, 0.0);

  const cullFaces = S.cam.cull !== false;
  if (quadCount) {
    // 两遍画：正面正常，背面偏移一点点再画。全局双面会让封闭箱体的底面盖住正面（带液体状态的件屋顶
    // 整片变白就是这么来的）；偏移后背面只补"正面没盖住的地方"，薄框件这类贴墙单面件才不会消失。
    // 关掉"剔背面"= 美术在 Blockbench 里看到的样子（它两面都画）：负尺寸的壳这时是完整的笼子，
    // 剔背面时同一份几何会只剩远端内壁。两种都真实，取决于看画的方式。
    gl.bindBuffer(gl.ARRAY_BUFFER, meshBuf);
    gl.enableVertexAttribArray(prog.aPos); gl.vertexAttribPointer(prog.aPos, 3, gl.FLOAT, false, 24, 0);
    gl.enableVertexAttribArray(prog.aUV);  gl.vertexAttribPointer(prog.aUV, 2, gl.FLOAT, false, 24, 12);
    gl.enableVertexAttribArray(prog.aShade); gl.vertexAttribPointer(prog.aShade, 1, gl.FLOAT, false, 24, 20);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, tex); gl.uniform1i(prog.uTex, 0);
    if (cullFaces) gl.enable(gl.CULL_FACE); else gl.disable(gl.CULL_FACE);
    // 单面组与负尺寸组分开画：负尺寸元素（负尺寸壳件的纸笼）在原版里是"从里往外看"的一层壳，
    // 近壁的面朝内、只有内表面可见。按背面剔除画会把近壁留下（变成实心块），所以这一组
    // 反过来剔正面——看到的就是玩家隔着笼子看见灯芯的样子。
    const twoSidedCount = (S.mesh && Number.isFinite(S.mesh.twoSided)) ? S.mesh.twoSided : quadCount;
    gl.drawArrays(gl.TRIANGLES, 0, Math.min(twoSidedCount, quadCount));
    if (quadCount > twoSidedCount) {
      gl.cullFace(gl.FRONT);
      gl.drawArrays(gl.TRIANGLES, twoSidedCount, quadCount - twoSidedCount);
      gl.cullFace(gl.BACK);
    }
    if (cullFaces) {
    // 第二遍只补"双面"那部分：负尺寸的壳（负尺寸壳件玻璃罩）必须只露出内表面，补画外表面会把
    // 里面的灯芯盖住，壳就变成实心块。服务端把双面四边形排在前面并给出顶点数。
    gl.cullFace(gl.FRONT);
    gl.enable(gl.POLYGON_OFFSET_FILL);
    gl.polygonOffset(1, 1);
    gl.drawArrays(gl.TRIANGLES, 0, Math.min(twoSidedCount, quadCount));
    gl.disable(gl.POLYGON_OFFSET_FILL);
    gl.cullFace(gl.BACK);
    }
  }

  gl.uniform1f(prog.uMode, 1.0);
  gl.enableVertexAttribArray(prog.aPos);
  gl.disableVertexAttribArray(prog.aUV); gl.disableVertexAttribArray(prog.aShade);

  if (S.cam.grid && gridCount) {
    gl.bindBuffer(gl.ARRAY_BUFFER, gridBuf);
    gl.vertexAttribPointer(prog.aPos, 3, gl.FLOAT, false, 12, 0);
    gl.uniform1f(prog.uBox, 1.0); gl.uniform1f(prog.uAlpha, 1.0);
    gl.uniform3f(prog.uColor, 0.34, 0.50, 0.72);
    gl.drawArrays(gl.LINES, 0, gridCount);
  }
  if (S.cam.grid && compassCount) {
    // 方位标压在模型上面也要看得见：它是坐标系，不是场景的一部分。
    gl.disable(gl.DEPTH_TEST); gl.depthMask(false);
    gl.bindBuffer(gl.ARRAY_BUFFER, compassBuf);
    gl.vertexAttribPointer(prog.aPos, 3, gl.FLOAT, false, 12, 0);
    gl.uniform1f(prog.uBox, 1.0); gl.uniform1f(prog.uAlpha, 1.0);
    gl.uniform3f(prog.uColor, 0.35, 0.62, 1.0);
    gl.drawArrays(gl.LINES, 0, 6);
    gl.uniform3f(prog.uColor, 1.0, 0.42, 0.36);
    gl.drawArrays(gl.LINES, 6, compassCount - 6);
    gl.enable(gl.DEPTH_TEST); gl.depthMask(true);
  }
  if ((boxFaceCount || boxCount || dimCount) && S.cam.boxes) {
    gl.disable(gl.DEPTH_TEST); gl.depthMask(false);
    gl.disable(gl.CULL_FACE);
    if (dimCount) {
      gl.bindBuffer(gl.ARRAY_BUFFER, dimBuf);
      gl.vertexAttribPointer(prog.aPos, 3, gl.FLOAT, false, 12, 0);
      gl.uniform1f(prog.uBox, 1.0); gl.uniform1f(prog.uAlpha, 0.42);
      gl.uniform3f(prog.uColor, 0.55, 0.68, 0.92);
      gl.drawArrays(gl.LINES, 0, dimCount);
    }
    if (boxFaceCount) {
      gl.bindBuffer(gl.ARRAY_BUFFER, boxFaceBuf);
      gl.vertexAttribPointer(prog.aPos, 3, gl.FLOAT, false, 12, 0);
      // 盒面只做"占位感"：0.11 的红色会把整块模型压成一片红，看不到模型的细节。
      gl.uniform1f(prog.uBox, 1.0); gl.uniform1f(prog.uAlpha, 0.05);
      gl.uniform3f(prog.uColor, 1.0, 0.32, 0.30);
      gl.drawArrays(gl.TRIANGLES, 0, boxFaceCount);
    }
    if (boxCount) {
      gl.bindBuffer(gl.ARRAY_BUFFER, boxBuf);
      gl.vertexAttribPointer(prog.aPos, 3, gl.FLOAT, false, 12, 0);
      gl.uniform1f(prog.uBox, 1.0); gl.uniform1f(prog.uAlpha, 0.92);
      gl.uniform3f(prog.uColor, 1.0, 0.44, 0.40);
      gl.drawArrays(gl.LINES, 0, boxCount);
    }
    if (hoverCount) {
      gl.bindBuffer(gl.ARRAY_BUFFER, hoverBuf);
      gl.vertexAttribPointer(prog.aPos, 3, gl.FLOAT, false, 12, 0);
      gl.uniform1f(prog.uBox, 1.0); gl.uniform1f(prog.uAlpha, 1.0);
      gl.uniform3f(prog.uColor, 1.0, 0.85, 0.45);
      gl.drawArrays(gl.LINES, 0, hoverCount);
    }
    if (handleCount) {
      gl.bindBuffer(gl.ARRAY_BUFFER, handleBuf);
      gl.vertexAttribPointer(prog.aPos, 3, gl.FLOAT, false, 12, 0);
      gl.uniform1f(prog.uBox, 1.0); gl.uniform1f(prog.uAlpha, 1.0);
      gl.uniform3f(prog.uColor, 1.0, 0.86, 0.35);
      gl.drawArrays(gl.LINES, 0, handleCount);
    }
    gl.depthMask(true); gl.enable(gl.DEPTH_TEST);
  }
  drawAxis();
}

// 屏幕方位玫瑰：把世界的东南西北投影到右下角。多格件、床在固定 45° 视角下换了朝向也像没动，
// 有了这圈字，变体切换后方向到底有没有变是看得见的。
function drawAxis() {
  const host = document.getElementById("axis");
  if (!host) return;
  const ctx = host.getContext("2d");
  const w = host.width, h = host.height;
  ctx.clearRect(0, 0, w, h);
  const centre = projectPoint([8, 8, 8]);
  const dirs = [
    { name: "北", d: [0, 0, -24], color: "#5b9cf0" },
    { name: "东", d: [24, 0, 0], color: "#f0655a" },
    { name: "南", d: [0, 0, 24], color: "rgba(150,160,175,0.8)" },
    { name: "西", d: [-24, 0, 0], color: "rgba(150,160,175,0.8)" },
  ];
  const cx = w / 2, cy = h / 2, r = w / 2 - 20;
  for (const dir of dirs) {
    const tip = projectPoint([8 + dir.d[0], 8 + dir.d[1], 8 + dir.d[2]]);
    let dx = tip[0] - centre[0], dy = tip[1] - centre[1];
    const len = Math.hypot(dx, dy) || 1;
    dx /= len; dy /= len;
    ctx.strokeStyle = dir.color; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(cx + dx * r, cy + dy * r); ctx.stroke();
    ctx.fillStyle = dir.color; ctx.font = "600 12px system-ui, sans-serif";
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillText(dir.name, cx + dx * (r + 11), cy + dy * (r + 11));
  }
  ctx.strokeStyle = "rgba(255,255,255,0.2)"; ctx.lineWidth = 1;
  ctx.beginPath(); ctx.arc(cx, cy, 3, 0, Math.PI * 2); ctx.stroke();
}

/* ── picking + drag editing ── */
function inv4(m) {
  const a = m, o = new Float32Array(16);
  const b00 = a[0] * a[5] - a[1] * a[4], b01 = a[0] * a[6] - a[2] * a[4], b02 = a[0] * a[7] - a[3] * a[4];
  const b03 = a[1] * a[6] - a[2] * a[5], b04 = a[1] * a[7] - a[3] * a[5], b05 = a[2] * a[7] - a[3] * a[6];
  const b06 = a[8] * a[13] - a[9] * a[12], b07 = a[8] * a[14] - a[10] * a[12], b08 = a[8] * a[15] - a[11] * a[12];
  const b09 = a[9] * a[14] - a[10] * a[13], b10 = a[9] * a[15] - a[11] * a[13], b11 = a[10] * a[15] - a[11] * a[14];
  const det = b00 * b11 - b01 * b10 + b02 * b09 + b03 * b08 - b04 * b07 + b05 * b06;
  if (!det) return null;
  const id = 1 / det;
  o[0] = (a[5] * b11 - a[6] * b10 + a[7] * b09) * id;
  o[1] = (a[2] * b10 - a[1] * b11 - a[3] * b09) * id;
  o[2] = (a[13] * b05 - a[14] * b04 + a[15] * b03) * id;
  o[3] = (a[10] * b04 - a[9] * b05 - a[11] * b03) * id;
  o[4] = (a[6] * b08 - a[4] * b11 - a[7] * b07) * id;
  o[5] = (a[0] * b11 - a[2] * b08 + a[3] * b07) * id;
  o[6] = (a[14] * b02 - a[12] * b05 - a[15] * b01) * id;
  o[7] = (a[8] * b05 - a[10] * b02 + a[11] * b01) * id;
  o[8] = (a[4] * b10 - a[5] * b08 + a[7] * b06) * id;
  o[9] = (a[1] * b08 - a[0] * b10 - a[3] * b06) * id;
  o[10] = (a[12] * b04 - a[13] * b02 + a[15] * b00) * id;
  o[11] = (a[9] * b02 - a[8] * b04 - a[11] * b00) * id;
  o[12] = (a[5] * b07 - a[4] * b09 - a[6] * b06) * id;
  o[13] = (a[0] * b09 - a[1] * b07 + a[2] * b06) * id;
  o[14] = (a[13] * b01 - a[12] * b03 - a[14] * b00) * id;
  o[15] = (a[8] * b03 - a[9] * b01 + a[10] * b00) * id;
  return o;
}
function projectPoint(p) {
  const c = $("gl"), w = c.clientWidth, h = c.clientHeight;
  const M = mat4();
  const x = M[0] * p[0] + M[1] * p[1] + M[2] * p[2] + M[3];
  const y = M[4] * p[0] + M[5] * p[1] + M[6] * p[2] + M[7];
  const z = M[8] * p[0] + M[9] * p[1] + M[10] * p[2] + M[11];
  const ww = M[12] * p[0] + M[13] * p[1] + M[14] * p[2] + M[15];
  return [(x / ww * 0.5 + 0.5) * w, (0.5 - y / ww * 0.5) * h];
}
function unproject(cx, cy) {
  const c = $("gl"), w = c.width, h = c.height;
  const IM = inv4(mat4());
  const nx = (cx / w) * 2 - 1, ny = 1 - (cy / h) * 2;
  const at = (nz) => {
    const o = [0, 0, 0, 0];
    for (let r = 0; r < 4; r++) o[r] = IM[r * 4] * nx + IM[r * 4 + 1] * ny + IM[r * 4 + 2] * nz + IM[r * 4 + 3];
    return [o[0] / o[3], o[1] / o[3], o[2] / o[3]];
  };
  return { near: at(-1), far: at(1) };
}
function pickBox(cx, cy) {
  if (!S.boxes.length) return null;
  const { eye, dir } = screenRay(cx, cy);
  let best = null;
  const origin = S.origin || [0, 0, 0];
  S.boxes.forEach((raw, i) => {
    const b = lift(raw, origin);
    let tmin = -1e9, tmax = 1e9, axis = 0, sign = 1;
    for (let a = 0; a < 3; a++) {
      const o = eye[a], d = dir[a];
      const lo = b[a], hi = b[a + 3];
      if (Math.abs(d) < 1e-6) { if (o < lo || o > hi) { tmin = 1e9; return; } continue; }
      let t1 = (lo - o) / d, t2 = (hi - o) / d;
      const s = d > 0 ? 1 : -1;
      if (t1 > t2) { const tt = t1; t1 = t2; t2 = tt; }
      if (t1 > tmin) { tmin = t1; axis = a; sign = s; }
      tmax = Math.min(tmax, t2);
    }
    if (tmin <= tmax && tmin > 0 && (!best || tmin < best.t)) best = { i, t: tmin, axis, sign };
  });
  return best;
}
let drag = null;
function localXY(e) {
  const r = $("gl").getBoundingClientRect();
  return [e.clientX - r.left, e.clientY - r.top];
}
function handlePoints(b) {
  const o = S.origin || [0, 0, 0];
  const w = lift(b, o);
  const cx = (w[0] + w[3]) / 2, cy = (w[1] + w[4]) / 2, cz = (w[2] + w[5]) / 2;
  return [
    { p: [w[0], cy, cz], axis: 0, sign: -1 },
    { p: [w[3], cy, cz], axis: 0, sign: 1 },
    { p: [cx, w[1], cz], axis: 1, sign: -1 },
    { p: [cx, w[4], cz], axis: 1, sign: 1 },
    { p: [cx, cy, w[2]], axis: 2, sign: -1 },
    { p: [cx, cy, w[5]], axis: 2, sign: 1 },
  ];
}
function hitHandle(cx, cy) {
  if (S.selBox === null || !S.boxes[S.selBox]) return null;
  let best = null;
  for (const h of handlePoints(S.boxes[S.selBox])) {

  const s = projectPoint(h.p);
  const d = Math.hypot(s[0] - cx, s[1] - cy);
  if (d <= 9 && (!best || d < best.d)) best = { ...h, d };
  }
  return best;
}

/* ── 屏幕位移换成世界位移 ──
   45° 视角下有两根世界轴在屏幕上几乎平行，随便挑两根算出来会接近 0；所以按行列式挑最不平行的一对。 */
function axisScreen(axis) {
  const base = TARGET.slice();
  const p = base.slice();
  p[axis] += 4;
  const a = projectPoint(base), b = projectPoint(p);
  return [(b[0] - a[0]) / 4, (b[1] - a[1]) / 4];
}
function bestAxes() {
  let best = null;
  for (const pair of [[0, 1], [0, 2], [1, 2]]) {
    const a = axisScreen(pair[0]), b = axisScreen(pair[1]);
    const det = a[0] * b[1] - a[1] * b[0];
    if (!best || Math.abs(det) > Math.abs(best.det)) best = { i: pair[0], j: pair[1], a, b, det };
  }
  return best;
}
function screenDeltaToWorld(dx, dy) {
  const { i, j, a, b, det } = bestAxes();
  if (!det) return { i, j, u: 0, v: 0 };
  return { i, j, u: (dx * b[1] - dy * b[0]) / det, v: (-dx * a[1] + dy * a[0]) / det };
}
const snapTo = (v, step) => Math.round(v / step) * step;
const clamp16 = (v) => Math.min(16, Math.max(0, v));
const QUANT = 1 / 16;

function applyAxis(box, axis, amount) {
  // 整体平移：尺寸不变，min 和 max 一起走，碰到 0..16 就贴边。
  if (!amount) return;
  let lo = box[axis] + amount, hi = box[axis + 3] + amount;
  if (lo < 0) { hi -= lo; lo = 0; }
  if (hi > 16) { lo -= hi - 16; hi = 16; }
  box[axis] = Math.max(0, lo);
  box[axis + 3] = Math.min(16, hi);
}
function setBox(index, box) {
  S.boxes[index] = box.map((v) => Math.round(v * 1e6) / 1e6);  // 保留 1/16 的整倍数，三位小数会把吸附弄丢
  S.dirty = true;
  buildBoxes(); highlightSelection(); renderInspector(); draw(); updateHud();
}
function addBoxAt(cx, cy) {
  const hit = pickBox(cx, cy);
  const origin = S.origin || [0, 0, 0];
  let center = [8, 8, 8];
  if (hit) {
    const { eye, dir } = screenRay(cx, cy);
    center = [0, 1, 2].map((a) => eye[a] + dir[a] * hit.t - origin[a]);
  }
  const size = 4;
  const box = [];
  for (const axis of [0, 1, 2]) {
    const lo = Math.min(16 - size, Math.max(0, Math.round((center[axis] - size / 2) / QUANT) * QUANT));
    box.push(lo, lo + size);
  }
  S.boxes = [...S.boxes, box];
  S.selBox = S.boxes.length - 1;
  S.dirty = true;
  buildBoxes(); highlightSelection(); renderInspector(); draw(); updateHud();
  toast("加了一个 4×4×4 的盒");
}

/* ── 指针 ── */
function onPointerDown(e) {
  if (e.button !== 0) return;
  const [cx, cy] = localXY(e);
  if (gl && gl.canvas.setPointerCapture) { try { gl.canvas.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ } }
  const handle = hitHandle(cx, cy);
  if (handle && S.selBox !== null) {
    drag = { kind: "handle", x0: cx, y0: cy, handle, index: S.selBox, box: S.boxes[S.selBox].slice() };
    return;
  }
  const hit = pickBox(cx, cy);
  if (hit !== null) {
    S.selBox = hit.i;
    highlightSelection(); buildBoxes(); renderInspector();
    drag = { kind: "body", x0: cx, y0: cy, index: hit.i, box: S.boxes[hit.i].slice() };
    updateHud();
    return;
  }
  drag = { kind: "orbit", x0: cx, y0: cy, yaw0: S.cam.yaw, pitch0: S.cam.pitch };
}
function onPointerMove(e) {
  if (!drag) {
    // 悬停在把手上给个 grab 光标，别让人猜哪里能拖
    const [hx, hy] = localXY(e);
    if (gl) gl.canvas.style.cursor = hitHandle(hx, hy) ? "grab" : "default";
    return;
  }
  const [cx, cy] = localXY(e);
  const dx = cx - drag.x0, dy = cy - drag.y0;
  const step = e.ctrlKey ? 1 : QUANT;
  if (drag.kind === "orbit") {
    S.cam.yaw = drag.yaw0 - dx * 0.008;
    S.cam.pitch = Math.max(-1.45, Math.min(1.45, drag.pitch0 + dy * 0.006));
    draw();
    return;
  }
  if (drag.kind === "handle") {
    const h = drag.handle;
    const axis = axisScreen(h.axis);
    const len2 = axis[0] * axis[0] + axis[1] * axis[1] || 1;
    const world = (dx * axis[0] + dy * axis[1]) / len2;
    const box = drag.box.slice();
    if (h.sign < 0) box[h.axis] = Math.min(clamp16(snapTo(drag.box[h.axis] + world, step)), box[h.axis + 3] - QUANT);
    else box[h.axis + 3] = Math.max(clamp16(snapTo(drag.box[h.axis + 3] + world, step)), box[h.axis] + QUANT);
    setBox(drag.index, box);
    return;
  }
  const { i, j, u, v } = screenDeltaToWorld(dx, dy);
  const box = drag.box.slice();
  applyAxis(box, i, snapTo(u, step));
  applyAxis(box, j, snapTo(v, step));
  setBox(drag.index, box);
}
function onPointerUp() { drag = null; if (gl) gl.canvas.style.cursor = "default"; }

/* ── 键盘 ── */
function onKey(e) {
  const typing = e.target && /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName);
  if (e.key === "/" && !typing) { e.preventDefault(); $("q").focus(); return; }
  if (e.key === "Escape") { $("q").blur(); return; }
  if ((e.metaKey || e.ctrlKey) && (e.key === "s" || e.key === "S")) {
    e.preventDefault();
    saveCell();
    return;
  }
  if (typing) return;
  if (e.key === "Delete" || e.key === "Backspace") {
    if (S.selBox === null || !S.boxes[S.selBox]) return;
    e.preventDefault();
    S.boxes.splice(S.selBox, 1);
    S.selBox = S.boxes.length ? Math.min(S.selBox, S.boxes.length - 1) : null;
    S.dirty = true;
    buildBoxes(); highlightSelection(); renderInspector(); draw(); updateHud();
    return;
  }
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    const rows = visible();
    if (!rows.length) return;
    const at = Math.max(0, rows.findIndex((b) => b.name === S.sel));
    const next = (at + (e.key === "ArrowDown" ? 1 : rows.length - 1)) % rows.length;
    select(rows[next].name);
  }
}

/* ── HUD 与统计 ── */
function updateHud() {
  const tl = $("hud-tl");
  if (!tl) return;
  const name = S.sel || "—";
  const bits = [name];
  if (S.cell) bits.push("格子 " + S.cell);
  bits.push(S.boxes.length + " 盒");
  if (S.selBox !== null && S.boxes[S.selBox]) bits.push("选中 #" + (S.selBox + 1));
  tl.textContent = bits.join(" · ") + (S.dirty ? " · 未保存" : "");
}
function updateStats() {
  const rows = S.blocks;
  const count = $("count");
  if (count) count.textContent = rows.length + " 个方块";
  const stats = $("stats");
  if (!stats) return;
  const done = rows.filter((b) => b.status === "artifact" || b.status === "game").length;
  stats.textContent = done + " 已求解 / " + rows.length;
}
async function loadBlocks() {
  const data = await api("/api/blocks");
  S.blocks = data.blocks || [];
  renderList();
  renderStates();
  updateStats();
  return S.blocks;
}

/* ── 启动 ── */
function bindControls() {
  const seg = (host, attr, apply) => {
    const box = $(host);
    if (!box) return;
    box.querySelectorAll("button").forEach((btn) => {
      btn.onclick = () => {
        box.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b === btn));
        apply(btn.dataset[attr]);
        renderList();
      };
    });
  };
  seg("lang", "l", (value) => { S.lang = value; renderList(); if (S.sel) select(S.sel, S.state); });
  seg("scope", "s", (value) => { S.scope = value; });
  const q = $("q");
  if (q) q.oninput = () => { S.q = q.value; renderList(); };
  const stateSel = $("state");
  if (stateSel) stateSel.onchange = () => { if (S.sel) select(S.sel, stateSel.value || null); };
  const solveTop = $("btn-solve-top");
  if (solveTop) solveTop.onclick = () => solve(S.sel);
  const emptySolve = $("empty-solve");
  if (emptySolve) emptySolve.onclick = () => solve(S.sel);
  const emptyClose = $("empty-close");
  if (emptyClose) emptyClose.onclick = () => { $("empty").style.display = "none"; };
  const persp = $("btn-persp"), ortho = $("btn-ortho");
  if (persp) persp.onclick = () => { S.cam.ortho = false; persp.classList.add("on"); ortho.classList.remove("on"); draw(); };
  if (ortho) ortho.onclick = () => { S.cam.ortho = true; ortho.classList.add("on"); persp.classList.remove("on"); draw(); };
  const boxes = $("btn-boxes");
  if (boxes) boxes.onclick = () => { S.cam.boxes = !S.cam.boxes; boxes.classList.toggle("on", S.cam.boxes); draw(); };
  const grid = $("btn-grid");
  if (grid) grid.onclick = () => { S.cam.grid = !S.cam.grid; grid.classList.toggle("on", S.cam.grid); draw(); };
  const reset = $("btn-reset");
  if (reset) reset.onclick = () => { S.cam.yaw = 0.785; S.cam.pitch = 0.52; fitView(); };
  const canvas = gl && gl.canvas;
  if (canvas) {
    canvas.addEventListener("pointerdown", onPointerDown);
    canvas.addEventListener("pointermove", onPointerMove);
    canvas.addEventListener("pointerup", onPointerUp);
    canvas.addEventListener("pointercancel", onPointerUp);
    canvas.addEventListener("pointerleave", () => { if (gl) gl.canvas.style.cursor = "default"; });
    canvas.addEventListener("dblclick", (e) => { const [cx, cy] = localXY(e); addBoxAt(cx, cy); });
    canvas.addEventListener("wheel", (e) => {
      e.preventDefault();
      S.cam.dist = Math.max(12, Math.min(400, S.cam.dist * (e.deltaY > 0 ? 1.09 : 0.92)));
      draw();
    }, { passive: false });
  }
  window.addEventListener("keydown", onKey);
  window.addEventListener("resize", () => draw());
}

function loop() {
  frame += 1;
  if (gl) draw();
  requestAnimationFrame(loop);
}

async function main() {
  try {
    initGL();
  } catch (e) {
    // 着色器/缓冲初始化出错：告诉人视口为什么空着，但继续把列表和检查器跑起来。
    window.showBootFail && window.showBootFail("WebGL 初始化失败：" + (e && e.message ? e.message : e) +
      "\n画布会留空，其余功能可用；也可以先试 edge --disable-gpu。");
  }
  bindControls();
  if (!gl) {
    // 没有 WebGL 时画布永远空白，会被人当成"又黑屏了"。在这里放一张说明卡，明确是哪个原因。
    const note = document.createElement("div");
    note.style.cssText = "position:absolute;inset:0;display:grid;place-items:center;color:#8b97a6;" +
      "font:13px/1.7 ui-monospace,monospace;text-align:center;padding:24px";
    note.innerHTML = "这个浏览器拿不到 WebGL 上下文，3D 视口无法绘制。<br>" +
      "左侧列表、碰撞盒数据、检查器都照常可用；要看模型请用 <b>edge --disable-gpu</b> 打开，或换一个浏览器。";
    document.getElementById("stage").appendChild(note);
  }
  try {
    const rows = await loadBlocks();
    const first = rows.find((b) => b.kind === "block" && !b.internal && !b.orphan) || rows[0];
    if (first) await select(first.name);
  } catch (e) {
    toast("读取方块索引失败：" + e.message, true);
  }
  requestAnimationFrame(loop);
}

// 页面完全没起来时（脚本语法错误、旧缓存、浏览器拦了脚本），黑屏什么都不说，人只能猜。
// 这里留一个哨兵：3 秒还没跑到这里就把原因写进页面，并把 window.onerror 抓到的那条带上。
(function () {
  window.showBootFail = (text) => {
    let box = document.getElementById("bootfail");
    if (!box) {
      box = document.createElement("div");
      box.id = "bootfail";
      box.style.cssText = "position:fixed;left:0;right:0;top:0;z-index:99;padding:14px 18px;" +
        "background:#3a1d1d;color:#ffd9d9;font:13px/1.6 ui-monospace,monospace;white-space:pre-wrap";
      document.body.appendChild(box);
    }
    box.style.display = "block";
    box.textContent = text;
  };
})();
window.__studioBooted = true;
main().catch((e) => {
  if (window.showBootFail) window.showBootFail("启动失败：" + (e && e.message ? e.message : e));
});
(function () {
  const describe = (text) => window.showBootFail && window.showBootFail(text);
  window.addEventListener("error", (ev) => {
    if (window.__studioBooted) return;
    describe("页面脚本报错：" + (ev.message || ev.type) + "\n" + (ev.filename || "") + ":" + (ev.lineno || 0));
  });
  setTimeout(() => {
    if (window.__studioBooted) return;
    describe("页面脚本没有跑起来（Ctrl+F5 强制刷新一次）。\n" +
      "仍是这样就把这行连同浏览器版本发我：url=" + location.href);
  }, 3000);
})();
