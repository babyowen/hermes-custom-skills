---
name: a-stock-closing-analysis
display_name: A股收盘日报
title: A股收盘日报分析
description: 每个交易日 16:00 生成 A股收盘日报。跑 closing_report.py 取妙想数据，再用零配额免费源（新浪/东财/腾讯）逐项核验并修正脚本的四类已知缺陷（榜单静默回退、市盈/市值取行错误、旧闻冒充今日、缺成交额与涨跌家数行），最后出紧凑文字版日报。触发词：A股收盘日报、收盘复盘、今日盘面、大盘收盘分析。
author: Hermes
version: 1.5.0
required_env_vars:
  - MX_APIKEY
credentials:
  - type: api_key
    name: MX_APIKEY
    description: 东方财富妙想 API Key
---

# A股收盘日报技能

## 概述

每个交易日收盘后生成一份 A股综合日报。

**核心原则：不堆数据，讲人话。** 目标是让普通人：一眼看懂今天市场发生了什么、看到涨跌分布和资金聚集方向、注意到值得关注的异动和新闻、得到一个情绪判断。

**脚本只负责取数，日报的准确性由第 3 步的核验决定。** 脚本没有告警机制，任何一次接口失败都会静默显示数日前数据，因此每次都必须走完核验清单。

## 每日交付流程

| Step | 动作 | 输入 → 输出 |
|:--:|:--|:--|
| 1 | 交易日判断（脚本内置 `is_trading_day()`，周末/节假日直接退出） | — |
| 2 | 跑脚本，**把脚本原始输出另存为 `reports/closing_{date}.raw_script.md`** | mx 缓存 → 原始草稿 |
| 3 | 按「核验清单」六项逐项核验，与原始草稿对照（这一步不能省） | 免费源 → 差异清单 |
| 4 | 改错、补回脚本缺的行（成交额、涨跌家数），情绪标签按核后家数重算 | 差异清单 → 最终数字 |
| 5 | 按「输出格式」写正式报告 → `reports/closing_{date}.md` | 最终报告 |
| 6 | 交付：最终报告正文就是回复正文，系统投递一次，不要再额外用 lark-cli 自推 | — |
| 7 | 若当日出现**新形态**缺陷：明细追加到 `references/incident-log.md`，**不要写进 SKILL.md** | — |

## 核验清单（零配额免费源）

脚本的四类缺陷每天都会出现，六项核验每次全跑，约 30 秒。

> 接口编码：**新浪、腾讯是 GBK**，东财是 UTF-8。手跑时 `curl -s --max-time 25 -A "Mozilla/5.0" <url> | iconv -f gbk -t utf-8`；python 里先拿 bytes 再 `decode('gbk', errors='replace')`（用 `text=True` 直接抓会抛 UnicodeDecodeError）。所有接口都要带 UA，否则可能被拒。

