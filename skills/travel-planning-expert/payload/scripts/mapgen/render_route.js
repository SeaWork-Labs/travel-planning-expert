// render_route.js —— 通用单面板·极简真实坐标 SVG 路线图（无底图）
// 内置于 travel-planning-expert 技能。
// 输入: routes.json（含 NODES 真实经纬度、NAMES、SEGS 真实导航路线转折点、PROVS 省份编号列表）
// 输出: 路线图_真实.svg —— 白底，仅绘真实导航路线 + 站点圆点 + 站名 + 省界，路名/里程/时间进表格。
//
// 用法（在 _work 目录执行）:
//   export MAP_KEY="$(cat ~/.workbuddy/tencent_map_key)"
//   node <skill>/scripts/mapgen/geocode_verify.js "景点名" "完整地址" <region>
//   node <skill>/scripts/mapgen/fetch_route.js
//   node <skill>/scripts/mapgen/render_route.js [routes.json 路径] [geo 目录]
// 依赖: polygon-clipping（把多个市界轮廓拼合成省界的工具）——已随包内置至 scripts/mapgen/lib/（自包含单文件，无需额外安装，ISC 许可）；
//       geo/{省编号}.json 由阿里云 DataV 下载到 geo/。
// 安全: KEY 仅从环境变量读取，绝不写死。
//
// ★ 固定画框原则（与 HTML 占位一致）：
//   - viewBox 恒为 BOX_W×BOX_H（默认 880×480，宽度=方案表格宽、高度固定 480），无论全国游还是城市游，图片占位尺寸不变；
//   - 地理坐标等比（contain）居中 fit 进画框，geo 比例不同只表现为留白不同；
//   - 标注文字(font 12)、线路粗细(stroke 3)、图例(字体 11 / 线 3.5) 均为恒定像素，
//     不随地理缩放变化，仅比正文(约 14–15px) 稍小。

const fs = require('fs');
const path = require('path');

// 依赖内置（scripts/mapgen/lib/polygon-clipping.umd.min.js），理论上不会缺失；仍兜底捕获异常。
let polygonClipping;
try {
  polygonClipping = require('./lib/polygon-clipping.umd.min.js');
} catch (e) {
  console.error('✗ 加载内置依赖 polygon-clipping（scripts/mapgen/lib/polygon-clipping.umd.min.js）失败：' + e.message);
  process.exit(1);
}

const routesPath = process.argv[2] || 'routes.json';
const geoDir = process.argv[3] || path.join(path.dirname(path.resolve(routesPath)), 'geo');
const data = JSON.parse(fs.readFileSync(routesPath, 'utf8'));
const NODES = data.NODES, NAMES = data.NAMES, SEGS = data.SEGS;
const PROVS = data.PROVS || [];                 // 如 ["440000","430000"]
const DAY_PALETTE = ['#7c3aed', '#1d6fb8', '#0e9f6e', '#e08214', '#d23b3b', '#0b7285', '#c2255c'];
const DAY_COLOR = data.DAY_COLOR || {};
const dayColor = d => DAY_COLOR[d] || DAY_PALETTE[(d - 1) % DAY_PALETTE.length];
const FERRY = new Set(data.FERRY_SEGS || []);   // 轮渡段索引（1-based），虚线表示
const LABEL = data.LABEL || {};                 // 可选逐站标签偏移 {id:{dx,dy,a,fs}}
const TITLE = data.TITLE || '自驾路线图';

// ---------- 墨卡托投影（与 Web Mercator 同单位：x=经度、y=mercY，均按 R 缩放） ----------
const mercY = lat => Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360)) * (180 / Math.PI);

// ---------- 收集坐标点，计算经纬度包围盒 ----------
const allPts = [];
SEGS.forEach(s => (s.points || []).forEach(p => allPts.push(p)));
Object.values(NODES).forEach(([lat, lng]) => allPts.push([lat, lng]));
const lngs = allPts.map(p => p[1]);
const lats = allPts.map(p => p[0]);
let minX = Math.min(...lngs), maxX = Math.max(...lngs);
let minLat = Math.min(...lats), maxLat = Math.max(...lats);
// 外扩 8% 给站名/标签留白
const padX = (maxX - minX) * 0.08 || 0.1, padY = (maxLat - minLat) * 0.08 || 0.1;
minX -= padX; maxX += padX; minLat -= padY; maxLat += padY;

const ringBB = { w: minX, e: maxX, s: minLat, n: maxLat };  // 原始经纬度，给 ringVisible 用

// ---------- 固定画框（恒定，跨所有规划一致）----------
const BOX_W = 880, BOX_H = 480;
const M = { t: 40, r: 26, b: 122, l: 26 };     // 上留标题、下留图例/注脚
const plotW = BOX_W - M.l - M.r;
const plotH = BOX_H - M.t - M.b;

