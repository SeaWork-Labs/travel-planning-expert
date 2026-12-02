# plan_data.json 字段填写规范与组装细节

> **什么时候读**：编写 / 修改 `plan_data.json` 之前必读。

## HTML 是怎么组装出来的（build_plan.py）

内容和版式是分开的：所有内容（行程/预算/住宿/美食/贴士/参考）都写在 `plan_data.json` 里，由 `scripts/build_plan.py` 套上 `assets/travel_plan_template.html` 模板的样式、内嵌真实路线 SVG，生成最终 HTML。**成品自动带上全部版式规则（概要≤20字 / 参考资料展开 / 固定画框 / 占比条 / 锚点条）**，不需要手写任何 HTML。

- **输入**：`<项目>/_work/plan_data.json`（全部内容）+ `路线图_真实.svg`（画图工具产出，默认在同目录）
- **命令**：
  ```bash
  python <技能目录>/scripts/build_plan.py _work/plan_data.json \
         --out 旅游规划_<目的地>_<出发日>.html --datadir _work
  # 不传 --out 时，按 plan_data.json 里的 out_name 输出到 _work 的上一级
  ```
- **占位符**：`plan_data.json` 的文字里可以写 `{TOTAL_KM}` `{TOLL}` `{PEAK}`，组装时自动替换成实测合计值。
- **字段填写要点**（可直接复制的完整样例：`assets/plan_data.example.json`）：
  - `survey_date`：**必填**，写成 `" 2026-09-10"` 这样（**开头有一个空格**）——用于每天行程行「第三方地图实测 {survey_date}」的动态显示，**不要留空**，否则日期显示会缺失（旧版脚本把日期写死在代码里，导致换任务时沿用了错误日期，现已改为必填字段）。
  - `days[].sum`：当天行程概要（总览表「概要」列）= **主要景点 + 住宿地 + 注意事项/建议（如有）**，≤20 字，不许出现 `→`/`km`/`公里`/`千米`/`小时`/`h`/`车程`（自动验收会查）
  - `summary.must_do`：每项带圈号和句末标点（如 `① …；`），渲染时自动换行
  - `map_cap_bold` / `map_cap_tail`、`overview_note_bold` / `overview_note_tail`：把说明文字拆成"加粗部分/不加粗部分"两段，保证和模板的加粗效果一致
  - `hotels[][].mark`、`food[].mark`、`tips_list[].b/.t`、`refs[]`、`transport.{roundtrip,local,roadbook}`

## plan_data.json 全部字段规范

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `title` | str | — | 页头主标题（**已弃用**：`build_plan.py` 现固定用 `{destination} · 旅游规划`（"·"两侧各两个空格）作主标题，如「滇西北 · 旅游规划」；`title` 仅作 `html_title` 兜底，可不填） |
| `html_title` | str | — | 浏览器标签页标题；不填默认 `旅游规划 · {title}` |
| `out_name` | str | — | 不传 `--out` 参数时用的输出文件名 |
| `survey_date` | str | ✅ | 第三方地图实测/查询日期，写成 `" 2026-09-10"`（**开头带一个空格**） |
| `svg_file` | str | — | 路线 SVG（**底图**）文件名，默认 `路线图_真实.svg`；本文件只放真实驾车路线节点，**不含**推荐景点 |
| `destination` | str | — | 目的地（如"滇西北"/"云南"/"丽江"，支持城市名；用于 `build_plan.py` 顶部卡片动态配色，按「目的地 + 出行月份」配色）；不填时回退取 `meta.sub` 末段城市 |
| `daily_drive_cap_h` | int | — | 自驾单日车程约束（小时），默认 6；用于自驾每日里程硬约束（单日里程 ≤ cap_h×100×1.10，超则须调整节点） |

