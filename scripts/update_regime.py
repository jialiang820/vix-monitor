#!/usr/bin/env python3
"""更新市场状态信号:用 SPY 日线(1993 年起)计算三个风险规避信号,写入 docs/data/regime.json。

- HMM 双阈值:两状态隐马尔可夫模型,观测为日对数收益;风险规避概率高于 0.9 进入、低于 0.1 退出。
- 跳跃模型(振幅加下行):特征为真实波幅的 5 日和 21 日指数均值、下行振幅、10 日和 21 日 Sortino 比率,
  切换惩罚系数 10。
- 下行波动规则:下行波动(半衰期 10 天的指数加权)超过过去 252 个交易日中位数的 1.5 倍。

两个模型从数据起点后第 1512 个交易日起,每 252 个交易日用此前最多 3024 个交易日的数据重新拟合一次;
每天的状态只用当日及之前的数据(HMM 为滤波概率,跳跃模型为前向动态规划)。
本地测试可用 --csv 读取含 open、high、low、close、adj_close 列的日线文件。"""
import argparse, json, sys, datetime as dt, warnings
from pathlib import Path
import numpy as np, pandas as pd

warnings.filterwarnings('ignore')
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs' / 'data' / 'regime.json'
SHOW_DAYS = 504                       # 网页显示最近约两年
MINTR, MAXTR, STEP = 1512, 3024, 252  # 首次拟合所需天数、训练窗口上限、重拟合间隔
HMM_IN, HMM_OUT = 0.9, 0.1
JM_LAM = 10
JM_COLS = ['lnTR5', 'lnTR21', 'dTR10', 'sort10', 'sort21']
RULE_MULT = 1.5


def load(csv=None):
    if csv:
        d = pd.read_csv(csv, index_col=0, parse_dates=True)[['open', 'high', 'low', 'close', 'adj_close']]
    else:
        import yfinance as yf

        def get(**kw):
            x = yf.download('SPY', progress=False, auto_adjust=False, **kw)
            if isinstance(x.columns, pd.MultiIndex): x.columns = x.columns.droplevel(1)
            x = x[['Open', 'High', 'Low', 'Close', 'Adj Close']]
            x.columns = ['open', 'high', 'low', 'close', 'adj_close']
            x.index = pd.to_datetime(x.index).normalize()
            if x.index.tz is not None: x.index = x.index.tz_localize(None)
            return x[~x.index.duplicated(keep='last')]
        # 再单独取最近一个月,两段按日期合并、逐格取有值的那份
        full, recent = get(start='1993-01-01'), get(period='1mo')
        d = recent.combine_first(full)
        print(f'Yahoo SPY:最后几行 {tail_info(d)}')
        now = pd.Timestamp.now(tz='America/New_York')
        if len(d) and d.index[-1].date() == now.date() and now.hour * 60 + now.minute < 16 * 60 + 30:
            d = d.iloc[:-1]                                         # 盘中运行时去掉尚未收盘的当天
        d = fill_from_intraday(d, intraday_days('SPY').get('SPY'), 'SPY')
        d = fill_tail(d, 'SPY')
    d = d.dropna().sort_index()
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


def tail_info(d, k=2):
    """最后 k 行的日期和缺了哪些列,写进日志,方便以后排查 Yahoo 的数据问题。"""
    out = []
    for t, r in d.tail(k).iterrows():
        miss = [c for c in d.columns if pd.isna(r[c])]
        out.append(t.strftime('%m-%d') + (f'(缺 {"、".join(miss)})' if miss else ''))
    return ','.join(out) or '无数据'


def fill_from_intraday(d, agg, name):
    """日线最近几天缺收盘价或整行缺失时,用小时线拼出的当天数据补上;日线已有的值不动。"""
    if agg is None or agg.empty:
        return d
    d = d.copy()
    for t, r in agg.iterrows():
        if t in d.index and pd.notna(d.at[t, 'close']):
            continue
        if t not in d.index:
            d.loc[t] = np.nan
        for c in ('open', 'high', 'low', 'close'):
            if pd.isna(d.at[t, c]):
                d.at[t, c] = r[c]
        print(f'[提示] {name} {t:%Y-%m-%d} 日线缺收盘价,用小时线补上(收 {r["close"]:.2f},和官方收盘价可能差几美分)')
    return d.sort_index()


def fill_tail(d, name):
    """Yahoo 最近一天的行常常只给了收盘价,复权价或高低开是空的(2026-12-23 出现过)。
    收盘价在时:复权价按前一天的复权系数推算,高低开用收盘价代替。之后每次运行都重算全部历史,
    Yahoo 补齐后自动换成准确值。只处理最后 3 行,中间的历史缺口不动。"""
    d = d.copy()
    for t in d.index[-3:]:
        r = d.loc[t]
        if pd.isna(r['close']) or not r.isna().any():
            continue
        prev = d.loc[:t].iloc[:-1].dropna()
        if prev.empty:
            continue
        miss = [c for c in d.columns if pd.isna(r[c])]
        if pd.isna(r['adj_close']):
            d.loc[t, 'adj_close'] = r['close'] * prev['adj_close'].iloc[-1] / prev['close'].iloc[-1]
        for c in ('open', 'high', 'low'):
            if pd.isna(r[c]):
                d.loc[t, c] = r['close']
        print(f'[提示] {name} {t:%Y-%m-%d} 缺 {"、".join(miss)},已用收盘价补上')
    return d


