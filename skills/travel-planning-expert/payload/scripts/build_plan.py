# -*- coding: utf-8 -*-
"""
旅游规划 HTML 通用组装器（skill 内置）。

把「规划内容」与「组装逻辑」解耦：所有行程/预算/住宿/美食/贴士/参考等
内容写进 plan_data.json，本脚本套用 assets/travel_plan_template.html 模板、
内联真实路线 SVG，生成最终 HTML。

用法：
    python build_plan.py <plan_data.json> [--out OUTPUT.html] [--datadir DIR]

    plan      : plan_data.json 路径（必填）
    --out     : 输出 HTML 路径（默认 = plan_data.json 同级目录/../<out_name>）
    --datadir : 路线 SVG 所在目录（默认 = plan_data.json 同级目录）

规则（与 SKILL.md 一致，生成时自动生效）：
    - 概览「概要」列 ≤20 字，固定为「主要景点 + 住宿地 + 注意事项/建议（如有）」，禁含路线/里程/车程信息（自动验收会查）
    - 住宿费用支持「每日系数法」自动估算：plan_data 提供 hotel_est（每晚平日基准价 + 入住日期）即自动按
      references/hotel_price_coefficients.md 的系数逐晚估算并覆盖「住宿」预算行、重算总计
    - 参考资料 <details open> 默认展开
    - 路线 SVG 固定画框 + 恒定标注（由 render_route.js 产出，本脚本只负责内嵌）
    - 预算占比条、每日锚点条、顶部摘要卡、腾讯实测标注
"""
import re, json, os, argparse, subprocess, shutil
from datetime import datetime

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
TPL = os.path.join(SCRIPT_DIR, '..', 'assets', 'travel_plan_template.html')

CIRCLED = ["①", "②", "③", "④", "⑤", "⑥", "⑦", "⑧", "⑨", "⑩"]


def money(v):
    """从 '¥800–1200' / '¥1,200' / '待定' 等文本中抽取金额（多值取最大，即区间上限）。

    返回 int；文本内无数字时返回 None（调用方按 0 处理，展示仍用原文）。
    """
    if isinstance(v, (int, float)):
        return int(v)
    nums = re.findall(r'\d[\d,]*', str(v if v is not None else ''))
    if not nums:
        return None
    return max(int(n.replace(',', '')) for n in nums)


def num(v, default=0.0):
    """容错取数：数字或含数字的字符串 -> float；无法解析 -> default。"""
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r'-?\d+(?:\.\d+)?', str(v if v is not None else ''))
    return float(m.group()) if m else float(default)


def pick_theme(dest, month):
    """顶部卡片动态配色：按目的地 + 季节返回 (hero 渐变, 摘要卡渐变)。

    滇西北/云南高原目的地按四季特征配色；其余目的地用季节通用中性配色。
    渐变均保证文字可读性（hero 深底白字 / 摘要卡浅底深字）。
    """
    d = (dest or "")
    yunnan = any(k in d for k in ("滇西北", "云南", "丽江", "大理", "香格里拉", "泸沽湖", "昆明"))
    if month in (12, 1, 2):
        season = 'winter'
    elif month in (3, 4, 5):
        season = 'spring'
    elif month in (6, 7, 8):
        season = 'summer'
    else:
        season = 'autumn'
    # 滇西北/高原：季节特征鲜明
    YUN = {
        'autumn': ("linear-gradient(135deg,#9a3412 0%,#b45309 55%,#92400e 100%)",
                   "linear-gradient(135deg,#fff7ed 0%,#ffedd5 100%)"),
        'winter': ("linear-gradient(135deg,#1e3a5f 0%,#2563a8 100%)",
                   "linear-gradient(135deg,#eff6ff 0%,#dbeafe 100%)"),
        'spring': ("linear-gradient(135deg,#15803d 0%,#22a35a 100%)",
                   "linear-gradient(135deg,#f0fdf4 0%,#dcfce7 100%)"),
        'summer': ("linear-gradient(135deg,#0f766e 0%,#14b8a6 100%)",
                   "linear-gradient(135deg,#ecfeff 0%,#cffafe 100%)"),
    }
    hero, summ = YUN[season]
    if not yunnan:
        GEN = {
            'autumn': ("linear-gradient(135deg,#7c2d12 0%,#b45309 100%)",
                       "linear-gradient(135deg,#fffbeb 0%,#fde68a 100%)"),
            'winter': ("linear-gradient(135deg,#334155 0%,#475569 100%)",
                       "linear-gradient(135deg,#f8fafc 0%,#e2e8f0 100%)"),
            'spring': ("linear-gradient(135deg,#4d7c0f 0%,#65a30d 100%)",
                       "linear-gradient(135deg,#f7fee7 0%,#ecfccb 100%)"),
            'summer': ("linear-gradient(135deg,#0369a1 0%,#0ea5e9 100%)",
                       "linear-gradient(135deg,#f0f9ff 0%,#e0f2fe 100%)"),
        }
        hero, summ = GEN[season]
    return hero, summ


# ---------------------------------------------------------------------------
# 酒店价格每日调整系数（住宿费用自动估算）
# 来源：references/hotel_price_coefficients.md（以该 md 为权威说明；此处为可执行副本，须保持同步）
# 基准 1.00 = 平日·工作日·非法定节假日·非寒暑假
# 列顺序：一线/商务型 | 二线及普通旅游城市 | 热门景区/县域/滨海亲子
HOTEL_COEFF_COLS = {"tier1": 0, "tier2": 1, "hot": 2}
HOTEL_COEFF_DEST_LABEL = {
    "tier1": "一线/商务型", "tier2": "二线及普通旅游城市", "hot": "热门景区/县域/滨海亲子",
}
HOTEL_COEFFS = {
    "工作日": [1.00, 1.00, 1.00],
    "周末":   [1.15, 1.30, 1.40],   # 周五·周六入住
    "元旦":   [1.10, 1.30, 1.40],
    "清明":   [1.10, 1.30, 1.40],
    "端午":   [1.10, 1.30, 1.40],
    "中秋":   [1.10, 1.30, 1.40],
    "五一":   [1.30, 1.80, 2.20],
    "国庆":   [1.30, 1.80, 2.20],
    "春节":   [1.50, 2.00, 2.50],
    "暑假":   [1.10, 1.40, 1.80],   # 7-8 月，非法定假
    "寒假":   [1.10, 1.15, 1.30],
}

