# -*- coding: utf-8 -*-
"""
旅游规划产物自动验收（verify_plan.py）
=====================================
检查 build_plan.py 生成的 HTML 是否满足本技能的结构硬要求。

设计目的：把"应该用工具生成"变成"不用工具生成就交不出去"——绕开工具
手写的 HTML 必然缺少模板的固定标记，验收据此判失败，强制回到
plan_data.json → build_plan.py 重新生成。

任一必检项不通过 → 返回非 0（自动化流程据此判定任务未完成，不得交付）。

用法：
    python verify_plan.py <产物HTML路径> [--self-drive]
      --self-drive   自驾行程额外检查「自驾路书」+ 路线图必须内联 <svg>（单文件自包含）
"""
import sys
import os
import re

# 复用 build_plan 的节假日识别能力（行程日期自动判定假期），避免两处重复维护。
try:
    _sd = os.path.dirname(os.path.abspath(__file__))
    if _sd not in sys.path:
        sys.path.insert(0, _sd)
    from build_plan import detect_trip_holiday as _detect_holiday  # noqa: E402
    from build_plan import HOLIDAYS as _HOLIDAYS  # noqa: E402
    _HAVE_DETECT = True
except Exception:
    _HAVE_DETECT = False


# 通用必检项：标记正则 -> 人类可读标签
REQUIRED = {
    "sum_card":  (r'class="[^"]*sum-card',        "顶部摘要卡 N1（.sum-card）"),
    "day_nav":   (r'class="[^"]*day-nav',         "Day 锚点条 N2（.day-nav）"),
    "budget_bar":(r'class="[^"]*bar',             "预算占比条 N3（.bar）"),
    "ref_box":   (r'class="[^"]*ref-box',         "参考资料 R4（.ref-box）"),
    "wx_export": (r'id="wxExportBtn"',            "公众号导出按钮（#wxExportBtn）"),
}

# 7 个固定板块标题（与模板 h2.idx 一致）
SECTIONS = ["行程总览", "每日详细安排", "交通指南", "住宿推荐", "美食清单", "预算估算", "实用贴士"]

# 自驾额外必检项
SELF_DRIVE_EXTRA = {
    "roadbook":  (r'自驾路书',        "自驾路书板块（8 项）"),
    "map_embed": (r'class="[^"]*map-embed', "路线图嵌入位（.map-embed）"),
}

# 酒店查询门禁用的「偏好档 → 白名单品牌词」映射（须与 references/hotel_whitelist.md 保持同步）。
# 用途：校验每个酒店条目记录的 query_extra 是否真带了「与住宿偏好同档」的品牌词。
TIER_BRANDS = {
    "舒适": ["全季", "桔子", "桔子水晶", "星程", "美仑", "美居", "城际", "漫心", "丽枫", "希岸",
            "喆啡", "维也纳", "维也纳国际", "维也纳智好", "凯悦", "康铂", "锦江", "白玉兰",
            "如家商旅", "如家精选", "和颐", "璞隐", "建国", "亚朵", "亚朵轻居", "亚朵X",
            "宜尚", "柏曼", "城市精选", "怡程", "隐沫", "万怡", "福朋喜来登", "雅乐轩",
            "Moxy", "假日", "诺富特", "欢朋", "君亭", "憬黎", "智选假日"],
    "豪华": ["施柏阁", "花间堂", "郁锦香", "丽芮", "丽笙精选", "J酒店", "诺金", "安麓", "亚朵S",
            "萨和", "A.T.House", "臻程", "凯程", "万豪", "万丽", "喜来登", "威斯汀", "JW万豪",
            "丽思卡尔顿", "瑞吉", "洲际", "皇冠假日", "希尔顿", "逸林", "索菲特", "费尔蒙",
            "美利亚", "凯悦", "君悦", "温德姆至尊", "凯宾斯基", "香格里拉", "四季", "安缦", "嘉悦里"],
    "经济": ["汉庭", "汉庭优佳", "海友", "你好", "锦江之星", "7天", "如家", "莫泰", "城市便捷",
            "精途", "宜必思", "速8", "戴斯"],
}

# 酒店查询门禁用「位置词」集合（取自问卷住宿位置偏好；默认 交通枢纽 → 市中心/站等）
_LOC_KW = ("市中心", "市", "县", "区", "站", "景区", "交通枢纽", "附近", "县城", "镇")


