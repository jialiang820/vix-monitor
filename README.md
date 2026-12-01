# VIX 期限结构监测

每个交易日收盘后,GitHub Actions 运行 `scripts/update_vix.py` 下载 VIX9D、VIX、VIX3M、VIX6M,
计算比值和历次倒挂,写入 `docs/data/vix_term.json`;GitHub Pages 从 `docs/` 发布网页。

同一个任务还会运行:
- `scripts/update_regime.py`:用 SPY 日线(1993 年起)计算 HMM 双阈值、跳跃模型(振幅加下行)、下行波动规则三个风险规避信号,
  写入 `docs/data/regime.json`。两个模型每 252 个交易日重新拟合一次,单次运行约 15 秒。
- `scripts/update_credit.py`:从 FRED 下载 ICE BofA 高收益债整体、BB、CCC 及以下的期权调整利差(只有最近 3 年),
  写入 `docs/data/credit.json`。FRED 通常在次日上午更新前一天的数据,所以利差会比 VIX 晚一天。

这两步失败时不影响 VIX 数据的更新。

本地预览:
    python3 -m pip install -r requirements.txt
    python3 scripts/update_vix.py
    python3 scripts/update_regime.py
    python3 scripts/update_credit.py
    cd docs && python3 -m http.server 8000     # 浏览器打开 http://localhost:8000