# ---------------------------------------------------------------------------
# 法定节假日表（2025–2027，以官方放假安排为基准）。
# 用途：按行程日期「自动识别假期」→ 触发住宿系数法，杜绝「同程静态起价误当国庆价」
# 导致漏算旺季上浮（2026-09 广西任务即因该漏洞，住宿估低约 ¥770）。
# 每个条目：(假期名, 起始日期, 结束日期) —— 含两端。
HOLIDAYS = {
    "2025": [
        ("元旦", "2025-01-01", "2025-01-03"),
        ("春节", "2025-01-28", "2025-02-04"),
        ("清明", "2025-04-04", "2025-04-06"),
        ("劳动", "2025-05-01", "2025-05-05"),
        ("端午", "2025-05-31", "2025-06-02"),
        ("中秋", "2025-10-06", "2025-10-08"),
        ("国庆", "2025-10-01", "2025-10-08"),
    ],
    "2026": [
        ("元旦", "2026-01-01", "2026-01-03"),
        ("春节", "2026-02-15", "2026-02-22"),
        ("清明", "2026-04-04", "2026-04-06"),
        ("劳动", "2026-05-01", "2026-05-05"),
        ("端午", "2026-06-19", "2026-06-21"),
        ("中秋", "2026-09-25", "2026-09-27"),
        ("国庆", "2026-10-01", "2026-10-07"),
    ],
    "2027": [
        ("元旦", "2027-01-01", "2027-01-03"),
        ("春节", "2027-02-06", "2027-02-13"),
        ("清明", "2027-04-04", "2027-04-06"),
        ("劳动", "2027-05-01", "2027-05-05"),
        ("端午", "2027-06-09", "2027-06-11"),
        ("中秋", "2027-09-15", "2027-09-17"),
        ("国庆", "2027-10-01", "2027-10-07"),
    ],
}

# 法定节假日名集合（用于 detect_trip_holiday 判定）
_HOLIDAY_NAMES = ("元旦", "春节", "清明", "劳动", "端午", "中秋", "国庆")
_SEASON_NAMES = ("暑假", "寒假")


def _norm_city(s):
    """城市名规范化：去「市/县/区/自治州/盟/旗」等后缀，便于跨源匹配。"""
    s = (s or "").strip()
    for suf in ("自治县", "自治区", "自治州", "市辖区", "市", "县", "区", "盟", "旗", "自治", "地区"):
        if s.endswith(suf):
            s = s[: -len(suf)]
    return s


def _last_city(route):
    """从路线串取最后一个城市名（去括号与箭头），作为该日住宿地。"""
    if not route:
        return ""
    seg = route.split("→")[-1].strip()
    seg = re.sub(r"[（(].*?[)）]", "", seg).strip()
    seg = re.sub(r"^(住|抵达|游|赴)", "", seg).strip()
    return _norm_city(seg)


def _parse_date(date_str, fallback_year=None):
    """解析 'YYYY-MM-DD' 或 'MM-DD'（缺年按 fallback_year，缺省取当前年）。返回 datetime 或 None。

    用正则 + 手工构造 datetime，避开 strptime('%m-%d') 在 Python 3.13+ 的
    「无年份日份解析歧义」DeprecationWarning。
    fallback_year 不再硬编码（旧版固定 2026，跨年后 MM-DD 日期会错判年份）。
    """
    if fallback_year is None:
        fallback_year = datetime.now().year
    s = (date_str or "").strip()
    m = re.match(r'^(\d{4})-(\d{1,2})-(\d{1,2})$', s)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.match(r'^(\d{1,2})-(\d{1,2})$', s)
    if m:
        try:
            return datetime(fallback_year, int(m.group(1)), int(m.group(2)))
        except ValueError:
            return None
    return None


def _night_tag(date_str):
    """单晚日期类型判定（法定节假日 > 寒暑假 > 周末 > 工作日）。返回标签或 None。"""
    dt = _parse_date(date_str)
    if not dt:
        return None
    for name, start, end in HOLIDAYS.get(str(dt.year), []):
        ds = _parse_date(start, dt.year)
        de = _parse_date(end, dt.year)
        if ds and de and ds <= dt <= de:
            return name
    if dt.month in (7, 8):
        return "暑假"
    if dt.month in (1, 2):
        return "寒假"
    return None  # 交由 calc_hotel_est 按星期判定周末/工作日


def money_min(v):
    """从价格文本取最小金额（区间下限/起价），用于平日基准。无数字返回 None。"""
    if isinstance(v, (int, float)):
        return int(v)
    nums = re.findall(r'\d[\d,]*', str(v if v is not None else ''))
    if not nums:
        return None
    return min(int(n.replace(',', '')) for n in nums)


def detect_trip_holiday(days):
    """扫描行程日期，返回 (holiday_name, season)。

    holiday_name：行程覆盖的法定节假日（多段取首段）；无则为 None。
    season：暑假/寒假；无则为 None。
    优先级：法定节假日 > 寒暑假。
    """
    hol = None
    season = None
    for d in days:
        tag = _night_tag(d.get("date", ""))
        if tag in _HOLIDAY_NAMES:
            if hol is None:
                hol = tag
        elif tag in _SEASON_NAMES:
            if season is None:
                season = tag
    return hol, season


def find_uncovered_years(days):
    """扫描行程日期，返回 HOLIDAYS 表未覆盖的年份列表（节假日表自动更新机制检测）。

    法定节假日表以国务院每年底公布的下一年度安排为准（当前覆盖 2025–2027）。
    行程年份超出覆盖范围时，_night_tag 对法定假期返回 None，系数法静默失效
    （漏算国庆/春节上浮）。调用方（build）据此打印警告并在产物「住宿/总计」
    行说明注记；SKILL.md「法定节假日表自动更新（临时节点）」约定：自每年
    12 月 27 日起，估算费用前须检索下一年度安排并更新 HOLIDAYS 表，直至
    更新成功取消该临时节点。
    """
    years = set()
    for d in days:
        dt = _parse_date(d.get("date", ""))
        if dt and str(dt.year) not in HOLIDAYS:
            years.add(str(dt.year))
    return sorted(years)


