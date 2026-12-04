let items=[],overrides={},selected=null,sources=[],ver={},sections=[],groupFilter='';
// 缩略图 URL 带版本号：保存后该物品的 proxy 变了，但浏览器会按 URL 缓存图片，
// 不带版本号时左侧格子会继续显示旧图（服务端已发 no-store，仍保险起见）。
// 格子可以被拉到 100px 以上，64px 画布再放大就发虚；按当前格宽选 64 或 128。
// 槽位按整数倍放大：zoom = 每游戏像素多少屏幕像素（4–8）。SVG/位图都按整数倍
// 缩放，18×18 的原版槽位与 16×16 的图标才会像游戏里那样边缘清晰、比例不变。
const SLOT_PIXELS=18, ICON_PIXELS=16, ZOOM_MIN=2, ZOOM_MAX=8;
const ORDER_KEY='it_order_v1';
// 面板宽 = (cols*18 + 2*7) * zoom。整数倍缩放必然留下不足一列的空隙，
// 所以自适应模式下把 (列数, zoom) 一起搜：填满率最高者胜，同分取更大的 zoom。
const PANEL_PAD=7, COLS_MIN=2, COLS_MAX=12;
let autoFit=true;
const manualCols=(function(){const v=+localStorage.getItem('it_cols_v2');return (v>=COLS_MIN&&v<=COLS_MAX)?v:6})();
let cols=manualCols;
autoFit=localStorage.getItem('it_autofit_v1')!=='0';
let fitState={cols:cols,zoom:4};
function availableWidth(){
const g=$('grid');return Math.max(60,((g&&g.clientWidth)?g.clientWidth:Math.round(window.innerWidth*0.44))-14)}
function computeFit(){
const avail=availableWidth();
if(!autoFit){return {cols:cols,
zoom:Math.max(ZOOM_MIN,Math.min(ZOOM_MAX,Math.floor(avail/(cols*SLOT_PIXELS+2*PANEL_PAD))))}}
// 只在"看得清"的档位里挑（一格 72–126px）：一味求填满会选到 3 倍缩放、
// 54px 的小格，反而不好微调；没有合适档位时退回纯填满最优。
let best=null, fallback=null;
for(let zoom=ZOOM_MIN;zoom<=ZOOM_MAX;zoom++){
const c=Math.min(COLS_MAX,Math.floor((avail-2*PANEL_PAD*zoom)/(SLOT_PIXELS*zoom)));
if(c<COLS_MIN)continue;
const fill=zoom*(c*SLOT_PIXELS+2*PANEL_PAD), score=fill/avail;
const cand={cols:c,zoom:zoom,score:score};
if(!fallback||score>fallback.score+1e-6||(Math.abs(score-fallback.score)<=1e-6&&zoom>fallback.zoom))fallback=cand;
const slotPx=SLOT_PIXELS*zoom;
if(slotPx<72||slotPx>126)continue;
if(!best||score>best.score+1e-6||(Math.abs(score-best.score)<=1e-6&&zoom>best.zoom))best=cand}
return best||fallback||{cols:COLS_MIN,zoom:ZOOM_MIN}}
function refreshFit(){fitState=computeFit();cols=fitState.cols;return fitState}
function slotZoom(){return fitState.zoom}
function slotPx(){return SLOT_PIXELS*slotZoom()}
function iconPx(){return ICON_PIXELS*slotZoom()}
function thumbUrl(id,v,px){return '/api/thumb?item='+encodeURIComponent(id)+'&v='+(v!==undefined?v:(ver[id]||0))+'&px='+(px||iconPx())}
function visibleItems(){
const q=$('filter').value.toLowerCase().trim();
const list=items.filter(i=>i.id.toLowerCase().includes(q)&&(!groupFilter||i.group===groupFilter));
return applySavedOrder(list)}
// 拖拽后的顺序存在本地（占位，按 id）：游戏里的顺序仍由创造栏的分节决定，
// 这里只是让开发者按自己的习惯排一遍；「恢复分组顺序」清掉即可回到创造栏顺序。
let savedOrder=(function(){try{const v=JSON.parse(localStorage.getItem(ORDER_KEY)||'[]');return Array.isArray(v)?v:[]}catch(e){return []}})();
function applySavedOrder(list){
if(!savedOrder.length)return list;
const rank=new Map(savedOrder.map((id,i)=>[id,i]));
return list.map((item,index)=>({item,index}))
           .sort((a,b)=>((rank.has(a.item.id)?rank.get(a.item.id):1e9+a.index)-
                         (rank.has(b.item.id)?rank.get(b.item.id):1e9+b.index)))
           .map(entry=>entry.item)}
