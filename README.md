# VIX 期限结构监测

每个交易日收盘后,GitHub Actions 运行 `scripts/update_vix.py` 下载 VIX9D、VIX、VIX3M、VIX6M,
计算比值和历次倒挂,写入 `docs/data/vix_term.json`;GitHub Pages 从 `docs/` 发布网页。

同一个任务还会运行:
- `scripts/update_regime.py`:用 SPY 日线(1993 年起)计算 HMM 双阈值、跳跃模型(振幅加下行)、下行波动规则三个风险规避信号,
  写入 `docs/data/regime.json`。两个模型每 252 个交易日重新拟合一次,单次运行约 15 秒。
- `scripts/update_credit.py`:从 FRED 下载 ICE BofA 高收益债整体、BB、CCC 及以下的期权调整利差(只有最近 3 年),
  写入 `docs/data/credit.json`。FRED 通常在次日上午更新前一天的数据,所以利差会比 VIX 晚一天。
  通过 FRED 官方接口下载,需要在仓库 Secrets 里设置 FRED_API_KEY(网页下载地址从 GitHub Actions 访问会超时)。
- `scripts/update_pairs.py`:用 VTV、CGDV、XLP、KO、QQQ 的复权日线计算四条防御比价线(防御股与 QQQ 的 30 日收益差,10 日平滑),
  写入 `docs/data/pairs.json`,用来观察下跌是不是科技领跌。回测显示单独择时没有稳定价值,只作观察。

这三步失败时不影响 VIX 数据的更新,但整次运行会在最后标红,GitHub 会发邮件提醒。

本地预览:
    python3 -m pip install -r requirements.txt
    python3 scripts/update_vix.py
    python3 scripts/update_regime.py
    python3 scripts/update_credit.py
    python3 scripts/update_pairs.py
    cd docs && python3 -m http.server 8000     # 浏览器打开 http://localhost:8000