def published_date(path):
    """页面上已有数据的最新日期;文件不存在或读不出来时返回 None。"""
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))['latest']['date']
    except Exception:
        return None


def last_dates(x, k=2):
    return ','.join(t.strftime('%m-%d') for t in pd.to_datetime(x.index[-k:])) if len(x) else '无数据'


def features(D):
    rS = np.log(D.adj_close).diff()
    prevc = D.close / np.exp(rS)                                   # 除息调整后的昨收,与今天同一价格尺度
    TR = np.log(np.maximum(D.high, prevc.fillna(D.open)) / np.minimum(D.low, prevc.fillna(D.open)))  # 真实波幅,含隔夜跳空
    ew = lambda s, hl: s.ewm(halflife=hl, min_periods=42).mean()
    DD = lambda hl: np.sqrt(ew(rS.clip(upper=0) ** 2, hl))
    F = pd.DataFrame({'lnTR5': np.log(ew(TR, 5)), 'lnTR21': np.log(ew(TR, 21)), 'dTR10': np.log(ew(TR * (rS < 0), 10) + 1e-4),
                      'lnDD21': np.log(DD(21) + 1e-4), 'sort10': ew(rS, 10) / DD(10), 'sort21': ew(rS, 21) / DD(21), 'r': rS})
    return rS, F


def hyst(v, m_in, m_out):
    s = np.zeros(len(v), dtype=int); on = False
    for t, x in enumerate(v):
        if np.isnan(x): s[t] = on; continue
        if not on and x > m_in: on = True
        elif on and x < m_out: on = False
        s[t] = on
    return s


# ---------------- HMM ----------------
def hmm_filter(X, m):
    from scipy.stats import multivariate_normal as mvn
    T = len(X); B = np.column_stack([mvn.pdf(X, m.means_[k], m.covars_[k], allow_singular=True) for k in range(2)]).reshape(T, 2) + 1e-300
    al = np.empty((T, 2)); p = m.startprob_ * B[0]; al[0] = p / p.sum(); A = m.transmat_
    for t in range(1, T):
        p = (al[t - 1] @ A) * B[t]; al[t] = p / p.sum()
    return al


def run_hmm(X, r, first, refit, N):
    from hmmlearn.hmm import GaussianHMM
    P = np.full(N, np.nan); m = None
    for a in refit:
        b = min(a + STEP, N); w0 = max(first, a - MAXTR); tr = X[w0:a]; mu, sd = tr.mean(0), tr.std(0)
        Z = (X[w0:b] - mu) / sd; Zt = Z[:a - w0]; cands = []
        if m is not None:                                           # 先从上一年的参数出发
            g = GaussianHMM(2, covariance_type='full', n_iter=200, tol=1e-4, init_params='')
            g.startprob_, g.transmat_, g.means_, g.covars_ = m.startprob_, m.transmat_, m.means_, m.covars_
            try: g.fit(Zt); cands.append(g)
            except Exception: pass
        for s_ in range(3 if m is not None else 6):
            g = GaussianHMM(2, covariance_type='full', n_iter=200, tol=1e-4, random_state=s_)
            try: g.fit(Zt); cands.append(g)
            except Exception: pass
        m = max(cands, key=lambda g: g.score(Zt)); post = m.predict_proba(Zt); r2 = r[w0:a] ** 2
        off = int((post[:, 1] * r2).sum() / post[:, 1].sum() > (post[:, 0] * r2).sum() / post[:, 0].sum())  # 波动大的状态为风险规避
        P[a:b] = hmm_filter(Z, m)[a - w0:, off]
    return P


# ---------------- 跳跃模型 ----------------
def dp(L, lam):
    """前向动态规划:V[t,k] 为截至 t 日、当天处于状态 k 的最小累计代价;同时回溯出整段的最优状态序列。"""
    T = L.shape[0]; L0 = L[:, 0].tolist(); L1 = L[:, 1].tolist()
    V0 = [0.0] * T; V1 = [0.0] * T; B0 = [0] * T; B1 = [0] * T; V0[0], V1[0] = L0[0], L1[0]
    for t in range(1, T):
        a, b = V0[t - 1], V1[t - 1] + lam
        if a <= b: V0[t] = L0[t] + a; B0[t] = 0
        else: V0[t] = L0[t] + b; B0[t] = 1
        a, b = V1[t - 1], V0[t - 1] + lam
        if a <= b: V1[t] = L1[t] + a; B1[t] = 1
        else: V1[t] = L1[t] + b; B1[t] = 0
    s = [0] * T; s[T - 1] = 0 if V0[T - 1] <= V1[T - 1] else 1
    for t in range(T - 2, -1, -1): s[t] = B0[t + 1] if s[t + 1] == 0 else B1[t + 1]
    return np.column_stack([V0, V1]), np.array(s)


