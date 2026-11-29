#!/usr/bin/env python3
"""合并上周 pending 与本轮新增 -> movies_pending_YYYYMMDD.json；旧文件改名 .merged。"""
import json
import glob
import os

WORK = '/home/ubuntu/.hermes/hermes-agent'
WEEKLY = '/home/ubuntu/.hermes/cache/scratch/weekly_records.json'
TODAY = '20261129'


def norm(t):
    import re
    t = re.sub(r'[（(].*', '', t or '')
    return re.sub(r'[\s：:·\-—]', '', t).strip()


old_files = [p for p in sorted(glob.glob(os.path.join(WORK, 'movies_pending_*.json')))]
records, seen = [], set()
for p in old_files:
    d = json.load(open(p))
    src = d.get('records', []) if isinstance(d, dict) else d
    print(f'{os.path.basename(p)}: {len(src)} records')
    for r in src:
        f = r.get('fields') if isinstance(r.get('fields'), dict) else r
        k = norm(f.get('电影名称'))
        if k in seen:
            continue
        seen.add(k)
        records.append(f)

weekly = json.load(open(WEEKLY))
added = 0
for f in weekly:
    k = norm(f.get('电影名称'))
    if k in seen:
        continue
    seen.add(k)
    records.append(f)
    added += 1

out = os.path.join(WORK, f'movies_pending_{TODAY}.json')
json.dump({'generated': TODAY, 'reason': 'lark-cli user token missing (need_user_authorization)',
           'note': '含历史未入库 pending 合并 + 本周新增；授权恢复后一次性入库，入库后改名 .done',
           'total': len(records), 'records': records},
          open(out, 'w'), ensure_ascii=False, indent=1)

for p in old_files:
    os.rename(p, p + '.merged')
print(f'merged -> {out}: total={len(records)} (old {len(records)-added} + weekly {added})')
