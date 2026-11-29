#!/usr/bin/env python3
"""把积压 pending + 本周新增写入飞书多维表格，带查重与入库后核对。

用法（在 ~/.hermes/hermes-agent 下）:
  python3 /home/ubuntu/.hermes/cache/scratch/insert_movies.py PENDING.json WEEKLY.json
行为:
  1) GET 最新表快照 -> feishu_movies_fresh.json，校验 code==0 且 mtime 晚于开跑时间
  2) 按 subject ID + 片名 双重查重（表内存在共用 ID 脏数据，只按 ID 会误判）
  3) 逐条 POST（stdin 传 JSON），判定 ok is True or code==0
  4) 结束后重新 GET 核对总数 == 旧总数 + 本轮新增数
"""
import json
import os
import re
import subprocess
import sys
import time

BASE = 'Q4kMbBW3SanPdDso48OcB0GinWg'
TABLE = 'tblOp5sDb4XWMHoj'
APP = f'/open-apis/bitable/v1/apps/{BASE}/tables/{TABLE}/records'
WORK = '/home/ubuntu/.hermes/hermes-agent'


def norm(t):
    t = re.sub(r'[（(].*', '', t or '')
    return re.sub(r'[\s：:·\-—]', '', t).strip()


def get_snapshot(path):
    p = os.path.join(WORK, path)
    if os.path.exists(p):
        os.remove(p)
    r = subprocess.run(['lark-cli', 'api', 'GET', APP, '--params',
                        json.dumps({'page_size': 200}), '--output', './' + path],
                       cwd=WORK, capture_output=True, text=True, timeout=120)
    if not os.path.exists(p):
        return None, (r.stdout + r.stderr)[:300]
    d = json.load(open(p))
    if d.get('code') != 0:
        return None, json.dumps(d, ensure_ascii=False)[:300]
    return d, None


def index(d):
    ids, names = set(), set()
    for it in d['data']['items']:
        f = it['fields']
        m = re.search(r'subject/(\d+)', f.get('豆瓣链接') or '')
        if m:
            ids.add(m.group(1))
        names.add(norm(f.get('电影名称') or ''))
    return ids, names


def main(files):
    t0 = time.time()
    snap, err = get_snapshot('feishu_movies_fresh.json')
    if not snap:
        print('GET_FAIL', err)
        sys.exit(3)
    ids, names = index(snap)
    old = len(snap['data']['items'])
    print(f'BEFORE total={old} ids={len(ids)} names={len(names)}')

    recs = []
    for fp in files:
        d = json.load(open(fp))
        src = d.get('records', []) if isinstance(d, dict) else d
        print(f'  load {os.path.basename(fp)}: {len(src)}')
        for r in src:
            f = r.get('fields') if isinstance(r.get('fields'), dict) else r
            recs.append(f)

    ok_n, skip, fail = 0, 0, []
    for f in recs:
        name = (f.get('电影名称') or '').strip()
        m = re.search(r'subject/(\d+)', f.get('豆瓣链接') or '')
        sid = m.group(1) if m else None
        if (sid and sid in ids) or norm(name) in names:
            skip += 1
            print(f'  SKIP dup: {name}')
            continue
        payload = json.dumps({'fields': f}, ensure_ascii=False)
        r = subprocess.run(['lark-cli', 'api', 'POST', APP, '--data', '-'],
                           cwd=WORK, capture_output=True, text=True,
                           input=payload, timeout=90)
        out = (r.stdout or '') + (r.stderr or '')
        try:
            j = json.loads(r.stdout)
        except Exception:
            j = {}
        good = (j.get('ok') is True) or (j.get('code') == 0)
        if good:
            ok_n += 1
            if sid:
                ids.add(sid)
            names.add(norm(name))
            print(f'  OK   {name}')
        else:
            fail.append({'name': name, 'resp': out[:300]})
            print(f'  FAIL {name}: {out[:200]}')
        time.sleep(0.25)

    print(f'\ninserted={ok_n} skipped={skip} failed={len(fail)}')

    snap2, err2 = get_snapshot('feishu_movies_verify.json')
    if not snap2:
        print('VERIFY_GET_FAIL', err2)
        sys.exit(4)
    after = len(snap2['data']['items'])
    print(f'AFTER total={after}  expect={old + ok_n}  match={after == old + ok_n}')

    # 汇总
    items = snap2['data']['items']
    def cnt(field, val):
        return sum(1 for it in items if (it['fields'].get(field) or '') == val)
    print('SUMMARY', json.dumps({
        'total': after,
        '未下载': cnt('下载状态', '未下载'), '已下载': cnt('下载状态', '已下载'),
        '未看': cnt('观看状态', '未看'), '已看': cnt('观看状态', '已看'),
    }, ensure_ascii=False))
    if fail:
        json.dump(fail, open('/home/ubuntu/.hermes/cache/scratch/insert_fail.json', 'w'),
                  ensure_ascii=False, indent=1)
    print(f'elapsed {time.time() - t0:.1f}s')


if __name__ == '__main__':
    main(sys.argv[1:])
