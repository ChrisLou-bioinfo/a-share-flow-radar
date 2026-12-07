#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
资金流向监控（A股）
=================================
设计前提：A股短期价格主要由资金流向决定，行业景气与估值只解释"为什么涨过"，
不能预测"会不会涨"。因此本工具不看基本面，只看钱在进还是在出。
本脚本的目的不是判断公司好坏，而是回答一个问题：**大资金在往哪走，什么时候在撤**。

数据源（只用腾讯行情接口，因为它稳定；东方财富 push2 接口经常限流返回空）：
  外盘 = 主动买（吃卖单走）  内盘 = 主动卖（砸买单走）
  净 = 外盘 - 内盘 → 正数代表主动买占优，负数代表主动卖占优
  净流入金额 ≈ 净手数 × 100股 × 均价

⚠ 局限（必须知道）：
  1. 这是**累积值**，看不出"几点几分开始撤"。要看撤退时点，必须每档记录做差分。
  2. 外盘/内盘只反映主动买卖盘，不区分大单小单，不是严格的"主力资金"。
  3. 集合竞价成交会混入，开盘前 5 分钟数据噪声大。
  4. 东方财富的"主力净流入"（按单笔金额分档）更精确，但接口不稳，能取到时优先用。

用法：
  python3 order_flow.py                # 监控默认关注池
  python3 order_flow.py 600276 512480  # 指定代码
  python3 order_flow.py --diff         # 与上一次快照做差分，判断资金是在进还是撤
"""
import sys, os, re, json, subprocess, datetime

CACHE = os.path.expanduser("~/.cache/zjlx_snap.json")

# 默认关注池（示例，请按自己的标的修改）
WATCH = [
    ("sh600276", "恒瑞医药"),
    ("sh512480", "半导体ETF"),
    ("sh512000", "券商ETF"),
    ("sh516780", "稀土ETF"),
    ("sh588200", "科创芯片ETF"),
    ("sh000001", "上证指数"),
    ("sz399006", "创业板指"),
]

def fetch(codes):
    """用腾讯行情接口取数，带重试。返回 {code: fields[]}"""
    out = {}
    for attempt in range(3):
        url = "https://qt.gtimg.cn/q=" + ",".join(codes)
        try:
            r = subprocess.run(["curl", "-s", "--max-time", "12", url],
                               capture_output=True, timeout=20)
            txt = r.stdout.decode("gbk", errors="ignore")
        except Exception:
            txt = ""
        for line in txt.split(";"):
            m = re.search(r'v_(\w+)="(.+?)"', line)
            if not m:
                continue
            code, payload = m.group(1), m.group(2)
            f = payload.split("~")
            if len(f) >= 50:
                out[code] = f
        if out:
            return out
    return out

def calc(f):
    """从行情字段算资金流指标"""
    try:
        name = f[1]
        price = float(f[3] or 0)
        prev = float(f[4] or 0)
        vol = float(f[6] or 0)      # 成交量(手)
        outer = float(f[7] or 0)    # 外盘(主动买,手)
        inner = float(f[8] or 0)    # 内盘(主动卖,手)
        high = float(f[33] or 0)
        low = float(f[34] or 0)
        amt_wan = float(f[37] or 0) # 成交额(万)
        vwap = amt_wan * 10000 / (vol * 100) if vol > 0 else price
        net_hand = outer - inner
        net_amt_wan = net_hand * 100 * vwap / 10000
        chg = (price / prev - 1) * 100 if prev else 0
        # 日内位置：0=最低 100=最高
        pos = (price - low) / (high - low) * 100 if high > low else 50
        # 从高点回吐幅度
        drawdown = (price / high - 1) * 100 if high > 0 else 0
        return {
            "name": name, "price": price, "chg": chg, "vol": vol,
            "outer": outer, "inner": inner,
            "net_hand": net_hand, "net_amt_wan": net_amt_wan,
            "high": high, "low": low, "pos": pos, "drawdown": drawdown,
            "amt_wan": amt_wan,
        }
    except Exception:
        return None

def load_prev():
    try:
        with open(CACHE, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}

def save_cur(data):
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    with open(CACHE, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)

def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    do_diff = "--diff" in sys.argv

    if args:
        codes = []
        for a in args:
            a = a.strip()
            if a.startswith(("sh", "sz")):
                codes.append(a)
            elif a.isdigit():
                codes.append(("sh" if a.startswith(("6", "5", "9")) else "sz") + a)
        watch = [(c, c) for c in codes]
    else:
        watch = WATCH

    codes = [c for c, _ in watch]
    raw = fetch(codes)
    prev = load_prev()
    now = datetime.datetime.now().strftime("%H:%M:%S")

    print(f"【资金流向监控】{datetime.date.today()} {now}")
    print("=" * 96)
    print(f"{'标的':<14}{'现价':>8}{'涨跌%':>8}{'净手数':>10}{'净流入(万)':>12}{'日内位置':>9}{'距高点':>8}")
    print("-" * 96)

    cur = {}
    alerts = []
    for code, _ in watch:
        f = raw.get(code)
        if not f:
            print(f"{code:<14}  取数失败")
            continue
        d = calc(f)
        if not d:
            continue
        cur[code] = d
        print(f"{d['name']:<14}{d['price']:>8.3f}{d['chg']:>+8.2f}{d['net_hand']:>+10.0f}"
              f"{d['net_amt_wan']:>+12.0f}{d['pos']:>8.0f}%{d['drawdown']:>+7.2f}%")

        # 异常标记
        if d["drawdown"] < -1.5 and d["net_hand"] < 0:
            alerts.append(f"⚠ {d['name']}：从高点回吐{d['drawdown']:.1f}% 且净流出{d['net_amt_wan']:+.0f}万 → 高位派发")
        if d["pos"] > 85 and d["net_hand"] > 0:
            alerts.append(f"↑ {d['name']}：贴近日内高点({d['pos']:.0f}%)且净流入 → 资金还在推")
        if d["chg"] > 1.0 and d["net_hand"] < 0:
            alerts.append(f"⚠ {d['name']}：涨{d['chg']:.1f}%但净流出{d['net_amt_wan']:+.0f}万 → 拉高派发嫌疑")
        if d["pos"] > 85 and d["net_hand"] < 0:
            alerts.append(f"⚠ {d['name']}：贴日高({d['pos']:.0f}%)却净流出{d['net_amt_wan']:+.0f}万 → 高位派发，小心")

    if do_diff and prev:
        print("\n【与上一档对比：资金是在进还是撤】")
        print("-" * 96)
        print(f"{'标的':<14}{'净流入变化(万)':>16}{'价格变化':>12}{'判读':<24}")
        for code in cur:
            if code not in prev:
                continue
            n0, n1 = prev[code], cur[code]
            dn = n1["net_amt_wan"] - n0["net_amt_wan"]
            dp = n1["price"] - n0["price"]
            if dn < -300 and dp <= 0:
                judge = "资金加速撤离"
            elif dn < -300 and dp > 0:
                judge = "拉高中撤出（警惕）"
            elif dn > 300 and dp > 0:
                judge = "资金进场推升"
            elif dn > 300 and dp <= 0:
                judge = "跌中有资金接"
            else:
                judge = "无明显变化"
            print(f"{n1['name']:<14}{dn:>+16.0f}{dp:>+12.3f}  {judge}")

    if alerts:
        print("\n【异常提示】")
        for a in alerts:
            print("  " + a)

    save_cur(cur)

if __name__ == "__main__":
    main()