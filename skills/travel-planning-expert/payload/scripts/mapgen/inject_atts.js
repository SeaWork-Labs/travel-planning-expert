// inject_atts.js —— 把推荐景点（非路线节点）注入已生成的 路线图_真实.svg
// 复用 render_route.js 的精确投影（BOX 880×480、M{t:40,r:26,b:122,l:26}、8% 外扩、等比 contain），
// 仅读取 NODES + SEGS 计算投影，与底图像素级对齐。
// 防遮挡：每个景点沿「真实地理方位」从所属城市节点外推，若与站名/其他景点标签冲突则旋转方向规避。
const fs = require('fs');
const path = require('path');

const routesPath = process.argv[2] || 'routes.json';
const inSvg = process.argv[3] || '路线图_真实.svg';
const outSvg = process.argv[4] || '路线图_真实_含景点.svg';

const data = JSON.parse(fs.readFileSync(routesPath, 'utf8'));
const NODES = data.NODES, NAMES = data.NAMES, SEGS = data.SEGS, ATTRS = data.ATTRS || [];
const DAY_PALETTE = ['#7c3aed', '#1d6fb8', '#0e9f6e', '#e08214', '#d23b3b', '#0b7285', '#c2255c'];
const DAY_COLOR = data.DAY_COLOR || {};
const dayColor = d => DAY_COLOR[d] || DAY_PALETTE[(d - 1) % DAY_PALETTE.length];
const LABEL = data.LABEL || {};

// ---------- 投影（与 render_route.js 完全一致） ----------
const mercY = lat => Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360)) * (180 / Math.PI);
const allPts = [];
SEGS.forEach(s => (s.points || []).forEach(p => allPts.push(p)));
Object.values(NODES).forEach(([lat, lng]) => allPts.push([lat, lng]));
const lngs = allPts.map(p => p[1]), lats = allPts.map(p => p[0]);
let minX = Math.min(...lngs), maxX = Math.max(...lngs);
let minLat = Math.min(...lats), maxLat = Math.max(...lats);
const padX = (maxX - minX) * 0.08 || 0.1, padY = (maxLat - minLat) * 0.08 || 0.1;
minX -= padX; maxX += padX; minLat -= padY; maxLat += padY;

const BOX_W = 880, BOX_H = 480;
const M = { t: 40, r: 26, b: 122, l: 26 };
const plotW = BOX_W - M.l - M.r;
const plotH = BOX_H - M.t - M.b;
const mercTop = mercY(maxLat), mercBot = mercY(minLat);
const geoW = (maxX - minX) || 0.1;
const geoHp = (mercTop - mercBot) || 0.1;
const scale = Math.min(plotW / geoW, plotH / geoHp);
const offX = M.l + (plotW - geoW * scale) / 2;
const offY = M.t + (plotH - geoHp * scale) / 2;
const px = lng => offX + (lng - minX) * scale;
const py = lat => offY + (mercTop - mercY(lat)) * scale;

// ---------- 站名标签包围盒（默认 LABEL 或全局默认） ----------
const stationBoxes = [];
Object.entries(NODES).forEach(([id, [lat, lng]]) => {
  const L = LABEL[id] || { dx: 11, dy: 5, a: 'start', fs: 12 };
  const x = px(lng) + L.dx, y = py(lat) + L.dy;
  const w = (NAMES[id].length) * (L.fs || 12) * 0.92;
  const h = 14;
  // anchor 决定 box 起点：start→左起；end→右起；middle→居中
  const bx = L.a === 'end' ? x - w : L.a === 'middle' ? x - w / 2 : x;
  stationBoxes.push({ x: bx, y: y - h / 2, w, h, name: NAMES[id] });
});

// 简单 AABB 相交检测（带 padding 缓冲）
function hit(a, b, pad = 3) {
  return !(a.x + a.w + pad < b.x || b.x + b.w + pad < a.x ||
           a.y + a.h + pad < b.y || b.y + b.h + pad < a.y);
}

// 点到线段距离（用于标签不压路线）
function ptSegDist(px0, py0, x1, y1, x2, y2) {
  const dx = x2 - x1, dy = y2 - y1;
  const L2 = dx * dx + dy * dy;
  let t = L2 ? ((px0 - x1) * dx + (py0 - y1) * dy) / L2 : 0;
  t = Math.max(0, Math.min(1, t));
  const cx = x1 + t * dx, cy = y1 + t * dy;
  return Math.hypot(px0 - cx, py0 - cy);
}

// 路线像素段（thin 抽样，与 render_route 一致）
const routeSegs = [];
SEGS.forEach(s => {
  const pts = (s.points || []).map(p => [px(p[1]), py(p[0])]);
  for (let i = 1; i < pts.length; i++) routeSegs.push([pts[i - 1][0], pts[i - 1][1], pts[i][0], pts[i][1]]);
});
function nearRoute(x, y, minD = 7) {
  return routeSegs.some(seg => ptSegDist(x, y, seg[0], seg[1], seg[2], seg[3]) < minD);
}

// ---------- 每个景点：方位外推 + 碰撞规避 ----------
const placed = [];   // 已放置的景点标签 box
const dbgArr = [];   // 调试坐标
const frags = [];
const PUSH = 30, LABELPUSH = 30 + 18;

