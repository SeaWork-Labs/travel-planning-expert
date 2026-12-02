# 同程程心 tc-chengxin 使用细则

> **什么时候读**：第一次调用同程查询前必读；脚本路径找不到 / 登录失效时复查。

## 能力边界（实测确认，只能做表里打勾的事）

| 能查什么 | 脚本 | 能否使用 | 返回内容 |
|---|---|---|---|
| 机票 | `flight-query.js` | ✅ | 航班、时刻、时长、价格、预订链接等 |
| 火车票 | `train-query.js` | ✅ | 车次、坐席、票价 |
| 酒店 | `hotel-query.js` | ✅ | **评分 + 点评数**、实时价、位置、亮点、预订链接等 |
| 景区/门票 | `scenery-query.js` | ✅ | 票价、评分、等级、**分季节的开放时间**、最晚入园 |
| 汽车票 | `bus-query.js` | ✅ | 班次、车程、票价 |
| 度假/行程 | `travel-query.js` | ✅ | 交通 + 酒店 + 景点 + 行程打包 |
| 综合交通 | `traffic-query.js` | ⚠️ | **只能查机票 + 火车** |
| 租车 / 里程 / 过路费 | — | ❌ | **没有这个能力，禁止用它查租车** |

> 上表脚本都是**同程连接器自带的**，位于 `${WORKBUDDY_CONFIG_DIR:-$HOME/.workbuddy}/plugins/cache/workbuddy-connector-plugins-official/tc-chengxin/*/skills/tc-chengxin/scripts/`（版本号那段用 `*` 通配；`tc-chengxin auth status` 显示已授权时，直接 `node <该目录>/scripts/hotel-query.js` 就能跑），**不在本技能包里**——别误以为本技能自带这些脚本（本技能自带哪些脚本见 SKILL.md 的 Resources）。
> ⚠️ **路径找不到时的备用办法**：如果上面的目录定位结果为空（连接器升级后路径变了），先用 `tc-chengxin --help` 确认命令行工具可用，再用 `ls -d "${WORKBUDDY_CONFIG_DIR:-$HOME/.workbuddy}/plugins/cache"/*/tc-chengxin/*/skills/tc-chengxin` 备用定位。**注意：本技能升级/重装会覆盖本文件，届时需按上述方法重新确认路径。**

## 调用模板（实测可用）

必须在 **Bash** 环境执行（用 PowerShell 调 `tc-chengxin` 实测返回空）：

```bash
TC_DIR=$(ls -d "${WORKBUDDY_CONFIG_DIR:-$HOME/.workbuddy}/plugins/cache/workbuddy-connector-plugins-official/tc-chengxin"/*/skills/tc-chengxin 2>/dev/null | head -1); cd "$TC_DIR"
export CHENGXIN_WORKBUDDY_OUTPUT_DIR="D:\\<工作区>\\<目的地>旅游规划\\outputs"   # Windows 下必须写成本机盘符路径（如 D:\work\...），不能写成 /d/... 或 $PWD/outputs
export CHENGXIN_API_KEY="$(tc-chengxin token)"
export CHENGXIN_OUTPUT_GUARD=display_contract
node scripts/hotel-query.js --destination "乌鲁木齐" --extra "市中心 4.5分以上 连锁酒店 2026-10-01入住 2晚"
```

- 结果解析：取 `WORKBUDDY_VISUAL_JSON_START` 与 `WORKBUDDY_VISUAL_JSON_END` 之间的 JSON，读里面的 `markdown` 字段。
- **解析的坑（实测）**：解析这段 JSON **必须用脚本文件或 heredoc 方式跑 Python**（`python - << 'PYEOF'` 或写一个 `_work/extract_tc.py`），**严禁在 bash 里内联 `python -c "..."`**——JSON 里含有反引号（markdown 代码块）和中文引号，内联写法的引号嵌套必然冲突，反复报语法错误浪费好几轮重试。建议把解析结果先存成 `.md` 文件再用 Grep/Read 提取行，比管道输出稳。
- **路径的坑**：`CHENGXIN_WORKBUDDY_OUTPUT_DIR` 必须是本机盘符路径（如 `D:\...`），不能写成 `/d/...` 或 `$PWD/outputs`。
- `tc-chengxin token` 失败时，先运行 `tc-chengxin auth status --json` 确认（返回 `{"authenticated":false}` 就是失效）；再运行 `tc-chengxin auth login --no-wait --json` 拿到 `authorize_url`，**把链接直接发给用户**（约 30 秒能自助重连，比只说"去连应用重连"实用得多），同时提示在「连应用」里重新连接「同程旅行」；用户选择不连就改用网络搜索并显著标注。

