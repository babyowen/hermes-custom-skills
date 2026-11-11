#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""F1 2027 上海站（中国大奖赛）结构化抓取。

设计原则：只抓「可复现、可 diff」的结构化信号；新闻/攻略类交给技能正文的 web_search。
任何真实变化（票开售、赛程 TBC 清零、支持赛事官宣）都表现为本脚本输出的一个 diff 事件。

子命令:
  schedule   官方赛程（F1 官网 JSON-LD）+ TBC 占位计数 + 支持赛事关键词
  tickets    票务状态（官方票务站 + F1 Experiences 中文套餐页）
  calendar   Jolpica 2027 赛历（API 2027 数据可能尚未录入，给了本地基线兜底）
  weather    赛期天气：距赛 >16 天用 archive 气候态，≤16 天用真实预报
  standings  当年车手/车队积分（赛事简版跟踪）
  all        全量抓取 + 与 state 对比，输出 new_events

用法: python3 f1_fetch.py all --json
"""
import argparse
import gzip
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

CST = timezone(timedelta(hours=8))
BASE = os.path.expanduser("~/.hermes/data/f1-shanghai-2027")
STATE_PATH = os.path.join(BASE, "state.json")
CLIMATE_PATH = os.path.join(BASE, "climate.json")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36 HermesF1Shanghai/1.0")

# 官网已公布（2026-09-16 FIA 官宣），作为 API 空窗期的基线
RACE_BASELINE = {
    "season": 2027,
    "round": 5,
    "raceName": "FORMULA 1 HEINEKEN CHINESE GRAND PRIX 2027",
    "circuit": "Shanghai International Circuit",
    "locality": "Jiading, Shanghai",
    "date": "2027-04-16/18",
    "sprint": False,
    "laps": 56,
    "calendar_source": "FIA/FOM 2026-09-16 官宣",
}

URLS = {
    "f1_race": "https://www.formula1.com/en/racing/2027/china",
    "ticketing": "https://ticketing.formula1.com/china/",
    "ticketing_zh": "https://ticketing.formula1.com/china/zh",
    "f1exp_zh": "https://f1experiences.com/zh-CN/2027-chinese-grand-prix",
    "f1exp_starter": "https://f1experiences.com/zh-CN/2027-chinese-grand-prix/starter",
    "f1exp_hero": "https://f1experiences.com/zh-CN/2027-chinese-grand-prix/hero",
    "jolpica_2027": "https://api.jolpi.ca/ergast/f1/2027/races/?limit=30",
    "jolpica_drivers": "https://api.jolpi.ca/ergast/f1/2026/driverstandings/?limit=8",
    "jolpica_teams": "https://api.jolpi.ca/ergast/f1/2026/constructorstandings/?limit=8",
}

LAT, LON = 31.3389, 121.2203  # 上海国际赛车场
SUPPORT_KEYS = ["Formula 2", "Formula 3", "Porsche", "F1 Academy", "Sprint"]


# ---------------------------------------------------------------- 基础工具
def fetch(url, timeout=25):
    """带 gzip + 伪装 UA 的抓取，失败重试一次。返回 (ok, text|errmsg)。"""
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept-Encoding": "gzip",
    })
    last = ""
    for _ in range(2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return True, str(raw.decode("utf-8", "ignore"))
        except Exception as e:                                   # noqa: BLE001
            last = "%s: %s" % (type(e).__name__, e)
    return False, last


def norm_hash(html):
    """可见文本规范化后再 hash。

    直接 hash 原始 HTML 会在 f1experiences 这类页面上产生假阳性（动态 nonce /
    时间戳每次请求都变，实测连跑两次 hash 就不同）。这里剥掉 script/style/标签
    和长 hex token、10 位以上时间戳，只留文案；价格等 2-4 位数字保留。
    """
    t = re.sub(r"(?is)<script.*?</script>", " ", html)
    t = re.sub(r"(?is)<style.*?</style>", " ", t)
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    t = re.sub(r"[0-9a-f]{8,}", " ", t)
    t = re.sub(r"\d{10,}", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return hashlib.sha256(t.encode("utf-8")).hexdigest()[:16]


def to_cst(iso):
    """'2027-04-16T03:00:00.000Z' -> ('2027-04-16 11:00', '周五')"""
    if not iso:
        return None, None
    s = iso.replace(".000Z", "Z").replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s).astimezone(CST)
    except Exception:                                            # noqa: BLE001
        return iso, None
    return dt.strftime("%Y-%m-%d %H:%M"), "周" + "一二三四五六日"[dt.weekday()]



def days_to_race():
    return (datetime(2027, 4, 16, tzinfo=CST) - datetime.now(CST)).days


def load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:                                            # noqa: BLE001
        return {"seen": {}, "samples": {}}


def save_state(state):
    os.makedirs(BASE, exist_ok=True)
    state["updated"] = datetime.now(CST).strftime("%Y-%m-%d %H:%M")
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)


def _cache_read(path, max_age_days):
    """读缓存；超过 max_age_days 返回 None。"""
    try:
        with open(path, encoding="utf-8") as f:
            c = json.load(f)
        age = (datetime.now(CST) - datetime.fromisoformat(c["cached_at"])).days
        if age <= max_age_days:
            return c
    except Exception:                                            # noqa: BLE001
        pass
    return None


def _cache_write(path, obj):
    os.makedirs(BASE, exist_ok=True)
    obj = dict(obj)
    obj["cached_at"] = datetime.now(CST).isoformat(timespec="seconds")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)



# ---------------------------------------------------------------- schedule
def cmd_schedule():
    ok, html = fetch(URLS["f1_race"])
    out = {"source": URLS["f1_race"], "baseline": RACE_BASELINE,
           "days_to_race": days_to_race()}
    if not ok:
        out["error"] = html
        return out

    # 1) JSON-LD 结构化赛程（比解析 DOM 稳）
    sessions = []
    for blk in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', html, re.S):
        try:
            d = json.loads(blk)
        except Exception:                                        # noqa: BLE001
            continue
        if isinstance(d, dict) and d.get("@type") == "SportsEvent":
            for ev in d.get("subEvent") or []:
                name = (ev.get("name") or "").replace(" - Chinese Grand Prix", "").strip()
                bj, wd = to_cst(ev.get("startDate"))
                sessions.append({"session": name, "utc": ev.get("startDate"),
                                 "beijing": bj, "weekday": wd})
            break
    out["sessions"] = sessions

    # 2) TBC 占位计数：5 -> 0 就是「正式时间公布」事件
    tbc = len(re.findall(r">\s*TBC\s*<", html))
    out["tbc_placeholders"] = tbc
    out["time_confirmed"] = (tbc == 0)
    out["time_note"] = ("官方时刻仍标 TBC，JSON-LD 里是暂定值" if tbc else "官方已公布正式时刻")

    # 3) 支持赛事 / 冲刺赛
    low = html.lower()
    out["support_events_mention"] = [k for k in SUPPORT_KEYS if k.lower() in low]
    out["page_hash"] = norm_hash(html)
    return out


# ---------------------------------------------------------------- tickets
def cmd_tickets():
    out = {"days_to_race": days_to_race(), "sources": {}}

    ok, html = fetch(URLS["ticketing"])
    if not ok:
        out["sources"]["official"] = {"error": html}
    else:
        low = html.lower()
        prices = re.findall(r"(?:CN¥|¥|NT\$|TWD|CNY|US\$|€)\s?[\d,]{2,7}", html)
        status = "unknown"
        if "sold out" in low or "售罄" in html:
            status = "soldout"
        elif prices or "buy tickets" in low or "add to cart" in low:
            status = "onsale"
        elif "waitlist" in low:
            status = "waitlist"
        out["sources"]["official"] = {
            "url": URLS["ticketing"], "status": status,
            "price_hints": prices[:12], "has_waitlist": "waitlist" in low,
            "page_hash": norm_hash(html),
        }

    for key, url in (("ticketing_zh", URLS["ticketing_zh"]),
                     ("f1exp_zh", URLS["f1exp_zh"]),
                     ("f1exp_starter", URLS["f1exp_starter"]),
                     ("f1exp_hero", URLS["f1exp_hero"])):
        ok, html = fetch(url)
        if not ok:
            out["sources"][key] = {"error": html}
            continue
        prices = re.findall(r"(?:CN¥|¥|NT\$|TWD|US\$|€)\s?[\d,]{2,7}", html)
        out["sources"][key] = {
            "url": url,
            "sold_out": ("售罄" in html) or ("sold out" in html.lower()),
            "price_hints": prices[:12],
            "page_hash": norm_hash(html),
        }

    statuses = [v.get("status") for v in out["sources"].values() if v.get("status")]
    if "onsale" in statuses:
        out["verdict"] = "onsale"
    elif statuses and all(s == "waitlist" for s in statuses):
        out["verdict"] = "waitlist"
    elif statuses:
        out["verdict"] = statuses[0]
    else:
        out["verdict"] = "unknown"
    return out


# ---------------------------------------------------------------- calendar
def cmd_calendar():
    out = {"baseline": RACE_BASELINE, "jolpica": {}}
    ok, body = fetch(URLS["jolpica_2027"])
    if not ok:
        out["jolpica"] = {"error": body, "status": "unreachable"}
        return out
    try:
        d = json.loads(body)
        races = d["MRData"]["RaceTable"]["Races"]
        out["jolpica"] = {
            "status": "ok" if races else "empty",
            "total": d["MRData"].get("total"),
            "races": [{"round": r.get("round"), "name": r.get("raceName"),
                       "date": r.get("date"), "circuit": r.get("circuit", {}).get("circuitId")}
                      for r in races],
        }
    except Exception as e:                                       # noqa: BLE001
        out["jolpica"] = {"error": "parse: %s" % e, "status": "error"}
    if out["jolpica"].get("status") == "empty":
        out["jolpica"]["note"] = "Jolpica 尚未录入 2027 赛历，用 baseline 兜底"
    return out


# ---------------------------------------------------------------- weather
def _openmeteo(host, start, end, kind=None):
    """取 Open-Meteo 逐日数据。

    archive 端点是 IP 级并发限流：连续打 4 个年份会直接 429
    "Too many concurrent requests"（实测）。所以这里带退避重试，
    调用方还要在年份之间 sleep。
    """
    kind = kind or ("forecast" if "forecast" in host else "archive")
    url = ("https://%s/v1/%s?latitude=%s&longitude=%s"
           "&daily=temperature_2m_max,temperature_2m_min,precipitation_sum"
           "&timezone=Asia%%2FShanghai&start_date=%s&end_date=%s"
           % (host, kind, LAT, LON, start, end))
    last = ""
    for wait in (0, 3, 7):
        if wait:
            time.sleep(wait)
        ok, body = fetch(url, timeout=30)
        if not ok:
            last = body[:160]
            continue
        try:
            j = json.loads(body)
        except Exception as e:                                   # noqa: BLE001
            last = "parse: %s" % e
            continue
        if j.get("error") or "daily" not in j:
            last = ("%s %s" % (j.get("reason"), j.get("error"))) if j.get("error") else "无 daily 字段"
            continue
        return j["daily"]
    return {"error": "open-meteo %s %s~%s 失败: %s" % (kind, start, end, last)}


def cmd_weather(refresh=False):
    d = days_to_race()
    out = {"days_to_race": d, "mode": None}
    if d <= 16:
        out["mode"] = "forecast"
        out["detail"] = _openmeteo("api.open-meteo.com", "2027-04-16", "2027-04-18")
        if out["detail"].get("error"):
            out["error"] = out["detail"]["error"]
        return out

    out["mode"] = "climatology"
    # 气候态几乎不随时间变，缓存 30 天——也避免每期重打 archive 被 429
    cached = None if refresh else _cache_read(CLIMATE_PATH, 30)
    if cached and cached.get("years"):
        out.update({k: cached.get(k) for k in
                    ("years", "tmax_avg", "tmin_avg", "rain_days", "sample_days")})
        out["cached"] = True
        out["cached_at"] = cached.get("cached_at")
        out["note"] = "赛期>16天，预报不可得；往年同期气候参考（缓存）"
        return out

    years, rows, errs = [], [], []
    for y in (2024, 2025, 2026):
        dly = _openmeteo("archive-api.open-meteo.com", "%d-04-14" % y, "%d-04-20" % y)
        time.sleep(1.5)              # 年份之间必须留间隔，否则 429
        if dly.get("error"):
            errs.append(dly["error"])
            continue
        years.append(y)
        rows.append(dly)
    if rows:
        tmax = [v for r in rows for v in r["temperature_2m_max"] if v is not None]
        tmin = [v for r in rows for v in r["temperature_2m_min"] if v is not None]
        rain = [v for r in rows for v in r["precipitation_sum"] if v is not None]
        out["years"] = years
        out["tmax_avg"] = round(sum(tmax) / len(tmax), 1) if tmax else None
        out["tmin_avg"] = round(sum(tmin) / len(tmin), 1) if tmin else None
        out["rain_days"] = len([v for v in rain if v >= 1.0])
        out["sample_days"] = len(rain)
        out["note"] = "赛期>16天，预报不可得，这是往年同期的气候参考，不是预报"
        out["cached"] = False
        _cache_write(CLIMATE_PATH, {"years": years,
                                    "tmax_avg": out["tmax_avg"],
                                    "tmin_avg": out["tmin_avg"],
                                    "rain_days": out["rain_days"],
                                    "sample_days": out["sample_days"]})
    if errs:
        out["errors"] = errs[:2]
    if not rows:
        # 抓取失败（Open-Meteo 常见 429/503）：回退到任意年龄的缓存，并明确标 stale
        stale = _cache_read(CLIMATE_PATH, 3650)
        if stale and stale.get("years"):
            out.update({k: stale.get(k) for k in
                        ("years", "tmax_avg", "tmin_avg", "rain_days", "sample_days")})
            out["stale"] = True
            out["cached_at"] = stale.get("cached_at")
            out["note"] = "赛期>16天；Open-Meteo 本次不可用，用上次缓存的气候参考（已标 stale）"
            out.pop("error", None)
        else:
            out["error"] = "archive 全部失败（多为 Open-Meteo 并发限流），且无缓存可回退"
    return out


# ---------------------------------------------------------------- standings
def cmd_standings():
    out = {}
    for key, url in (("drivers", URLS["jolpica_drivers"]), ("teams", URLS["jolpica_teams"])):
        ok, body = fetch(url)
        if not ok:
            out[key] = {"error": body}
            continue
        try:
            lists = json.loads(body)["MRData"]["StandingsTable"]["StandingsLists"]
            rows = []
            if lists:
                for r in lists[0].get("DriverStandings") or []:
                    rows.append({"pos": r.get("position"), "driver": "%s %s" % (
                        r.get("Driver", {}).get("givenName", ""),
                        r.get("Driver", {}).get("familyName", "")),
                        "team": (r.get("Constructors") or [{}])[0].get("name"),
                        "points": r.get("points"), "wins": r.get("wins")})
                for r in lists[0].get("ConstructorStandings") or []:
                    rows.append({"pos": r.get("position"),
                                 "team": r.get("Constructor", {}).get("name"),
                                 "points": r.get("points"), "wins": r.get("wins")})
            out[key] = {"rows": rows}
        except Exception as e:                                   # noqa: BLE001
            out[key] = {"error": "parse: %s" % e}
    return out


# ---------------------------------------------------------------- diff
def _sig(payload):
    """把一次抓取压成可比较的语义快照——比裸 HTML hash 可靠得多。"""
    sch = payload.get("schedule") or {}
    tk = payload.get("tickets") or {}
    off = (tk.get("sources") or {}).get("official") or {}
    starter = (tk.get("sources") or {}).get("f1exp_starter") or {}
    zh = (tk.get("sources") or {}).get("f1exp_zh") or {}
    return {
        "tbc": sch.get("tbc_placeholders"),
        "sessions": "|".join("%s@%s" % (s.get("session"), s.get("beijing"))
                             for s in (sch.get("sessions") or [])),
        "verdict": tk.get("verdict"),
        "official_status": off.get("status"),
        "official_prices": ",".join(off.get("price_hints") or []),
        "starter_sold_out": starter.get("sold_out"),
        "zh_sold_out": zh.get("sold_out"),
        "support": ",".join(sch.get("support_events_mention") or []),
    }


def detect_events(payload, state):
    """对比上次的语义快照，产出「值得单独告知」的离散事件。

    一次性事件（开售、时刻公布）写进 seen，永久只报一次；
    页面 hash 变化不入 seen（它本身就是与上次比对得出，天然不重复）。
    """
    seen = state.setdefault("seen", {})
    samples = state.setdefault("samples", {})
    now = datetime.now(CST).strftime("%Y-%m-%d")
    events = []
    cur = _sig(payload)
    prev = state.get("last") or {}

    def emit(key, kind, text, once=True):
        if once and key in seen:
            return
        if once:
            seen[key] = {"kind": kind, "text": text, "first_seen": now}
        events.append({"key": key, "kind": kind, "text": text})

    # --- 重事件：只在状态「跨过拐点」时报 ---
    if prev.get("verdict") == "waitlist" and cur.get("verdict") == "onsale":
        emit("ticket_onsale", "票务", "2027 中国站门票已开售（候补名单 → 开售）")
    if prev.get("verdict") == "onsale" and cur.get("verdict") == "soldout":
        emit("ticket_soldout", "票务", "官方票务站转为售罄")
    if prev.get("tbc") and prev.get("tbc") > 0 and cur.get("tbc") == 0:
        emit("time_confirmed", "赛程", "官方已公布 2027 中国站正式时刻（TBC 清零）")
    if prev.get("sessions") and cur.get("sessions") and prev["sessions"] != cur["sessions"]:
        emit("session_time_%s" % cur["sessions"][:40].replace(" ", ""), "赛程",
             "赛程时刻有变动：%s" % cur["sessions"])
    if prev.get("official_prices") != cur.get("official_prices") and cur.get("official_prices"):
        emit("price_%s" % cur["official_prices"][:40], "票务",
             "官方票务页出现价格：%s" % cur["official_prices"])
    if prev.get("official_status") != cur.get("official_status"):
        emit("official_status_%s" % cur.get("official_status"), "票务",
             "官方票务站状态 %s → %s" % (prev.get("official_status"), cur.get("official_status")))
    if prev.get("support") != cur.get("support") and cur.get("support"):
        emit("support_%s" % cur.get("support")[:40], "赛事", "支持赛事关键词变化：%s" % cur.get("support"))

    # --- 轻事件：页面文案有实质变化（已规范化，去动态 token）---
    for name, info in (payload.get("tickets") or {}).get("sources", {}).items():
        h = info.get("page_hash")
        old = (samples.get(name) or {}).get("hash")
        if h and old and old != h:
            emit("chg_%s_%s" % (name, h), "页面变化", "%s 页面文案有更新" % name, once=False)
        if h:
            samples.setdefault(name, {})["hash"] = h
    sch = payload.get("schedule") or {}
    if sch.get("page_hash"):
        old = (samples.get("f1_race") or {}).get("hash")
        if old and old != sch["page_hash"]:
            emit("chg_f1race_%s" % sch["page_hash"], "页面变化", "F1 官网中国站页面有更新", once=False)
        samples.setdefault("f1_race", {})["hash"] = sch["page_hash"]

    state["last"] = cur
    return events


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="F1 2027 上海站结构化抓取")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("schedule", "tickets", "calendar", "weather", "standings", "all"):
        p = sub.add_parser(name)
        p.add_argument("--json", action="store_true", help="输出 JSON")
        p.add_argument("--no-state", action="store_true", help="不读写 state（调试用）")
        p.add_argument("--refresh", action="store_true", help="忽略气候态缓存，强制重取")
    args = ap.parse_args()

    fns = {"schedule": cmd_schedule, "tickets": cmd_tickets, "calendar": cmd_calendar,
           "weather": cmd_weather, "standings": cmd_standings}
    state = {"seen": {}, "samples": {}} if args.no_state else load_state()

    if args.cmd == "all":
        payload = {}
        errs = []
        for name, fn in fns.items():
            try:
                payload[name] = cmd_weather(args.refresh) if name == "weather" else fn()
            except Exception as e:                               # noqa: BLE001
                payload[name] = {"error": "%s: %s" % (type(e).__name__, e)}
                errs.append(name)
        payload["new_events"] = [] if args.no_state else detect_events(payload, state)
        payload["generated_at"] = datetime.now(CST).strftime("%Y-%m-%d %H:%M")
        if not args.no_state:
            save_state(state)
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        return 1 if errs else 0

    payload = cmd_weather(args.refresh) if args.cmd == "weather" else fns[args.cmd]()
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    return 0 if "error" not in payload else 1


if __name__ == "__main__":
    sys.exit(main())