def auto_build_hotel_est(days, hotels, dest_type="tier2"):
    """依据行程日期 + 酒店清单自动构造 hotel_est（平日基准=同程起价，逐晚套系数）。

    返回 est dict（供 calc_hotel_est 使用）；无可用住宿晚则返回 None。
    规则：取每日 route 末段城市 → 匹配 hotels 同名城市首店「起价」作平日基准；
          末日（返程日）通常无住宿，匹配不到城市即跳过；匹配不到则告警跳过。
    """
    city_hotels = {}
    for city, items in hotels:
        city_hotels.setdefault(_norm_city(city), []).extend(items)
    nights = []
    n = len(days)
    for i, d in enumerate(days):
        if i == n - 1:  # 末日视为返程日，无住宿
            continue
        c = _last_city(d.get("route", ""))
        items = city_hotels.get(c)
        if not items:
            continue  # 末段城市不在住宿清单（如出发地），跳过该晚
        base = money_min(items[0].get("price"))
        if base is None:
            continue
        nights.append({"city": c, "base": base, "date": d.get("date", ""),
                       "tag": _night_tag(d.get("date", ""))})
    if not nights:
        return None
    return {"dest_type": dest_type, "nights": nights}


def _hotel_night_tag(night, holiday, season):
    """判定某一晚的日期类型（重叠优先级：法定节假日 > 寒暑假 > 周末 > 工作日）。

    2026-09-29 修复：原实现只看显式 tag/holiday/season，否则仅按星期判周末/工作日，
    未调用 HOLIDAYS 表感知的 _night_tag——显式提供 hotel_est 且未声明 holiday 时
    法定节假日静默失效（文档宣称「按日期自动判定」）。现补上自动判定。
    """
    if night.get("tag"):
        return night["tag"]
    if holiday:
        return holiday
    if season:
        return season
    auto = _night_tag(str(night.get("date", "")))
    if auto:
        return auto
    try:
        wd = datetime.strptime(str(night["date"]), "%Y-%m-%d").weekday()
    except Exception:
        wd = -1
    return "周末" if wd in (4, 5) else "工作日"


def calc_hotel_est(est):
    """按「每晚平日基准价 × 当日系数」逐晚估算住宿费；返回 (合计, 逐晚明细)。

    est = {
      "dest_type": "tier1"|"tier2"|"hot",
      "holiday":  可选 "国庆"/"春节"/...（整段行程假期，覆盖所有晚）
      "season":   可选 "暑假"/"寒假",
      "nights": [ {"city":.., "base":<平日基准价>, "date":"YYYY-MM-DD", "tag":可选} , ... ]
    }
    """
    dest = est.get("dest_type", "tier2")
    ci = HOTEL_COEFF_COLS.get(dest, 1)
    hol = est.get("holiday")
    sea = est.get("season")
    total = 0
    lines = []
    for n in est.get("nights", []):
        base = num(n.get("base"))
        tag = _hotel_night_tag(n, hol, sea)
        row = HOTEL_COEFFS.get(tag)
        coeff = row[ci] if row else 1.0
        cost = round(base * coeff)
        total += cost
        lines.append((n.get("city", ""), base, tag, coeff, cost))
    return total, lines


# 公众号纯文字版弹窗（导出功能依赖这些 DOM 节点；模板含此结构，组装器需内联）
WX_MODAL = '''<!-- 公众号纯文字版弹窗 -->
<div id="wxModal" class="wx-modal" hidden>
  <div class="wx-modal-box">
    <div class="wx-modal-head">
      <span>微信公众号纯文字版（可直接复制粘贴）</span>
      <button id="wxCloseBtn" class="wx-close" type="button" aria-label="关闭">✕</button>
    </div>
    <textarea id="wxText" class="wx-text" readonly></textarea>
    <div class="wx-modal-foot">
      <button id="wxCopyBtn" class="wx-btn" type="button">复制全文</button>
      <button id="wxDownloadBtn" class="wx-btn wx-btn-ghost" type="button">下载 .txt</button>
    </div>
  </div>
</div>'''


def fill_deep(obj, fill):
    """就地递归替换对象内所有字符串中的占位符（dict / list 均可）。"""
    if isinstance(obj, dict):
        for k, v in list(obj.items()):
            obj[k] = fill(v) if isinstance(v, str) else fill_deep(v, fill)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            obj[i] = fill(v) if isinstance(v, str) else fill_deep(v, fill)
    return obj


def mark_cls(label):
    """把标注文字映射到 CSS 类：已核实->ok / 未确认->un / 其余(推断)->inf。"""
    l = (label or "").strip()
    if l.startswith("已核实") or l in ("已确认",):
        return "ok"
    if "未确认" in l:
        return "un"
    return "inf"


