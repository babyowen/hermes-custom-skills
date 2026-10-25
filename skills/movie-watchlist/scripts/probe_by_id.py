#!/usr/bin/env python3
"""按 subject ID 批量取豆瓣详情（实时评分/类型/国家/导演/主演/简介）。

比 db_probe.py（先 suggest 再详情）更稳：候选源（探索接口/豆列/榜单文章）通常已带 subject ID，
省掉 subject_suggest 的限流环节，22 个 ID 连跑无压力（间隔 1.5s）。

用法：cd ~/.hermes/cache/scratch && python3 probe_by_id.py 37322586 36847425 ... > probe_ids.txt 2>&1
输出：stdout 每行一条 JSON + 落盘 movies_detail.json。
判定：type 必须 == 'movie'；genres 为空多为舞台剧/剧场录像（如《戒酒五步曲》），慎入；
votes < 500 的新片评分不稳，宁愿下周再看。
"""
import json
import sys
import time
import urllib.request

UA = ('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 '
      '(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1')


def detail(sid):
    req = urllib.request.Request(
        f'https://m.douban.com/rexxar/api/v2/movie/{sid}?for_mobile=1&ck=',
        headers={'User-Agent': UA, 'Referer': f'https://m.douban.com/movie/subject/{sid}/'})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))


def main(ids):
    out = []
    for sid in ids:
        rec = {'id': sid}
        try:
            d = detail(sid)
            rat = d.get('rating') or {}
            rec.update({
                'title': d.get('title'), 'year': d.get('year'),
                'score': rat.get('value'), 'votes': rat.get('count'),
                'genres': d.get('genres'), 'countries': d.get('countries'),
                'directors': [x.get('name') for x in (d.get('directors') or [])],
                'actors': [x.get('name') for x in (d.get('actors') or [])][:3],
                'intro': (d.get('intro') or '')[:260],
                'type': d.get('type'), 'pubdate': d.get('pubdate') or [],
            })
        except Exception as e:
            rec['err'] = f'{type(e).__name__}: {e}'
        out.append(rec)
        print(json.dumps(rec, ensure_ascii=False))
        time.sleep(1.5)
    with open('movies_detail.json', 'w') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
