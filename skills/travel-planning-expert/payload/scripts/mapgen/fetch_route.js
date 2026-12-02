// fetch_route.js —— 按 routes.json 的路段节点对，调用腾讯地图 driving 接口抓取真实导航坐标与路名。
// 输出：更新 routes.json（points 填真实 polyline、distKm 填实测距离），并备份 routes_raw.json。
// ⚠️ 安全：KEY 只从环境变量 MAP_KEY 读取，绝不写死。
// 用法： MAP_KEY=xxxx node fetch_route.js
const https = require('https');
const fs = require('fs');

const KEY = process.env.MAP_KEY;
if (!KEY) { console.error('× 请先设置环境变量 MAP_KEY（腾讯地图 WebService Key）'); process.exit(1); }

const routes = JSON.parse(fs.readFileSync('routes.json', 'utf8'));
const NODES = routes.NODES, ALTAY = routes.ALTAY;

function get(u) {
  return new Promise((res, rej) => {
    const req = https.get(u, { timeout: 12000, headers: { Referer: 'https://map.qq.com/' } }, r => {
      let d = ''; r.on('data', c => d += c);
      r.on('end', () => { try { res(JSON.parse(d)); } catch (e) { res({ _raw: d.slice(0, 120) }); } });
    });
    req.on('error', rej);
    req.on('timeout', () => req.destroy(new Error('timeout')));
  });
}

// 腾讯 direction 返回 polyline 为 GCJ-02 差值编码数组，解码为 [[lat,lng],...]
function decodePoly(poly) {
  const pts = []; let lat = poly[0], lng = poly[1];
  pts.push([+lat.toFixed(6), +lng.toFixed(6)]);
  for (let i = 2; i < poly.length; i += 2) {
    lat += poly[i] / 1e6; lng += poly[i + 1] / 1e6;
    pts.push([+lat.toFixed(6), +lng.toFixed(6)]);
  }
  return pts;
}

const sleep = ms => new Promise(r => setTimeout(r, ms));

async function drive(from, to, waypoint) {
  // 支持 waypoint 强制走特定地标（如 G315 沿 U型公路）—— 否则腾讯默认绕高速
  let u = `https://apis.map.qq.com/ws/direction/v1/driving/?from=${from[0]},${from[1]}&to=${to[0]},${to[1]}&key=${KEY}`;
  if (waypoint) u += `&waypoints=${waypoint[0]},${waypoint[1]}`;
  if (process.env.ROUTE_POLICY) u += `&policy=${process.env.ROUTE_POLICY}`; // 4=高速优先；默认不传
  const r = await get(u);
  if (r.status === 0) {
    const route = r.result.routes[0];
    const pts = decodePoly(route.polyline);
    const names = [...new Set(route.steps.map(s => s.road_name).filter(Boolean))]
      .filter(n => n !== '内部道路' && n !== '未知道路');
    return { ok: true, points: pts, distKm: Math.round(route.distance / 1000), names, toll: route.toll, durMin: Math.round(route.duration || 0) };
  }
  return { ok: false, status: r.status, msg: r.message };
}

// 解析段端点：支持 viaAltay 模式（一端为 null，经停 ALTAY）
function segEndpoints(seg) {
  if (seg.viaAltay && seg.toNode === null) return [NODES[seg.fromNode], ALTAY];
  if (seg.viaAltay && seg.fromNode === null) return [ALTAY, NODES[seg.toNode]];
  return [NODES[seg.fromNode], NODES[seg.toNode]];
}

(async () => {
  const newSegs = []; let total = 0;
  for (const seg of routes.SEGS) {
    const [from, to] = segEndpoints(seg);
    // 支持 waypoint 字段：seg.waypoint = 节点序号（强制走该节点）
    const wp = seg.waypoint != null ? NODES[seg.waypoint] : null;
    const r = await drive(from, to, wp);
    if (r.ok) {
      const s = { ...seg, points: r.points, distKm: r.distKm, fallback: false, roadNames: r.names, toll: r.toll, time: r.durMin };
      newSegs.push(s); total += r.distKm;
      const wpNote = wp ? ` (waypoint=${seg.waypoint})` : '';
      console.log(`段${seg.i} 距离${r.distKm}km 点${r.points.length}${wpNote} 路名:[${r.names.join(', ')}]`);
    } else {
      console.log(`段${seg.i} 失败 status=${r.status} ${r.msg} —— 保留原坐标兜底`);
      newSegs.push({ ...seg, fallback: true });
    }
    await sleep(350); // 轻量限速，避免 Key 被限流
  }
  // 保留 routes.json 的所有非核心顶层字段（如 TITLE / NAMES 等自定义字段）
  const { NODES: _n, ALTAY: _a, SEGS: _s, TOTAL_KM: _t, ...rest } = routes;
  const out = { ...rest, NODES, SEGS: newSegs, TOTAL_KM: Math.round(total) };
  fs.writeFileSync('routes_raw.json', JSON.stringify(out));
  fs.writeFileSync('routes.json', JSON.stringify(out));
  console.log(`✓ routes.json 已更新（真实坐标；road 暂保留原值待人工定名）总里程 ≈${Math.round(total)}km`);
})();
