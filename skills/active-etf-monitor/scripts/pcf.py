#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PCF（申购赎回清单）取数与解析 —— 主动ETF 每日持仓的唯一来源。

沪深两所均为官方、免登录、免费通道（2026-10-26 实测通过）：
  沪（5xxxxx）：query.sse.com.cn 两个 commonQuery 接口（篮子 + 基本信息）
      ⚠️ 上交所接口忽略日期参数，**只返回最新一个交易日** → 必须每日抓取并落盘归档，否则历史丢失。
  深（15xxxx）：www.szse.cn 报表接口列文件 → reportdocs.static.szse.cn 抓 GBK 定宽文本（可按日回补）。

口径边界：PCF 是服务一级申赎的篮子文件（含现金替代标志/保证金率/替代金额），
**不等于基金完整资产明细** → 报告措辞一律写「申购赎回清单（PCF）口径」。
"""
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

CACHE = os.path.expanduser("~/.hermes/cache/active-etf/pcf")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"}
CST = dt.timezone(dt.timedelta(hours=8))

SSE_BASE = "https://query.sse.com.cn/commonQuery.do"
SSE_SQL_COMPONENT = "COMMON_SSE_CP_JJLB_ETFJJGK_GGSGSHQD_COMPONENT_C"
SSE_SQL_JBXX = "COMMON_SSE_CP_JJLB_ETFJJGK_GGSGSHQD_JBXX_C"
SZ_LIST = "http://www.szse.cn/api/report/ShowReport/data?SHOWTYPE=JSON&CATALOGID=sgshqd&txtJCorDH={code}&txtStart={s}&txtEnd={e}"
SZ_FILE = "http://reportdocs.static.szse.cn{path}"


def _get(url, headers=None, timeout=60, enc="utf-8", attempts=3, backoff=1.5):
    last = None
    h = dict(UA)
    if headers:
        h.update(headers)
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode(enc, errors="replace")
        except Exception as e:  # query.sse.com.cn 偶发 read timeout(HTTP 000)
            last = e
            time.sleep(backoff * (i + 1))
    raise last if isinstance(last, BaseException) else RuntimeError(f"请求失败: {url}")


def market_of(code):
    return "sh" if code.startswith(("5", "6")) else "sz"


def sec_prefix(sec):
    """成分证券 → 行情前缀"""
    if sec.startswith(("6", "9", "5")):
        return "sh"
    if sec.startswith(("0", "3", "1", "2")):
        return "sz"
    if sec.startswith(("4", "8")):
        return "bj"
    return "sh"


def snapshot_dir(code):
    d = os.path.join(CACHE, code)
    os.makedirs(d, exist_ok=True)
    return d


def load_snapshots(code):
    d = snapshot_dir(code)
    out = []
    for fn in sorted(os.listdir(d)):
        if fn.endswith(".json"):
            try:
                out.append(json.load(open(os.path.join(d, fn), encoding="utf-8")))
            except Exception:
                pass
    return out


def save_snapshot(code, snap):
    p = os.path.join(snapshot_dir(code), f"{snap['trading_day']}.json")
    json.dump(snap, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return p


# ------------------------------------------------------------------ 上交所

def _sse_get(sql_id, code, tries=3):
    u = f"{SSE_BASE}?sqlId={sql_id}&FUNDID2={code}&isPagination=false"
    t = _get(u, headers={"Referer": "https://www.sse.com.cn/"}, attempts=tries)
    d = json.loads(t)
    if str(d.get("success")).lower() == "false":
        raise RuntimeError(f"SSE 接口报错: {str(d.get('error'))[:120]}")
    return d


def fetch_sse(code):
    jb = _sse_get(SSE_SQL_JBXX, code)
    info = (jb.get("result") or [{}])[0]
    comp = _sse_get(SSE_SQL_COMPONENT, code)
    rows = comp.get("result") or []
    holdings = []
    for r in rows:
        sec = (r.get("INSTRUMENT_ID") or "").strip()
        if not sec:
            continue
        try:
            qty = float(str(r.get("QUANTITY") or 0).replace(",", ""))
        except ValueError:
            qty = 0.0
        holdings.append({"code": sec, "name": (r.get("INSTRUMENT_NAME") or "").strip(),
                         "qty": qty, "cash_sub_flag": r.get("SUBSTITUTION_CASH_AMOUNT"),
                         "mkt": sec_prefix(sec), "foreign": sec[:2].isalpha()})
    day = (info.get("TRADING_DAY") or "").strip()
    trading_day = f"{day[:4]}-{day[4:6]}-{day[6:8]}" if re.match(r"^\d{8}$", day) else (day or None)
    return {"holdings": holdings, "trading_day": trading_day, "record_num": info.get("RECORD_NUM"),
            "source": f"{SSE_BASE}?sqlId={SSE_SQL_COMPONENT}&FUNDID2={code}",
            "note": "上交所接口只给最新一个交易日，已落盘归档"}


# ------------------------------------------------------------------ 深交所

def sz_list(code, days=15):
    e = dt.datetime.now(CST).date()
    s = e - dt.timedelta(days=days)
    t = _get(SZ_LIST.format(code=code, s=s.isoformat(), e=e.isoformat()))
    d = json.loads(t)
    rows = ((d[0].get("data") if d else None) or [])
    out = []
    for r in rows:
        blob = r.get("jjdm") or ""
        m = re.search(r"encode-open='([^']+)'", blob)
        if not m:
            continue
        path = m.group(1)
        md = re.search(r"(\d{8})", path)
        out.append({"path": path, "date": md.group(1) if md else None,
                    "label": re.sub(r"<[^>]+>", "", blob)[:60]})
    out.sort(key=lambda x: x["date"] or "", reverse=True)
    return out


def parse_sz_text(txt):
    """解析定宽文本『组合信息内容』段：代码 | 简称 | 数量 | 现金替代标志 | ..."""
    i = txt.find("组合信息内容")
    if i < 0:
        raise RuntimeError("深交所 PCF 文本缺少『组合信息内容』段")
    seg = txt[i:]
    holdings = []
    for line in seg.splitlines()[1:]:
        line = line.strip()
        if not line or line.startswith("----") or line.startswith("证券代码"):
            continue
        m = re.match(r"([0-9A-Z]{1,8})\s+(\S.*?)\s{2,}([\d,]+)\s", line)
        if not m:
            continue
        sec, name, qty = m.group(1), m.group(2).strip(), m.group(3)
        holdings.append({"code": sec, "name": name, "qty": float(qty.replace(",", "")),
                         "cash_sub_flag": ("允许" if "允许" in line else ("禁止" if "禁止" in line else None)),
                         "mkt": sec_prefix(sec)})
    mday = re.search(r"\(\s*(\d{4}-\d{2}-\d{2})\s*\)", txt)
    return holdings, (mday.group(1) if mday else None)


def fetch_sz(code, date=None):
    files = sz_list(code)
    if not files:
        return {"holdings": [], "trading_day": None, "source": SZ_LIST.format(code=code, s="-", e="-"),
                "error": "深交所列出 0 个 PCF 文件（未上市或该区间无披露）"}
    pick = None
    if date:
        tag = date.replace("-", "")
        pick = next((f for f in files if f["date"] == tag), None)
    pick = pick or files[0]
    txt = _get(SZ_FILE.format(path=pick["path"]), enc="gbk")
    holdings, day = parse_sz_text(txt)
    return {"holdings": holdings,
            "trading_day": day or (f"{pick['date'][:4]}-{pick['date'][4:6]}-{pick['date'][6:]}" if pick["date"] else None),
            "source": SZ_FILE.format(path=pick["path"]), "record_num": len(holdings),
            "raw_path": pick["path"], "note": "深交所可按日回补历史"}


# ------------------------------------------------------------------ 权重与变动

def quote_prices(holdings, batch=60):
    prices = {}
    items = [(h["mkt"], h["code"]) for h in holdings]
    for i in range(0, len(items), batch):
        chunk = items[i:i + batch]
        q = ",".join(m + c for m, c in chunk)
        try:
            txt = _get(f"https://qt.gtimg.cn/q={q}", enc="gbk", attempts=2, timeout=30)
        except Exception:
            continue
        for line in txt.split(";"):
            m = re.match(r'v_(\w+)="(.*)"', line.strip())
            if not m:
                continue
            f = m.group(2).split("~")
            if len(f) > 4:
                try:
                    px = float(f[3])
                except ValueError:
                    px = 0.0
                if px > 0:
                    prices[m.group(1)[2:]] = px
    return prices


def compute_weights(holdings):
    prices = quote_prices(holdings)
    total = 0.0
    for h in holdings:
        px = prices.get(h["code"])
        h["price"] = px
        h["value"] = (h["qty"] * px) if px else None
        if h["value"]:
            total += h["value"]
    if total > 0:
        for h in holdings:
            h["weight"] = round(h["value"] / total * 100, 3) if h.get("value") else None
    qty_total = sum(h["qty"] for h in holdings) or 1
    for h in holdings:
        h["qty_share_pct"] = round(h["qty"] / qty_total * 100, 3)
        if h.get("weight") is None:
            h["weight_basis"] = "qty_share"
    return {"priced": sum(1 for h in holdings if h.get("price")), "total": len(holdings),
            "weight_basis": "price" if total > 0 else "qty_share"}


def diff_snapshots(prev, cur):
    if not prev:
        return None
    p = {h["code"]: h for h in prev.get("holdings", [])}
    c = {h["code"]: h for h in cur.get("holdings", [])}
    added = [{"code": k, "name": c[k]["name"], "weight": c[k].get("weight")} for k in c if k not in p]
    removed = [{"code": k, "name": p[k]["name"], "weight": p[k].get("weight")} for k in p if k not in c]
    deltas = []
    for k in set(p) & set(c):
        w0, w1 = p[k].get("weight"), c[k].get("weight")
        if w0 is None or w1 is None:
            continue
        if abs(w1 - w0) >= 0.3:
            deltas.append({"code": k, "name": c[k]["name"], "weight_prev": w0, "weight_now": w1,
                           "delta": round(w1 - w0, 3)})
    deltas.sort(key=lambda x: -abs(x["delta"]))
    return {"prev_day": prev.get("trading_day"), "added": added[:10], "removed": removed[:10],
            "top_weight_changes": deltas[:10],
            "added_n": len(added), "removed_n": len(removed), "changed_n": len(deltas)}


# ------------------------------------------------------------------ 对外接口

def fetch_pcf(code, date=None, top_n=10):
    market = market_of(code)
    try:
        raw = fetch_sse(code) if market == "sh" else fetch_sz(code, date=date)
    except urllib.error.HTTPError as e:
        return {"ok": False, "code": code, "market": market, "error": f"HTTP {e.code}: {e.reason}"}
    except Exception as e:
        return {"ok": False, "code": code, "market": market, "error": f"{type(e).__name__}: {e}"}

    if raw.get("error"):
        return {"ok": False, "code": code, "market": market, "error": raw["error"], "source": raw.get("source")}
    holdings = raw.get("holdings") or []
    if not holdings:
        return {"ok": False, "code": code, "market": market,
                "error": "PCF 篮子为空（通常=未上市/当日无披露）", "source": raw.get("source")}

    w = compute_weights(holdings)
    holdings.sort(key=lambda h: (-(h.get("weight") or 0), -(h.get("qty") or 0)))
    snap = {"code": code, "market": market, "trading_day": raw.get("trading_day"),
            "securities_n": len(holdings), "weight_basis": w["weight_basis"],
            "priced_n": w["priced"], "source": raw.get("source"),
            "fetched_at": dt.datetime.now(CST).isoformat(timespec="seconds"),
            "holdings": holdings}
    prev = None
    for s in reversed(load_snapshots(code)):
        if s.get("trading_day") != snap["trading_day"]:
            prev = s
            break
    snap["changes"] = diff_snapshots(prev, snap)
    path = save_snapshot(code, snap)
    top10 = round(sum((h.get("weight") or 0) for h in holdings[:top_n]), 2)
    return {"ok": True, "code": code, "market": market, "date": raw.get("trading_day"),
            "securities_n": len(holdings), "top10_weight_pct": top10,
            "weight_basis": w["weight_basis"], "priced_n": w["priced"],
            "source": raw.get("source"), "snapshot": path,
            "holdings": holdings[:top_n], "changes": snap["changes"], "note": raw.get("note")}


def main():
    import argparse
    ap = argparse.ArgumentParser(description="PCF 申购赎回清单取数（沪 5xxxxx / 深 15xxxx）")
    ap.add_argument("codes", nargs="+")
    ap.add_argument("--date", default=None)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    out = {c: fetch_pcf(c, date=a.date) for c in a.codes}
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        for c, v in out.items():
            if v.get("ok"):
                print(f"{c} {v['date']} 篮子 {v['securities_n']} 只｜前十权重 {v['top10_weight_pct']}%｜口径 {v['weight_basis']}")
                for h in v["holdings"][:10]:
                    print(f"    {h['code']} {h['name']} {h['qty']:g} 权重 {h.get('weight')}%")
            else:
                print(f"{c} 取数失败: {v.get('error')}")
    sys.exit(0 if any(v.get("ok") for v in out.values()) else 2)


if __name__ == "__main__":
    main()
