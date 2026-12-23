#!/usr/bin/env python3
"""更新防御比价线:VTV、CGDV、XLP、KO 相对 QQQ 的 30 日收益差(10 日平滑),写入 docs/data/pairs.json。

S = 10 日 EMA( [ln(防御) − ln(QQQ)] 的 30 日变化 ),单位 %。S 在 0 以上表示过去 30 个交易日防御股跑赢 QQQ。
用来观察"这轮下跌是不是科技领跌",不作为择时信号:回测显示单独择时没有稳定价值。
数据:Yahoo Finance 复权收盘价。本地测试可用 --csv(列为各代码的复权收盘价)。
"""
import argparse, json, sys, datetime as dt, warnings
from pathlib import Path
import numpy as np
import pandas as pd
warnings.filterwarnings('ignore')

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs' / 'data' / 'pairs.json'
DEF = ['VTV', 'CGDV', 'XLP', 'KO']
BASE = 'QQQ'
N, M = 30, 10                  # ROC 窗口、EMA 平滑天数
SHOW = 504                     # 页面显示最近约两年


def load(csv=None):
    if csv:
        d = pd.read_csv(csv, index_col=0, parse_dates=True)
    else:
        import yfinance as yf

        def get(**kw):
            x = yf.download(DEF + [BASE], auto_adjust=True, progress=False, **kw)['Close']
            x.index = pd.to_datetime(x.index)
            if x.index.tz is not None:
                x.index = x.index.tz_localize(None)
            return x
        # Yahoo 的长区间结果偶尔缺最近的交易日(2026-12-23 出现过),再单独取最近一个月补上
        full, recent = get(start='2020-06-01'), get(period='1mo')
        print(f'Yahoo QQQ:长区间最后 {last_dates(full[BASE].dropna())},最近一个月最后 {last_dates(recent[BASE].dropna())}')
        d = pd.concat([full, recent])
        d = d[~d.index.duplicated(keep='last')].sort_index()
        now = pd.Timestamp.now(tz='America/New_York')
        if len(d) and d.index[-1].date() == now.date() and now.hour * 60 + now.minute < 16 * 60 + 30:
            d = d.iloc[:-1]                                      # 盘中运行时去掉尚未收盘的当天
    d = d[[c for c in DEF + [BASE] if c in d.columns]].sort_index()
    d = d[d[BASE].notna()]
    return d[~d.index.duplicated(keep='last')]


def published_date(path):
    """页面上已有数据的最新日期;文件不存在或读不出来时返回 None。"""
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))['latest']['date']
    except Exception:
        return None


def last_dates(x, k=2):
    return ','.join(t.strftime('%m-%d') for t in pd.to_datetime(x.index[-k:])) if len(x) else '无数据'


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--csv'); ap.add_argument('--out', default=str(OUT)); a = ap.parse_args()
    P = load(a.csv)
    if len(P) < 300:
        sys.exit(f'[错误] QQQ 只有 {len(P)} 行')
    q = P[BASE]
    dd = q / q.rolling(252, min_periods=1).max() - 1
    S, ST, rel = {}, {}, {}
    for k in DEF:
        if k not in P or P[k].dropna().empty:
            print(f'[警告] {k} 没有数据', file=sys.stderr); continue
        R = np.log(P[k]) - np.log(q)
        roc = R - R.shift(N)
        S[k] = roc.ewm(span=M, min_periods=M).mean()
        ST[k] = (S[k] > 0).astype(float).where(S[k].notna())
        rel[k] = roc
    idx = P.index[-SHOW:]
    out = {'updated_at': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d %H:%M'), 'params': {'n': N, 'm': M},
           'd': [x.strftime('%Y-%m-%d') for x in idx], 'q': [round(float(v), 2) for v in q.reindex(idx)],
           'dd': [round(float(v) * 100, 2) for v in dd.reindex(idx)],
           'S': {k: [None if pd.isna(v) else round(float(v) * 100, 2) for v in S[k].reindex(idx)] for k in S}}
    last = idx[-1]
    L = {'date': last.strftime('%Y-%m-%d'), 'qqq': round(float(q[last]), 2), 'dd': round(float(dd[last]) * 100, 1), 'pairs': {}}
    for k in S:
        st = ST[k].dropna()
        if st.empty or st.index[-1] != last:
            continue
        cur = st.iloc[-1]; chg = st[st != cur]
        since = st.index[st.index > chg.index[-1]][0] if len(chg) else st.index[0]
        L['pairs'][k] = {'s': round(float(S[k][last]) * 100, 2), 'rel30': round(float(rel[k][last]) * 100, 2),
                         'def': int(cur), 'since': since.strftime('%Y-%m-%d')}
    L['n_def'] = sum(v['def'] for v in L['pairs'].values()); L['n'] = len(L['pairs'])
    out['latest'] = L
    prev = published_date(a.out)
    if prev and L['date'] < prev:
        sys.exit(f"[错误] 这次只取到 {L['date']} 的 QQQ 数据,比页面上已有的 {prev} 还旧,保留原数据不覆盖。"
                 "多半是 Yahoo 临时少返回了最近的交易日,下一次运行通常会恢复。")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(f"已更新至 {L['date']}:QQQ 距一年高点 {L['dd']}%,{L['n_def']}/{L['n']} 条比价线在 0 上方 " +
          ', '.join(f"{k} {v['s']:+.2f}%" for k, v in L['pairs'].items()))


if __name__ == '__main__':
    main()