def loss(Z, C): return 0.5 * ((Z[:, None, :] - C[None]) ** 2).sum(2)


def fit_jm(Z, lam, inits):
    best = None
    for C in inits:
        C = C.copy()
        for _ in range(50):
            V, s = dp(loss(Z, C), lam)
            if s.min() == s.max(): break
            Cn = np.array([Z[s == k].mean(0) for k in range(2)])
            if np.allclose(Cn, C, atol=1e-8): break
            C = Cn
        V, s = dp(loss(Z, C), lam); obj = V[-1].min()
        if best is None or obj < best[0]: best = (obj, C, s)
    return best


def run_jm(X, r, first, refit, N):
    out = np.zeros(N, dtype=int); prev = None; rng = np.random.default_rng(0)
    for a in refit:
        b = min(a + STEP, N); w0 = max(first, a - MAXTR); tr = X[w0:a]; mu, sd = tr.mean(0), tr.std(0)
        Z = np.clip((X[w0:b] - mu) / sd, -6, 6); Zt = Z[:a - w0]; r2 = r[w0:a] ** 2
        inits = [Zt[rng.choice(len(Zt), 2, replace=False)] for _ in range(6)]
        q = Zt[:, 0]; inits.append(np.array([Zt[q <= np.median(q)].mean(0), Zt[q > np.quantile(q, 0.8)].mean(0)]))
        obj, C, s = fit_jm(Zt, JM_LAM, inits + ([prev] if prev is not None else [])); prev = C
        if s.min() == s.max(): continue
        off = int(r2[s == 1].mean() > r2[s == 0].mean()); V, _ = dp(loss(Z, C), JM_LAM)
        out[a:b] = (np.argmin(V, axis=1) == off)[a - w0:]
    return out


def since(dates, s):
    """当前状态从哪一天开始。"""
    ch = np.flatnonzero(s[1:] != s[:-1])
    return dates[ch[-1] + 1].strftime('%Y-%m-%d') if len(ch) else dates[0].strftime('%Y-%m-%d')


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--csv'); ap.add_argument('--out', default=str(OUT)); args = ap.parse_args()
    D = load(args.csv); idx = D.index; N = len(D)
    if N < MINTR + 500: sys.exit(f'[错误] SPY 日线只有 {N} 行,不足以拟合')
    rS, F = features(D); r = rS.fillna(0).values; c = D.adj_close.values
    first = int(np.flatnonzero(F[['lnTR5', 'lnDD21', 'sort21']].notna().all(axis=1).values)[0])
    refit = list(range(first + MINTR, N, STEP))
    p = run_hmm(F[['r']].values, r, first, refit, N)
    hmm = hyst(p, HMM_IN, HMM_OUT)
    jm = run_jm(F[JM_COLS].values, r, first, refit, N)
    dv = np.sqrt(252 * (rS.clip(upper=0) ** 2).ewm(halflife=10).mean()); ratio = (dv / dv.rolling(252).median()).values
    rule = hyst(ratio, RULE_MULT, RULE_MULT)
    k0 = max(N - SHOW_DAYS, refit[0]); sl = slice(k0, N); last = N - 1
    out = {'updated_at': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d %H:%M'),
           'params': {'hmm_in': HMM_IN, 'hmm_out': HMM_OUT, 'jm_lambda': JM_LAM, 'rule_mult': RULE_MULT},
           'last_refit': idx[refit[-1]].strftime('%Y-%m-%d'),
           'latest': {'date': idx[last].strftime('%Y-%m-%d'), 'spy': round(float(c[last]), 2), 'hmm_p': round(float(p[last]), 3),
                      'h': int(hmm[last]), 'j': int(jm[last]), 'r': int(rule[last]), 'rule_ratio': round(float(ratio[last]), 2),
                      'since': {'h': since(idx, hmm), 'j': since(idx, jm), 'r': since(idx, rule)}},
           'd': [x.strftime('%Y-%m-%d') for x in idx[sl]], 'c': [round(float(v), 2) for v in c[sl]],
           'p': [round(float(v), 3) for v in p[sl]],
           'h': ''.join(map(str, hmm[sl])), 'j': ''.join(map(str, jm[sl])), 'r': ''.join(map(str, rule[sl]))}
    prev = published_date(args.out)
    if prev and out['latest']['date'] < prev:
        print(f"[提示] 这次只取到 {out['latest']['date']} 的 SPY 数据,比页面上已有的 {prev} 还旧,保留原数据不覆盖。")
        return
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    L = out['latest']
    print(f"已更新至 {L['date']}:HMM 概率 {L['hmm_p']}(状态 {L['h']}),跳跃模型 {L['j']},下行波动规则 {L['r']},最近一次重拟合 {out['last_refit']}")


if __name__ == '__main__':
    main()