// 地理包围盒（墨卡托单位，x=经度、y=mercY 同单位）
const mercTop = mercY(maxLat), mercBot = mercY(minLat);
const geoW = (maxX - minX) || 0.1;             // 经度跨度（度，与 mercY 同 Web Mercator 单位）
const geoHp = (mercTop - mercBot) || 0.1;      // 墨卡托纬度跨度
const scale = Math.min(plotW / geoW, plotH / geoHp);   // 等比 contain
const offX = M.l + (plotW - geoW * scale) / 2;         // 居中
const offY = M.t + (plotH - geoHp * scale) / 2;

// 恒定像素尺寸（比正文稍小）
const SZ = {
  title: 14,        // 标题
  route: 3,         // 路线线宽
  border: 1.2,      // 省界
  station: 2,       // 站点描边
  label: 12,        // 站名
  legendLine: 3.5,  // 图例线
  legend: 11,       // 图例字
  cap: 10           // 注脚字
};

const px = lng => offX + (lng - minX) * scale;
const py = lat => offY + (mercTop - mercY(lat)) * scale;

// ---------- 省界：地市轮廓 union 成省轮廓（GCJ-02，与腾讯同系） ----------
function loadProvince(adcode) {
  const fp = path.join(geoDir, adcode + '.json');
  if (!fs.existsSync(fp)) {
    console.error('× 缺省界文件 ' + adcode + ' → ' + fp + '（请先下载 geo/' + adcode + '.json）');
    return null;
  }
  const g = JSON.parse(fs.readFileSync(fp, 'utf8'));
  const polys = [];
  g.features.forEach(f => {
    if (!f.geometry) return;
    const c = f.geometry.coordinates; // MultiPolygon: [poly[poly[ring]]]
    if (f.geometry.type === 'Polygon') polys.push(c);
    else polys.push(...c);
  });
  try { return polygonClipping.union(polys[0], ...polys.slice(1)); }
  catch (e) { console.error('× union 失败 ' + adcode + ': ' + e.message); return null; }
}
const PROV = PROVS.map(a => [a, loadProvince(a)]).filter(([, m]) => m);

// ---------- 工具 ----------
function ringVisible(ring, bb) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [lng, lat] of ring) {
    if (lng < x0) x0 = lng; if (lng > x1) x1 = lng;
    if (lat < y0) y0 = lat; if (lat > y1) y1 = lat;
  }
  return !(x1 < bb.w || x0 > bb.e || y1 < bb.s || y0 > bb.n);
}
// 道格拉斯-普克抽稀
function dpSimplify(pts, eps) {
  if (pts.length < 3) return pts;
  const keep = new Array(pts.length).fill(false);
  keep[0] = keep[pts.length - 1] = true;
  const stack = [[0, pts.length - 1]];
  const dist2Seg = (p, a, b) => {
    const dx = b[0] - a[0], dy = b[1] - a[1];
    const L2 = dx * dx + dy * dy;
    let t = L2 ? ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2 : 0;
    t = Math.max(0, Math.min(1, t));
    const ex = a[0] + t * dx - p[0], ey = a[1] + t * dy - p[1];
    return ex * ex + ey * ey;
  };
  while (stack.length) {
    const [s, e] = stack.pop();
    let maxD = -1, idx = -1;
    for (let i = s + 1; i < e; i++) {
      const d = dist2Seg(pts[i], pts[s], pts[e]);
      if (d > maxD) { maxD = d; idx = i; }
    }
    if (maxD > eps * eps && idx > 0) { keep[idx] = true; stack.push([s, idx], [idx, e]); }
  }
  return pts.filter((_, i) => keep[i]);
}
function thin(points, maxN) {
  const p = points || [];
  if (p.length <= maxN) return p;
  const step = p.length / maxN, out = [];
  for (let i = 0; i < maxN - 1; i++) out.push(p[Math.floor(i * step)]);
  out.push(p[p.length - 1]);
  return out;
}
function provPaths(bb, eps) {
  const out = [];
  for (const [, mp] of PROV) {
    let d = '';
    for (const poly of mp) {
      for (const ring of poly) {
        if (!ringVisible(ring, bb)) continue;
        const simp = dpSimplify(ring, eps);
        if (simp.length < 4) continue;
        d += simp.map((p, i) => {
          const x = px(p[0]), y = py(p[1]);
          return (i ? 'L' : 'M') + x.toFixed(1) + ',' + y.toFixed(1);
        }).join('') + 'Z';
      }
    }
    if (d) out.push(`<path d="${d}" fill="#f0f3f7" fill-rule="evenodd" stroke="#9aa7b4" stroke-width="${SZ.border}" vector-effect="non-scaling-stroke" stroke-linejoin="round"/>`);
  }
  return out;
}

// ---------- 生成 SVG（固定 viewBox） ----------
const parts = [];
parts.push(`<svg viewBox="0 0 ${BOX_W} ${BOX_H}" xmlns="http://www.w3.org/2000/svg" font-family="'PingFang SC','Microsoft YaHei',sans-serif" preserveAspectRatio="xMidYMid meet">`);
parts.push(`<rect x="0" y="0" width="${BOX_W}" height="${BOX_H}" fill="#ffffff"/>`);
if (PROV.length) parts.push(...provPaths(ringBB, 0.012));
else console.warn('⚠ 未绘省界（PROVS 为空或 geo 缺失），仅绘路线');

