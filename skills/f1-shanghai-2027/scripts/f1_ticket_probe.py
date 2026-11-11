#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""F1 2027 上海站票务静默探针 —— 专供 cron `monitor` 使用。

设计约束（改之前务必看懂）：
  1. **输出必须确定性**：cron 每 tick 比对 stdout，相同就跳过、不唤醒 LLM。
     所以这里绝不能出现时间戳、随机数、耗时、抓取次数之类会变的东西。
  2. 只抓最少必要的页面（2 个请求），保持每 tick 的代价接近零。
  3. 状态串宁可粗糙也不要抖动：把多源压成一行稳定 key=value。

输出示例（一行）：
  official=waitlist prices=0 promo=0 f1exp=soldout
开票那一刻会变成：
  official=onsale prices=12 promo=1 f1exp=soldout
→ 与上次不同 → cron 唤醒 agent 出告警。
"""
import gzip
import re
import sys
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36 HermesF1Probe/1.0")
URLS = ("https://ticketing.formula1.com/china/",
        "https://f1experiences.com/zh-CN/2027-chinese-grand-prix/starter")
PRICE_RE = re.compile(r"(?:CN¥|¥|NT\$|TWD|CNY|US\$|€)\s?[\d,]{2,7}")


def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
            return raw.decode("utf-8", "ignore")
    except Exception as e:                                       # noqa: BLE001
        return "ERR:%s" % type(e).__name__


def official_state():
    html = fetch(URLS[0])
    if html.startswith("ERR:"):
        return html, 0, 0
    low = html.lower()
    prices = len(PRICE_RE.findall(html))
    # "开售中的促销/入口"信号：候补消失、出现购买入口
    promo = int(("waitlist" not in low) and
                any(k in low for k in ("buy ticket", "add to cart", "onsale", "on sale")))
    if "sold out" in low:
        status = "soldout"
    elif prices or promo:
        status = "onsale"
    elif "waitlist" in low:
        status = "waitlist"
    else:
        status = "unknown"
    return status, prices, promo


def f1exp_state():
    html = fetch(URLS[1])
    if html.startswith("ERR:"):
        return html
    if "售罄" in html or "sold out" in html.lower():
        return "soldout"
    return "available"


def main():
    status, prices, promo = official_state()
    exp = f1exp_state()
    print("official=%s prices=%d promo=%d f1exp=%s" % (status, prices, promo, exp))
    return 0


if __name__ == "__main__":
    sys.exit(main())
