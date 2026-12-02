// geocode_verify.js —— 节点坐标双重验证（geocoder + placeSearchNearby）
// 用法： node geocode_verify.js "赛里木湖"  "新疆博尔塔拉州赛里木湖景区" [region]
// 输出：两个权威坐标 + 偏差，提示哪个更可信
const https = require('https');

function httpsJson(url) {
  return new Promise((resolve, reject) => {
    const req = https.get(url, { timeout: 15000 }, x => { let d = ''; x.on('data', c => d += c); x.on('end', () => { try { resolve(JSON.parse(d)); } catch (e) { reject(new Error('parse fail: ' + d.slice(0, 200))); } }); });
    req.on('error', reject); req.on('timeout', () => req.destroy(new Error('timeout')));
  });
}

// 1. 腾讯 geocoder
async function geocoder(address, key) {
  const u = `https://apis.map.qq.com/ws/geocoder/v1/?address=${encodeURIComponent(address)}&key=${key}`;
  const j = await httpsJson(u);
  if (j.status !== 0) throw new Error('geocoder status=' + j.status + ' ' + j.message);
  const r = j.result.location;
  return { lat: r.lat, lng: r.lng, address: j.result.title || address, precision: j.result.level };
}

// 2. 腾讯 placeSearchNearby
async function placeSearchNearby(keyword, location, key) {
  const u = `https://apis.map.qq.com/ws/place/v1/search?keyword=${encodeURIComponent(keyword)}&boundary=nearby(${location.lat},${location.lng},50000)&key=${key}`;
  const j = await httpsJson(u);
  if (j.status !== 0) throw new Error('place status=' + j.status + ' ' + j.message);
  return j.data.slice(0, 3).map(p => ({ name: p.title, lat: p.location.lat, lng: p.location.lng, address: p.address, distance: p._distance }));
}

function dq(a, b) {
  const R = 6371, t = x => x * Math.PI / 180;
  const dLat = t(b.lat - a.lat), dLng = t(b.lng - a.lng);
  const s = Math.sin(dLat / 2) ** 2 + Math.cos(t(a.lat)) * Math.cos(t(b.lat)) * Math.sin(dLng / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(s));
}

(async () => {
  const KEY = process.env.MAP_KEY;
  if (!KEY) { console.error('✗ 未设置 MAP_KEY 环境变量'); process.exit(1); }
  const keyword = process.argv[2] || '赛里木湖';
  const fullAddr = process.argv[3] || keyword;
  console.log(`关键字: ${keyword}`);
  console.log(`完整地址: ${fullAddr}\n`);

  try {
    console.log('【1】腾讯 geocoder（可能返回行政中心，不准）');
    const g = await geocoder(fullAddr, KEY);
    console.log(`  ${g.precision}  [${g.lat.toFixed(4)}, ${g.lng.toFixed(4)}]  ${g.address}\n`);

    console.log('【2】腾讯 placeSearchNearby（推荐用此结果）');
    const places = await placeSearchNearby(keyword, g, KEY);
    places.forEach((p, i) => {
      const offset = dq(g, p);
      const tag = i === 0 ? '★ 推荐' : '  ';
      console.log(`  ${tag} [${i + 1}] [${p.lat.toFixed(4)}, ${p.lng.toFixed(4)}]  偏 geocoder ${(offset).toFixed(1)}km  ${p.name}`);
      console.log(`        ${p.address}`);
    });
    console.log('\n【建议】用第 1 个 placeSearchNearby 结果作节点坐标（更接近真实景点）');
    console.log('【警告】对景观公路（独库、G217 等）上的节点，必须用公路途经点而非景区中心——否则腾讯会绕路');
  } catch (e) {
    console.error('✗', e.message);
  }
})();