**推荐景点自动标注（固化于技能）**：若 `<datadir>/routes.json` 含 `ATTRS` 数组（每项 `{name, day, lat, lng, connectNode}`，为行程内、非路线节点的景点，`connectNode` 填所属当天上一个顺路节点 ID），`build_plan.py` 会在组装时**自动**调用 `scripts/mapgen/inject_atts.js` 把景点按天配色、虚线连 `connectNode`、菱形标记 + 同色名称注入 SVG，产物命名 `<底图名>_含景点.svg` 并内嵌。即：**只要 routes.json 写了 ATTRS，无需手动跑脚本，build 即自动标图**；`svg_file` 始终指向底图即可。防遮挡由脚本自动处理（沿真实地理方位外推、避让站名/其他景点标签/路线，自检无重叠）。
| `meta.from` / `meta.dest` | str | — | 出发地 / 目的地（副标题第 3 元素「出发地→目的地」用；不填回退 `destination`） |
| `meta.depart_date` | str | — | 出发日期（副标题第 2 元素「出发日期」用；不填回退 `days[0].date`） |
| `meta.transport_label` | str | — | 出行方式（副标题第 5 元素「大交通+当地出行」用，如「高铁+动车」/「自驾」；不含选项「无所谓」；不填回退「公共交通」/「自驾」） |
| `meta.sub` / `meta.chips` | str / list[str] | — | **已弃用**：顶部副标题与 chips 现由 `build_plan.py` 按固定规范自动拼装（见下「顶部卡片固定规范」）；`sub`/`chips` 仅作无 `prefs` 时的兼容回退，新规划不必填 |
| `prefs.hotel_tier` / `prefs.experiences` | str / list[str] | — | **顶部 chips 来源**：酒店类型偏好（如「舒适酒店」，排除「无所谓」）+ 体验偏好（≤3 个，如「自然风光/历史人文/网红打卡」，排除「无所谓」）；顺序即 chips 顺序（位于「总花费/人均」之前） |
| `summary.people_label` | str | — | 人数描述（副标题第 1 元素「人数」用，如「一家三口（1儿童）」；不填回退 `{people}人`） |
| `summary.{days,nights,people,budget_cap,must_do}` | int / int / int / str / list[str] | ✅ | 摘要数字 + 「出发前必做或须知」清单（标签已改为「出发前必做或须知」）；`people`=出行总人数（必填，顶部 chips「人均」=基准总预算÷people 自动计算；缺失时回退显示 `budget_cap`「预算上限」）。**超预算>50% 时 `must_do` 须含一条（≤100 字）超支说明：超支金额+比例+占比前三项+降预算可行建议（门禁 4.10.2b）** |
| `days[]` | list[obj] | ✅ | 每天一项 `{d,date,route,km,h,toll,mode,price,sum,am,pm,eve}`；`km/h/toll` 填数字；`sum` = **主要景点 + 住宿地 + 注意事项/建议（如有）**，≤20 字，不许含路线/里程/车程信息（自动验收会查）。⚠️ **里程/车程按实际交通方式填**：自驾填真实驾车 `km/h` + `toll`（过路费）；**公共交通 `km/h` 填实际公共交通里程/车程（高铁/动车/大巴/公交运营里程，【推断】/同程实时），`toll` 填 0（不自驾无过路费），`mode` 标方式（高铁/动车/大巴/公交/出租/飞机/步行，build 据此显示 🚄 等图标 +「{mode}实际里程·车程」，不显过路费、不触发 >6h 软上限）；`route` 仍写当天行程节点**。**可选 `price`**（公共交通当日票价，有则 build 在里程列加「｜票价 ¥X」，与自驾显过路费对应）；**节点间 >100km 的公共交通段，规划优先选高铁**（而非大巴/飞机）。 |
| `budget[]` | list[obj] | ✅ | 每项 `{name,val,note}`；`val` 单值或区间（如 `"¥800–1200"`，占比按上限）。⚠️ **固定行名（不许自创其他含义），自驾与公共交通统一为**：**「大交通」必须为预算表第一行**（从出发点到目的地的长途交通，飞机/高铁/自驾优先，单列往返、禁止并入「其他」）；**其余固定行**：「住宿」「餐饮」「门票/活动」「其他」「总计」。两者差异仅在"当地交通"部分：**公共交通用 1 行「当地交通费用」**（目的地城际 rail + 市内公交/出租/景区专线，按实际公共交通估算，票价替代过路费）；**自驾用 3 行「租车费」「油/电费」「过路费」替代「当地交通费用」**（纯电也叫「油/电费」，说明写进 note；过路费=第三方地图实测 TOTAL_TOLL）。行序——公共交通：大交通 → 当地交通费用 → 住宿 → 餐饮 → 门票/活动 → 其他 → 总计；自驾：大交通 → 租车费 → 油/电费 → 过路费 → 住宿 → 餐饮 → 门票/活动 → 其他 → 总计 |
| `budget_level` / `budget_note` / `peak_note` | str | ✅ | 预算水平 / 预算说明 / 旺季价格说明 |
| `peak_total` | int | — | 旺季峰值合计；不填就等于基准合计（即已含旺季涨价的估算值） |
| `dest_type` | str | — | 目的地类型（tier1/tier2/hot），只用于住宿涨价系数分档；不填默认 `tier2`。节假日不用在这里声明，build_plan.py 自动识别 |
| `over_budget_policy` | str | — | 超预算时红字说明的**自定义内容**（用户唯一可注入的调整指示）；提供则 build_plan.py **原样呈现**、不再自动加任何降档/压缩建议；不写就由脚本自动分析各预算项占比并红字列明偏高项。 |
| `hotel_est` | obj | 条件 | 住宿自动估算的输入：`{dest_type:"tier1\|tier2\|hot", holiday?, season?, nights:[{city,base,date,tag?}]}`；提供了 build_plan.py 就自动算住宿小计、覆盖预算「住宿」行并重算总计（详见预算公式住宿项）。**不提供时，如果行程日期撞上法定节假日/寒暑假，build_plan.py 会自动按路线终点城市 + 酒店「起价」构造并套系数**（平日基准=同程起价），不用人工声明 |
| `hotels` | list[tuple] | 条件 | 形如 `[[城市, [{name,score,why,price,mark,chain,query_extra,role}]]]`；每城固定 2 家（`role:"首选"` + `role:"备选"`，门禁 4.12 校验）；`chain` = 品牌名（推荐池命中时填，如「亚朵」「全季」，非白名单留空）；`query_extra` = 本次同程查询实际用的 `--extra` 原文（须含「偏好档品牌词 + 位置词」，门禁 4.11 校验），缺失即判未跑真实连锁查询；**同程不可用时留空 `[]`**（板块只显示提示，不推荐） |
| `hotels_intro` / `food_note` | str | ✅ | 住宿 / 美食板块的说明文字（含「不推荐」时的提示语） |
| `food[]` | list[obj] | 条件 | 每项 `{city,desc,mark}`，`desc` 必须含「必吃榜」来源标注；**查不到必吃榜数据时留空 `[]`** |
| `transport.{roundtrip,local,roadbook}` | list[str] | ✅ | 三段交通列表；自驾必填 `roadbook`（路书） |
| `tips_weather` / `tips_list[]` | str / list[obj] | ✅ | 天气提示 / 每条 `{b,t}`（b=依据，t=内容） |
| `refs_summary` / `refs[]` | str / list[str] | ✅ | 参考资料标题 / 条目 |
| `map_cap_bold` / `map_cap_tail` | str | ✅ | 路线图说明文字（加粗/不加粗两段拆开写），可含 `{TOTAL_KM}` |
| `overview_note_bold` / `overview_note_tail` | str | ✅ | 总览表下方的注（加粗/不加粗两段拆开写），可含 `{TOLL}` |
| `footer` | str | ✅ | 页脚文字 |