| # | 核验项 | 免费源与命令 | 判据 |
|:--:|:--|:--|:--|
| 1 | **各榜单是否回退**（涨幅/跌幅/换手/涨停/跌停/涨>5%/跌>5%） | 读文件 **mtime** 或 `_raw.json` 的字段键 `{2026-11-17}`；⚠️ **CSV 表头日期是脚本套的当日模板，回退时照样写今天，不可信** | 非当日即回退，必须换源或重取；**涨榜与跌榜常同时回退**（配额耗尽时脚本最后两个调用一起失败），两榜都要查 |
| 2 | **跌幅榜**（回退最频繁，脚本最后一调用必失败） | `https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData?page=1&num=10&sort=changepercent&asc=1&node=hs_a`（gbk，带 UA） | 新浪 `asc=1` 前五为真值；东财 `push2/api/qt/clist/get?...fid=f3&po=0` 可互校 |
| 3 | **涨停/跌停家数** | `https://push2ex.eastmoney.com/getTopicZTPool?ut=7eea3edcaed734bea9cbfc24409ed989&dpt=wz.ztzt&Pageindex=0&pagesize=300&sort=fbt:asc&date=YYYYMMDD`（DT 池同路径 `getTopicDTPool`） | `data.qdate` 必须等于当日；`data.tc`=家数。**DT 池带 `sort=fbt:*` 只回 tc、pool 为空，完全不带 sort 直接空响应**——DT 池必须写 `sort=fund:asc`（或 `sort=zdp:asc`）才拿到明细；ZT 池用 `sort=fbt:asc` 正常 |
| 4 | **5 个指数点位/涨跌幅** | `https://qt.gtimg.cn/q=sh000001,sz399001,sz399006,sh000688,sh000300`（gbk，f3=价 f32=涨跌幅 f4=昨收） | 5 个逐个比；f4 等于昨日收盘即说明该指数回退了 |
| 5 | **成交额与涨跌家数**（脚本不产出这两行） | `https://push2delay.eastmoney.com/api/qt/ulist.np/get?fltt=2&secids=1.000001,0.399001,0.899050&fields=f2,f3,f6,f104,f105,f106` | f6=成交额（沪深相加，北交所另计）、f104/f105/f106=涨/跌/平（**三个 secid 缺一不可**，漏 0.899050 就出不了三市口径）。**自己算的报「三市口径」**（沪深 ulist 相加＋北交所，11/17＝1,346:4,162）；媒体多用「沪深两市」口径（同日 1,326:4,119），**引用媒体数字必须标注口径，两者不得混用或错标来源**。⚠️ ulist 漏掉停牌/退市/无行情股（11/18 比真值少约 280 只），**必须与媒体标题互校**：11/20 ulist 三市 317:5,300 ↔ 深圳商报「300多只上涨、5200多只下跌」、韭研公社「涨313、跌5236」→ 同量级即可用；相差一个量级则不采信 |
| 6 | **市盈最低 / 市值最小** | 妙想 CSV 按列排序取极值，或腾讯 `qt.gtimg.cn` 的 f39=PE_TTM、f45=总市值 | PE 用 **TTM** 升序取最小（`PE_D` 是动态PE，会错乱）；市值用**总市值升序**，过滤 `总市值=0.00`（未上市/无行情）与退市股；**市值最小按查询定义排除 ST**（11/17 排除 ST 后为恒合股份 5.65亿；含 ST 则 *ST卓然 0.93亿，两种口径必须写明用哪种） |

**第六项的脚本写法与正确写法：**

```python
# ❌ 脚本现状：市盈取列表首个 PE>0 行、市值取列表末行 —— 两者都不是真极值
# ✅ 正确：对 fulllist 排序取极值，并过滤无效行
valid = [x for x in rows if float(_val(x,'PETTM') or 0) > 0 and '退' not in _name(x)]
pe_min = min(valid, key=lambda x: float(_val(x,'PETTM')))      # 传 PETTM，不要传 PE_TTM
valid_cap = [x for x in rows if float(str(_val(x,'TOAL_MARKET_VALUE') or 0)) > 0]
cap_min = min(valid_cap, key=lambda x: float(_val(x,'TOAL_MARKET_VALUE')))
```

**新闻类（要闻/特别关注）核验：** 读 mx-search JSON 每条的 `date` 字段，非当日即旧闻。固定查询词返回的常是 5–8 月旧闻，改用**日期锚定查询**：

- `11月17日A股收盘 涨停复盘 <当日主线板块> <当日龙头股> 股价创历史新高`
- `11月17日A股股价创历史新高个股 创上市新高 新股上市首日 涨幅 中签收益`（当日有新股时必用）

取不到当日新闻就整块省略，不要拿旧闻凑数。mx-search 与 xuangu 配额分开计，xuangu 用满 10 次后 mx-search 仍可调。

**新闻取不到时的兜底顺序**：日期锚定 mx-search → `web_search`（逐条核对标题/正文日期必须是当日）→ 整块省略并在报告里注明「今日未取到可核验新闻」。DuckDuckGo 不是有效兜底（中文结果质量差、常返回字母「A」类垃圾），只在脚本内部作最后回退。

## 输出格式（用户硬性偏好，不要改）

- 版面**清爽紧凑**，拒绝大段文字和冗余装饰
- 每个区块一个**图标前缀**（图标表见 `references/report-styles.md`）
- 数据用**竖线 `｜`** 分隔，一行展示多个条目；不开新行、不用列表符号
- 涨跌幅统一 `+/-X.XX%`
- 大盘指数两行排列（每行 2–3 个）
- 极值变化用 `←新入榜: XX` 标注，不单独拆行
- 要闻用 `📰 标题（来源）`，不加多余装饰
- 盘后小结 1–2 句，带 `📝` / `⚠️`
- **拒绝 Markdown 表格、拒绝长段落**（飞书表格渲染不可控）
- 交付时若改过脚本数据，末尾用一行 `⚠️` 说明改了什么