// 标题
parts.push(`<text x="${BOX_W / 2}" y="26" text-anchor="middle" font-size="${SZ.title}" font-weight="700" fill="#0f3d52">${TITLE}</text>`);

// 路线（按天配色，先画压在站点下层）
parts.push('<!-- 真实导航路线 -->');
SEGS.forEach(s => {
  const color = dayColor(s.day);
  const isFerry = FERRY.has(s.i);
  const pts = thin(s.points || [], 300).map(p => [px(p[1]), py(p[0])]);   // 注意 p=[lat,lng]
  if (pts.length < 2) return;
  const d = pts.map(q => q[0].toFixed(1) + ',' + q[1].toFixed(1)).join(' ');
  const dash = isFerry ? ' stroke-dasharray="6 4"' : '';
  parts.push(`<polyline points="${d}" fill="none" stroke="${color}" stroke-width="${SZ.route}" vector-effect="non-scaling-stroke" stroke-linejoin="round" stroke-linecap="round"${dash}/>`);
});

// 站点圆点 + 站名
parts.push('<!-- 站点（真实坐标） -->');
Object.entries(NODES).forEach(([id, [lat, lng]]) => {
  const r = (id === '1' || id === String(data.startNode)) ? 6 : 5;
  parts.push(`<circle cx="${px(lng).toFixed(1)}" cy="${py(lat).toFixed(1)}" r="${r}" fill="#ffffff" stroke="#33414d" stroke-width="${SZ.station}" vector-effect="non-scaling-stroke"/>`);
});
Object.entries(NODES).forEach(([id, [lat, lng]]) => {
  const L = LABEL[id] || { dx: 11, dy: 5, a: 'start', fs: SZ.label };
  const x = px(lng) + L.dx, y = py(lat) + L.dy;
  const bold = (id === '1' || id === String(data.startNode)) ? ' font-weight="700"' : '';
  const fs = L.fs || SZ.label;
  parts.push(`<text x="${x.toFixed(1)}" y="${y.toFixed(1)}" text-anchor="${L.a}" font-size="${fs}" fill="#1f2933"${bold}>${NAMES[id]}</text>`);
});

// 图例（按天，固定底部两列；尺寸恒定）
parts.push('<!-- 图例 -->');
const daySegs = {};
SEGS.forEach(s => { (daySegs[s.day] = daySegs[s.day] || []).push(s); });
const dayOrder = Object.keys(daySegs).map(Number).sort((a, b) => a - b);
const legX0 = M.l + 6;
const legX1 = M.l + plotW * 0.5 + 6;
const legY0 = BOX_H - M.b + 16;
const legend = dayOrder.map((day, k) => {
  const segs = daySegs[day];
  const from = NAMES[segs[0].fromNode], to = NAMES[segs[segs.length - 1].toNode];
  const col = k % 2, row = Math.floor(k / 2);
  const x = col ? legX1 : legX0, y = legY0 + row * 23;
  const c = dayColor(day);
  const ferry = segs.some(s => FERRY.has(s.i)) ? '（含轮渡）' : '';
  return `  <line x1="${x.toFixed(0)}" y1="${y.toFixed(0)}" x2="${(x + 28).toFixed(0)}" y2="${y.toFixed(0)}" stroke="${c}" stroke-width="${SZ.legendLine}" vector-effect="non-scaling-stroke"/>
  <text x="${(x + 34).toFixed(0)}" y="${(y + 4).toFixed(0)}" font-size="${SZ.legend}" fill="#33414d">第${day}天 ${from}→${to}${ferry}</text>`;
}).join('\n');
parts.push(`<g>
${legend}
</g>`);
if (PROV.length) {
  parts.push(`<text x="${M.l}" y="${BOX_H - 8}" font-size="${SZ.cap}" fill="#9aa7b4">省界源自民政部标准地图数据（DataV GeoAtlas，GCJ-02）；站点按真实经纬度，路线为腾讯地图真实驾车导航几何</text>`);
}

parts.push('</svg>');
const svg = parts.join('\n');
const outName = '路线图_真实.svg';
fs.writeFileSync(outName, svg, 'utf8');
console.log('SVG 输出: ' + outName + '  viewBox ' + BOX_W + 'x' + BOX_H + ' (固定画框)  大小 ' + (svg.length / 1024).toFixed(0) + 'KB');
console.log('段号 | 起→终 | 主路名 | 距离 | 驾驶');
const fmt = m => `${Math.floor(m / 60)}小时${m % 60}分`;
SEGS.forEach(s => {
  console.log(`${s.i} | ${NAMES[s.fromNode]}→${NAMES[s.toNode]} | ${s.road || '-'} | ${s.distKm}km | ${fmt(s.time)}${s.approx ? ' [估算]' : ''}`);
});
console.log('TOTAL_KM', data.TOTAL_KM);
