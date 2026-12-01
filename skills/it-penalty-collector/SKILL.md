---
name: it-penalty-collector
description: Use when 采集银行业科技条线（信息技术条线）监管处罚入库 ITPenaltyWiki——官方处罚公示抓取、打标、案例卡/概念页更新、周报。触发词：科技处罚/ITPenaltyWiki/科技条线罚单/信息科技处罚采集
---

# ITPenaltyWiki 银行科技条线处罚采集

周任务：每周一 **19:00** 自动跑。知识库 `~/ITPenaltyWiki`（GitHub `babyowen/ITPenaltyWiki`，private）。

**一句话定位**：把金融监管总局体系（总局机关 + 36 个省级/计划单列市监管局）和人民银行总行的处罚公示，
经**结构化解析 + 三档打标**落成台账，再由台账生成案例卡、案由概念页和综合分析的银行科技条线处罚知识库。

---

## 执行流程（周一 19:00 自动轮）

### Step 1：增量采集（脚本，几乎不耗 token）

```bash
cd ~/ITPenaltyWiki
python3 scripts/collect.py --incremental --json
```

- 输出 JSON 摘要：`records_new / strong_new / weak_new / ledger_total / strong_list / error_count`。
- **脚本失败才回退人工**：先看 `error_count`；个别站点报错（栏目 404、单文档 fetch 失败）属正常噪声，不要整轮重跑。
- 站点地图缓存在 `data/site_map.json`；若发现某省长期 0 条，再用 `--refresh-sites` 重建（要跑 1 分多钟，非必要不做）。

### Step 2：打标复核（判断型工作，唯一需要读案由的地方）

**弱命中队列已按用户口径停用**：征信/反洗钱/账户/支付清算类不再进报告、不再排队（台账里仍保留 `level=weak` 字段供追溯，`pending_weak.jsonl` 已删除）。

本轮只看两件事：

- 新增强命中里有没有**误判**（业务外包被当科技外包、保险财务造假被当数据问题、阻碍检查被当系统问题）→ 有就按 Step 2b 改规则
- 新增处罚里有没有**高频新表述没被命中**（读新增记录的 `act_raw`）→ 按 Step 2b 处理

### Step 2b：规则维护（发现漏判/误判时）

```bash
# 只改 collect.py 顶部的 STRONG / CATS / NEGATIVE / OUTSOURCE_TECH / OUTSOURCE_BIZ
python3 scripts/collect.py --reclassify    # 不回源重算全量台账，秒级
```
改完必须在报告里写明：改了什么规则、影响多少条、给一条真实样本作证。

### Step 3：B 线·二手解读精读（每次 1–2 篇，纯判断）

`web_search` 找本周/近期**别人总结的经验教训与处罚解读**，精读全文（不是只看摘要）：

- 罚单盘点类：移动支付网（`mpaypass.com.cn`）、21 经济网、安全内参（`secrss.com`）、证券日报/上海证券报
- 咨询机构季度分析：KPMG《金融业监管数据处罚分析》、PwC《银行业金融机构监管处罚及政策动态》
- 律所/协会解读、银行招标与年报里的**整改动作**（如灾备建设、EAST 治理项目采购）

入库判定：**有独创分析框架、一手统计口径或可复用的整改清单**才写入 `wiki/synthesis/`；
只是复述已入库罚单的新闻稿直接排除，并在报告里写排除理由。

### Step 4：生成与更新页面

```bash
python3 scripts/make_pages.py        # 案例卡 + 概念页统计块 + index
python3 scripts/check_refs.py --root wiki   # 幻影引用，必须过
```

- **案例卡**（`wiki/cases/`）由脚本自动生成，机构级强命中才有；新卡片的「该案看点」「对分支机构的可操作提示」两节是占位，**本轮要对新增的重点卡片补写**（分行级、纯科技案由、金额≥100 万优先）。
- **概念页**（`wiki/concepts/`）：`<!-- AUTO:START -->` 之间是脚本重写区，禁手改；人写区（口径/法条/分行视角）可增补，但**法条不准猜文号**，拿不准写"（文号待核实）"。
- **综合页**（`wiki/synthesis/`）：有新判断就新开一页或补一节，不覆盖基线数字页的既有结论。
- `wiki/log.md`：**插入文件第 1 行之前**（最新在前），前缀 `|||||## [YYYY-MM-DD] ...`，从现有首行复制前缀。
- `wiki/index.md`：「最近活动」顶部插 `|||||- [日期] ...`（前缀复制，绝不 dump 该段）＋分类正文节插条目；自检 `grep -c "<slug>" wiki/index.md` ≥ 2。

