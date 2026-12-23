#!/usr/bin/env python3
"""检查网页上的数据有没有过期,过期就以非零退出码结束,让工作流标红、GitHub 发邮件。

以 vix_term.json 的最新日期作为"最近一个已收盘交易日",它来自 Cboe 官网,不受 Yahoo 的问题影响。
  市场状态、防御比价线:应和它同一天。美东收盘后到 20 点之间不检查,Yahoo 可能还没更新完。
  高收益债利差:FRED 晚一天发布,落后不超过 2 个交易日都算正常。
  VIX 本身:距今超过 4 个工作日没更新才算过期。"""
import datetime as dt, json, sys
from pathlib import Path
from zoneinfo import ZoneInfo
import numpy as np

D = Path(__file__).resolve().parents[1] / 'docs' / 'data'


def latest(f):
    try:
        return json.loads((D / f).read_text(encoding='utf-8'))['latest']['date']
    except Exception:
        return None


def gap(a, b):
    """a 到 b 之间隔了几个工作日(不含节假日表,够用)。"""
    return int(np.busday_count(a, b))


now = dt.datetime.now(ZoneInfo('America/New_York'))
ref = latest('vix_term.json')
grace = now.weekday() < 5 and 16 <= now.hour < 20
bad = []
if ref is None or gap(ref, now.date().isoformat()) > 4:
    bad.append(f'VIX 期限结构停在 {ref}')
if ref:
    for f, name in [('regime.json', '市场状态信号'), ('pairs.json', '防御比价线')]:
        v = latest(f)
        if v is None or (v < ref and not grace):
            bad.append(f'{name}停在 {v},Cboe 最近的交易日是 {ref}')
    c = latest('credit.json')
    if c is None or gap(c, ref) > 2:
        bad.append(f'高收益债利差停在 {c},Cboe 最近的交易日是 {ref}')
print(f'美东 {now:%m-%d %H:%M},参照日 {ref}:' + ('全部正常' if not bad else ';'.join(bad)))
sys.exit(1 if bad else 0)