function persistOrder(){
savedOrder=[...document.querySelectorAll('#cells .cell')].map(c=>c.dataset.id);
localStorage.setItem(ORDER_KEY,JSON.stringify(savedOrder))}
const $=x=>document.getElementById(x);
function toast(m){const t=$('toast');t.textContent=m;t.classList.add('show');clearTimeout(t._t);t._t=setTimeout(()=>t.classList.remove('show'),1800)}
// 自绘滚动条：原生条被 CSS 隐藏，这里按 scrollHeight/clientHeight 画一根细条。
// 位置百分比来自 scrollTop，尺寸变化用 ResizeObserver + MutationObserver 跟着更新。

// ── 长按拖动排序 ──────────────────────────────────────────────────────────
// 指针按住 240ms 才进入拖动（短按仍是选中，滚动也不会被误触）。抬起的是克隆体，
// 原格留在 DOM 里当"洞"，其它格用 FLIP（先量旧位、再量新位、反向位移过渡回来）让位，
// 所以整个过程是连续的，不是瞬移。
const DRAG_HOLD=240, DRAG_SLOP=8;
let suppressClick=false, dragState=null, ghostEl=null;
function cellsBox(){return $('cells')}
function cellRect(cell){return cell.getBoundingClientRect()}
function flipShift(before, moved){
const after=[...cellsBox().children];
after.forEach(cell=>{
const old=before.get(cell);if(!old)return;
const now=cellRect(cell);
const dx=old.left-now.left, dy=old.top-now.top;
if(Math.abs(dx)<0.5&&Math.abs(dy)<0.5)return;
cell.classList.add('shifting');
cell.style.transition='none';
cell.style.transform='translate('+dx+'px,'+dy+'px)';
requestAnimationFrame(()=>{cell.style.transition='transform .16s cubic-bezier(.2,.7,.3,1)';cell.style.transform=''});
setTimeout(()=>{cell.classList.remove('shifting');cell.style.transition='';cell.style.transform=''},260)});
if(moved)moved.classList.remove('shifting')}
function startGhost(cell){
const rect=cellRect(cell);
const scale=slotZoom();
ghostEl=document.createElement('div');
ghostEl.className='dragghost';
ghostEl.style.width=rect.width+'px';ghostEl.style.height=rect.height+'px';
ghostEl.style.background="url('/api/slot') 0 0/100% 100% no-repeat";
const img=cell.querySelector('img');
if(img){const g=document.createElement('img');g.src=img.src;g.style.cssText='position:absolute;left:5.5556%;top:5.5556%;width:88.889%;height:88.889%;object-fit:contain';ghostEl.appendChild(g)}
ghostEl.dataset.zoom=String(scale);
document.body.appendChild(ghostEl);
cell.classList.add('lifted');
dragState.cell=cell;dragState.active=true;dragState.armed=false;
cell.classList.remove('armed');
document.body.style.cursor='grabbing';
document.body.style.userSelect='none'}
function placeGhost(x,y){
if(!ghostEl)return;
const w=parseFloat(ghostEl.style.width), h=parseFloat(ghostEl.style.height);
ghostEl.style.left=(x-w/2)+'px';ghostEl.style.top=(y-h/2)+'px'}
function dropTargetAt(x,y){
if(!ghostEl)return null;
ghostEl.style.visibility='hidden';
const el=document.elementFromPoint(x,y);
ghostEl.style.visibility='';
if(!el)return null;
const cell=el.closest?el.closest('.cell'):null;
return cell&&cell!==dragState.cell?cell:null}
function reorderTo(targetCell,x,y){
const box=cellsBox();
const cells=[...box.children];
const rects=new Map(cells.map(c=>[c,cellRect(c)]));
const targetRect=cellRect(targetCell);
const after=(y>targetRect.top+targetRect.height/2)||
            (Math.abs(y-(targetRect.top+targetRect.height/2))<targetRect.height/4 && x>targetRect.left+targetRect.width/2);
box.insertBefore(dragState.cell, after?targetCell.nextSibling:targetCell);
flipShift(rects)}
function finishDrag(commit){
if(!dragState)return;
const wasActive=dragState.active;
clearTimeout(dragState.holdTimer);clearTimeout(dragState.armTimer);
const cell=dragState.cell;
if(ghostEl){ghostEl.remove();ghostEl=null}
if(cell)cell.classList.remove('lifted','armed');
document.body.style.cursor='';document.body.style.userSelect='';
dragState=null;
if(wasActive){
suppressClick=true;
setTimeout(()=>{suppressClick=false},0);
persistOrder();renderGroups();
const anchor=$('grid').scrollTop;
buildGrid();markSel(selected);$('grid').scrollTop=anchor;
if(commit!==false)renderCtx()}}
function onCellPointerDown(event){
if(event.pointerType==='mouse'&&event.button!==0)return;
const cell=event.target.closest?event.target.closest('.cell'):null;
if(!cell)return;
dragState={source:cell,x0:event.clientX,y0:event.clientY,active:false,cell:null};
dragState.armTimer=setTimeout(()=>{
if(dragState&&!dragState.active)dragState.source.classList.add('armed')},120);
dragState.holdTimer=setTimeout(()=>{
if(dragState&&!dragState.active){startGhost(dragState.source);placeGhost(dragState.x0,dragState.y0)}},DRAG_HOLD);
event.preventDefault()}
function onPointerMove(event){
if(!dragState)return;
if(!dragState.active){
if(Math.hypot(event.clientX-dragState.x0,event.clientY-dragState.y0)>DRAG_SLOP){
clearTimeout(dragState.holdTimer);clearTimeout(dragState.armTimer);
dragState.source.classList.remove('armed');dragState=null}
return}
event.preventDefault();
placeGhost(event.clientX,event.clientY);
const target=dropTargetAt(event.clientX,event.clientY);
if(target)reorderTo(target,event.clientX,event.clientY)}
function onPointerUp(){if(dragState)finishDrag(true)}
function attachBar(scroller,host){
if(!scroller||!host)return null;
const bar=host.querySelector('.sbar');if(!bar)return null;
const thumb=document.createElement('i');bar.appendChild(thumb);
let dragging=false,grab=0;
const maxScroll=()=>Math.max(0,scroller.scrollHeight-scroller.clientHeight);
function sync(){
const max=maxScroll();
if(max<2){bar.style.display='none';return}
bar.style.display='block';
const trackH=bar.clientHeight;
const h=Math.max(26,Math.round(trackH*scroller.clientHeight/scroller.scrollHeight));
thumb.style.height=h+'px';
thumb.style.top=Math.round((trackH-h)*(scroller.scrollTop/max))+'px'}
scroller.addEventListener('scroll',sync,{passive:true});
window.addEventListener('resize',sync);
if(window.ResizeObserver)new ResizeObserver(sync).observe(scroller);
if(window.MutationObserver)new MutationObserver(sync).observe(scroller,{childList:true,subtree:true});
// 滚轮落在条上也要滚内容：条不在滚动容器里，事件不会自动冒泡到它。
bar.addEventListener('wheel',e=>{scroller.scrollTop+=e.deltaY;e.preventDefault()},{passive:false});
bar.addEventListener('mousedown',e=>{
if(e.target===thumb)return;
const r=bar.getBoundingClientRect();
scroller.scrollTop=(e.clientY-r.top)/r.height*scroller.scrollHeight-scroller.clientHeight/2});
thumb.addEventListener('mousedown',e=>{dragging=true;grab=e.clientY-thumb.getBoundingClientRect().top;
thumb.classList.add('drag');document.body.style.userSelect='none';e.preventDefault();e.stopPropagation()});
window.addEventListener('mousemove',e=>{
if(!dragging)return;
const r=bar.getBoundingClientRect(),h=thumb.offsetHeight;
const ratio=Math.min(1,Math.max(0,(e.clientY-r.top-grab)/Math.max(1,r.height-h)));
scroller.scrollTop=ratio*maxScroll()});
window.addEventListener('mouseup',()=>{if(!dragging)return;dragging=false;
thumb.classList.remove('drag');document.body.style.userSelect=''});
sync();return sync}
// 整块面板由服务端拼：原版容器九宫格边框 + 平铺的原版槽位精灵，
// 所以左栏看到的就是"物品摆在一个 GUI 里"，不是一堆分开的小卡片。
function paintPanel(){
const board=$('board');const list=visibleItems();const zoom=slotZoom();
const rows=Math.max(1,Math.ceil(list.length/Math.max(1,cols)));
board.style.backgroundImage="url('/api/panel?rows="+rows+"&cols="+cols+"')";
board.style.backgroundSize=(cols*SLOT_PIXELS+2*PANEL_PAD)*zoom+'px '+(rows*SLOT_PIXELS+2*PANEL_PAD)*zoom+'px'}
function buildGrid(){
const g=$('cells');g.innerHTML='';
const px=iconPx();
paintPanel();
visibleItems().forEach(i=>{
const c=document.createElement('div');c.className='cell'+(i.id===selected?' sel':'');c.dataset.id=i.id;
c.innerHTML='<img src="'+thumbUrl(i.id,undefined,px)+'"><div class="tag">'+i.id+'</div>'+(overrides[i.id]?'<div class="dot"></div>':'');
c.onclick=()=>{if(suppressClick){suppressClick=false;return}select(i.id)};c.title=i.id;g.appendChild(c)});
markSel(selected)}
function patchCell(id){
const c=document.querySelector('.cell[data-id="'+CSS.escape(id)+'"]');if(!c)return;
const img=c.querySelector('img');if(img)img.src=thumbUrl(id);
if(!c.querySelector('.dot')&&overrides[id]){const d=document.createElement('div');d.className='dot';c.appendChild(d)}
if(c.querySelector('.dot')&&!overrides[id]){const d=c.querySelector('.dot');d.remove()}}
// 相邻对比：把当前项放回它在网格里的 neighbourhood，用同一套原尺寸槽位渲染，
// 这样微调时能直接判断它和一排邻居放一起是否协调。
function renderCtx(curUrl){
const row=$('ctxrow');if(!row)return;row.innerHTML='';
const list=visibleItems();const idx=list.findIndex(i=>i.id===selected);if(idx<0)return;
// 固定 7 格、当前项恒在第 4 格。头尾不补空洞而是环绕取邻居：列表首尾也排满，
// 不会出现"半排空格"那种没做完的样子，位置也不会因为选到边界而跳动。
const n=list.length;
for(let k=-3;k<=3;k++){
const i=((idx+k)%n+n)%n;const item=list[i];
const c=document.createElement('div');c.className='ctxcell'+(k===0?' cur':'');
c.dataset.id=item.id;c.title=item.id;
const img=document.createElement('img');
img.src=(k===0&&curUrl)?curUrl:thumbUrl(item.id);
c.onclick=()=>select(item.id);
c.appendChild(img);row.appendChild(c)}}
function renderGroups(){
const box=$('groups');if(!box)return;box.innerHTML='';
const all=document.createElement('button');
all.className=groupFilter?'':'on';
all.innerHTML='全部<b>'+items.length+'</b>';
all.onclick=()=>{groupFilter='';renderGroups();buildGrid();renderCtx()};
box.appendChild(all);
sections.forEach(section=>{
const b=document.createElement('button');
if(groupFilter===section.title)b.classList.add('on');
const title=section.title.replace(/^\d+\s*/,'');
b.innerHTML=title+'<b>'+section.count+'</b>';
b.title=section.title;
b.onclick=()=>{groupFilter=(groupFilter===section.title?'':section.title);renderGroups();buildGrid();renderCtx()};
box.appendChild(b)});
if(savedOrder.length){
const reset=document.createElement('button');
reset.className='reset';reset.textContent='恢复分组顺序';
reset.title='清掉本地拖拽顺序，回到创造栏的分节顺序';
reset.onclick=()=>{savedOrder=[];localStorage.removeItem(ORDER_KEY);renderGroups();buildGrid();renderCtx();toast('已恢复创造栏顺序')};
box.appendChild(reset)}}
async function refresh(){await loadOverrides();const d=await(await fetch('/api/items')).json();items=d.items;sections=d.sections||[];$('stat').textContent=items.length+' 个物品 · '+Object.keys(overrides).length+' 项已调';renderGroups();buildGrid()}
async function loadOverrides(){const d=await(await fetch('/api/overrides')).json();overrides=d.items||{}}
async function loadSources(){const d=await(await fetch('/api/source-options')).json();sources=d.options||[];const s=$('source');sources.forEach(o=>{const p=document.createElement('option');p.value=o;p.textContent=o.split('/').pop();s.appendChild(p)})}
// 控件显示的就是"游戏内当前值"：选中时用服务端算出的 effective 填进来，只有被用户
// 动过的字段才作为候选回传。旧实现把所有字段整包回传、默认按全局 15.7px 填，
// 于是茶杯这种游戏内 4.9px 的小物件在预览里被撑成一整格——预览和左栏对不上。
const DIRTY=new Set();
const FIELDS={target:'target_px',ox:'offset_x',oy:'offset_y',yaw:'yaw',anchor:'anchor',source:'source',shadeStrength:'shade_strength',note:'note'};
function candidate(){const out={};DIRTY.forEach(k=>{const f=FIELDS[k];if(!f)return;
if(k==='shadeStrength')out[f]=(+$('shadeStrength').value)/100;else if(k==='note'||k==='anchor'||k==='source')out[f]=$(k).value;else out[f]=+$(k).value});return out}
function fill(p,anchor){
const strength=(p.shade_strength!==undefined&&p.shade_strength!==null)?p.shade_strength:1;
$('target').value=p.target_px??15.7;$('ox').value=p.offset_x??0;$('oy').value=p.offset_y??0;$('yaw').value=p.yaw??0;
$('anchor').value=anchor||'auto';$('source').value=p.source??'';
$('shadeStrength').value=Math.round(Math.max(0,Math.min(1.5,strength))*100);
$('note').value=p.note??'';DIRTY.clear();sync()}
function sync(){$('vT').textContent=(+$('target').value).toFixed(1);$('vX').textContent=(+$('ox').value).toFixed(2);$('vY').textContent=(+$('oy').value).toFixed(2);$('vR').textContent=(+$('yaw').value).toFixed(0);$('vShade').textContent=(+$('shadeStrength').value).toFixed(0)}
let deb;function sched(){clearTimeout(deb);deb=setTimeout(preview,100)}
// 候选渲染要 0.7–1.8s，连点两个图标时先发的请求可能后到，把新选择盖掉。
// 只认最后一次请求：序号对不上的响应直接丢，并给图打上它属于哪个物品。
let previewSeq=0;
// 拖滑杆会连发请求，而单张预览要 0.9–2.2s（多元素件这类大模型）：不取消旧请求，
// 服务端就被一串过期候选堵住，用户感觉"拉一下卡好几秒"。新请求发出前先 abort 旧的。
let previewAbort=null;
async function fetchPreview(item,c){
if(previewAbort){try{previewAbort.abort()}catch(e){}}
const ac=new AbortController();previewAbort=ac;
const q='item='+encodeURIComponent(item)+((c&&Object.keys(c).length)?'&candidate='+encodeURIComponent(JSON.stringify(c)):'');
try{return await (await fetch('/api/preview?'+q,{signal:ac.signal})).json()}
catch(e){return {aborted:ac.signal.aborted,error:String(e&&e.message||e)}}}
function applyPreview(d,item){
if(d.aborted)return;
if(d.error){$('metrics').textContent='ERROR: '+d.error;return}
const url='data:image/png;base64,'+d.png;$('big').src=url;
$('big').dataset.item=item;$('metrics').dataset.item=item;renderCtx(url);
const p=d.report;const auto=p.auto?p.auto.target_px:null;
const tuned=(auto!==null&&Math.abs(auto-p.target_px)>0.005)?'  (自动 '+auto.toFixed(2)+')':'';
$('metrics').textContent='target  '+p.target_px.toFixed(2)+' px'+tuned+'      anchor  '+(p.floor_anchor?'floor':'center')+'   shade  '+(p.shade_strength??1).toFixed(2)+'   |   bounds '+JSON.stringify(p.bounds)+'   |   offset ('+p.offset_x.toFixed(2)+','+p.offset_y.toFixed(2)+')  yaw '+p.yaw}
async function preview(){if(!selected)return;const item=selected,seq=++previewSeq;const d=await fetchPreview(item,candidate());
if(seq!==previewSeq||item!==selected)return;applyPreview(d,item)}
// 只移动高亮，不重建网格：buildGrid 会清空 #grid，滚动位置随之归零，
// 点一个图标就把左栏弹回顶部。选中状态只影响 .sel 这一个 class。
function markSel(id){
const prev=document.querySelector('.cell.sel');if(prev)prev.classList.remove('sel');
if(!id)return;
const cur=document.querySelector('.cell[data-id="'+CSS.escape(id)+'"]');if(cur)cur.classList.add('sel')}
async function select(id){
selected=id;clearTimeout(deb);previewSeq++;markSel(id);
// 带上该物品的 override（可能只在内存里还没保存）作为候选，服务端会回合成 effective。
const d=await fetchPreview(id,overrides[id]||null);if(id!==selected)return;
if(d.error){$('metrics').textContent='ERROR: '+d.error;return}
// 先拿游戏内的真实参数填控件，再用这张图当预览：默认状态必须等于进游戏看到的样子。
fill(d.report.effective,d.report.anchor);
const on=!!overrides[id];$('badge').textContent=on?'已调':'默认';$('badge').className='badge'+(on?' on':'');
applyPreview(d,id)}
['target','ox','oy','yaw','shadeStrength','note'].forEach(k=>$(k).addEventListener('input',()=>{DIRTY.add(k);sync();sched()}));
['anchor','source'].forEach(k=>$(k).addEventListener('change',()=>{DIRTY.add(k);sched()}));
async function save(){
if(!selected)return;
// 只回传"动过的字段"，所以保存必须合并到已有 override：整条替换会把上次存的
// 明暗/几何抹掉（先调明暗再调尺寸，明暗就凭空消失了）。
overrides[selected]=Object.assign({},overrides[selected]||{},candidate());
const r=await fetch('/api/overrides',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({set:{[selected]:overrides[selected]}})});const d=await r.json();
if(d.error){toast('ERR '+d.error);return}
ver[selected]=(ver[selected]||0)+1;
// 只重画这一格，不重建整个网格：重建会丢滚动位置，也会让整屏图片重新加载。
patchCell(selected);
$('badge').textContent='已调';$('badge').className='badge on';
$('stat').textContent=items.length+' 个物品 · '+Object.keys(overrides).length+' 项已调';
toast('已保存并同步 '+selected+(d.regenerated&&d.regenerated.length?'（proxy 已重建）':'（仅明暗档，无需重建）'));
renderCtx($('big').src)}
async function saveAll(){if(!Object.keys(overrides).length){toast('暂无 override');return}
// 逐项增量：页面里那份是它自己改过的集合，整份覆盖会抹掉别人存的项。
const r=await fetch('/api/overrides',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({set:overrides})});const d=await r.json();
if(d.error){toast('ERR '+d.error);return}
refresh();toast('全部已同步到 proxy（'+ d.regenerated.length +' 项重建）')}
async function reset(){if(!selected)return;delete overrides[selected];
const r=await fetch('/api/overrides',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({remove:[selected]})});
const d=await r.json();
if(d.error){toast('ERR '+d.error);return}
ver[selected]=(ver[selected]||0)+1;patchCell(selected);$('badge').textContent='默认';$('badge').className='badge';
// 重置会连 proxy 一起重新生成，格子必须用新 mtime 的图，否则左栏停在调过的样子。
$('stat').textContent=items.length+' 个物品 · '+Object.keys(overrides).length+' 项已调';
toast('已重置 '+selected+(d.reverted&&d.reverted.length?'（proxy 已回到默认）':''));
await select(selected)}
$('filter').addEventListener('input',()=>{buildGrid();renderCtx()});
// Sidebar width + column count are persisted in localStorage.
// 左侧栏是视觉核心，默认就占 ~40% 宽、6 列；之前默认 300px/2 列显得空。
// 旧的 it_sidebar/it_cols 是 340px/2 列时代存下的窄值，沿用会让改动等于没发生；
// 换到 it_sidebar_v2/it_cols_v2，默认值在下次打开时生效一次，之后照旧记拖拽结果。
let sidebarW=+(localStorage.getItem('it_sidebar_v2')||Math.round(window.innerWidth*0.4));
let lastPx=0;
function applyLayout(){
document.documentElement.style.setProperty('--sidebar',sidebarW+'px');
const previous=fitState;
const fit=refreshFit();
document.documentElement.style.setProperty('--cols',cols);
$('colLabel').textContent=cols;
const zoom=fit.zoom;
document.documentElement.style.setProperty('--slot',slotPx()+'px');
document.documentElement.style.setProperty('--pad',(PANEL_PAD*zoom)+'px');
// 只在 zoom 档位或列数变化时重建网格：拖动分隔条会连续触发 applyLayout，
// 每像素重刷一遍缩略图会把服务打满。
if(items.length){if(zoom!==lastPx||fit.cols!==previous.cols){lastPx=zoom;buildGrid()}}
$('autoFit').classList.toggle('on',autoFit);renderCtx()}
function setCols(d){autoFit=false;cols=Math.max(COLS_MIN,Math.min(COLS_MAX,cols+d));
localStorage.setItem('it_cols_v2',cols);localStorage.setItem('it_autofit_v1','0');applyLayout()}
function setAutoFit(){autoFit=true;localStorage.setItem('it_autofit_v1','1');applyLayout()}
(function(){const sp=$('splitter');let dragging=false;
sp.addEventListener('mousedown',e=>{dragging=true;sp.classList.add('drag');document.body.style.cursor='col-resize';e.preventDefault()});
window.addEventListener('mousemove',e=>{if(!dragging)return;sidebarW=Math.max(180,Math.min(720,e.clientX));applyLayout()});
window.addEventListener('mouseup',()=>{if(!dragging)return;dragging=false;sp.classList.remove('drag');document.body.style.cursor='';localStorage.setItem('it_sidebar_v2',sidebarW)})})();
// 窗口尺寸变了也要重新算列数与缩放（拖分隔条走的是同一条 applyLayout）。
let resizeTimer=0;
window.addEventListener('resize',()=>{clearTimeout(resizeTimer);resizeTimer=setTimeout(applyLayout,120)});
// 长按拖动：指针事件挂在容器上，单元格由 buildGrid 重建也不影响。
$('cells').addEventListener('pointerdown',onCellPointerDown);
window.addEventListener('pointermove',onPointerMove,{passive:false});
window.addEventListener('pointerup',onPointerUp);
window.addEventListener('pointercancel',onPointerUp);
attachBar($('grid'),$('grid').parentElement);
attachBar(document.querySelector('main'),document.querySelector('main').parentElement);
applyLayout();
(async()=>{await loadSources();await refresh();if(items.length)await select(items[0].id)})();