### Step 5：Git 同步

```bash
cd ~/ITPenaltyWiki && git add -A && git commit -m "ingest(YYYY-MM-DD): ..." && git push
git ls-remote origin refs/heads/main   # 与本地 git rev-parse HEAD 对齐才算成功
```

**空轮（无新处罚）照常 commit + push**（台账、log 仍是有效变更），报告照写，不以 `[SILENT]` 代替。

### Step 6：推送报告（正文即最终回复，不要再自己调 lark-cli）

见下方「报告格式」。

---

## 判据级坑点（都是这个库踩过的）

1. **itemId 是全局共享的**，不是各省独立。在某个省局页面上看到的 `itemId` 可能属于另一个省。所以**不能按站点循环抓**，要先把所有「行政处罚」栏目去重成全局列表（`site_map.json.columns`）再统一抓，文档按 `docId` 去重。
2. **每个栏目只暴露最近 54 期**：`pageIndex≥4` 返回 404，把 `pageSize` 放大同样 404。→ 每周增量绝不漏，但**历史回填深度受限于站点**，别承诺"三年台账"。
3. **详情页 HTML 是 Vue 模板，抓不到正文**；必须走 `DocInfo/SelectByDocId/data_docId=<id>.json`，正文在 `docClob` 字段（HTML 表格）。
4. **省份从文档取，不从栏目取**：用详情 JSON 的 `docSource`（会把 `行政处罚局` 归一成 `总局`、`江苏监管局` 归一成 `江苏`）。
5. **「外包」是最大噪声源**：`劳务外包/外包费/营销外包/催收外包/发卡营销业务违规外包/业务外包` 属业务条线，不算信息科技外包。判定时**先判负再判正**，否则"利息收入中坐支劳务外包费"会被当成科技罚单。
6. **混合案由必须拆子项**：`items` 逐项拆、`hit_items` 只装命中项、`n_hit/n_items` 给浓度。"相关贷款、票据等业务管理不审慎，监管数据报送不合规等"里只有一项是科技。
7. **罚没金额是整条记录总额**，绝不能表述成"因某项科技违规被罚 X 万"。
8. **保险类混在同一个库里**：总局体系银保合并，`inst_type=保险` 的科技处罚留在台账和 CSV，但**不生成案例卡**（主业是银行）。报告里若提到保险样本要标明。
9. **"相关责任人员"合并行 vs 个人行**：人行口径罚单会把每个责任人单列（含部门），总局口径常合并成"XX银行及相关责任人员"。`subject_type` 与 `dept`/`tech_dept` 字段就是为这个准备的——**科技部门人员被连带罚**是本库最有价值的独有观察维度，报告里要单独列。
10. **`doc_no` 常有缺失**：总局汇总表没有文号列。缺就写"未载明"，不要拼。
11. **重分类不要重抓**：`--reclassify` 用 `act_raw` 重算，秒级完成；重抓全量要 3 分钟且有带宽成本。
12. **`write_file` 写 log 会截断**：追加一律 Python `open(path,'a')` 或"读全文再前插"。

---

## 报告格式（飞书投递，文本列表，不用 Markdown 表格）

```
🗂 ITPenaltyWiki 周报｜YYYY-MM-DD

一句话结论：本周新增 X 条，科技条线强命中 Y 条（其中分行级 Z 条），最值得注意的是……

【新增强命中】
• 日期 省局 机构（层级）罚金额｜案由分类
　案由原文：……
（没有就写"本周无新增强命中"）

【本周精读】
• 标题 —— 对库的真实增量一句话（没入库的写排除理由）

【台账现状】
• 累计 X 条 / 强命中 Y 条／覆盖 Z 个辖区

【GitHub】✅ 已推送（commit abc1234）
```

**要求**：结论前置；每条不超过两行；数字必须来自脚本输出，不要手算。

---

## 参考

- `references/api-endpoints.md` —— 官方接口全清单与探测方法（含 36 省局 itemId 发现、PBC 静态页结构）
- `references/classification.md` —— 三档打标规则、真实误判样本与校准记录
- 库内文档：`SCHEMA.md`（页格式/字段/提交纪律）、`wiki/synthesis/penalty-baseline.md`（基线数字与口径边界）
