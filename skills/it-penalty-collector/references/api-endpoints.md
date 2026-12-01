# 官方接口清单（ITPenaltyWiki A 线）

全部为静态 JSON / 静态 HTML，**无需 Key、无需浏览器、无配额**。UA 用普通浏览器串即可。

## 一、金融监管总局（www.nfra.gov.cn）

基址：`https://www.nfra.gov.cn/cn/static/data`

### 1. 站点→处罚栏目发现

```
GET {base}/item/getOrgWebItemList/data_orgname=<省拼音>.json
```
返回该省局整站菜单树，递归找 `itemName` 含「行政处罚」的 `itemId`。

省拼音清单（36 个，全部实测可用）：
`beijing tianjin hebei shanxi neimenggu liaoning jilin heilongjiang shanghai jiangsu zhejiang anhui fujian jiangxi shandong henan hubei hunan guangdong guangxi hainan chongqing sichuan guizhou yunnan xizang shaanxi gansu qinghai ningxia xinjiang dalian ningbo xiamen qingdao shenzhen`

### 2. 栏目名反查（用于找全「本级/分局本级」子栏目）

```
GET {base}/item/getItemNameById/data_itemId=<id>.json
```
菜单树里通常只暴露「行政处罚」父栏目；「监管局本级行政处罚」「监管分局本级行政处罚」两个子栏目**历史更深**
（父栏目 54 期只覆盖 6 个月，本级子栏目 54 期能覆盖 15 个月），要按 `base_id ± 45` 扫出来。

实测（江苏 base=1241）：1241 行政处罚 / 1261 监管局本级 / 1262 监管分局本级 / 1274 行政处罚（重复栏目）。

**注意 itemId 全局共享**：不同省局的菜单会互相暴露对方的栏目 id，所以 36 个站点扫出来的栏目要**全局去重**再抓，
不要按站点循环（否则同一文档抓多次，且 station 标签会错）。实测去重后 108 个栏目。

### 3. 文档列表（每个栏目最多 3 页）

```
GET {base}/DocInfo/getDocInfoListByItemId/data_itemId=<id>,pageIndex=<1..3>,pageSize=18.json
```
- 返回 `{rptCode, msg, data:{total, rows:[{docId, docTitle, publishDate, ...}]}}`
- **pageIndex≥4 返回 404；pageSize 改成 60/100/200 同样 404** —— 硬上限 54 期/栏目
- `total` 字段是栏目历史总期数（如江苏本级 1389），但翻不到，别被它误导

### 4. 文档详情（正文）

```
GET {base}/DocInfo/SelectByDocId/data_docId=<docId>.json
```
- 有用字段：`docTitle / docSubtitle / publishDate / docSource（省局名，用作 station）/ docClob（正文 HTML）`
- `docClob` 里是标准表格，列头固定：**当事人名称 / 行政处罚决定书文号 / 主要违法违规行为 / 行政处罚内容 / 作出决定机关**
- 详情页 HTML（`ItemDetail.html?docId=`）是 Vue 模板，`web_extract`/curl 都只有 `{{data.xxx}}` 占位，**必须走这个 JSON**

### 5. 无效路径（别再试）

`SelectDocByItemId`、`SelectByItemId`、`SelectDocByItemPId`、`getDocInfoListByItemId` 带 `&` 拼参、
`/branch/<省>/cbircweb/...` —— 全部 404。参数一律用**逗号**拼接：`data_itemId=1241,pageIndex=1,pageSize=18.json`。

## 二、人民银行总行（www.pbc.gov.cn）

```
GET https://www.pbc.gov.cn/zhengwugongkai/4081330/4081344/4081407/4081705/index.html
```
- 静态 HTML，列表项格式：`<a href="/…/<时间戳id>/index.html" title="银罚决字〔2026〕68-70号">…</a><span class="date">2026-10-16</span>`
- 单页 20 期，覆盖约 11 个月；**`index_1.html`/`index_2.html`/`?page=2` 全部 404**，翻页拿不到——总行 12 个月基本够用
- 详情页同样是静态 HTML 表格，列头：**序号 / 当事人名称 / 行政处罚决定书文号 / 违法行为类型 / 行政处罚内容 / 作出行政处罚决定机关名称 / 作出行政处罚决定日期 / 公示期限 / 备注**
- `违法行为类型` 是编号列表（1. 2. 3.…），一条罚单常含 10+ 项，**科技条线往往只是其中 1–2 项**
- 责任人会逐个单列，括号里带部门（如「王某（江苏银行股份有限公司信息科技部、大数据部）」），这是科技部门被连带问责的证据来源

## 三、地方金融管理局（未纳入 A 线）

`jsjrb.gov.cn` 等省级地方金融管理局（原地方金融监管局）公开的是**行政批复**（终止小贷公司经营资格）、
「双随机、一公开」抽查通报，**没有统一的处罚公示栏目**，且监管对象是小贷/担保/保理/租赁等地方金融组织，不是银行分支机构。
→ 走 B 线检索，不作为 A 线采集源。

## 四、探测新接口的通用方法

1. 浏览器打开目标列表页，跑 `performance.getEntriesByType('resource')` 过滤 `static/data`，拿到 XHR 真身
2. 把参数从 `&` 改逗号试：`data_a=1,pageIndex=1.json`
3. 404 的判定看响应体：命中路由但资源不存在返回 `{"rptCode":404,...}`；路由本身不存在返回 nginx/X-WEB 的 404 页
