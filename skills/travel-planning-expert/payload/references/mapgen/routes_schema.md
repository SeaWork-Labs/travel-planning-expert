# routes.json 路线数据格式

这是 `fetch_route.js`（抓路线工具）的输出格式，也是画图脚本的输入。坐标统一用 **GCJ-02**（国测局坐标，俗称"火星坐标"，与国内地图数据通用），和省界底图数据同一体系，不会错位。

> SKILL.md 的「路线图嵌入」环节会指向本文件末尾的「路线图嵌入工作流」。

> **节点粒度（景点先行管线约定）**：`NODES` 是覆盖的**市/县**级节点（行程经过的行政节点）；`LANDMARKS` 是入选推荐的**具体景点**（带 `day` 标注属于第几天）。节点定路线骨架，景点在图上标注；`NODES` 由推荐景点的地理分布反推得出（见 `references/attraction_pipeline.md`）。

## 完整格式示例（7 天环线行程）

```jsonc
{
  "NODES": {                  // 站点字典：键是字符串序号，值是 [纬度, 经度]
    "1": [36.616621, 101.777795],   // 西宁（起点）
    "2": [37.472699, 101.437747],   // 门源油菜花海
    "12": [36.586464, 100.499182],  // 青海湖二郎剑
    "13": [36.616621, 101.777795]   // 西宁（终点，可以和起点同一个节点）
  },
  "NAMES": {                  // 节点显示名（推荐放在 routes.json，不要写死在脚本里）
    "1": "西宁", "2": "门源油菜花海", /* ... */ "12": "青海湖"
  },
  "startNode": 1,             // 起点节点序号（用来画"起·终点"徽标）
  "SEGS": [
    {
      "i": 1,                 // 段序号
      "fromNode": 1,          // 从哪个节点出发
      "toNode": 2,            // 到哪个节点
      "day": 1,               // 第几天（从 1 数起；纯停留日没有段）
      "road": "张汶高速",     // 路段名称
      "distKm": 140,          // 里程（km）
      "time": 100,            // 驾驶时间（分钟，用户给定）
      "points": [             // 真实驾车路线的转折点序列 [[纬度,经度], ...]（抓取工具抓回来后填入）
        [36.6171, 101.7782],
        /* ... 几百到几千个点 */
      ],
      "approx": false         // true = 抓到的几何与标注里程差超过 15% 但仍保留（以用户给的里程为准）
    }
  ],
  "LANDMARKS": [              // 自然地标/景点（不在 NODES 行程序列里、但图上需要标注的）
    {
      "name": "祁连山脉",
      "type": "mountain",     // mountain/desert/lake/basin/city/poi
      "lat": 39.15, "lng": 100.95
    },
    {
      "name": "莫高窟",
      "type": "poi",
      "day": 3,               // 可选：标注是第几天停留的景点
      "lat": 40.05, "lng": 94.82
    }
  ],
  "TOTAL_KM": 2440,           // 总里程（标题/图例用）
  "TITLE": "青甘大环线自驾路线图（逆时针·7天）"  // 标题；⚠️ 公共交通行程 TITLE 不含"自驾"（如「滇西北环线 · 真实路网路线图」），路线几何仍用真实驾车路网绘制（供地图参照骨架）
}
```

## 字段规则

- **TITLE（标题）按行程类型命名**：自驾可含"自驾"（如「青甘大环线自驾路线图」）；**公共交通不含"自驾"二字**（如「滇西北环线 · 真实路网路线图」），路线几何仍用真实驾车路网绘制（供地图参照骨架）。`build_plan.py` 对公共交通行程防御性剥离 SVG 内"自驾"字样。
- **ATTRS（推荐景点）对所有行程类型生效**：自驾与公共交通行程的 `routes.json` 都须写 `ATTRS`（每项 `{name,day,lat,lng,connectNode}`），`build_plan.py` 组装时自动把景点按天配色、虚线连 `connectNode`、菱形标记注入 SVG，**不区分交通方式**——自驾行程同样在路线图上标景点。
- **NODES 的键必须是字符串**（写 `"1"` 不要写 `1`），JSON 对象的键没有数字类型。
- **环线要闭合**：最后一段的 `toNode` 指回起点节点；或者显式加一段 `fromNode:末站, toNode:1` 的闭合段。
- **points 为空或太少**：画图脚本应跳过该段；抓取失败时一定要有备用处理（保留原坐标或改画直线）。
- **viaAltay 模式**（个别线路特有）：某段经过一个中途点但它的端点之一不在主序列里时，设 `viaAltay:true` + `null` 端点。

