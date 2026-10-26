#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PCF（申购赎回清单）取数模块 —— 每日持仓的唯一来源。

状态：数据源实测见 references/sources.md。
未上市的产品没有 PCF；已上市产品的取数配方在下方 fetch_pcf 内实现。
"""
import datetime as dt

CST = dt.timezone(dt.timedelta(hours=8))


def fetch_pcf(code, date=None):
    """返回 {ok, code, date, source, holdings:[{code,name,qty,weight}], error}。"""
    return {"ok": False, "code": code, "date": date,
            "error": "PCF 源尚未接通（见 references/sources.md），上市后按该文件配方实现"}