## 模块结构（实际产出）

| Step | 模块 | 数据源 |
|:--:|:--|:--|
| 1 | 大盘指数 + 涨跌分布 | mx-data + mx-xuangu |
| 2 | 涨停聚焦 + 资金聚焦 | mx-xuangu |
| 3 | 异动扫描（涨跌幅/换手/量能 TOP5 + 市值/市盈极值） | mx-xuangu + 极端值缓存 |
| 4 | 特别关注（新高/新股/创纪录） | mx-search |
| 5 | 其他要闻 | mx-search |
| 6 | 盘后小结（情绪判断 + 明日关注） | 模板 |

> 板块热力图、北向资金/两融/龙虎榜、指数估值体检、异常信号检测依赖 lixinger（付费），**当前不产出，也不要去调**。`references/report-workflow.md` 里这几节是历史设计稿，不属现行交付范围。

## 依赖

- `mx-data` 行情、`mx-xuangu` 条件选股、`mx-search` 资讯（环境变量 `MX_APIKEY` 已配置）
- 免费核验源：新浪 `vip.stock.finance.sina.com.cn`、东财 `push2delay/push2ex.eastmoney.com`、腾讯 `qt.gtimg.cn`（全部零配额）

## API JSON 解析路径（与官方文档不同）

- `mx-data` → `data.data.searchDataResultDTO.dataTableDTOList`；涨跌幅字段名是 **「最新涨跌幅」**（键 `ZDF_f3_C_3`），收盘价键是数字 ID
- `mx-xuangu` → `data.data.allResults.result.dataList`，总数 `.total`
- `mx-search` → `data.data.llmSearchResponse.data`（`title`/`content`/`date`/`source`/`jumpUrl`）

## 使用方式

```bash
~/.hermes/hermes-agent/venv/bin/python3 \
  ~/.hermes/skills/a-stock-closing-analysis/scripts/closing_report.py
```

**定时**：cron `0ecce809a17b`，交易日 16:00（`0 16 * * 1-5`）。

## 数据文件

- `~/.hermes/cache/a-stock-closing/reports/closing_{date}.md` — 正式报告
- `~/.hermes/cache/a-stock-closing/reports/closing_{date}.raw_script.md` — 脚本原始输出（核验对照用）
- `~/.hermes/cache/a-stock-closing/_extremes.json` — 极端值缓存（次日 `←新入榜` 对比用；榜单回退时它也会被污染，回退日不要信这个标注）

## 已知陷阱

### A. 榜单/指数静默回退（每天都发生）

`run_mx()` 不看返回码，`_find_json()` 在拿不到新文件时**返回最旧的文件且不告警**，于是报告显示数日前数据、脚本 exit 0。累计已 46 次，跌幅榜几乎每个交易日都回退（2026-11-05 那一组连显 12 个交易日）。

**识别**：核 `_raw.json` 字段键日期或文件 mtime（**别信 CSV 表头**，回退文件的表头仍是当日）。
**看哪些榜**：跌幅榜几乎每天回退，但**涨幅榜也会回退到前一交易日**，且两个「最大/最小」榜会在配额耗尽时**一起回退** —— 每次 7 个榜单逐一看，不能只看跌幅榜。
**处置**：该榜单换免费源（跌幅榜 → 新浪 `asc=1`；涨幅榜 → 新浪 `asc=0`，两榜都用腾讯 f32 逐只复核，注意 20CM 股取整后可为 `+20.05%`；家数 → 东财 ZT/DT 池；指数 → 腾讯 f32/f4；成交额与家数 → 东财 ulist）。

### B. 市盈/市值取行错误

见「核验清单」第 6 项。`PE_D`（动态PE）与 `PETTM` 是两列，按 `PE_D` 排序结果完全错乱。

### C. 旧闻冒充今日

见「核验清单」新闻类。固定查询词会返回 4–10 月旧闻；必要时改用日期锚定查询。

**同日盘前稿＝昨日复盘（易漏判）**：`date` 字段是当天、但发布时间 07:00–09:00 的稿件（券商晨报、赢家日报、金融工程日报、`A股市场三大指数高开低走…`）写的都是**前一交易日**，不能当今日要闻。**新闻除了核日期，还要核发布时间 ≥15:00**；脚本固定查询每天约只有 3–4 条是收盘后的真当日稿。