def _money(s):
    """从 '¥7,128' / '7128' 之类字符串解析整数金额。"""
    if not s:
        return 0
    m = re.search(r'\d[\d,]*', str(s))
    return int(m.group().replace(',', '')) if m else 0


def strip_noise(html):
    """去掉 <style>/<script>，避免 CSS 选择器文本误判为结构标记。"""
    body = re.sub(r'<style[\s\S]*?</style>', '', html, flags=re.I)
    body = re.sub(r'<script[\s\S]*?</script>', '', body, flags=re.I)
    return body


def main():
    if len(sys.argv) < 2:
        print("用法: python verify_plan.py <产物HTML> [--self-drive]")
        return 2

    path = sys.argv[1]
    self_drive = "--self-drive" in sys.argv

    if not os.path.isfile(path):
        print("[FAIL] 文件不存在: %s" % path)
        return 2

    with open(path, encoding="utf-8", errors="ignore") as f:
        raw = f.read()
    body = strip_noise(raw)

    errors = []

    # 1) 通用必检项
    for key, (pat, label) in REQUIRED.items():
        if not re.search(pat, body, flags=re.I):
            errors.append("缺失 %s" % label)

    # 2) 7 个固定板块齐全
    missing_sec = [s for s in SECTIONS if s not in body]
    if missing_sec:
        errors.append("缺失板块: " + "、".join(missing_sec))

    # 3) 自驾额外必检
    if self_drive:
        for key, (pat, label) in SELF_DRIVE_EXTRA.items():
            if not re.search(pat, body, flags=re.I):
                errors.append("自驾缺失 %s" % label)
        # 自驾路线图须内联 <svg>（单文件自包含）；build_plan.py 产出的 .map-embed
        # 内是 <div class="map-svg">{SVG}</div>，绝不含 <iframe> 外链
        if re.search(r'class="[^"]*map-embed', body, flags=re.I):
            has_inline_svg = bool(re.search(r'<svg[\s\S]*?>', body, flags=re.I))
            has_iframe = bool(re.search(r'<iframe', body, flags=re.I))
            if has_iframe and not has_inline_svg:
                errors.append("自驾路线图未内联 SVG（疑似外链 iframe，违反单文件自包含约束）")
            if not has_inline_svg:
                errors.append("自驾路线图未内联 SVG（build_plan.py 应内联真实路线几何）")

    # 4) 行程总览「概要」列硬约束（禁止与路线/里程/车程列重复 + ≤20 字）
    # 总览表每行：<tr><td>Day X</td><td>{路线}</td><td>{里程/车程}</td><td>{概要}</td></tr>
    # 「概要」为第 4 个 td；路线列含 "→"、里程/车程列含 "km/h"，故须精确取第 4 列，避免误伤。
    sum_violations = []
    for m in re.finditer(
            r'<tr><td>Day \d+</td>(?:<td>.*?</td>){2}<td>(.*?)</td></tr>', body, re.S):
        cell = re.sub(r'<[^>]+>', '', m.group(1)).strip()
        if len(cell) > 20:
            sum_violations.append("「%s」超 20 字（%d 字）" % (cell, len(cell)))
        bad = [t for t in ("→", "km", "公里", "千米", "小时", "h", "车程")
               if t.lower() in cell.lower()]
        if bad:
            sum_violations.append("「%s」含路线/里程/车程信号(%s)"
                                  % (cell, "/".join(bad)))
        if any(p in cell for p in ("见每日安排", "详见", "同上", "待补充", "略")):
            sum_violations.append("「%s」为占位文本，须填写住宿地+主要景点" % cell)
    if sum_violations:
        errors.append("行程总览「概要」列不合规（共 %d 处）：%s"
                      % (len(sum_violations), "；".join(sum_violations)))

    # 4.5) 酒店 / 美食合规（落实「数据来源与价格策略」第 4 / 5 条）
    # 酒店：仅同程实时数据可得时推荐；条目须含数字评分 + 价格，且不得用「未确认」标注
    #   （同程不可用时应不推荐酒店，而非网络搜索降级）。结构（2026-09-30 修订）：
    #   推荐池有货 → 每地最多 2 家且均出自推荐池；池内没货 → 至多 1 家备选，不硬凑。
    HOTEL_RE = (r'<li[^>]*><b>(.*?)</b>.*?（同程 (.*?)）— 推荐理由：(.*?) ｜ 价格区间：(.*?) '
                r'<span class="mark mark-(ok|inf|un)">([^<]*)</span>')
    hotel_blocks = re.findall(r'<h3>(.*?)</h3><ul>(.*?)</ul>', body, re.S)
    hotel_viol = []
    primary_names = set()
    for city, block in hotel_blocks:
        items = re.findall(HOTEL_RE, block, re.S)
        n = len(items)
        roles = re.findall(r'data-role="([^"]*)"', block)
        qextras = re.findall(r'data-qextra="([^"]*)"', block)
        # 门禁 4.12（2026-10-14）：每住宿地应推 2 家（首选+备选），结构合规即可放行
        if n != 2:
            hotel_viol.append("城市「%s」应推荐 2 家（首选+备选），实际 %d 家" % (city, n))
        else:
            primary_names.add(items[0][0])
            if roles != ["首选", "备选"]:
                hotel_viol.append("城市「%s」两家角色须为 首选→备选，实际 %s" % (city, roles))
        for name, score, _why, price, mcls, mk in items:
            if mcls == "un":
                hotel_viol.append("酒店「%s」使用了未确认标注（同程不可用时应不推荐酒店，而非网络搜索降级）" % name)
            if not re.search(r'\d', score):
                hotel_viol.append("酒店「%s」评分缺失或非数字" % name)
            if not re.search(r'[¥\d]', price):
                hotel_viol.append("酒店「%s」价格区间缺失" % name)
    # 门禁 4.12 补充：每日行程「住宿：」出现的酒店名必须 ∈ 首选名集合（备选不得进入每日行程）
    for sn in re.findall(r'住宿[:：]([^<；;]+)', body):
        sn = sn.strip()
        if sn and sn not in primary_names:
            hotel_viol.append("每日行程出现非首选酒店「%s」（每日只应显示首选）" % sn)
    if hotel_viol:
        errors.append("住宿推荐不合规（门禁4.12）：" + "；".join(hotel_viol))

    # 美食：仅推荐大众点评必吃榜；条目 desc 须含「必吃榜」来源标注（无数据时应不推荐、留空）；
    #   每地 ≤3 家。
    #   ⚠️ 必须在「美食清单」板块内校验：body 是整篇 HTML，<li><b> 也出现在「实用贴士」
    #   等板块，而文末「标注说明」含 `　<span class="mark ...">`；非贪婪正则会从贴士的
    #   <li><b> 跨板块桥接到标注说明的 mark，造成假阳性。故先切片到美食板块再校验。
    _sec_split = re.split(r'<section', body)
    _food_sec = [s for s in _sec_split if '美食清单' in s]
    _food_scope = _food_sec[0] if _food_sec else body
    food_li = re.findall(r'<li><b>(.*?)</b>(.*?)　<span class="mark mark-(ok|inf|un)">', _food_scope, re.S)
    food_city_cnt = {}
    food_viol = []
    for fcity, desc, _mcls in food_li:
        food_city_cnt[fcity] = food_city_cnt.get(fcity, 0) + 1
        if "必吃榜" not in desc:
            food_viol.append("美食条目未标注必吃榜来源（仅推荐大众点评必吃榜）")
    for fcity, cnt in food_city_cnt.items():
        if cnt > 3:
            food_viol.append("城市「%s」美食推荐 %d 家，超过每地最多 3 家" % (fcity, cnt))
    if food_viol:
        errors.append("美食推荐不合规（共 %d 处）：%s" % (len(food_viol), "；".join(food_viol)))

    # 美食清单为空时的 provenance 自检：防止「知道规则但漏跑检索」的降级。
    # 之前崇左任务即因漏跑 WebSearch 必吃榜检索，food 被直接留空却无痕迹。
    # 规则（SKILL.md 第 5 条【强制】）：food 为空须先跑检索，且 food_note 须体现已检索。
    if _food_sec and not food_li:
        _has_prov = ("检索" in _food_scope) or ("必吃榜" in _food_scope)
        if not _has_prov:
            errors.append("美食清单为空，但「美食清单」板块未体现已执行必吃榜检索（须含「检索」或「必吃榜」字样），疑似漏跑 WebSearch 必吃榜检索")

    # 4.6) 每日详细安排叙事规范（落实「上午/下午/晚上」标准叙事）
    # 每个 day 块须有 上午/下午/晚上 三槽非空；非末日（d<总天数）的「晚上」
    # 须含住宿信号（住/酒店/民宿/宿）——美食不作强制（并非每地都有必吃榜）。
    day_chunks = re.findall(
        r'<div class="day-block" id="d(\d+)">(.*?)(?=<div class="day-block" id="d\d+"|</section>)',
        body, re.S)
    if day_chunks:
        day_ids = [int(d) for d, _ in day_chunks]
        max_day = max(day_ids)
        for did, content in day_chunks:
            slots = dict(re.findall(r'<b>(上午|下午|晚上)：</b>(.*?)</div>', content, re.S))
            for k in ("上午", "下午", "晚上"):
                if not slots.get(k, "").strip():
                    errors.append("Day %s 的「%s」为空（每日详细安排三槽均须填写）" % (did, k))
            if int(did) < max_day:
                eve = slots.get("晚上", "")
                if not re.search(r'住|酒店|民宿|宿', eve):
                    errors.append("Day %s 晚上未含住宿信息（须列推荐住宿名称）" % did)

    # 4.7) 车型与油/电费（自驾新能源约束）
    if re.search(r'纯电|混动', body):
        if not re.search(r'充', body):
            errors.append("车型为纯电/混动，路书须含充电规划（每300km充电站·快充优先）")
        if not re.search(r'油/电费|电/油', body):
            errors.append("车型为纯电/混动，预算须有「油/电费」行")
    # 油费旧名整改：自驾油费行应统一改名为「油/电费」
    if re.search(r'<td>油费</td>', body):
        errors.append("预算「油费」应改名为「油/电费」（自驾统一口径）")

    # 4.8) 实用贴士规范（六类覆盖 + 依据标注）
    tip_secs = re.split(r'<section', body)
    tip_sec = [s for s in tip_secs if '实用贴士' in s]
    if tip_sec:
        tip_items = re.findall(r'<li><b>(.*?)</b>(.*?)</li>', tip_sec[0], re.S)
        if not tip_items:
            errors.append("实用贴士至少应有 1 条（tips_list 非空）")
        for _b, _t in tip_items:
            if not _b.strip() or not _t.strip():
                errors.append("实用贴士存在空项（b/t 须齐全）")
    if '实用贴士' in body and '🌤️' not in body:
        errors.append("实用贴士缺少天气与穿衣行（tips_weather）")

    # 4.9) 住宿 / 总计 说明红字 + 未来价估算（落实预算估算红字规则）
    budget_secs = re.split(r'<section', body)
    budget_sec = [s for s in budget_secs if '预算估算' in s]
    if budget_sec:
        fut_kw = ('未来', '实际', '预计', '上浮', '溢价', '旺季',
                  '波动', '涨幅', '国庆', '峰值')
        rows = re.findall(r'<tr[^>]*>(.*?)</tr>', budget_sec[0], re.S)
        for row in rows:
            tds = re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)
            if len(tds) < 4:
                continue
            name = re.sub(r'<[^>]+>', '', tds[0]).strip()
            note = re.sub(r'<[^>]+>', '', tds[-1]).strip()
            if name in ('住宿', '总计'):
                if not any(k in note for k in fut_kw):
                    errors.append("预算「%s」行说明缺少未来价格合理估算（须含上浮/预计/国庆等）" % name)

    # 4.10) 节假日住宿必过系数法 + 超预算 20% 红字说明（落实「系数法强制 + 超支须说明」）
    if budget_sec:
        brows = re.findall(r'<tr[^>]*>(.*?)</tr>', budget_sec[0], re.S)
        parsed = []
        for row in brows:
            tds = re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)
            if len(tds) < 4:
                continue
            name = re.sub(r'<[^>]+>', '', tds[0]).strip()
            val = re.sub(r'<[^>]+>', '', tds[1]).strip()
            note = re.sub(r'<[^>]+>', '', tds[-1]).strip()
            parsed.append((name, val, note))

        # 4.10.1 节假日系数法：扫描行程日期判定假期（从每日详细安排 Day 块取日期）
        trip_holiday = None
        if _HAVE_DETECT:
            _dates = [{"date": m.group(1)} for m in re.finditer(
                r'Day \d+.*?（(\d{2}-\d{2}|\d{4}-\d{2}-\d{2})）', body, re.S)]
            if _dates:
                trip_holiday, _ = _detect_holiday(_dates)
        # 兜底：若无法 import，则从预算说明中识别假期关键词
        if not trip_holiday:
            _allnotes = " ".join(n for _, _, n in parsed)
            for kw in ("国庆", "春节", "劳动", "五一", "端午", "中秋", "元旦", "暑假", "寒假"):
                if kw in _allnotes:
                    trip_holiday = kw
                    break
        if trip_holiday:
            stay_note = ""
            for name, _v, _n in parsed:
                if name == "住宿":
                    stay_note = _n
                    break
            coeff_kw = ("系数", "平日基准", "×", "上浮", "国庆系数", "旺季")
            if not any(k in stay_note for k in coeff_kw):
                errors.append("行程命中假期「%s」，但「住宿」行说明未体现系数法估算（须含系数/平日基准/×系数等），疑似以静态起价直接进预算，漏算旺季上浮" % trip_holiday)

        # 4.10.2 超预算红字说明：总计 > 预算上限时，须有「超预算原因（占比/偏高项）」说明
        cap = None
        mcap = re.search(r'class="sum-num">([^<]+)</div><div class="sum-label">预算上限', body)
        _meta_cap = re.search(r'<meta name="budget-cap" content="(\d+)">', body)
        if mcap:
            mnum = re.search(r'\d[\d,]*', mcap.group(1))
            if mnum:
                cap = int(mnum.group().replace(',', ''))
        elif _meta_cap:
            cap = int(_meta_cap.group(1))
        total_val = None
        # 显式取「总计」行的说明（修复旧版依赖上层循环残留 note 变量的隐性泄漏）
        total_note = ""
        for name, val, n in parsed:
            if name == "总计":
                mnum = re.search(r'\d[\d,]*', val)
                if mnum:
                    total_val = int(mnum.group().replace(',', ''))
                total_note = n
                break
        if cap and total_val and total_val > cap:
            pct = (total_val - cap) / cap
            # 只查「是否说明了超预算原因」：须含 超预算/超支 + 原因类词（占比/偏高项）。
            # 不再要求任何建议类词（优先/降档/压缩/建议/降级）——超预算只标红说明原因，不给降档/压缩建议。
            _has_cause = any(k in total_note for k in ("超预算", "超支")) and \
                         any(k in total_note for k in ("占比", "住宿", "交通", "餐饮", "门票", "偏高"))
            if not _has_cause:
                errors.append("超出预算上限（¥%d / %.0f%%），「总计」行红字说明缺失超预算原因（须含 超预算/超支 + 占比/住宿/交通/餐饮/门票 等偏高项说明）" % (total_val - cap, pct * 100))

            # 4.10.2b 超预算 > 50% 强制「出发前必做或须知」单行说明（≤100 字）
            # 要求：超支金额 + 比例 + 占比最高前三项费用 + 经验证的降预算可行建议。
            if total_val > cap * 1.5:
                _mb = re.search(r'class="must-do"[^>]*>(.*?)</div>', body, re.S)
                _mtxt = re.sub(r'<[^>]+>', '', _mb.group(1)) if _mb else ''
                _mtxt = _mtxt.replace('\\n', '\n')
                _top3 = [n for n, _v, _n in sorted(parsed, key=lambda x: -_money(x[1]))
                        if n != '总计'][:3]
                _has_over = any(k in _mtxt for k in ('超支', '超预算'))
                _has_amt = bool(re.search(r'¥[\d,]+', _mtxt))
                _has_ratio = bool(re.search(r'\d+(\.\d+)?\s*%|倍', _mtxt))
                _has_top3 = all(n in _mtxt for n in _top3)
                _sug = ('高铁', '火车', '动车', '租车', '酒店', '档次', '景点',
                        '精简', '减少', '降价', '低价', '便宜', '压缩', '调低')
                _has_sug = any(k in _mtxt for k in _sug)
                _lines = [l.strip() for l in _mtxt.split('\n') if l.strip()]
                _ded = [l for l in _lines if ('超支' in l or '超预算' in l)]
                _len_ok = any(len(l) <= 100 for l in _ded) if _ded else False
                if not (_has_over and _has_amt and _has_ratio and _has_top3 and _has_sug and _len_ok):
                    errors.append(
                        "超预算>50%%（超 ¥%d / %.0f%%）：「出发前必做或须知」须含【超支金额+比例+占比前三项(%s)+可行降预算建议】，且该说明单行≤100字"
                        % (total_val - cap, (total_val - cap) / cap * 100, '、'.join(_top3)))

        # 4.10.3 节假日表覆盖检查（法定节假日自动更新机制的门禁锚点，2026-09 新增）
        # 行程年份超出 build_plan.py HOLIDAYS 表覆盖范围时，系数法对法定假期静默失效
        # （漏算国庆/春节上浮）。build_plan.py 会自动在「住宿/总计」行说明追加
        # 「节假日表未覆盖」注记；产物若缺该注记，判不合规（疑似脱管手搓或旧版产物）。
        # 仅校验显式 YYYY-MM-DD 日期；MM-DD 无年份，由 build_plan 侧按当前年兜底判定并注记。
        if _HAVE_DETECT:
            _covered = set(_HOLIDAYS.keys())
            _years = {m.group(1)[:4] for m in re.finditer(
                r'Day \d+.*?（(\d{4}-\d{2}-\d{2})）', body, re.S)}
            _uncovered = sorted(y for y in _years if y not in _covered)
            if _uncovered:
                _ack = any("未覆盖" in n for name, _v, n in parsed
                           if name in ("住宿", "总计"))
                if not _ack:
                    errors.append(
                        "行程年份 %s 超出法定节假日表覆盖范围，但「住宿/总计」行说明缺少「未覆盖」注记"
                        "（须先执行节假日表自动更新机制：检索国务院安排并更新 HOLIDAYS 表后重建，"
                        "或由 build_plan.py 自动注记「假期上浮未计入」）" % "、".join(_uncovered))

    # 4.11) 酒店查询门禁：每个酒店须带「偏好档品牌词 + 位置词」作为 --extra 关键词（防止未跑真实连锁查询就兜底非连锁）
    # 证据：build_plan.py 把每个酒店条目的 query_extra 渲染成 <li data-qextra="...">。
    _chips_txt = " ".join(re.findall(r'class="chip"[^>]*>(.*?)</span>', body, re.S))
    _htier = "舒适"
    for _t in ("豪华", "舒适", "经济"):
        if _t in _chips_txt:
            _htier = _t
            break
    _brand_set = TIER_BRANDS.get(_htier, [])
    _hb_all = re.findall(r'<h3>(.*?)</h3><ul>(.*?)</ul>', body, re.S)
    _bad_q = []
    for _city, _block in _hb_all:
        # 该城是否走过白名单路径：依据每家 <li data-wl="1"> 判定（避免 why 文本里的「白名单」字样误判）
        _li_wl = re.findall(r'data-wl="([01])"', _block)
        _is_wl_city = any(w == '1' for w in _li_wl)
        for _qe in re.findall(r'data-qextra="([^"]*)"', _block):
            _qe2 = _qe.replace("&amp;", "&").replace("&quot;", '"')
            _has_loc = any(k in _qe2 for k in _LOC_KW)
            if _is_wl_city:
                _has_brand = any(b in _qe2 for b in _brand_set)
                if not (_has_brand and _has_loc):
                    _bad_q.append("%s[须含偏好档(%s)品牌词+位置词：%s]" % (_city, _htier, _qe or '（空）'))
            else:
                # 纯非白名单城市（县城无白名单供给）：豁免品牌词，仅须含位置词/查询意图词
                if not _has_loc:
                    _bad_q.append("%s[非白名单城市须含位置词：%s]" % (_city, _qe or '（空）'))
    if _bad_q:
        errors.append("酒店查询 --extra 不合规（白名单城市须含【偏好档(%s)品牌词+位置词】；非白名单城市须含位置词）：%s"
                      % (_htier, "；".join(_bad_q[:4])))

    # 5) 反向手搓检测：同时缺 ≥3 个核心标记 → 判脱管手搓
    handcraft_missing = [
        k for k in ("sum_card", "day_nav", "budget_bar", "wx_export")
        if not re.search(REQUIRED[k][0], body, flags=re.I)
    ]
    if len(handcraft_missing) >= 3:
        labels = " / ".join(REQUIRED[k][1] for k in handcraft_missing)
        errors.append("检测到脱管手搓特征（缺失 %s）——最终 HTML 必须经 build_plan.py 生成" % labels)

    if errors:
        print("=" * 52)
        print("[校验未通过] 产物未满足技能结构硬约束：")
        for e in errors:
            print("  ✗ " + e)
        print("=" * 52)
        print("修复：补齐 _work/plan_data.json 缺失字段 → 重跑 build_plan.py → 再 verify_plan.py 至全绿。")
        print("注意：门禁未过时只改 plan_data.json / 模板 / 生成器，禁止直接改产物 HTML 凑数。")
        return 1

    print("[校验通过] 产物结构满足技能硬约束（7 板块 + N1/N2/N3/R1/R4 + 公众号导出）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