def _run_attraction_inject(routes_json, base_svg, out_svg):
    """若 routes.json 含 ATTRS，调用 mapgen/inject_atts.js 把推荐景点标入路线 SVG。
    返回 True 表示注入成功（out_svg 已生成），False 表示跳过/失败（调用方应回退到底图）。"""
    here = os.path.dirname(os.path.abspath(__file__))
    script = os.path.join(here, 'mapgen', 'inject_atts.js')
    if not (os.path.exists(script) and os.path.exists(base_svg)):
        return False
    # node 发现：优先 PATH，降级到本机托管 node
    node = shutil.which('node')
    if not node:
        for c in (os.path.expandvars(r'%USERPROFILE%\.workbuddy\binaries\node\versions\22.22.2-6\node.exe'),
                  '/c/Users/win10/.workbuddy/binaries/node/versions/22.22.2-6/node.exe'):
            if os.path.exists(c):
                node = c
                break
    if not node:
        print('[warn] 未找到 node，跳过推荐景点注入（回退到底图）')
        return False
    try:
        r = subprocess.run([node, script, routes_json, base_svg, out_svg],
                           capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            print('[warn] inject_atts.js 返回非零，跳过景点注入：', r.stderr[-300:])
            return False
        return os.path.exists(out_svg)
    except Exception as e:
        print('[warn] 调用 inject_atts.js 异常，跳过景点注入：', e)
        return False


def build(plan_path, out_path, datadir):
    D = json.load(open(plan_path, encoding='utf-8'))

    tpl = open(TPL, encoding='utf-8').read()
    # 抽取前先剥离 HTML 注释：模板「废弃区域」注释里含字面 <style>/<script> 字样，
    # 会诱导下方正则误抓到注释里的假标签，导致最终产物 <script> 以注释文本开头、
    # 整段 JS 解析失败、导出按钮等全部监听失效。剥离注释后再取真实块更稳妥。
    tpl_clean = re.sub(r'<!--.*?-->', '', tpl, flags=re.S)
    CSS = re.search(r'<style>(.*?)</style>', tpl_clean, re.S).group(1)
    # 取最后一个真实 <script> 块（模板仅有一个真实脚本，在文末）；findall[-1] 兜底避免
    # 任何残留字面量再次误导。
    _scripts = re.findall(r'<script>(.*?)</script>', tpl_clean, re.S)
    if not _scripts:
        raise RuntimeError("模板中未找到 <script> 块，无法注入导出逻辑")
    SCRIPT = _scripts[-1]
    # 长图导出库（html-to-image，单文件 UMD，约 20KB）：整读后内联进产物 <head>，
    # 保持产物「单文件自包含、离线可用」；库文件缺失时置空，产物按钮会提示"长图库未加载"
    _png_lib_path = os.path.join(SCRIPT_DIR, '..', 'assets', 'lib', 'html-to-image.umd.min.js')
    PNG_LIB = open(_png_lib_path, encoding='utf-8').read() if os.path.exists(_png_lib_path) else ''

    svg_file = D.get('svg_file', '路线图_真实.svg')
    # ---------- 推荐景点自动标注 ----------
    # 若 datadir 下 routes.json 含 ATTRS（非路线节点的推荐景点），则自动调用
    # mapgen/inject_atts.js 把景点按天配色、虚线连所属城市节点注入 SVG；
    # 注入产物命名为 <底图名>_含景点.svg 并内嵌，原 svg_file 指向底图即可。
    svg_path = os.path.join(datadir, svg_file)
    use_svg = svg_path
    routes_json = os.path.join(datadir, 'routes.json')
    if os.path.exists(routes_json):
        try:
            with open(routes_json, encoding='utf-8') as _rf:
                _rj = json.load(_rf)
            if _rj.get('ATTRS'):
                # 底图：若 svg_file 已是注入版则回退到未注入名，避免二次注入
                _base_name = svg_file.replace('_含景点', '') if '_含景点' in svg_file else svg_file
                _base = os.path.join(datadir, _base_name)
                _out_name = (_base_name[:-4] + '_含景点.svg') if _base_name.endswith('.svg') else (_base_name + '_含景点.svg')
                _out = os.path.join(datadir, _out_name)
                if _run_attraction_inject(routes_json, _base, _out):
                    use_svg = _out
        except Exception as _e:
            print('[warn] 推荐景点自动注入检查失败，回退到底图：', _e)
    SVG = open(use_svg, encoding='utf-8').read()
    # 公共交通防御：路线几何仍参照自驾真实路网绘制，但标题/图例不得出现"自驾"二字
    # （按 data_rules.md 第 0 节固化规则；routes.json TITLE 已约定不含"自驾"，此处兜底剥离）
    if not ((D.get('vehicle') or {}).get('type') == '自驾' or D.get('transport_mode') == '自驾'):
        if '自驾' in SVG:
            SVG = SVG.replace('自驾', '')

    days = D['days']
    budget = D['budget']
    TOTAL_KM = round(sum(num(d.get('km')) for d in days))
    TOTAL = sum(money(b.get('val')) or 0 for b in budget)
    PEAK = D.get('peak_total', TOTAL)
    TOLL = round(sum(num(d.get('toll')) for d in days))

    # ---- 节假日表覆盖检查（自动更新机制锚点，2026-09 新增）----
    # 行程年份超出 HOLIDAYS 覆盖范围 → 系数法对法定假期静默失效。此处打印警告，
    # 并在产物「住宿/总计」行说明自动追加「未覆盖」注记（verify_plan 4.10.3 据此校验）。
    UNCOVERED = find_uncovered_years(days)
    if UNCOVERED:
        print("⚠️ 警告：法定节假日表未覆盖 %s 年，系数法对法定假期失效（漏算国庆/春节上浮）。"
              "请先执行「法定节假日表自动更新」：WebSearch 国务院安排并更新 build_plan.py 的 HOLIDAYS 表后重建。"
              % "、".join(UNCOVERED))
    UNCOVERED_NOTE = ("法定节假日表未覆盖 %s 年，法定假期上浮未计入、估算偏低，出行前请按官方安排复核酒店价格"
                      % "、".join(UNCOVERED)) if UNCOVERED else ""

    # ---- 住宿费用自动估算（每日系数法）----
    # 触发优先级：
    #   1) plan_data 显式提供 hotel_est → 用显式（可精调 base/tag/holiday）；
    #   2) 否则若行程日期命中法定节假日/寒暑假 → 自动按 route 末段城市 + 酒店「起价」
    #      构造 hotel_est 并套系数（平日基准=同程起价，× 当日系数），杜绝「静态起价误当
    #      国庆价」导致漏算旺季上浮；
    #   3) 非假期 → 保留原手工住宿价（不强行套系数）。
    # 同程 hotel-query 返回价为「静态起价」，不随日期浮动 —— 仅可作系数 base，不得直接进预算。
    hotel_est = D.get("hotel_est")
    auto_used = False
    if not hotel_est:
        hol, sea = detect_trip_holiday(days)
        if hol or sea:
            _dest = D.get("dest_type", "tier2")
            auto_est = auto_build_hotel_est(days, D.get("hotels", []), _dest)
            if auto_est:
                hotel_est = auto_est
                auto_used = True
                print("检测到行程命中%s，自动套用系数法估算住宿（平日基准=同程起价）"
                      % ("法定节假日「%s」" % hol if hol else "「%s」" % sea))

    if hotel_est:
        h_total, h_lines = calc_hotel_est(hotel_est)
        dest = hotel_est.get("dest_type", "tier2")
        dest_label = HOTEL_COEFF_DEST_LABEL.get(dest, "二线及普通旅游城市")
        base_sum = sum(l[1] for l in h_lines)
        per = "；".join("%s ¥%d×%s" % (c, b, coeff) for c, b, tag, coeff, cost in h_lines)
        if auto_used:
            auto_note = (
                "系数法**自动**套用（行程日期命中假期，平日基准=同程起价，非国庆实际价）：平日基准 Σ=¥%d（%s）；"
                "目的地类型=%s；法定节假日/旺季系数已逐晚计入，估算国庆/旺季实际住宿 ≈ ¥%d（【推断】）；"
                "以预订页实时为准，建议尽早锁价"
                % (base_sum, per, dest_label, h_total)
            )
        else:
            auto_note = (
                "按每日系数法自动估算（住宿 = Σ 每晚平日基准价 × 当日系数）：平日基准 Σ=¥%d（%s）；"
                "目的地类型=%s；法定节假日/旺季系数已逐晚计入，估算国庆/旺季实际住宿 ≈ ¥%d（【推断】）；"
                "以预订页实时为准，建议尽早锁价"
                % (base_sum, per, dest_label, h_total)
            )
        if UNCOVERED_NOTE:
            auto_note += "；⚠️ " + UNCOVERED_NOTE
        replaced = False
        for b in budget:
            if b.get("name") == "住宿":
                b["val"] = "¥%d" % h_total
                b["note"] = auto_note
                replaced = True
                break
        if not replaced:
            budget.append({"name": "住宿", "val": "¥%d" % h_total, "note": auto_note})
        # 重算总计 / 峰值（peak_total 缺省 = 基准合计，即已含旺季上浮的估算值）
        TOTAL = sum(money(b.get('val')) or 0 for b in budget)
        PEAK = D.get('peak_total', TOTAL)
        print("住宿自动估算：平日基准 Σ=¥%d → 国庆/旺季 ≈ ¥%d（逐晚：%s）"
              % (base_sum, h_total,
                 "；".join("%s %s×%s=¥%d" % (c, tag, coeff, cost) for c, b, tag, coeff, cost in h_lines)))

        # ---- O1 说明口径一致性校验（2026-09-29 新增）----
        # 背景：peak_note 由 AI 手写，曾出现「手写 ×2.2 而实际 tier2 国庆系数 ×1.8」的口径漂移。
        # 规则：
        #   1) 系数校验：peak_note 中出现的「×N」/「系数 N」（1.0<N<5.0 视为系数）若与
        #      实际逐晚套用的系数不符 → 报警并自动纠正为实际主系数（取逐晚最大值，即假期/旺季档）；
        #   2) 金额校验：peak_note 中「¥N」若与 base_sum/h_total/TOTAL/CAP 及其差值均不符 →
        #      仅报警不擅改（金额语境多义，交人工复核）。
        def _check_note_consistency():
            applied = sorted({float(c) for _c, _b, _t, c, _co in h_lines})
            main_coeff = "%g" % max(applied) if applied else None
            if not main_coeff:
                return
            # 待检文本：peak_note（总计行说明）+ budget_note（预算说明行）+ over_budget_policy（超预算红字理由，若用户自定义）
            targets = [("peak_note", D.get('peak_note', '')),
                       ("budget_note", D.get('budget_note', '')),
                       ("over_budget_policy", D.get('over_budget_policy', ''))]
            for field, note in targets:
                if not isinstance(note, str) or not note:
                    continue
                fixed = note
                # 1) 系数一致性（自动纠正）
                for m in set(re.findall(r'[×xX]\s*(\d+(?:\.\d+)?)', note)) | set(re.findall(r'系数\s*[:：]?\s*(\d+(?:\.\d+)?)', note)):
                    try:
                        v = float(m)
                    except ValueError:
                        continue
                    if not (1.0 < v < 5.0):
                        continue  # 非系数量级（如 ×2 段数）不判
                    if any(abs(v - a) < 0.05 for a in applied):
                        continue  # 与实际系数一致
                    print("⚠️ 口径不一致：%s 中系数「%s」与实际套用系数（%s）不符，已自动纠正为「%s」——"
                          "请复核 plan_data 中手写说明，勿凭记忆写系数。" % (field, m, "/".join("%g" % a for a in applied), main_coeff))
                    fixed = re.sub(r'([×xX]\s*)%s' % re.escape(m), r'\g<1>%s' % main_coeff, fixed)
                    fixed = re.sub(r'(系数\s*[:：]?\s*)%s' % re.escape(m), r'\g<1>%s' % main_coeff, fixed)
                # 2) 金额一致性（仅报警，语境多义不擅改）
                valid = {base_sum, h_total, TOTAL}
                _cap = money(D['summary'].get('budget_cap')) if isinstance(D.get('summary'), dict) else None
                if _cap:
                    valid |= {_cap, TOTAL - _cap, h_total - base_sum, TOTAL - base_sum}
                for m in re.findall(r'[¥￥]\s*([\d,]+(?:\.\d+)?)', note):
                    try:
                        v = int(round(float(m.replace(',', ''))))
                    except ValueError:
                        continue
                    if v and v not in valid:
                        print("⚠️ 金额存疑：%s 中「¥%s」与已算出的基准/合计/上限及差值均不符，请人工复核"
                              "（有效参考：基准 Σ=¥%d、住宿估算 ¥%d、总计 ¥%d）。" % (field, m, base_sum, h_total, TOTAL))
                if fixed != note:
                    D[field] = fixed
        _check_note_consistency()

    # ---- 超预算说明（仅标红列偏高项占比，无任何降档/压缩建议）----
    # 规则：总预算 > 上限 → 自动分析各预算项占比，红字列明偏高项及占比，提示以预订页实时价为准；
    #       不做任何降档/压缩建议。若用户提供 over_budget_policy（用户唯一可注入的调整指示），则原样呈现。
    CAP = money(D['summary'].get('budget_cap'))
    over_budget_explanation = ""
    if CAP and TOTAL > CAP:
        over = TOTAL - CAP
        pct = over / CAP
        policy = D.get("over_budget_policy")
        if policy:
            # 用户唯一可注入的调整指示，原样呈现，技能不自动加建议
            over_budget_explanation = "⚠️ 超预算说明（红字）：" + policy
        else:
            # 自动分析各预算项占比，列明偏高项，不给出降档/压缩建议
            comps = []
            for b in D.get('budget', []):
                if b.get('name') == '总计':
                    continue
                nums = re.findall(r'\d[\d,]*', str(b.get('val', '')))
                v = int(round(float(nums[-1].replace(',', '')))) if nums else 0  # 区间取上限
                if v:
                    comps.append((b['name'], v))
            tot_comp = sum(v for _, v in comps) or TOTAL
            comps.sort(key=lambda x: -x[1])
            parts = ["%s占比 %.0f%%（¥%d）" % (nm, v / tot_comp * 100, v) for nm, v in comps[:3]]
            detail = "、".join(parts)
            over_budget_explanation = ("⚠️ 超预算说明（红字）：超预算 ¥%d（%.0f%%）。"
                                       "主要偏高项：%s。以预订页实时价为准；如需调整请指示。"
                                       % (over, pct * 100, detail))

    # 实测/查询日期（不再硬编码，避免跨任务沿用旧日期）
    SURVEY = D.get('survey_date', '')

    # 占位符替换（内容里可用 {TOTAL_KM}/{TOLL}/{PEAK}）
    repl = {'TOTAL_KM': str(TOTAL_KM), 'TOLL': str(TOLL), 'PEAK': str(PEAK)}

    def fill(s):
        if not isinstance(s, str):
            return s
        for k, v in repl.items():
            s = s.replace('{%s}' % k, v)
        return s

    # 契约：任意字符串字段均可用占位符 —— 加载后对全部字段递归替换
    fill_deep(D, fill)

    # ---- chips（多行，与已验证版一致）----
    chips_html = "\n      ".join(f'<span class="chip">{c}</span>' for c in D['meta']['chips'])

    # ---- 摘要卡：必做清单（circled number 已写入 JSON 各项，逐项换行）----
    md = D['summary']['must_do']
    must = '<b>出发前必做或须知：</b>' + (md[0] if md else "")
    for t in md[1:]:
        must += "\n      " + t

    # ---- 每日行程 ----
    day_nav = "".join(f'<a href="#d{d["d"]}">Day {d["d"]}</a>' for d in days)
    # ---- 顶部卡片动态配色（按目的地 + 季节）----
    _dest = D.get('destination') or ''
    if not _dest:
        _ms = (D.get('meta') or {}).get('sub', '')
        _parts = [p.strip() for p in _ms.split('→')]
        _dest = _parts[-1].split('｜')[0].strip() if _parts else ''
    _md = re.search(r'(\d{1,2})-(\d{1,2})', days[0].get('date', '')) if days else None
    _month = int(_md.group(1)) if _md else 11
    hero_bg, sum_bg = pick_theme(_dest, _month)
    is_self_drive = ((D.get('vehicle') or {}).get('type') == '自驾'
                     or D.get('transport_mode') == '自驾')
    # 摘要卡里程项：自驾显示「实测总里程」；公共交通不显示总里程（用户确认）
    _km_item = (f'<div class="sum-item"><div class="sum-num">{TOTAL_KM}<small>km</small></div>'
                f'<div class="sum-label">实测总里程</div></div>') if is_self_drive else ''

    # ---- 顶部三区固定规范（合并为单一 hero 卡）----
    # 主标题：{目的地}·旅游规划；副标题 5 元素（出发地→目的地/天数晚/人数/出发日期/出行方式）；
    # chips 4 类（酒店类型偏好 / 体验偏好≤3 / 总花费 / 人均花费），酒店·体验排除「无所谓」
    _meta = D.get('meta') or {}
    _from = (_meta.get('from') or '').strip()
    _dest_title = (D.get('destination') or _meta.get('dest') or '').strip()
    _sm = D.get('summary') or {}
    _people = _sm.get('people')
    _people_label = (_sm.get('people_label') or (f"{_people}人" if isinstance(_people, (int, float)) else '')).strip()
    _depart = (_meta.get('depart_date') or (days[0].get('date', '') if days else '')).strip()
    _mode_label = (_meta.get('transport_label') or ('自驾' if is_self_drive else '公共交通')).strip()
    _prefs = D.get('prefs') or {}
    _htier = (_prefs.get('hotel_tier') or '').strip()
    _exp = [e.strip() for e in (_prefs.get('experiences') or []) if e and e.strip() and e.strip() != '无所谓'][:3]
    _chips = []
    if _htier and _htier != '无所谓':
        _chips.append(f'<span class="chip">🏨 {_htier}</span>')
    for e in _exp:
        _chips.append(f'<span class="chip">🔹 {e}</span>')
    # 自驾：在「总花费」前插入「总里程」chip（实测总里程）；公共交通不显示总里程（用户确认）
    if is_self_drive:
        _chips.append(f'<span class="chip sum-item">🚗 总里程 {TOTAL_KM} km</span>')
    _chips.append(f'<span class="chip sum-item">💰 总花费 ¥{TOTAL}</span>')
    if isinstance(_people, (int, float)) and _people > 0:
        _chips.append(f'<span class="chip sum-item">👤 人均 ¥{round(TOTAL / _people)}</span>')
    elif _sm.get('budget_cap'):
        _chips.append(f'<span class="chip">💰 预算上限 {_sm.get("budget_cap")}</span>')
    # 兼容旧 plan_data：无 prefs 时回退 meta.chips
    if not _chips and _meta.get('chips'):
        _chips = [f'<span class="chip">{c}</span>' for c in _meta['chips']]
    chips_html = "\n      ".join(_chips)
    # 副标题顺序（固化）：人数 · 出发日期 · 出发地→目的地 · 天数晚 · 出行方式
    sub_html = " · ".join(p for p in [_people_label,
                                       _depart,
                                       f"{_from}→{_dest_title}",
                                       f"{_sm.get('days')}天{_sm.get('nights')}晚",
                                       _mode_label] if p)

    day_blocks = ""
    for d in days:
        _km, _h, _toll = num(d.get("km")), num(d.get("h")), num(d.get("toll"))
        if _km > 0:
            if is_self_drive:
                kmline = f'🚗 当日 {_km:.0f} km / {_h:.2f}h ｜ 过路费 ¥{_toll:.0f}（腾讯地图实测{SURVEY}）'
                # 自驾每日里程硬约束：单日里程不得超过「单日车程约束」换算里程的 110%（容差 10%），
                # 超出必须调整节点。约束来自 plan_data.daily_drive_cap_h（默认 6h），约束里程 = cap_h×100×1.10。
                _cap_h = num(D.get('daily_drive_cap_h') or 6)
                _cap_km = _cap_h * 100 * 1.10
                if _h > _cap_h or _km > _cap_km:
                    kmline += ' <span class="mark mark-un">未确认·超单日里程/车程约束（容差10%·须调整节点）</span>'
            else:
                _mode = d.get('mode') or '公共交通'
                _icon = {'高铁': '🚄', '动车': '🚄', '火车': '🚆', '大巴': '🚌',
                         '公交': '🚌', '公交/专线': '🚌', '出租': '🚕',
                         '飞机': '✈️', '步行': '🚶'}.get(_mode, '🚉')
                kmline = f'{_icon} 当日 {_km:.0f} km / {_h:.2f}h（{_mode}实际里程·车程，{SURVEY} 同程/铁路）'
                _price = d.get('price')
                if _price:
                    kmline += f' ｜ 票价 ¥{_price}'
        else:
            kmline = "🚶 当日景区内/市内活动，无跨城长途交通"
        day_blocks += f'''
    <div class="day-block" id="d{d['d']}">
      <div class="day-title">Day {d['d']} ｜ {d['route']} <span style="font-weight:400;color:var(--ink-soft)">（{d['date']}）</span></div>
      <div class="day-km">{kmline}</div>
      <div class="slot"><b>上午：</b>{d['am']}</div>
      <div class="slot"><b>下午：</b>{d['pm']}</div>
      <div class="slot"><b>晚上：</b>{d['eve']}</div>
    </div>'''

    # ---- 总览表 ----
    overview_rows = ""
    for d in days:
        _km, _h = num(d.get("km")), num(d.get("h"))
        if _km > 0:
            mc = f"{_km:.0f} km / {_h:.2f}h" + (" ⚠️" if _h > 6 else "")
        else:
            mc = "0（景区内）"
        overview_rows += f"<tr><td>Day {d['d']}</td><td>{d['route']}</td><td>{mc}</td><td>{d['sum']}</td></tr>"

    # ---- 预算 ----
    def bar(pct):
        return f'<div class="bar"><i style="width:{pct:.1f}%"></i></div><b>{pct:.0f}%</b>'

    budget_rows = ""
    for b in budget:
        v = money(b.get('val'))
        pct = (v or 0) / TOTAL * 100 if TOTAL else 0
        note = b.get('note', '')
        # 住宿 / 总计 两行说明以红字渲染（固化规则：当前价 vs 未来价差异 + 合理估算）
        if b.get('name') in ('住宿', '总计'):
            note = f'<span class="warn-red">{note}</span>'
        budget_rows += (f'<tr><td>{b["name"]}</td><td class="price">{b["val"]}</td>'
                        f'<td class="pct">{bar(pct) if v else "—"}</td><td>{note}</td></tr>')

    # ---- 住宿 ----
    hotel_html = ""
    for city, items in D['hotels']:
        hotel_html += f"<h3>{city}</h3><ul>"
        for it in items:
            m = "mark-" + mark_cls(it.get('mark', ''))
            # 连锁判定：以 mark 含「白名单」为准（避免非白名单品牌因 chain 非空被误显为大牌连锁）
            is_chain = '白名单' in (it.get('mark', '') or '')
            tier = it.get('tier', '')
            if is_chain:
                tier_label = '档次：%s·大牌连锁' % tier
            elif tier == '非连锁':
                tier_label = '档次：非连锁'
            elif tier:
                tier_label = '档次：%s' % tier
            else:
                tier_label = ''
            tier_tag = (f' <span style="background:#eef2ff;color:#4338ca;font-size:12px;'
                        f'padding:1px 6px;border-radius:6px;margin-left:4px">{tier_label}</span>') if tier_label else ''
            # 可见标注只保留来源状态（已核实/推断），剥离「·白名单/·备选」冗余前缀
            mk_disp = it.get('mark', '').split('·')[0]
            # 同程真实连锁查询所用 --extra 关键词（含偏好档品牌词 + 位置词），
            # 渲染为 data-qextra 供 verify_plan.py 门禁校验「查询酒店是否带对关键词」。
            _qextra = (str(it.get('query_extra', '')) or '').replace('&', '&amp;').replace('"', '&quot;')
            # 角色标签（门禁 4.12）：首选 / 备选，渲染为 data-role 并加可见徽标
            _role = (it.get('role') or '').strip()
            _role_tag = (f' <span style="background:#fff7ed;color:#c2410c;font-size:12px;'
                         f'padding:1px 6px;border-radius:6px;margin-left:4px">{_role}</span>' if _role else '')
            _is_wl = '白名单' in (it.get('mark', '') or '')
            hotel_html += (f'<li data-qextra="{_qextra}" data-role="{_role}" data-wl="{1 if _is_wl else 0}"><b>{it["name"]}</b>{_role_tag}{tier_tag}（同程 {it["score"]}）— 推荐理由：{it["why"]} ｜ '
                           f'价格区间：{it["price"]}/晚 <span class="mark {m}">{mk_disp}</span></li>')
        hotel_html += "</ul>"

    # ---- 美食（每项独立成行，标注前用全角空格，与已验证版一致）----
    food_items = []
    for f in D['food']:
        m = "mark-" + mark_cls(f.get('mark', ''))
        food_items.append(f'<li><b>{f["city"]}</b>{f["desc"]}　<span class="mark {m}">{f.get("mark","")}</span></li>')
    food_html = "\n      ".join(food_items)
    # 美食为空（无必吃榜数据）→ 不渲染空 <ul>，仅保留板块标题与提示 note
    food_block = ("<ul>\n      " + food_html + "\n    </ul>") if food_items else ""

    # ---- 交通：往返/当地/路书（多行 ul，与已验证版一致）----
    def ul(items):
        return "<ul>\n      " + "\n      ".join(f"<li>{fill(x)}</li>" for x in items) + "\n    </ul>"

    transport_roundtrip = ul(D['transport']['roundtrip'])
    transport_local = ul(D['transport']['local'])
    transport_roadbook = ul(D['transport']['roadbook'])

    # ---- 贴士列表（每项独立成行）----
    tips_html = "\n      ".join(f'<li><b>{t["b"]}：</b>{t["t"]}</li>' for t in D['tips_list'])

    # ---- 参考（每项独立成行）----
    refs_html = "\n        ".join(f"<li>{fill(r)}</li>" for r in D['refs'])

    # ---------------- 组装 body（逐字节复刻已验证版）----------------
    # 总计行红字说明：基准情景 + 节假日表未覆盖注记（如有） + 超预算红字说明（若有）
    total_note = "基准情景；" + fill(D.get('peak_note', ''))
    if UNCOVERED_NOTE:
        total_note += " ｜ ⚠️ " + UNCOVERED_NOTE
    if over_budget_explanation:
        total_note += " ｜ " + over_budget_explanation

    # 摘要卡第 4 格：人均 = 基准总预算（已含旺季估算）÷ 出行人数；
    # people 缺失或非法时回退显示预算上限（兼容旧 plan_data）
    _people = D['summary'].get('people') if isinstance(D.get('summary'), dict) else None
    if isinstance(_people, (int, float)) and _people > 0:
        _sum4, _sum4_label = "¥%d" % round(TOTAL / _people), "人均（%d 人）" % _people
    else:
        _sum4, _sum4_label = str(D['summary'].get('budget_cap', '')), "预算上限"

    body = f'''
  <header class="hero" style="background:{hero_bg}">
    <h1>📍 {D['destination']}&nbsp;&nbsp;·&nbsp;&nbsp;旅游规划</h1>
    <div class="sub">{sub_html}</div>
    <div class="meta">
      {chips_html}
    </div>
  </header>

  <div class="must-card sum-card">
    <div class="must-do">
      {must}
    </div>
  </div>

  <section>
    <h2><span class="idx">1</span>行程总览</h2>
    <div class="map-embed no-wx">
      <div class="map-svg">{SVG}</div>
      <div class="map-cap">
        <b>{D['map_cap_bold']}</b>{fill(D['map_cap_tail'])}
      </div>
    </div>
    <div class="table-scroll">
      <table>
        <thead><tr><th>天数</th><th>路线</th><th>里程 / 车程</th><th>概要</th></tr></thead>
        <tbody>{overview_rows}</tbody>
      </table>
    </div>
    <div class="note">⚠️ <b>{D['overview_note_bold']}</b>{D['overview_note_tail']}</div>
  </section>

  <section id="sec-daily">
    <h2><span class="idx">2</span>每日详细安排</h2>
    <div class="day-nav no-wx">{day_nav}</div>
    {day_blocks}
  </section>

  <section>
    <h2><span class="idx">3</span>交通指南</h2>
    <h3>{('🚗 往返大交通' if is_self_drive else '🚉 往返大交通')}</h3>
    {transport_roundtrip}
    <h3>🧭 当地出行</h3>
    {transport_local}
    <h3>🧭 {('自驾路书' if is_self_drive else '出行说明')}</h3>
    {transport_roadbook}
  </section>

  <section>
    <h2><span class="idx">4</span>住宿推荐</h2>
    <div class="note">⚠️ {D['hotels_intro']}</div>
    {hotel_html}
  </section>

  <section>
    <h2><span class="idx">5</span>美食清单</h2>
    {food_block}
    <div class="note">⚠️ {D['food_note']}</div>
  </section>

  <section>
    <h2><span class="idx">6</span>预算估算</h2>
    <div class="table-scroll">
      <table>
        <thead><tr><th>项目</th><th>估算</th><th>占比</th><th>说明</th></tr></thead>
        <tbody>{budget_rows}
          <tr class="total-row"><td>总计</td><td class="price">¥{TOTAL}</td><td>预算水平：{D['budget_level']}</td><td><span class="warn-red">{total_note}</span></td></tr>
        </tbody>
      </table>
    </div>
    <p class="tip">💡 {D['budget_note']}</p>
  </section>

  <section>
    <h2><span class="idx">7</span>实用贴士</h2>
    <div class="tip">🌤️ {D['tips_weather']}</div>
    <ul>
      {tips_html}
    </ul>
  </section>

  <details class="ref-box" open>
    <summary>📚 {D['refs_summary']}</summary>
    <div class="ref-inner">
      <ol>
        {refs_html}
      </ol>
      <div style="margin-top:8px">标注说明：<span class="mark mark-ok">已核实</span>同程实时查询 / 腾讯地图实测　<span class="mark mark-inf">推断</span>AI 经验判断　<span class="mark mark-un">未确认</span>出行前须自行确认</div>
    </div>
  </details>

  <div class="action-bar">
    <button id="wxExportBtn" class="wx-btn" type="button">📋 导出微信公众号格式</button>
    <button id="pngExportBtn" class="wx-btn" type="button">🖼 导出长图</button>
  </div>

  <footer>{D['footer']}</footer>
'''

    html = f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="budget-cap" content="{CAP}">
<title>{D.get('html_title', '旅游规划 · ' + D['title'])}</title>
<style>{CSS}</style>
<script>{PNG_LIB}</script>
</head>
<body>
<div class="wrap">{body}</div>
{WX_MODAL}
<script>{SCRIPT}</script>
</body>
</html>'''

    open(out_path, "w", encoding="utf-8").write(html)
    print("OK ->", out_path, "| bytes:", len(html.encode("utf-8")),
          "| total ¥", TOTAL, "| km", TOTAL_KM, "| peak ¥", PEAK)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('plan', help='plan_data.json 路径')
    ap.add_argument('--out', help='输出 HTML 路径')
    ap.add_argument('--datadir', help='路线 SVG 所在目录（默认 = plan_data.json 同级目录）')
    a = ap.parse_args()

    plan_path = os.path.abspath(a.plan)
    datadir = a.datadir or os.path.dirname(plan_path)
    if a.out:
        out_path = os.path.abspath(a.out)
    else:
        out_name = json.load(open(plan_path, encoding='utf-8')).get('out_name', '旅游规划.html')
        out_path = os.path.join(os.path.dirname(plan_path), '..', out_name)
    build(plan_path, out_path, datadir)


if __name__ == '__main__':
    main()