### D. mx-xuangu 字段键含日期后缀 — 禁止硬编码

键形如 `010000_TRADING_VOLUMES<70>{2026-11-17}`。用子串模糊匹配，不要写死日期：

```python
def _val(item, *ks):
    for k in ks:                       # 精确匹配优先
        v = item.get(k)
        if v not in (None, ''): return v
    for k in ks:                       # 子串回退
        for ik, iv in item.items():
            if k in ik and iv not in (None, ''): return iv
    return ''
# 调用：_val(item,'TRADING_VOLUMES','AMOUNT')、_val(item,'PETTM')
```

### E. 妙想账户休眠——配额 10 次/天（状态码 113）

脚本有 11 个 xuangu 查询、日报本身要 11 次，**第 11 个（跌幅榜）必然失败**。激活方式见 `references/mx-quota.md`；未激活期间就按核验清单用免费源补。

### F. 脚本不产出成交额与涨跌家数两行

情绪标签由涨停/跌停家数算，家数一旦回退标签就会反向（如 33:63 被判为「多空均衡」）。拿到核验后的家数再下标签。

### G. 东财接口时好时坏

`push2` / `push2delay` / `push2ex` 会出现整天 502 或空响应。备用顺序：东财 → 新浪 → 腾讯；新浪 `hq.sinajs.cn` 也出现过 403。新浪全市场分页接口按 `changepercent` 二分定位涨跌分界页可算家数（`node=hs_a` 含北交所，平盘股跨页不稳）。

**`clist` 按 `f3` 二分数家数不可单独采信**：`f3="-"` 的停牌/退市/无行情行都排在中性档（边界前），二分得到的「最后一个 `f3≥0`」是「上涨＋平盘＋无行情」三者之和。11/20 沪深二分得 668，真值仅约 301（深圳商报「300多只上涨」、韭研「涨313」）——**虚高 2 倍以上**。要数家数就把边界附近逐行拉回来扣掉 `f3="-"` 与 `f3=0.00` 的行，或直接用列表第 5 项的 ulist；`f3` 排序当且仅当边界附近明细已核对时才能当家数用。

### H. hermes 升级（uv 重建 venv）后丢第三方依赖

症状：某区块数值与昨日完全一致 + `~/.hermes/cache/mx_data/output/` 下无当日新文件。修复：

```bash
uv pip install --python ~/.hermes/hermes-agent/venv/bin/python3 duckduckgo_search pandas openpyxl
```

### I. mx-search 超时会回退 DuckDuckGo，返回垃圾条目

腾讯云上 DDG 中文结果质量极差（曾返回 `A - Wikipedia`）。脚本已有 `_is_garbage_title()` 过滤 + 1 次重试；若整块过滤后为空，就整块隐藏，不要手工塞条目。

## 反例黑名单

| 不要做 | 为什么 |
|:--|:--|
| 直接把脚本输出当日报交付 | 四类缺陷每天出现，交付即错 |
| 六项核验没走完就往飞书推 | 回退数据一推送就是错报，事后才发现已来不及 |
| 用 `PE_D` 排序说「市盈最低」 | 动态PE 口径，金科股份 PE_D 308 而 TTM 0.23 |
| 市值最小取列表末行 | 列表按总市值升序，末行是最大的那档，不是最小 |
| 拿 4–10 月的新闻当「今日特别关注」 | 用户会立刻发现，且旧闻常含已过时的股价 |
| 重跑脚本指望它自己修好 | 配额耗尽，重跑只会再回退一次 |
| 把当日事故明细写进 SKILL.md | 正文只放规则，明细进 `references/incident-log.md` |
| 为「完整」去调 lixinger | 付费且未接入，调不通也拿不到数据 |

## 逐日事故明细

每日的缺陷组合、真值基线、当日可用的免费接口与查询模板全部记在 `references/incident-log.md`（当前 43 次）。需要历史基线或某天接口全挂时的替代链路时去那里查。

- `references/incident-log.md` — 逐日事故与真值基线（体积大，只在需要时读）
- `references/report-styles.md` — 图标表与历史版式样例（图标表有效，样例含未实现的板块热力/聪明钱/估值章节，仅作样式参考）
- `references/mx-quota.md` — 妙想配额与激活
- `references/search-cost-optimization.md` — 搜索成本控制