## 节点名字放哪（两种做法）

| 做法 | 位置 | 适用 |
|---|---|---|
| 放在 `routes.json.NAMES` | 数据文件 | 推荐：节点名跟着数据走，换项目也能用 |
| 写死在渲染脚本的常量里 | 画图脚本 | 旧做法：节点名固定，数据文件更精简 |

**推荐放 routes.json**——写死在脚本里的话，改节点名要同时改数据和脚本两处，容易漏。

## 时间字段

- 有 `time`（分钟数）：直接显示给定的值
- 没有 `time`：按路名推断路段类型、用经验均速估算
  ```js
  const SPEED = { highway: 90, duku: 45, ahe: 55, mountain: 45, g315: 70 };
  function segType(road) {
    if (road.includes('高速') || road.includes('G6') || road.includes('G30')) return 'highway';
    if (road.includes('G315') || road.includes('315')) return 'g315';
    if (road.includes('独库')) return 'duku';
    if (road.includes('G227') || road.includes('227')) return 'mountain';
    return 'highway';
  }
  ```

## 按天着色（行程 ≥ 2 天时）

- 每段有 `day` 字段（从 1 数起）
- 纯停留日（如第 3/4 天住在原地玩）没有段 → 在 LANDMARKS 里用 `day: 3/4` 标注
- `DAY_COLORS = ['#ff6b6b', '#ffa94d', '#ffd43b', '#51cf66', '#4dabf7', '#b197fc', '#f783ac']`（7 种颜色循环用）
- 段标签上方加「第N天」彩色徽标
- 每段路线颜色 = DAY_COLORS[day-1]

## waypoint 字段（强制走指定道路/景观公路）

第三方的路线接口不加途经点时默认走"最快"路线（通常含高速）。如果行程要走景观公路，必须强制指定：

```jsonc
{
  "i": 7, "fromNode": 7, "toNode": 9, "day": 6,
  "road": "柳格高速+315国道", "distKm": 226, "time": 190,
  "waypoint": 8            // 节点序号：强制经过指定途经点
}
```

`fetch_route.js` 会把它拼成 `&waypoints=纬度,经度` 传给接口。

**进阶：景观公路在地图路网里有断点时，需要多点分段拼接**

只加一个途经点可能不够——实测某景观公路在路网中有约 7km 的断点，任何跨越该点的导航都绕行 400+km。处理办法：
1. 用 `placeSearchNearby` 搜公路沿线的多个真实地点
2. 拆成多段依次抓真实几何
3. 断点处用一小段直线补齐（通常 <10km，占总长 2%）

详见 `pitfalls.md` 第 6 条（实测案例：9 段拼接 336.6km vs 手工标注 340km，**只差 1%**）。

## 节点坐标怎么拿（必须双重验证）

1. **第三方 geocoder**：返回景点/区域的"中心点"（可能偏）
2. **placeSearchNearby**：按景点名搜索，返回景点真实坐标（更准）

**景观公路上的节点**（如山区公路沿线景点），必须用**公路途经点**的坐标，不能用景区中心（否则导航会绕路 1000+km）。

**验证示例**：
```js
// 第一次：geocoder
geocoder('新疆博尔塔拉州赛里木湖景区') → [44.9067, 82.0653] (错：返回的是市区)
// 第二次：placeSearchNearby
placeSearchNearby('赛里木湖景区', [44.8, 81.9]) → [44.5894, 81.3690] (对：公路旁)
```