## 酒店链式查询法（先查连锁，无连锁再回退预算匹配）

`hotel-query.js` 背后是同程程心**大模型**，它按「目的地 + `--extra` 提示词」返回一组**经模型筛选/排序的精选子集，并非该地全部库存**。因此：

- **只传日期（generic）** → 模型倾向返回以本地独立酒店为主的 top 集合，**六大集团连锁常被漏掉**（实测：大柴旦、敦煌只传日期时完全不返回全季/桔子/维也纳/亚朵，但用品牌词一查就有）。
- **必须带品牌词才能翻出连锁**：把推荐池品牌名写进 `--extra`，模型才会把对应连锁排出来。

### 两步法

**第 1 步 · 查白名单连锁**（每个住宿地都先跑这一步）：

```bash
node scripts/hotel-query.js --destination "<城市>" \
  --extra "2026-MM-DD 入住 全季 桔子 维也纳 丽枫 亚朵 如家商旅 和颐 锦江都城 康铂 宜尚 柏曼 市中心或<当天最后景区名>附近" \
  --channel webchat --surface card
```

- **品牌词按用户「住宿类型」偏好档位取**（豪华/舒适/经济），详见 `hotel_whitelist.md` 三张分档清单（本例为舒适档）；品牌词不用一次塞满，可分批（如「全季 桔子」「维也纳 亚朵」）。
- **位置词**：勾 15 用「市中心」、勾 16 用「**<当天最后景区名>附近**」（**不是通用「景区附近」**，取该住宿夜对应日最后一个景区名，例：敦煌 Day4→「鸣沙山月牙泉附近」）；15+16 都勾→「市中心或<当天最后景区名>附近」。
- 个别品牌（丽枫/全季）有时返回错区域，以**城市名命中**为准。
- 从返回结果里挑「酒店名含推荐池品牌」且 `评分≥4.5`、价格在预算内的 → 即「大牌连锁」候选。
- 命中 2 家以内（含）即采用；同程数据以**城市名**过滤（如「全季酒店(大柴旦翡翠步行街店)」算大柴旦，德令哈/格尔木分店忽略）。

**第 2 步 · 无连锁时回退（预算+偏好最优）**：

若第 1 步**没有任何**推荐池品牌命中（县城/镇常见），改跑回退查询：

```bash
node scripts/hotel-query.js --destination "<城市>" \
  --extra "2026-MM-DD 入住 评分4.8以上 舒适型 口碑好 推荐 预算<每晚预算>以内 市中心或<当天最后景区名>附近" \
  --channel webchat --surface card
```

- 若返回「无结果」（约束过紧，茶卡/小镇易触发）→ **放宽**：去掉预算上限或降到「评分4.5以上」，重跑一次。
- 在结果里按「评分 + 点评数 + 价格贴近预算」综合选第 1 名，档次标注「非连锁」。
- 严格遵循数量约束：命中连锁 → 每地最多 2 家；未命中 → 至多 1 家备选，不硬凑。

> 品牌词清单见 `references/hotel_whitelist.md` 的「查询关键词」小节（与推荐池一致，改推荐池时同步更新）。

## 结果展示规则（重要）

同程官方要求"原样展示它的报价内容"，而本技能又要产出自己的规划 HTML。按下面的规则两者兼顾：

1. **查询环节**：按同程要求在对话里原样展示一次实时报价（含预订链接、二维码）；
2. **最终交付**：以自己生成的规划 HTML 为准；
3. 两者不互相替代——规划 HTML 只引用价格 / 评分数字，**不搬它的表格、不内嵌它的二维码**。
