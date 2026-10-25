#!/usr/bin/env python3
"""豆瓣探索接口扫描 + 与飞书表快照查重 -> 输出未入库的 7.5+ 候选（含 subject ID）。

为什么用这个：`movie.douban.com/j/new_search_subjects` 是「选电影/Explore」页的公开 JSON 接口，
无需登录、无 API key，按评分排序直接返回 title / rate / id / directors / casts，
一次就能拿到近两年的高分片 + subject ID，是本管道最省事、覆盖最全的候选源（2026-10-25 验证）。

用法（在 ~/.hermes/cache/scratch/ 下跑，勿用系统 temp）：
  # 1) 先落盘飞书表快照（见 SKILL.md 工具命令，GET --output feishu_movies.json）
  # 2) 扫描：
  python3 douban_explore_scan.py --table /home/ubuntu/.hermes/hermes-agent/feishu_movies.json > scan.txt 2>&1
   可选：--years 2025,2026 2024,2024  --min 7.5  --pages 6
输出：scan.txt（人读）+ cands_new.json（机器读，供下一步按 ID 取详情）。
注意：接口只给 subject ID，字段详情（国家/类型/简介/评价人数）用 probe_by_id.py 取；
      结果中混有演唱会/春晚/舞台剧录像/综艺/总集篇，脚本已按关键词过滤，仍需人工过一眼。
"""
import argparse
import json
import re
import sys
import time
import urllib.request

UA = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/120 Safari/537.36')
REFERER = 'https://movie.douban.com/explore'

# 非「电影正片」的噪声词：演唱会/晚会/综艺/舞台剧录像/总集篇/特摄舞台等
NOISE = ['演唱会', '音乐会', '春晚', '晚会', '特别篇', '特别集', '特辑', '音乐剧', '舞台剧',
         '总集篇', '战队', '假面骑士', '赛马娘', 'LIVE', '专场', '跨年', '颁奖', '中场秀',
         '开幕式', '吐槽大会', '先行上映版', '现场版', '现场影像']


def fetch(start, year_range):
    url = ('https://movie.douban.com/j/new_search_subjects?sort=S&range=0,10'
           '&tags=%E7%94%B5%E5%BD%B1&year_range=' + year_range + '&start=' + str(start))
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Referer': REFERER})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))


def norm(t):
    t = re.sub(r'[（(].*', '', t or '')
    return re.sub(r'[\s：:·\-—]', '', t).strip()


def load_existing(path):
    d = json.load(open(path))
    assert d.get('code') == 0, 'GET 快照无效：' + str(d.get('msg'))
    ids, names = set(), set()
    for r in d['data']['items']:
        f = r['fields']
        m = re.search(r'subject/(\d+)', f.get('豆瓣链接', '') or '')
        if m:
            ids.add(m.group(1))
        names.add(norm(f.get('电影名称', '')))
    return ids, names


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--table', default='/home/ubuntu/.hermes/hermes-agent/feishu_movies.json')
    ap.add_argument('--years', nargs='*', default=['2025,2026', '2024,2024'])
    ap.add_argument('--min', type=float, default=7.5)
    ap.add_argument('--pages', type=int, default=6, help='每个年份区间抓几页(每页20条)')
    a = ap.parse_args()

    exist_ids, exist_names = load_existing(a.table)
    noise = re.compile('|'.join(NOISE))
    seen, rows = set(), []
    for yr in a.years:
        for page in range(a.pages):
            try:
                items = (fetch(page * 20, yr).get('data') or [])
            except Exception as e:
                print('ERR', yr, page, type(e).__name__, e)
                time.sleep(4)
                continue
            if not items:
                break
            for it in items:
                try:
                    rate = float(it.get('rate') or 0)
                except Exception:
                    rate = 0.0
                if rate < a.min or it.get('id') in seen:
                    continue
                seen.add(it.get('id'))
                title = it.get('title') or ''
                if noise.search(title):
                    continue
                if it['id'] in exist_ids or norm(title) in exist_names:
                    continue
                rows.append({'title': title, 'rate': rate, 'id': it['id'], 'yr': yr,
                             'directors': it.get('directors') or [],
                             'casts': (it.get('casts') or [])[:3]})
            time.sleep(2)
    rows.sort(key=lambda x: -x['rate'])
    print(f"KNOWN={len(exist_ids)} NEW={len(rows)}")
    for c in rows:
        print(f"{c['rate']:<4} {c['title']:<38} {c['id']:<10} {c['yr']:<9} "
              f"{'/'.join(c['directors'])[:16]:<17} {'/'.join(c['casts'])}")
    with open('cands_new.json', 'w') as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == '__main__':
    sys.exit(main())