## 合并段示例

```js
// 旧段10: 甲→乙(points_A), 旧段11: 乙→丙(points_B)
// 合并: points = points_A.concat(points_B.slice(1))  // 去掉重复的衔接点
// 段号顺延, SEGS 少一段, 环线仍然闭合
```

## 重抓前必备份

景观公路（山区公路等）节点附近改坐标后，导航可能绕路 1000+km。每次重抓前必备份：

```bash
cp routes.json routes_backup.json
```

万一绕路可以从备份恢复真实几何。

---

## 路线图嵌入工作流（自驾 / 公共交通通用）

1. 调用**本技能内置的画图工具** `scripts/mapgen/`：
   - `geocode_verify.js`：节点坐标双重验证（geocoder + placeSearchNearby 两种方式互查），景观公路/山区节点必做
   - `fetch_route.js`：抓取第三方地图真实驾车路线转折点（MAP_KEY 从环境变量注入，**绝不写进脚本/产物**）
   - `render_route.js`：通用单面板 SVG 渲染（按 `routes.json` 的 `PROVS` 省份编号画省界、按 `day` 字段配色）
2. 省界底图数据：生成时从阿里云 DataV 下载到项目 `_work/geo/{省编号}.json`（省编号：广东 440000 / 湖南 430000 / 广西 450000 / 海南 460000 / 新疆 650000 / …），**不随技能打包**
3. 以 inline `<svg>` 的方式**嵌进规划 HTML 第一板块「行程总览」顶部**（单文件自包含，手机上也能看）

3.1 **固定画框 + 恒定标注（必须遵守）**：`render_route.js` 的 `viewBox` 恒为 `880×480`（宽度=正文表格宽、高度固定 480），与模板 `.map-embed` 占位一致——不管去哪玩，插入图片的占位尺寸都一样；地理坐标等比居中放进画框，各地图比例不同只表现为留白不同。标注字号(12)/路线线宽(3)/图例(11) 是固定像素，不随地图缩放变化，只比正文(~14–15px)稍小；所有描边用 `vector-effect="non-scaling-stroke"` 锁定屏幕像素粗细。

4. **没有 Key 时直接改用示意版**（不问用户、不中断）：直线连接 + 实测里程标注 + 页面强制标注「示意版，非真实路网几何」+ 附 Key 申请指引。细节见 SKILL.md 第 2 阶段「无 Key 时的处理」

> 画图命令示例（在 `<目的地>旅游规划/_work` 目录执行）：
> ```bash
> export MAP_KEY="$(cat ~/.workbuddy/tencent_map_key)"
> # ① 下载所需省界底图（按路线覆盖的省份）
> curl -s "https://geo.datav.aliyun.com/areas_v3/bound/430000_full.json" -o geo/430000.json
> curl -s "https://geo.datav.aliyun.com/areas_v3/bound/440000_full.json" -o geo/440000.json
> # ② 节点坐标双重验证（景观公路必做）
> node <技能目录>/scripts/mapgen/geocode_verify.js "张家界" "湖南张家界市武陵源区" 430000
> # ③ 抓真实驾车路线
> node <技能目录>/scripts/mapgen/fetch_route.js
> # ④ 渲染 SVG
> node <技能目录>/scripts/mapgen/render_route.js routes.json geo
> # 产物 路线图_真实.svg → 内嵌进规划 HTML
> ```
> 依赖 `polygon-clipping`（把多个市界拼成一个省界的工具）：已以单文件形式内置（`scripts/mapgen/lib/polygon-clipping.umd.min.js`），**不需要额外安装、离线可用**。只影响真实版路线图渲染；问卷生成、HTML 组装、自动验收和「示意版」路线图都不受影响。
> 字段结构见上文，示意版绘制规格见 `minimal_svg_mode.md`，踩坑记录见 `pitfalls.md`——**改画图工具前必读**。
