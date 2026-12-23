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
            x = yf.download(DEF + [BASE], auto_adjust=False, progress=False, **kw)
            out = []
            for f in ('Close', 'Adj Close'):
                y = x[f].copy()
                y.index = pd.to_datetime(y.index).normalize()
                if y.index.tz is not None: y.index = y.index.tz_localize(None)
                out.append(y[~y.index.duplicated(keep='last')])
            return out
        # 再单独取最近一个月,两段按日期合并、逐格取有值的那份
        (cf, af), (cr, ar) = get(start='2020-06-01'), get(period='1mo')
        close, adj = cr.combine_first(cf), ar.combine_first(af)
        print(f'Yahoo QQQ:收盘价最后 {last_dates(close[BASE].dropna())},复权价最后 {last_dates(adj[BASE].dropna())}')
        for k, agg in intraday_days(DEF + [BASE]).items():
            for t, r in agg.iterrows():
                if k in close.columns and (t not in close.index or pd.isna(close.at[t, k])):
                    close.loc[t, k] = r['close']
                    print(f'[提示] {k} {t:%Y-%m-%d} 日线缺收盘价,用小时线补上(收 {r["close"]:.2f},和官方收盘价可能差几美分)')
        close = close.sort_index()
        d = fill_adj(close, adj.reindex(close.index))
        now = pd.Timestamp.now(tz='America/New_York')
        if len(d) and d.index[-1].date() == now.date() and now.hour * 60 + now.minute < 16 * 60 + 30:
            d = d.iloc[:-1]                                      # 盘中运行时去掉尚未收盘的当天
    d = d[[c for c in DEF + [BASE] if c in d.columns]].sort_index()
    d = d[d[BASE].notna()]
    return d[~d.index.duplicated(keep='last')]


def intraday_days(tickers):
    """用小时线拼出最近几个交易日的开高低收。Yahoo 的日线有时最近一天只有开高低、没有收盘价
    (2026-12-23 实测 SPY、QQQ 的 12-22 都是这样),小时线却是完整的。
    收盘价取当天最后一根小时线的收盘,和官方收盘价通常只差几美分;只算已经收盘的交易日。"""
    import yfinance as yf
    try:
        h = yf.download(tickers, period='5d', interval='1h', auto_adjust=False, progress=False)
    except Exception as e:
        print(f'[警告] 小时线下载失败:{e}', file=sys.stderr)
        return {}
    if h is None or h.empty:
        return {}
    idx = h.index if h.index.tz is not None else h.index.tz_localize('UTC')
    h.index = idx.tz_convert('America/New_York')
    now = pd.Timestamp.now(tz='America/New_York')
    done = lambda day: day < now.date() or (day == now.date() and now.hour * 60 + now.minute >= 16 * 60 + 30)
    out = {}
    for t in ([tickers] if isinstance(tickers, str) else tickers):
        x = pd.DataFrame({f: h[f][t] if isinstance(h.columns, pd.MultiIndex) else h[f] for f in ('Open', 'High', 'Low', 'Close')}).dropna()
        if x.empty:
            continue
        g = x.groupby(x.index.date)
        agg = pd.DataFrame({'open': g['Open'].first(), 'high': g['High'].max(), 'low': g['Low'].min(), 'close': g['Close'].last()})
        agg.index = pd.to_datetime(agg.index)
        out[t] = agg[[done(day.date()) for day in agg.index]]
    return out


def fill_adj(close, adj):
    """Yahoo 最近一天常常有收盘价、没有复权价(2026-12-23 出现过)。
    最后 3 行里复权价为空、收盘价在的,按前一天的复权系数推算;之后每次运行都重算,Yahoo 补齐后自动换成准确值。"""
    adj = adj.copy()
    for k in adj.columns:
        ok = adj[k].notna() & close[k].notna()
        if not ok.any():
            continue
        t0 = ok[ok].index[-1]
        for t in adj.index[-3:]:
            if t > t0 and pd.isna(adj.at[t, k]) and pd.notna(close.at[t, k]):
                adj.at[t, k] = close.at[t, k] * adj.at[t0, k] / close.at[t0, k]
                print(f'[提示] {k} {t:%Y-%m-%d} 缺复权价,已按收盘价推算')
    return adj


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
        print(f"[提示] 这次只取到 {L['date']} 的 QQQ 数据,比页面上已有的 {prev} 还旧,保留原数据不覆盖。")
        return
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(f"已更新至 {L['date']}:QQQ 距一年高点 {L['dd']}%,{L['n_def']}/{L['n']} 条比价线在 0 上方 " +
          ', '.join(f"{k} {v['s']:+.2f}%" for k, v in L['pairs'].items()))


if __name__ == '__main__':
    main()
