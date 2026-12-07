#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
国家队动向监控（宽基ETF份额追踪）
================================================
设计灵感：@yinjw0 关于追踪A股国家队持仓的帖子（2026-11-30）
https://x.com/yinjw0/status/2127256912878272837
其核心观点：**研究国家队真正有价值的不是猜它今天买了多少，而是观察它长期配置哪些资产、
在什么市场环境下增持、以及资金是否出现持续性变化。**

为什么盯宽基ETF份额：
  国家队（中央汇金、证金、国新等）进场护盘的主要通道是宽基ETF。
  ETF份额增加 = 净申购 = 有资金进场（不是二级市场买卖，是申购新份额）
  ETF份额减少 = 净赎回 = 资金离场
  这个数字骗不了人：二级市场可以左手倒右手做出成交量，但份额增减是真金白银的申赎。

三个重点（按原帖）：
  ① 看ETF：沪深300、上证50、中证500、中证1000等宽基ETF份额变化
  ② 看个股：汇金/证金/社保季度持仓（本脚本不含，需季度查）
  ③ 看持续性：不看单日，看连续数周、数月的变化

本脚本只做第①项里能自动化的部分：每日抓份额快照，算变化。

数据源：东方财富 push2 接口 f84=总份额（元/份）
⚠ 局限：
  - 东方财富接口偶发限流（返回空），需重试；已内置3次重试
  - 份额变化只能算"申赎净额"，无法区分是汇金还是其他机构
  - 季报持仓才是真正的"国家队"身份证明，份额只能当代理指标

用法：
  python3 etf_share.py         # 抓当日份额，与历史对比
  python3 etf_share.py --history # 看历史记录
"""
import sys, os, re, json, subprocess, datetime, time

HIST = os.path.expanduser("~/.cache/etf_share_hist.json")

# 国家队可能进场的宽基ETF（代码, 简称, 交易所前缀）
ETFS = [
    ("510300", "沪深300ETF华泰柏瑞", "1"),
    ("510050", "上证50ETF华夏", "1"),
    ("510500", "中证500ETF南方", "1"),
    ("512100", "中证1000ETF南方", "1"),
    ("588000", "科创50ETF华夏", "1"),
    ("159915", "创业板ETF易方达", "0"),
    ("510310", "沪深300ETF易方达", "1"),
    ("159919", "沪深300ETF嘉实", "0"),
]

def fetch_one(code, mkt):
    """取单只ETF的份额与价格。
    数据源：腾讯行情接口（稳定）—— f[72]=总份额(份)、f[3]=现价、f[4]=昨收。
    东方财富 push2 接口虽也有(secid/f84)，但限流严重、频繁返回空，故不用。
    """
    prefix = "sh" if mkt == "1" else "sz"
    url = f"https://qt.gtimg.cn/q={prefix}{code}"
    for attempt in range(3):
        try:
            r = subprocess.run(["curl", "-s", "--max-time", "12", url],
                               capture_output=True, timeout=18)
            txt = r.stdout.decode("gbk", errors="ignore")
            m = re.search(r'v_' + prefix + code + r'="(.+?)"', txt)
            if m:
                f = m.group(1).split("~")
                if len(f) > 76 and f[72]:
                    return {
                        "code": code,
                        "name": f[1],
                        "price": float(f[3] or 0),
                        "share": float(f[72]),          # 总份额（份）
                        "mktcap": float(f[72]) * float(f[3] or 0),
                    }
        except Exception:
            pass
        time.sleep(2)
    return None

def load_hist():
    try:
        with open(HIST, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}

def save_hist(h):
    os.makedirs(os.path.dirname(HIST), exist_ok=True)
    with open(HIST, "w", encoding="utf-8") as fh:
        json.dump(h, fh, ensure_ascii=False, indent=1)

def main():
    if "--history" in sys.argv:
        h = load_hist()
        if not h:
            print("还没有历史记录")
            return
        for date in sorted(h.keys()):
            print(f"\n【{date}】")
            for code, v in h[date].items():
                print(f"  {v.get('name','?'):<20} {v.get('share',0)/1e8:>10.2f}亿份 "
                      f"净值{v.get('price',0):.3f} 市值{v.get('mktcap',0)/1e8:>8.1f}亿")
        return

    today = datetime.date.today().isoformat()
    hist = load_hist()
    prev_dates = [d for d in sorted(hist.keys()) if d < today]
    prev = hist[prev_dates[-1]] if prev_dates else {}

    cur = {}
    print(f"【国家队通道·宽基ETF份额监控】{today}")
    print("=" * 100)
    if prev:
        print(f"对比基准：{prev_dates[-1]}")
        print(f"{'ETF':<20}{'份额(亿份)':>12}{'较基准变化':>14}{'估算净申赎(亿元)':>18}{'判读':<16}")
        print("-" * 100)
    else:
        print(f"{'ETF':<20}{'份额(亿份)':>12}{'净值':>10}{'市值(亿)':>12}")
        print("-" * 100)

    total_net = 0.0
    for code, short, mkt in ETFS:
        d = fetch_one(code, mkt)
        if not d:
            print(f"{short:<20}  取数失败")
            continue
        cur[code] = d
        sh = d["share"] / 1e8
        if prev and code in prev:
            dsh = (d["share"] - prev[code]["share"]) / 1e8
            # 估算净申赎金额：份额变化 × 净值
            net = dsh * 1e8 * d["price"] / 1e8
            total_net += net
            if dsh > 0.5:
                judge = "申购（资金进）"
            elif dsh < -0.5:
                judge = "赎回（资金走）"
            else:
                judge = "基本持平"
            print(f"{d['name'] or short:<20}{sh:>12.2f}{dsh:>+14.2f}{net:>+18.2f}  {judge:<16}")
        else:
            print(f"{d['name'] or short:<20}{sh:>12.2f}{d['price']:>10.3f}{d['mktcap']/1e8:>12.1f}")

    if prev:
        print("-" * 100)
        print(f"{'合计估算净申赎':<20}{'':>12}{'':>14}{total_net:>+18.2f} 亿元")
        if total_net > 20:
            print("\n→ 宽基ETF整体净申购，有大资金借道ETF进场")
        elif total_net < -20:
            print("\n→ 宽基ETF整体净赎回，大资金在撤")
        else:
            print("\n→ 宽基ETF申赎基本平衡，无明确大资金动作")

    hist[today] = cur
    save_hist(hist)
    print(f"\n已记录 {len(cur)} 只ETF份额快照（累计{len(hist)}个交易日）")

if __name__ == "__main__":
    main()