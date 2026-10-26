#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""主动ETF 18 只监测：名单/生命周期 + 行情 + （上市后）每日持仓 PCF。

数据源（全部免登录、免密钥）：
  1) 名单：天天基金代码库 http://fund.eastmoney.com/js/fundcode_search.js（名称含「主动ETF」）
  2) 基本面/生命周期：天天基金 f10 基本概况 https://fundf10.eastmoney.com/jbgk_<code>.html
  3) 行情：腾讯行情 https://qt.gtimg.cn/q=sz158900,sh581000 ...（GBK）
  4) 每日持仓：交易所 PCF（见 references/sources.md；未上市时无数据）

用法：
  active_etf.py [--json] [--date D] {roster|quotes|holdings|all|debug}
退出码：0 正常；2 有需关注项（未成立/未上市占多数、行情缺失、持仓缺失）；1 执行失败。
"""
import argparse
import concurrent.futures
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.request

CACHE = os.path.expanduser("~/.hermes/cache/active-etf")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"}
CST = dt.timezone(dt.timedelta(hours=8))

FUNDCODE_URL = "https://fund.eastmoney.com/js/fundcode_search.js"
JBGK_URL = "https://fundf10.eastmoney.com/jbgk_{code}.html"
TXQ_URL = "https://qt.gtimg.cn/q={q}"


def die(msg, code=1):
    print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False) if "--json" in sys.argv
          else "ERROR: " + msg, file=sys.stderr)
    sys.exit(code)


def http(url, headers=None, timeout=25, enc="utf-8"):
    h = dict(UA)
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode(enc, errors="replace")


def market_of(code):
    return "sz" if code.startswith("15") else "sh"


def secid(code):
    return ("1." if market_of(code) == "sh" else "0.") + code


# ---------------------------------------------------------------- roster

def discover_codes(refresh=False):
    """从天天基金代码库找出全部「主动ETF」。返回 [(code, name, ftype)]"""
    path = os.path.join(CACHE, "fundcodes.js")
    fresh = os.path.exists(path) and (dt.datetime.now().timestamp() - os.path.getmtime(path) < 86400)
    if refresh or not fresh:
        try:
            txt = http(FUNDCODE_URL, timeout=40)
            os.makedirs(CACHE, exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(txt)
        except Exception:
            if not os.path.exists(path):
                raise
            txt = open(path, encoding="utf-8", errors="ignore").read()
    else:
        txt = open(path, encoding="utf-8", errors="ignore").read()
    items = re.findall(r'\["(\d{6})","[^"]*","([^"]+)","([^"]+)","[^"]*"\]', txt)
    hits = [(c, n, t) for c, n, t in items if "主动" in n and ("ETF" in n or "ETF" in t)]
    return sorted(hits)


FIELD_LABELS = {
    "基金全称": "full_name", "基金简称": "short_name", "基金代码": "code", "基金类型": "fund_type",
    "发行日期": "issue_date", "成立日期/规模": "inception", "净资产规模": "aum", "份额规模": "shares",
    "基金管理人": "manager", "基金托管人": "custodian", "基金经理人": "managers",
    "管理费率": "mgmt_fee", "托管费率": "custody_fee", "最高认购费率": "sub_fee",
    "业绩比较基准": "benchmark", "跟踪标的": "tracking",
}


FIRST_BATCH_PREFIX = ("1589", "581")
FIRST_BATCH_EXACT = {"158900", "158901", "158902", "158903", "158905", "158906", "158907",
                     "158908", "158909", "581000", "581010", "581020", "581030", "581050",
                     "581060", "581070", "581080", "581090"}


def batch_of(code):
    return "首批" if code in FIRST_BATCH_EXACT else "后续批次"


def parse_jbgk(code, attempts=3):
    last = None
    for i in range(attempts):
        try:
            html = http(JBGK_URL.format(code=code), timeout=25)
            out = _parse_jbgk_html(code, html)
            if len(out) > 3:
                return out
            last = out
        except Exception as e:
            last = e
        dt_ = 1.2 * (i + 1)
        import time as _t
        _t.sleep(dt_)
    if isinstance(last, Exception):
        raise last
    return last or {"code": code}


def _parse_jbgk_html(code, html):
    txt = re.sub(r"<script[\s\S]*?</script>", " ", html)
    txt = re.sub(r"<style[\s\S]*?</style>", " ", txt)
    txt = re.sub(r"<[^>]+>", "\x1f", txt)
    txt = re.sub(r"[ \t\r\n]+", " ", txt)
    parts = [p.strip() for p in txt.split("\x1f") if p.strip()]
    out = {"code": code, "_source": JBGK_URL.format(code=code)}
    for i, p in enumerate(parts):
        if p in FIELD_LABELS:
            val = ""
            for j in range(i + 1, min(i + 4, len(parts))):
                if parts[j] not in FIELD_LABELS and parts[j] not in ("什么是保本基金的保本模式?",):
                    val = parts[j]
                    break
            out[FIELD_LABELS[p]] = val
    return out


def load_basics(codes, refresh=False, workers=6):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, "basics.json")
    cache = {}
    if os.path.exists(path):
        try:
            cache = json.load(open(path, encoding="utf-8"))
        except Exception:
            cache = {}
    stale = [c for c in codes if refresh or c not in cache or
             (dt.datetime.now().timestamp() - cache.get(c, {}).get("_ts", 0) > 6 * 3600)]
    if stale:
        with concurrent.futures.ThreadPoolExecutor(workers) as ex:
            futs = {ex.submit(parse_jbgk, c): c for c in stale}
            for f in concurrent.futures.as_completed(futs):
                c = futs[f]
                try:
                    d = f.result()
                    d["_ts"] = dt.datetime.now().timestamp()
                    if len(d) > 3:
                        cache[c] = d
                except Exception as e:
                    cache.setdefault(c, {})["_error"] = f"{type(e).__name__}: {e}"
        json.dump(cache, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return {c: cache.get(c, {}) for c in codes}


# ---------------------------------------------------------------- quotes

def parse_quote_line(line):
    m = re.match(r'v_(\w+)="(.*)"', line.strip().rstrip(";"))
    if not m:
        return None
    f = m.group(2).split("~")
    if len(f) < 40:
        return None

    def num(i, scale=1.0):
        try:
            return float(f[i]) / scale
        except (ValueError, IndexError):
            return None

    return {
        "market_code": m.group(1), "name": f[1], "code": f[2],
        "price": num(3), "prev_close": num(4), "open": num(5),
        "volume_hand": num(6), "ts": f[30] if len(f) > 30 else None,
        "chg": num(31), "chg_pct": num(32), "high": num(33), "low": num(34),
        "amount_wan": num(37), "turnover_pct": num(38),
        "float_cap_yi": num(44), "total_cap_yi": num(45),
        "limit_up": num(47), "limit_down": num(48), "vol_ratio": num(49), "vwap": num(51),
        "raw_fields": len(f),
    }


def fetch_quotes(codes):
    if not codes:
        return {}
    q = ",".join(market_of(c) + c for c in codes)
    txt = http(TXQ_URL.format(q=q), timeout=20, enc="gbk")
    out = {}
    for line in txt.split(";"):
        if "=" not in line:
            continue
        d = parse_quote_line(line)
        if d and d.get("code"):
            out[d["code"]] = d
    return out


# ---------------------------------------------------------------- nav

LSJZ_URL = "https://api.fund.eastmoney.com/f10/lsjz?fundCode={code}&pageIndex=1&pageSize={n}"


def fetch_nav_one(code, n=2):
    t = http(LSJZ_URL.format(code=code, n=n), headers={"Referer": "https://fundf10.eastmoney.com/"}, timeout=20)
    d = json.loads(t)
    rows = ((d.get("Data") or {}).get("LSJZList") or [])
    if not rows:
        return {"has_nav": False, "error": (d.get("ErrMsg") or "净值列表为空（通常=尚未成立）")}
    r = rows[0]
    return {"has_nav": True, "nav_date": r.get("FSRQ"), "nav": float(r["DWJZ"]) if r.get("DWJZ") else None,
            "nav_cum": float(r["LJJZ"]) if r.get("LJJZ") else None,
            "nav_chg_pct": float(r["JZZZL"]) if r.get("JZZZL") else None,
            "trade_state": f"{r.get('SGZT') or ''}/{r.get('SHZT') or ''}".strip("/"),
            "recent": [{"date": x.get("FSRQ"), "nav": x.get("DWJZ"), "chg_pct": x.get("JZZZL")} for x in rows],
            "source": LSJZ_URL.format(code=code, n=n)}


def fetch_nav(codes, workers=6):
    out = {}
    if not codes:
        return out
    with concurrent.futures.ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(fetch_nav_one, c): c for c in codes}
        for f in concurrent.futures.as_completed(futs):
            c = futs[f]
            try:
                out[c] = f.result()
            except Exception as e:
                out[c] = {"has_nav": False, "error": f"{type(e).__name__}: {e}"}
    return out


# ---------------------------------------------------------------- holdings (PCF)

def fetch_holdings(codes, date=None):
    """每日持仓：上市后从交易所 PCF 取；未上市/无源时返回带原因的占位。"""
    from pcf import fetch_pcf  # 独立模块，便于单点替换数据源
    res = {}
    for c in codes:
        try:
            res[c] = fetch_pcf(c, date=date)
        except Exception as e:
            res[c] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    return res


# ---------------------------------------------------------------- assembly

def lifecycle_state(b, q):
    """按 发行日期/成立日期/行情 判断 募集期→已成立→已上市"""
    inc = (b.get("inception") or "").strip()
    has_inception = bool(re.match(r"\d{4}", inc))
    price = (q or {}).get("price") or 0
    listed = bool(price and price > 0)
    if listed:
        return "已上市"
    if has_inception:
        return "已成立待上市"
    if (b.get("issue_date") or "").strip():
        return "募集期"
    return "未知"


def build_all(refresh=False, date=None):
    now = dt.datetime.now(CST)
    codes_names = discover_codes(refresh=refresh)
    codes = [c for c, _n, _t in codes_names]
    name_by_code = {c: n for c, n, _t in codes_names}
    basics = load_basics(codes, refresh=refresh)
    quotes = fetch_quotes(codes)
    navs = fetch_nav(codes)
    products = []
    for c in codes:
        b = dict(basics.get(c) or {})
        q = quotes.get(c)
        products.append({
            "code": c, "name": b.get("short_name") or name_by_code.get(c), "market": market_of(c),
            "batch": batch_of(c),
            "manager": b.get("manager"), "managers": b.get("managers"),
            "issue_date": b.get("issue_date"), "inception": b.get("inception"),
            "aum": b.get("aum"), "shares": b.get("shares"),
            "mgmt_fee": b.get("mgmt_fee"), "custody_fee": b.get("custody_fee"),
            "benchmark": b.get("benchmark"), "tracking": b.get("tracking"),
            "state": lifecycle_state(b, q), "quote": q, "nav": navs.get(c),
            "basics_error": b.get("_error"),
        })
    by_state = {}
    for p in products:
        by_state[p["state"]] = by_state.get(p["state"], 0) + 1
    listed = [p for p in products if p["state"] == "已上市"]
    out = {
        "ok": True, "generated_at": now.isoformat(timespec="seconds"), "date": (date or now.date().isoformat()),
        "count": len(products), "by_state": by_state,
        "listed_n": len(listed), "quoted_n": sum(1 for p in products if p.get("quote")),
        "with_nav_n": sum(1 for p in products if (p.get("nav") or {}).get("has_nav")),
        "products": products,
        "sources": [FUNDCODE_URL, JBGK_URL.format(code="<code>"), TXQ_URL.format(q="<codes>"),
                    LSJZ_URL.format(code="<code>", n="<n>")],
        "boundary": "名单与基本面来自天天基金，行情来自腾讯行情，净值为东财历史净值；未上市产品无价格，PCF/持仓仅上市后有",
    }
    return out


# ---------------------------------------------------------------- CLI

def emit(obj, as_json, lines=None):
    if as_json:
        print(json.dumps(obj, ensure_ascii=False, indent=1))
    else:
        for l in (lines or []):
            print(l)


def main():
    ap = argparse.ArgumentParser(description="主动ETF 18 只监测")
    ap.add_argument("cmd", choices=["roster", "quotes", "holdings", "all", "debug"])
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--date", default=None, help="业务日期 YYYY-MM-DD（持仓/行情参考日）")
    ap.add_argument("--refresh", action="store_true", help="忽略缓存重新取数")
    a = ap.parse_args()
    try:
        if a.cmd == "debug":
            codes = [c for c, _n, _t in discover_codes(refresh=a.refresh)]
            q = fetch_quotes(codes[:1])
            c = codes[0]
            txt = http(TXQ_URL.format(q=market_of(c) + c), timeout=20, enc="gbk")
            raw = txt.split('"')[1].split("~")
            for i, v in enumerate(raw):
                print(f"  [{i:2}] {v!r}")
            return
        if a.cmd == "roster":
            codes_names = discover_codes(refresh=a.refresh)
            basics = load_basics([c for c, _n, _t in codes_names], refresh=a.refresh)
            rows = []
            for c, n, _t in codes_names:
                b = basics.get(c) or {}
                rows.append({"code": c, "name": b.get("short_name") or n, "market": market_of(c),
                             "batch": batch_of(c),
                             "manager": b.get("manager"), "issue_date": b.get("issue_date"),
                             "inception": b.get("inception"), "aum": b.get("aum"),
                             "managers": b.get("managers"), "mgmt_fee": b.get("mgmt_fee"),
                             "benchmark": b.get("benchmark"), "error": b.get("_error")})
            obj = {"ok": True, "count": len(rows), "products": rows}
            lines = [f"{r['code']} {r['name']} | {r['manager']} | 发行 {r['issue_date']} | 成立 {r['inception']}"
                     for r in rows]
            emit(obj, a.json, lines)
        elif a.cmd == "quotes":
            codes = [c for c, _n, _t in discover_codes()]
            qs = fetch_quotes(codes)
            listed = {c: q for c, q in qs.items() if (q.get("price") or 0) > 0}
            obj = {"ok": True, "count": len(qs), "listed": len(listed), "quotes": qs}
            lines = [f"{c} {q['name']} 价 {q['price']} 涨跌 {q['chg_pct']}% 额 {q['amount_wan']}万"
                     for c, q in qs.items()]
            emit(obj, a.json, lines)
        elif a.cmd == "holdings":
            codes = [c for c, _n, _t in discover_codes()]
            h = fetch_holdings(codes, date=a.date)
            ok = sum(1 for v in h.values() if v.get("ok"))
            obj = {"ok": ok > 0, "count": len(h), "with_data": ok, "holdings": h}
            emit(obj, a.json, [f"{c}: {'OK' if v.get('ok') else v.get('error')}" for c, v in h.items()])
            if ok == 0:
                sys.exit(2)
        else:
            obj = build_all(refresh=a.refresh, date=a.date)
            emit(obj, a.json, [
                f"主动ETF 共 {obj['count']} 只 | 状态分布 {obj['by_state']} | 有行情 {obj['quoted_n']}",
            ])
    except urllib.error.URLError as e:
        die(f"网络请求失败: {e}")
    except Exception as e:
        die(f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
