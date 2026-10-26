# 数据源实测记录（2026-10-26 实测，全部免登录免密钥）

主机环境：腾讯云 Ubuntu（中国大陆网络），python3 stdlib 直连即可，**不需要 venv、不需要代理**。

## 1. 名单（18 只的发现）— ✅ 实测可用
```
GET https://fund.eastmoney.com/js/fundcode_search.js
```
3.2 MB JS 数组（`var r = [["000001","HXCZHH","华夏成长混合","混合型-灵活","…"], …]`），全库约 2.8 万只基金。
筛法：`"主动" in 名称 and "ETF" in 名称` → 当前恰好 18 条 = 首批 18 只主动 ETF。
**注意**：这是「名称筛法」，后续批次（第 2、3 批）上市后也会命中 → 报告要区分「首批 18 只」与「后续批次 N 只」。

## 2. 基本面/生命周期 — ✅ 实测可用
```
GET https://fundf10.eastmoney.com/jbgk_<code>.html      # 基本概况
```
HTML 里的键值对，脚本把它转成纯文本后按标签切片，取到：基金全称、发行日期、**成立日期/规模**、净资产规模、份额规模、管理人、托管人、基金经理、管理/托管费率、业绩比较基准、跟踪标的。
- 募集期产品的字段值是 `发行日期 2026年10月23日` + `成立日期/规模 / --` + `净资产规模 ---` → **这就是「尚未成立」的判据**。
- 该页偶发返回不完整（并发/限速）→ 脚本内置 3 次重试（实测建信 158909 首轮空、重试后正常）。

## 3. 场内行情 — ✅ 实测可用
```
GET https://qt.gtimg.cn/q=sz158900,sh581000,...      # 需按 GBK 解码
```
`v_sz158900="51~均衡主动ETF南方~158900~0.000~…"` 以 `~` 分隔。脚本用到字段位：
`[1]名称 [2]代码 [3]价 [4]昨收 [5]今开 [6]成交量(手) [30]时间戳 [31]涨跌 [32]涨跌% [33]最高 [34]最低 [37]成交额(万) [38]换手率 [44]流通市值(亿) [45]总市值(亿) [47]涨停 [48]跌停 [49]量比 [51]均价`
- **未上市产品**：腾讯已收录代码与名称，但价格/成交量全为 `0.000/0`、`[38]` 为空 → 脚本按 `price>0` 判「已上市」。
- 沪市代码前缀 `sh`（58xxxx）、深市 `sz`（158xxx/15xxxx）。

## 4. 净值 — ✅ 实测可用
```
GET https://api.fund.eastmoney.com/f10/lsjz?fundCode=<code>&pageIndex=1&pageSize=<n>
    Referer: https://fundf10.eastmoney.com/
```
返回 `{"Data":{"LSJZList":[{"FSRQ":"2026-10-23","DWJZ":"4.1811","LJJZ":"1.8774","JZZZL":"1.75","SGZT":"场内买入","SHZT":"场内卖出",…}]}}`（用 510300 验证）。
未成立产品返回空列表 + `TotalCount: 0` → 脚本判 `has_nav=false`（这是正常态，不是故障）。

## 5. 每日持仓（PCF）— 待上市后启用
- 制度：主动 ETF 每交易日**上午 8:30** 披露申赎清单（PCF），清单基于真实组合编制，含证券代码+数量（+现金替代/现金差额），**不等于完整持仓**。
- 取数链接：上交所「ETF公告申购赎回清单」`https://www.sse.com.cn/disclosure/fund/etflist/`（详情页形如 `…/detail.shtml?etfClass=33&fundid=510300&tradingday=20261024`，前端 JS 渲染）；深交所「申购赎回清单」`http://www.szse.cn/disclosure/fund/currency/index.html?txtJCorDH=159915`（ETF 列表接口 `http://www.szse.cn/api/report/ShowReport?SHOWTYPE=JSON&CATALOGID=1945&txtQueryKeyAndJC=<code>` 已验证可返回并给出 PCF 链接）。
- **18 只目前全部未上市 → 没有任何 PCF 可取**（不是接口问题）。实施方案见 `scripts/pcf.py` 与本节更新记录。

## 6. 新闻/关注点
不用脚本，由 agent 用 `web_search` + `web_extract` 现取（3–5 条查询、点进去读 2–3 篇全文）。优先官方公告与权威财经媒体；散户帖不算依据。

## 失效时的备用路径
| 源失效 | 备用 |
|:--|:--|
| 天天基金 f10 改版 | 用 `fundcode_search.js` 的名称 + `http://fund.eastmoney.com/<code>.html` 页面 |
| 腾讯行情不可用 | 东财 `push2.eastmoney.com/api/qt/stock/get?secid=1.581000&fields=…`（本机实测有 302 跳转，需补 header）；新浪 `hq.sinajs.cn` 本机返回 403 |
| 交易所 PCF 取不到 | 在简报写「持仓源受阻」，不猜；或改用产品公告 PDF（官网/巨潮）——需人工确认后再启用 |
