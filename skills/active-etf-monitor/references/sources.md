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

## 5. 每日持仓（PCF）— ✅ 沪深两所均实测打通（2026-10-26）
实现见 `scripts/pcf.py`：`python3 pcf.py 510300 159915` / `--json`。
职责分工：**PCF 是服务一级申赎的篮子文件（含现金替代标志/保证金率/替代金额），≠ 基金完整资产明细** → 报告一律写「申购赎回清单（PCF）口径」。

### 5.1 上交所（沪 5xxxxx，含 581000–581090）
```
篮子：https://query.sse.com.cn/commonQuery.do?sqlId=COMMON_SSE_CP_JJLB_ETFJJGK_GGSGSHQD_COMPONENT_C&FUNDID2=<code>&isPagination=false
基本信息：同域 sqlId=COMMON_SSE_CP_JJLB_ETFJJGK_GGSGSHQD_JBXX_C（给 TRADING_DAY / RECORD_NUM）
```
- 必需请求头：`Referer: https://www.sse.com.cn/`（缺了直接报 `success:false / System Error`）+ `User-Agent`（缺了超时）。无 cookie。
- 返回 JSON：`result[]`，字段 `INSTRUMENT_ID / INSTRUMENT_NAME / QUANTITY`。
- 实测：510300（300 只，80.7KB，HTTP 200）、588000（50 只）、513100（101 只，含 AAPL 等海外标的，`INSTRUMENT_ID` 为字母代码）。
- ⚠️ **接口忽略一切日期参数，只返回最新一个交易日** → 沪市必须**每交易日抓一次并落盘**，否则历史永久丢失（脚本已自动归档到 `~/.hermes/cache/active-etf/pcf/<code>/<交易日>.json`）。
- ⚠️ `query.sse.com.cn` 偶发 read timeout（HTTP 000）→ 脚本内置 3 次重试 + 60s 超时。

### 5.2 深交所（深 15xxxx，含 158900–158909）
```
列表：http://www.szse.cn/api/report/ShowReport/data?SHOWTYPE=JSON&CATALOGID=sgshqd&txtJCorDH=<code>&txtStart=YYYY-MM-DD&txtEnd=YYYY-MM-DD
文件：http://reportdocs.static.szse.cn/files/text/etf/ETF<code><YYYYMMDD>.txt   （路径取自列表里的 encode-open=）
```
- URL **必须带 `/data`**（缺了返回 50x 维护页）；`txtStart` 必填；`sgshqd` 是「申购赎回清单」的别名。只需 `User-Agent`，无 cookie，http/https 都通。
- 文件编码 **GBK**（`Content-Type: text/plain; charset=GBK`），定宽文本，`组合信息内容` 段列序：证券代码｜证券简称｜股份数量｜现金替代标志｜申购/赎回保证金率｜申购/赎回替代金额｜挂牌市场｜映射代码｜是否实物对价申赎；数量含千分位逗号。
- 解析正则：`re.match(r"\s*([0-9A-Z]{1,8})\s+(\S.*?)\s{2,}([\d,]+)\s", line)`
- 实测：159915（100 只，25.5KB，GBK 解码后标题 `创业板ETF易方达申购赎回清单 ( 2026-10-26 )`）；**可按日回补历史**（20261022/20261023 等可取）。

### 5.3 权重与变动
- 权重 = 数量 × 成分股最新价 ÷ 合计（价格取自腾讯行情批量接口，脚本按 60 只一批分片）；取不到价时回退「数量占比」并在输出里标 `weight_basis=qty_share`。
- 与**上一份不同交易日快照**对比，输出 `added / removed / top_weight_changes`（权重变动阈值 0.3 个百分点）。
- 实测前十权重：510300 = 22.8%（贵州茅台 3.69%）、159915 = 50.8%、588000 = 56.1% —— 量级合理。

### 5.4 未上市产品的正常态
沪深接口都返回空（沪 `result=[]`、深 `recordcount=0`）→ 脚本判「篮子为空＝未上市/当日无披露」，这是**正常态不是故障**，简报里不告警。当前 18 只全部属于这种状态。

### 5.5 其它源（不采用）
集思录 PCF 需登录；东财 push2 本次空返回且无篮子数据；天天基金 `FundArchivesDatas.aspx?type=jjcc` 只有季报前十大（滞后一季度）——**仅可作交叉校验，不能当每日持仓**。


## 6. 新闻/关注点
不用脚本，由 agent 用 `web_search` + `web_extract` 现取（3–5 条查询、点进去读 2–3 篇全文）。优先官方公告与权威财经媒体；散户帖不算依据。

## 失效时的备用路径
| 源失效 | 备用 |
|:--|:--|
| 天天基金 f10 改版 | 用 `fundcode_search.js` 的名称 + `http://fund.eastmoney.com/<code>.html` 页面 |
| 腾讯行情不可用 | 东财 `push2.eastmoney.com/api/qt/stock/get?secid=1.581000&fields=…`（本机实测有 302 跳转，需补 header）；新浪 `hq.sinajs.cn` 本机返回 403 |
| 交易所 PCF 取不到 | 在简报写「持仓源受阻」，不猜；或改用产品公告 PDF（官网/巨潮）——需人工确认后再启用 |
