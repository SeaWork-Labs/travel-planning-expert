#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
preflight.py —— travel-planning-expert 第 0 阶段：环境检查

检查本技能的两项真实外部依赖：
  1. 同程程心 tc-chengxin  —— 决定「价格 / 评分」能否取实时值
  2. 腾讯位置服务 Key      —— 决定「里程 / 车程 / 过路费」能否实测、路线图能否画真实几何

另检查本地运行环境（缺失只影响部分能力，不会中断流程）：
  - Node.js        —— 画图工具（geocode/fetch/render）必需；缺失则真实路线图无法生成
  - polygon-clipping —— render_route.js 画真实路线所需的拼合库，已随包内置
                       （scripts/mapgen/lib/polygon-clipping.umd.min.js，无需额外安装）；
                       内置文件缺失说明安装包损坏，恢复文件即可，问卷/构建/验收不受影响

腾讯地图 MCP 备用通道由调用方（AI）用 MCP 工具测试，本脚本只做占位说明。
注意：MCP 连接本身也需要同一把 Key（连接器配置为 sse?key=${TENCENT_MAP_KEY}），
      且该 Key 在本机是加密存储、MCP 也没有读取接口 —— 脚本不尝试读取。

安全红线：只报告 Key 的「状态 + 状态码 + 长度」，绝不显示 Key 内容，
          不写入任何日志或产物文件。

用法：
    python preflight.py                    # 人类可读输出
    python preflight.py --json             # 机器可读（供 AI 解析）
    python preflight.py --skip-network     # 跳过网络探活，只判「命令/文件是否存在」
    python preflight.py --key-file <路径>  # 覆盖默认 Key 文件路径

退出码：
    0 = 依赖齐备（价格实时 + 里程实测 + 真实几何）
    1 = 存在依赖缺失（不是脚本错误，按降级规则继续，不要中断流程）
    2 = 脚本自身错误
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode
from urllib.request import urlopen

# ----------------------------------------------------------------------------
# 常量
# ----------------------------------------------------------------------------

DEFAULT_KEY_FILE = os.path.join(os.path.expanduser("~"), ".workbuddy", "tencent_map_key")
GEOCODER_URL = "https://apis.map.qq.com/ws/geocoder/v1/?"
# 探活用的固定地址：稳定、跨城市无歧义，只关心 status 是否为 0
PROBE_ADDRESS = "广东省深圳市南山区深圳大学"
HTTP_TIMEOUT = 12
CLI_TIMEOUT = 25

# 腾讯位置服务 WebService 状态码（来源：官方 WebService 状态码文档）
# 只收录与本技能相关的码；0=成功。值 = (状态名, 处置建议)
STATUS_TABLE = {
    0: ("valid", None),
    110: ("origin_not_authorized", "请求来源未被授权：到控制台检查该 Key 的域名 / IP 白名单配置"),
    111: ("signature_failed", "签名验证失败：检查是否误开了签名校验，或 Secret Key 配置有误"),
    112: ("ip_not_authorized", "IP 未被授权：到控制台为服务器 IP 添加白名单，或改用签名校验"),
    113: ("feature_not_authorized", "此功能未被授权：到控制台为该 Key 开通对应 API 权限"),
    120: ("qps_limited", "QPS 超限：稍等 1–2 秒重试即可，非 Key 失效"),
    121: ("quota_exceeded", "当日调用量已达上限：改用 MCP 通道，或隔日再跑"),
    190: ("key_invalid", "Key 无效：可能已被删除或禁用，请到控制台确认后重新申请"),
    199: ("webservice_disabled", "该 Key 未开启 WebService 功能：到控制台为 Key 勾选 WebService API"),
    300: ("missing_param", "缺少必要字段"),
    301: ("missing_key_param", "缺少 key 参数"),
    311: ("key_malformed", "Key 格式错误：文件内容可能含多余字符或复制不完整，请重写该文件"),
    347: ("no_result", "查询无结果（探活地址未命中，通常不影响真实查询）"),
    500: ("server_error", "后端超时：服务侧问题，稍后重试，不判 Key 失效"),
    510: ("server_unreachable", "后端服务无法连接：服务侧问题，稍后重试"),
    520: ("server_failed", "后端服务请求失败：服务侧问题，稍后重试"),
    530: ("server_parse_failed", "后端返回数据解析失败：服务侧问题，稍后重试"),
}

# 服务端故障类：不判 Key 失效
SERVER_SIDE_STATES = {
    "qps_limited", "server_error", "server_unreachable",
    "server_failed", "server_parse_failed", "network_error",
}

KEY_FILE_HINT = (
    '申请免费 Key：控制台 https://lbs.qq.com/dev/console/key/manage （创建应用 → 勾选 WebService API），'
    '然后写入本机文件：echo "<你的Key>" > ~/.workbuddy/tencent_map_key'
)


