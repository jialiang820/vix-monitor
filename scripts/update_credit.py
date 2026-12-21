#!/usr/bin/env python3
"""更新高收益债利差:从 FRED 下载 ICE BofA 美国高收益债整体、BB、CCC 及以下的期权调整利差(OAS),
计算 CCC 减 BB,写入 docs/data/credit.json。FRED 上这几条序列只保留最近 3 年。
本地测试可用 --csv 读取含 HY、BB、CCC 列的日度文件。"""
import argparse, io, json, os, sys, time, datetime as dt, urllib.request
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs' / 'data' / 'credit.json'
SERIES = {'HY': 'BAMLH0A0HYM2', 'BB': 'BAMLH0A1HYBB', 'CCC': 'BAMLH0A3HYC'}
URL = 'https://fred.stlouisfed.org/graph/fredgraph.csv?id={}'
API = 'https://api.stlouisfed.org/fred/series/observations?series_id={}&api_key={}&file_type=json'
KEY = os.environ.get('FRED_API_KEY', '')


def fred(sid, tries=3):
    """有 FRED_API_KEY 时走 FRED 官方接口;网页下载地址 fredgraph.csv 从 GitHub Actions 访问会卡到超时。"""
    for k in range(tries):
        try:
            if KEY:
                with urllib.request.urlopen(API.format(sid, KEY), timeout=30) as r:
                    obs = json.load(r)['observations']
                s = pd.Series(pd.to_numeric([o['value'] for o in obs], errors='coerce'), index=pd.to_datetime([o['date'] for o in obs]))
            else:
                req = urllib.request.Request(URL.format(sid), headers={'User-Agent': 'Mozilla/5.0 (vix-monitor)'})
                with urllib.request.urlopen(req, timeout=30) as r:
                    d = pd.read_csv(io.StringIO(r.read().decode('utf-8')))
                s = pd.Series(pd.to_numeric(d.iloc[:, 1], errors='coerce').values, index=pd.to_datetime(d.iloc[:, 0]))
            s = s.dropna()
            return s
        except Exception as e:
            msg = str(e).replace(KEY, '***') if KEY else str(e)
            print(f'[警告] {sid} 第 {k + 1} 次下载失败({"接口" if KEY else "网页"}):{msg}', file=sys.stderr)
            time.sleep(5)
    sys.exit(f'[错误] {sid} 下载失败')


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--csv'); ap.add_argument('--out', default=str(OUT)); args = ap.parse_args()
    if args.csv: d = pd.read_csv(args.csv, index_col=0, parse_dates=True)[list(SERIES)]
    else: d = pd.DataFrame({k: fred(v) for k, v in SERIES.items()})
    d = d.dropna().sort_index()
    d = d[(d.diff() != 0).any(axis=1) | (d.index == d.index[0])]   # 去掉节假日沿用前值的行
    d['CCB'] = d['CCC'] - d['BB']
    w = d.resample('W-FRI').last().dropna()
    if w.index[-1] > d.index[-1]: w = w.rename(index={w.index[-1]: d.index[-1]})   # 本周未结束时,最后一个点标实际日期
    L, P5 = d.iloc[-1], d.iloc[-6]
    latest = {'date': d.index[-1].strftime('%Y-%m-%d'),
              'level': {k: round(float(L[k]), 2) for k in ['HY', 'BB', 'CCC', 'CCB']},
              'pct': {k: round(float((d[k] <= L[k]).mean()), 3) for k in ['HY', 'BB', 'CCC', 'CCB']},
              'chg5_bp': {k: round(float(100 * (L[k] - P5[k]))) for k in ['HY', 'BB', 'CCC', 'CCB']},
              'above_low63_bp': {k: round(float(100 * (L[k] - d[k].iloc[-63:].min()))) for k in ['HY', 'BB', 'CCC', 'CCB']}}
    out = {'updated_at': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d %H:%M'), 'series': SERIES,
           'start': d.index[0].strftime('%Y-%m-%d'), 'latest': latest,
           'x': [i.strftime('%Y-%m-%d') for i in w.index],
           'HY': [round(float(v), 2) for v in w['HY']], 'BB': [round(float(v), 2) for v in w['BB']], 'CCB': [round(float(v), 2) for v in w['CCB']]}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(f"已更新至 {latest['date']}:HY {latest['level']['HY']}%,BB {latest['level']['BB']}%,CCC 减 BB {latest['level']['CCB']} 个百分点")


if __name__ == '__main__':
    main()