ATTRS.forEach((a, idx) => {
  const node = NODES[a.connectNode];
  const nx = px(node[1]), ny = py(node[0]);
  const ax = px(a.lng), ay = py(a.lat);
  // 真实地理方向（像素空间，y 向下）
  let dx = ax - nx, dy = ay - ny;
  let mag = Math.hypot(dx, dy);
  if (mag < 1e-3) { dx = 0; dy = -1; mag = 1; }   // 重合时默认向上
  const realAng = Math.atan2(dy, dx);              // 弧度，0=东 +y=南
  const color = dayColor(a.day);

  const cands = [0, 45, -45, 90, -90, 135, -135, 180].map(o => realAng + o * Math.PI / 180);
  let chosen = null;
  for (const ang of cands) {
    const c = Math.cos(ang), s = Math.sin(ang);
    const mx = nx + c * PUSH, my = ny + s * PUSH;
    const lx = nx + c * LABELPUSH, ly = ny + s * LABELPUSH;
    // 标签锚点 + box
    let anchor = 'middle', bx0;
    if (c > 0.5) anchor = 'start';
    else if (c < -0.5) anchor = 'end';
    const tw = (a.name.length) * 11 * 0.92;
    if (anchor === 'start') bx0 = lx;
    else if (anchor === 'end') bx0 = lx - tw;
    else bx0 = lx - tw / 2;
    const ldy = s > 0.3 ? 4 : (s < -0.3 ? -4 : 4);
    const box = { x: bx0, y: ly + ldy - 7, w: tw, h: 14 };
    // 约束：标记/标签在画框内，标签避开标题(上)与图例(下)
    if (mx < 12 || mx > 868 || my < 12 || my > 468) continue;
    if (lx < 12 || lx > 868 || ly < 38 || ly > 350) continue;
    // 不与站名冲突
    if (stationBoxes.some(b => hit(box, b))) continue;
    // 不与已放置景点标签冲突
    if (placed.some(b => hit(box, b))) continue;
    // 标签不压路线
    if (nearRoute(lx, ly)) continue;
    chosen = { mx, my, lx, ly: ly + ldy, anchor, box };
    break;
  }
  if (!chosen) {
    // 兜底：沿真实方向推更远
    const c = Math.cos(realAng), s = Math.sin(realAng);
    const mx = nx + c * (PUSH + 18), my = ny + s * (PUSH + 18);
    const lx = nx + c * (LABELPUSH + 18), ly = ny + s * (LABELPUSH + 18);
    let anchor = 'middle'; if (c > 0.5) anchor = 'start'; else if (c < -0.5) anchor = 'end';
    const tw = a.name.length * 11 * 0.92;
    const bx0 = anchor === 'start' ? lx : anchor === 'end' ? lx - tw : lx - tw / 2;
    chosen = { mx, my, lx, ly: ly + 4, anchor, box: { x: bx0, y: ly - 3, w: tw, h: 14 } };
  }
  placed.push(chosen.box);
  dbgArr.push({ name: a.name, node: NAMES[a.connectNode], nx: nx.toFixed(1), ny: ny.toFixed(1), mx: chosen.mx.toFixed(1), my: chosen.my.toFixed(1), lx: chosen.lx.toFixed(1), ly: chosen.ly.toFixed(1), anchor: chosen.anchor, color, box: chosen.box });

  // 虚线（节点→标记，当天色）
  frags.push(`<line x1="${nx.toFixed(1)}" y1="${ny.toFixed(1)}" x2="${chosen.mx.toFixed(1)}" y2="${chosen.my.toFixed(1)}" stroke="${color}" stroke-width="2" stroke-dasharray="5 4" vector-effect="non-scaling-stroke"/>`);
  // 菱形标记（当天色，白描边）
  const m = chosen.mx, my = chosen.my, r = 5;
  frags.push(`<polygon points="${m},${my - r} ${m + r},${my} ${m},${my + r} ${m - r},${my}" fill="${color}" stroke="#ffffff" stroke-width="1.2" vector-effect="non-scaling-stroke"/>`);
  // 景点名（当天色）
  frags.push(`<text x="${chosen.lx.toFixed(1)}" y="${chosen.ly.toFixed(1)}" text-anchor="${chosen.anchor}" font-size="11" font-weight="600" fill="${color}">${a.name}</text>`);
});

// ---------- 注入：在 </svg> 前插入 ----------
let svg = fs.readFileSync(inSvg, 'utf8');
const inject = '\n<!-- 推荐景点（按天配色，虚线连所属城市节点） -->\n' + frags.join('\n') + '\n';
svg = svg.replace('</svg>', inject + '</svg>');
fs.writeFileSync(outSvg, svg, 'utf8');
console.log('注入完成 → ' + outSvg + '（景点 ' + ATTRS.length + ' 个）');
// 调试输出：标记/标签坐标
console.log('坐标明细：');
dbgArr.forEach(d => {
  console.log(`  ${d.node}→${d.name} : 节点(${d.nx},${d.ny}) 标记(${d.mx},${d.my}) 标签(${d.lx},${d.ly}) 锚=${d.anchor} 色${d.color}`);
});
// 标签两两重叠自检
let overlap = 0;
for (let i = 0; i < dbgArr.length; i++) for (let j = i + 1; j < dbgArr.length; j++) {
  if (hit(dbgArr[i].box, dbgArr[j].box, 0)) { overlap++; console.log('  ⚠ 标签重叠: ' + dbgArr[i].name + ' / ' + dbgArr[j].name); }
}
// 标签压路线自检
let onRoute = 0;
dbgArr.forEach(d => { if (nearRoute(parseFloat(d.lx), parseFloat(d.ly))) { onRoute++; console.log('  ⚠ 标签压路线: ' + d.name); } });
console.log('标签两两重叠数: ' + overlap + '，标签压路线数: ' + onRoute);