# ----------------------------------------------------------------------------
# 同程程心
# ----------------------------------------------------------------------------

def find_chengxin_cli():
    """定位 tc-chengxin 可执行文件（PATH 优先，Windows 退化时用已知绝对路径兜底）。"""
    exe = shutil.which("tc-chengxin")
    if exe:
        return exe
    home = os.path.expanduser("~")
    candidates = [
        os.path.join(home, ".workbuddy", "binaries", "node", "cli-connector-packages", "tc-chengxin.cmd"),
        os.path.join(home, ".workbuddy", "binaries", "node", "cli-connector-packages", "tc-chengxin.CMD"),
        os.path.join(home, ".workbuddy", "binaries", "node", "cli-connector-packages", "tc-chengxin"),
        os.path.join(home, "AppData", "Roaming", "npm", "tc-chengxin.cmd"),
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return None


def check_chengxin():
    """检测同程授权状态。返回 dict。"""
    item = {"id": "chengxin", "label": "同程程心", "available": False,
            "state": "unknown", "detail": "", "hint": None,
            "install_guidance": "在「连应用」中连接「同程旅行」；或执行 `tc-chengxin auth login --no-wait --json` 取授权链接发给用户（约 30 秒自助重连）",
            "skip_impact": "价格/评分失去实时来源 → 按规则不推荐酒店；美食仅保留可查证的大众点评必吃榜项；其余价格（门票/油费等）走网络搜索并标注「非实时报价」；不阻断流程"}

    exe = find_chengxin_cli()
    if not exe:
        item.update(state="cli_missing", detail="未找到 tc-chengxin 命令",
                    hint="在「连应用」中连接「同程旅行」；若已连接仍报缺失，检查 PATH")
        return item

    try:
        proc = subprocess.run([exe, "auth", "status", "--json"],
                              capture_output=True, text=True, timeout=CLI_TIMEOUT)
    except subprocess.TimeoutExpired:
        item.update(state="timeout", detail="授权状态检测超时",
                    hint="按「可用」继续但实时价格可能延迟；如价格查询失败则降级网络搜索")
        return item
    except Exception as exc:  # noqa: BLE001
        item.update(state="cli_error", detail="命令执行失败：%s" % str(exc)[:120],
                    hint="在「连应用」中重新连接「同程旅行」")
        return item

    out = (proc.stdout or "") + (proc.stderr or "")
    authenticated = None
    match = re.search(r"\{.*\}", out, re.S)
    if match:
        try:
            authenticated = json.loads(match.group(0)).get("authenticated")
        except Exception:  # noqa: BLE001
            authenticated = None

    if authenticated is True:
        item.update(available=True, state="authenticated", detail="已授权，价格与评分为实时值")
    elif authenticated is False:
        item.update(state="not_authenticated", detail="授权已失效（authenticated=false）",
                    hint="执行 tc-chengxin auth login --no-wait --json 取授权链接发给用户（约 30 秒自助重连），"
                         "或在「连应用」重新连接「同程旅行」")
    else:
        item.update(state="unparsable", detail="无法解析授权状态（返回码 %s）" % proc.returncode,
                    hint="在「连应用」中重新连接「同程旅行」")
    return item


# ----------------------------------------------------------------------------
# 腾讯地图 Key
# ----------------------------------------------------------------------------

def read_map_key(key_file):
    """读取 Key：环境变量 MAP_KEY 优先（与 fetch_route.js 一致），其次本机文件。"""
    env_key = (os.environ.get("MAP_KEY") or "").strip()
    if env_key:
        return env_key, "env:MAP_KEY"
    if os.path.exists(key_file):
        try:
            with open(key_file, encoding="utf-8-sig") as fh:
                file_key = fh.read().strip()
        except Exception:  # noqa: BLE001
            return None, "file_unreadable"
        if file_key:
            return file_key, "file:%s" % key_file
    return None, "none"


def probe_map_key(key, timeout=HTTP_TIMEOUT, retries=1):
    """调一次 geocoder 探活。返回 (status, message) 或 ('NETERR', 详情)。"""
    url = GEOCODER_URL + urlencode({"address": PROBE_ADDRESS, "key": key})
    last_err = None
    for attempt in range(retries + 1):
        try:
            with urlopen(url, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8", "replace"))
            return payload.get("status"), payload.get("message")
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)[:120]
            if attempt < retries:
                time.sleep(1.0)
    return "NETERR", last_err


def check_map_key(key_file, skip_network=False):
    """检测本机 Key 的存在性与有效性。返回 dict。"""
    item = {"id": "map_key", "label": "腾讯地图 Key", "available": False,
            "state": "unknown", "status": None, "source": None,
            "key_len": None, "detail": "", "hint": None,
            "install_guidance": KEY_FILE_HINT,
            "skip_impact": "里程失去实测来源（违反「禁止估算」红线）→ 路线图无法生成真实几何，须走 MCP 实测或明确告知未实测；本环境为硬依赖，强烈建议安装"}

    key, source = read_map_key(key_file)
    item["source"] = source

    if not key:
        item.update(state="unconfigured", detail="未配置",
                    hint=KEY_FILE_HINT)
        return item

    item["key_len"] = len(key)  # 仅长度，非内容

    if skip_network:
        item.update(available=True, state="assumed_configured",
                    detail="已配置（%s，长度 %d），本次跳过网络探活" % (source, len(key)))
        return item

    status, message = probe_map_key(key)

    if status == "NETERR":
        item.update(state="network_error", status="NETERR",
                    detail="网络探活失败：%s" % (message or ""),
                    hint="网络问题，不判 Key 失效；可加 --skip-network 只判存在性")
        return item

    state, advice = STATUS_TABLE.get(status, ("unknown_status", None))
    if advice is None and state != "valid":
        advice = "未知状态码，请把 message 原文一并提供给用户排查"

    item.update(status=status, state=state,
                detail="status=%s %s" % (status, message or ""))

    if state == "valid":
        item.update(available=True, detail="有效（来源 %s，长度 %d，status=0）" % (source, len(key)))
    elif state in SERVER_SIDE_STATES:
        item.update(hint=advice)          # 服务侧问题：不判 Key 失效
    else:
        item.update(hint=advice)
    return item


# ----------------------------------------------------------------------------
# 腾讯地图 MCP（占位说明）
# ----------------------------------------------------------------------------

def map_mcp_placeholder():
    return {
        "id": "map_mcp", "label": "腾讯地图 MCP", "available": None,
        "state": "probe_by_caller",
        "detail": "本脚本无法探测，由 AI 调用 geocoder 探活",
        "hint": "MCP 连接同样需要腾讯位置服务 Key（连接器配置 sse?key=${TENCENT_MAP_KEY}）；"
                "实测其方向接口不返回 polyline，故 MCP 只能兜底里程，无法替代本机 Key 画真实路线几何",
    }


# ----------------------------------------------------------------------------
# 本地运行环境（非连接类依赖）
# ----------------------------------------------------------------------------

def check_runtime():
    """检测生图管线所需运行环境。返回 dict：
       node         —— 若缺失，真实路线图整个生图管线无法运行
       polygon_clip —— 内置库（scripts/mapgen/lib/）若缺失，仅真实几何渲染退化
                       （问卷/构建/门禁不受影响）
    注意：本项只作环境提示，不改变 同程/Key 的退出码语义。
    """
    script_dir = os.path.dirname(os.path.abspath(__file__))
    skill_root = os.path.dirname(script_dir)

    # 1) Node.js：geocode_verify / fetch_route / render_route 三项均依赖
    node_exe = shutil.which("node")
    node_item = {"id": "node", "label": "Node.js", "available": False,
                 "state": "missing", "detail": "", "hint": None,
                 "install_guidance": "安装 Node.js LTS（https://nodejs.org 下载，按向导安装），重跑生图管线",
                 "skip_impact": "真实路线图无法生成（geocode/fetch/render 均依赖 Node）；问卷 / 规划 HTML 构建 / 结构门禁不受影响，可改用「示意版」"}
    if node_exe:
        try:
            proc = subprocess.run([node_exe, "-v"], capture_output=True, text=True,
                                  timeout=10)
            ver = (proc.stdout or proc.stderr or "").strip().lstrip("v")
            if ver:
                node_item.update(available=True, state="ok",
                                 detail="已安装 v%s" % ver)
        except Exception:  # noqa: BLE001
            node_item.update(state="unparsable", detail="node 命令存在但版本探测失败")
    if not node_item["available"]:
        node_item.update(
            detail="未检测到 Node.js",
            hint="生图管线（真实路线图）依赖 Node.js，请安装后重试；"
                 "问卷 / 规划 HTML 构建 / 结构门禁 不依赖 Node，仍可正常进行")

    # 2) polygon-clipping：已 vendoring 内置（scripts/mapgen/lib/），仅 render_route.js 真实几何渲染需要
    pc_lib = os.path.join(skill_root, "scripts", "mapgen", "lib", "polygon-clipping.umd.min.js")
    pc_item = {"id": "polygon_clip", "label": "polygon-clipping", "available": False,
               "state": "missing", "detail": "", "hint": None,
               "install_guidance": "内置库缺失（包损坏）：从技能发布包恢复 scripts/mapgen/lib/polygon-clipping.umd.min.js 即可（无需 npm install）",
               "skip_impact": "真实版路线图渲染退化为「无省界叠加」；问卷 / 构建 / 门禁不受影响"}
    if os.path.isfile(pc_lib):
        pc_item.update(available=True, state="ok",
                       detail="已内置（scripts/mapgen/lib/，真实几何渲染可用）")
    else:
        pc_item.update(
            detail="内置库缺失（scripts/mapgen/lib/polygon-clipping.umd.min.js 不存在）",
            hint="从技能发布包恢复该文件即可（无需 npm install）；恢复前真实版路线图退化为无省界叠加")

    return {"node": node_item, "polygon_clip": pc_item}


# ----------------------------------------------------------------------------
# 结论与呈现
# ----------------------------------------------------------------------------

def derive_degradation(items):
    """按依赖状态推导降级结论。MCP 状态未知，只作附加说明。"""
    chengxin_ok = bool(items["chengxin"]["available"])
    key_ok = bool(items["map_key"]["available"])

    if key_ok:
        mileage, geometry, level = "measured", "real", "full"
    else:
        mileage, geometry, level = "none", "none", "blocked"

    return {
        "price": "realtime" if chengxin_ok else "web_search",
        "mileage": mileage,
        "geometry": geometry,
        "level": level,
        "map_key_note": None if key_ok else "若 MCP 通道的 Key 仍有效，里程可走 MCP 实测；但几何仍只能示意版",
    }


def render_text(items, degradation, runtime=None):
    lines = ["=== travel-planning-expert 环境预检（第 0 阶段）==="]
    for key in ("chengxin", "map_key", "map_mcp"):
        item = items[key]
        if item["available"] is True:
            mark = "[OK]"
        elif item["available"] is None:
            mark = "[--]"
        else:
            mark = "[!!]"
        lines.append("%s %-12s %s" % (mark, item["label"], item["detail"]))
        if item.get("hint"):
            lines.append("     -> %s" % item["hint"])
        # 依赖不完整（available is False）：给出安装指引与不装影响，支撑「是否安装」决策流
        if item["available"] is False:
            if item.get("install_guidance"):
                lines.append("     安装指引：%s" % item["install_guidance"])
            if item.get("skip_impact"):
                lines.append("     不装影响：%s" % item["skip_impact"])

    if runtime:
        lines.append("")
        lines.append("运行环境（生图管线）：")
        for key in ("node", "polygon_clip"):
            item = runtime[key]
            mark = "[OK]" if item["available"] is True else "[!!]"
            lines.append("%s %-16s %s" % (mark, item["label"], item["detail"]))
            if item.get("hint"):
                lines.append("     -> %s" % item["hint"])
            if item["available"] is False:
                if item.get("install_guidance"):
                    lines.append("     安装指引：%s" % item["install_guidance"])
                if item.get("skip_impact"):
                    lines.append("     不装影响：%s" % item["skip_impact"])

    lines.append("")
    lines.append("数据能力：价格=%s ｜ 里程=%s ｜ 路线几何=%s"
                 % (degradation["price"], degradation["mileage"], degradation["geometry"]))
    if degradation["level"] == "blocked":
        lines.append("影响：地图 Key 缺失 -> 里程失去实测来源（违反「禁止估算」红线），且无法绘制路线图")
        lines.append("     同程缺失不影响里程，仅价格/评分降级为网络搜索（须显著标注「非实时报价」）")
    else:
        lines.append("结论：地图数据齐备，可产出真实路线图与实测里程。")
    if degradation.get("map_key_note"):
        lines.append("提示：%s" % degradation["map_key_note"])
    return "\n".join(lines)


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------

def build_report(key_file, skip_network):
    items = {
        "chengxin": check_chengxin(),
        "map_key": check_map_key(key_file, skip_network=skip_network),
        "map_mcp": map_mcp_placeholder(),
    }
    runtime = check_runtime()
    degradation = derive_degradation(items)
    ok = bool(items["chengxin"]["available"] and items["map_key"]["available"])
    runtime_ok = bool(runtime["node"]["available"])
    return {
        "checked_at": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
        "ok": ok,
        "items": items,
        "runtime": runtime,
        "runtime_ok": runtime_ok,
        "degradation": degradation,
        "next_step": "环境就绪，直接进入第 1 阶段（问卷）"
                     if ok else "存在缺失：向用户说明影响并提供连接引导；用户可选择不连，按降级规则继续",
    }


def main():
    parser = argparse.ArgumentParser(description="travel-planning-expert 环境预检")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--skip-network", action="store_true", help="跳过网络探活")
    parser.add_argument("--key-file", default=DEFAULT_KEY_FILE, help="腾讯地图 Key 文件路径")
    args = parser.parse_args()

    try:
        report = build_report(args.key_file, args.skip_network)
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write("preflight 脚本错误：%s\n" % exc)
        return 2

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_text(report["items"], report["degradation"], report["runtime"]))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    sys.exit(main())