> 任意文字字段里都可以用占位符 `{TOTAL_KM}` / `{TOLL}` / `{PEAK}`，组装时自动按实测合计替换。

## 顶部卡片固定规范（hero 卡 + 其下独立「出发前必做或须知」卡）

顶部由**两张卡**组成：`build_plan.py` 按下列固定规范从字段拼装，**不读 `meta.sub`/`meta.chips`**（除非无 `prefs` 才回退）。
- **hero 卡**（`<header class="hero">`，不再挂 `sum-card`）：主标题 + 副标题 + chips。
- **「出发前必做或须知」卡**（hero 之下、紧邻，`<div class="must-card sum-card">`）：即原合并进 hero 的摘要卡内容，现已**移出 hero 单独成卡**（满足「原摘要卡区域」定位）；`sum-card` 类名挂于此卡以满足 `verify_plan.py` 的 N1 检查与公众号导出。

三区定位：主标题=目的地名；副标题=定性叙述（是什么行程）；chips=定量+属性（花多少/什么偏好），两者零重复。

- **主标题（h1）**：固定 `{destination} · 旅游规划`（"·"两侧**各两个空格**，渲染用 `&nbsp;&nbsp;`；如「滇西北 · 旅游规划」）。
- **副标题（sub，5 元素，· 分隔，缺项省略该段，顺序固定）**：
  1. 人数（`summary.people_label`）
  2. 出发日期（`meta.depart_date`）
  3. 出发地→目的地（`meta.from→meta.dest`）
  4. 天数·晚数（`summary.days天summary.nights晚`）
  5. 出行方式（`meta.transport_label`，大交通+当地出行，不含「无所谓」）
  → 例：`一家三口（1儿童） · 2026-11-17 · 深圳→滇西北 · 6天5晚 · 高铁+动车`
- **chips（4 类，顺序固定，从 `prefs` + 预算自动生成）**：
  1. 🏨 酒店类型偏好（`prefs.hotel_tier`，非「无所谓」才显）
  2. 🔹 体验偏好（≤3 个，`prefs.experiences`，非「无所谓」才显）
  3. 💰 总花费 `¥{TOTAL}`
  4. 👤 人均 `¥{round(TOTAL/people)}`
  - **自驾额外项**：出行方式=自驾时，在「总花费」**之前**插入 `🚗 总里程 {TOTAL_KM} km`（实测总里程），此情形 chips 共 5 类。公共交通**不显示**总里程 chip（用户确认）。
  → 自驾例：`🏨 舒适酒店` `🔹 自然风光` `🔹 历史人文` `🚗 总里程 704 km` `💰 总花费 ¥12518` `👤 人均 ¥4173`
- **出发前必做或须知**：原 sum-card 的「出发前必做」清单，标签改为「**出发前必做或须知**」，作为 hero 之下的独立 `.must-card.sum-card` 卡（**不在 hero 内**）。

> 注：公共交通顶部**不显示里程**（用户确认）；自驾实测总里程仍见于路线图图注与交通指南，且自驾时以「总里程」chip 形式出现在顶部 chips（在「总花费」之前）。验证脚本 `verify_plan.py` 的 N1 检查依赖 `class="...sum-card"`，该类名已挂在 hero 之下的「出发前必做或须知」卡（`.must-card.sum-card`）上，不受影响。

## 修改纪律

改版式规则只动 `assets/travel_plan_template.html` 或 `scripts/build_plan.py`，**不要直接改生成的 HTML**；换目的地做新规划只改 `plan_data.json`，同一套工具直接复用。
