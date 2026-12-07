#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
市场情绪监控（A股）
================================================
设计灵感：@yinjw0 关于A股情绪数据看板的帖子（2026-12-05）
https://x.com/yinjw0/status/2128686514519601318
其核心观点："情绪指标不能完全预测市场顶部和底部，但真正价值是帮助发现市场情绪是否
已经明显偏离正常状态。当所有人都觉得赚钱很容易时要警惕风险；当所有人都不愿意谈论
股票时也别忘了寻找机会。"

帖子列的六个观察维度：
  1. 市场整体涨跌和波动程度
  2. 成交量与换手率
  3. 融资资金和风险偏好
  4. 涨跌家数与市场宽度
  5. 涨停、跌停和炸板情况
  6. 投资者讨论和避险需求

本脚本自动化其中**可靠可取**的三项：
  - 涨停家数（当日全市场）
  - **炸板率**（曾涨停后又开板 / 涨停总数）——这是最灵敏的情绪指标
  - 连板高度与涨停行业分布

为什么炸板率重要：
  涨停代表多头意愿，炸板代表多头撑不住。炸板率高说明"封板的钱不够"，
  是资金撤退的早期信号。经验区间（需长期校准，非绝对）：
    炸板率 < 25%  → 情绪健康
    25% ~ 45%    → 情绪转弱
    45% ~ 65%    → 情绪脆弱
    > 65%        → 情绪崩溃，当日大概率普跌
  ⚠ 该区间来自有限样本（2026-12-04 实测炸板率67.6%，当日创业板指-4.48%），
    **样本量不足以称为判据，只能当参考**。需持续记录校准。

数据源：东方财富 push2ex 涨停池接口（实测可用；跌停池接口返回 null，未采用）
  https://push2ex.eastmoney.com/getTopicZTPool?dpt=wz.ztzt&date=YYYYMMDD

⚠ 局限：
  - 只有涨停侧数据，跌停家数取不到（接口返回 null）
  - 涨跌家数依赖 push2 接口，经常限流失败，失败时该行留空
  - 炸板率的分母是"收盘仍涨停的家数"，严格说应该是"曾涨停家数"，
    本脚本用 `涨停池中 zbc>0 的数量 / 涨停池总数` 近似，会低估真实炸板率

用法：
  python3 sentiment.py         # 抓当日
  python3 sentiment.py 20261204  # 抓指定日期
  python3 sentiment.py --history # 看历史记录
"""
import sys, os, re, json, subprocess, datetime, time

HIST = os.path.expanduser("~/.cache/qingxu_hist.json")

def fetch_zt(date):
    """取涨停池。返回 (总数, 明细list) 或 (None, [])"""
    url = ("https://push2ex.eastmoney.com/getTopicZTPool?"
           "ut=7eea3edcaed734bea9cbfc24409ed989&dpt=wz.ztzt"
           f"&Pageindex=0&pagesize=300&sort=fbt%3Aasc&date={date}")
    for attempt in range(3):
        try:
            r = subprocess.run(["curl", "-s", "--max-time", "15", url],
                               capture_output=True, timeout=20)
            txt = r.stdout.decode("utf-8", errors="ignore")
            if txt.strip():
                d = json.loads(txt)
                data = d.get("data")
                if data:
                    return data.get("tc"), (data.get("pool") or [])
        except Exception:
            pass
        time.sleep(1)
    return None, []

def fetch_breadth():
    """取涨跌家数。失败返回 None"""
    url = ("https://push2.eastmoney.com/api/qt/ulist.np/get?fltt=2"
           "&secids=1.000001,0.399001&fields=f104,f105,f106")
    for attempt in range(3):
        try:
            r = subprocess.run(["curl", "-s", "--max-time", "10", url],
                               capture_output=True, timeout=15)
            txt = r.stdout.decode("utf-8", errors="ignore")
            if txt.strip():
                d = json.loads(txt)
                diff = d.get("data", {}).get("diff")
                if diff:
                    up = sum(x.get("f104", 0) for x in diff)
                    dn = sum(x.get("f105", 0) for x in diff)
                    fl = sum(x.get("f106", 0) for x in diff)
                    return up, dn, fl
        except Exception:
            pass
        time.sleep(1)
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

def judge_zhaban(rate):
    if rate is None:
        return "—"
    if rate < 25:
        return "情绪健康"
    if rate < 45:
        return "情绪转弱"
    if rate < 65:
        return "情绪脆弱"
    return "⚠ 情绪崩溃"

def main():
    if "--history" in sys.argv:
        h = load_hist()
        if not h:
            print("还没有历史记录")
            return
        print(f"{'日期':<12}{'涨停':>6}{'炸板率':>9}{'最高连板':>9}{'涨跌比':>9}  判读")
        print("-" * 62)
        for d in sorted(h):
            v = h[d]
            print(f"{d:<12}{str(v.get('zt','-')):>6}{str(v.get('zhaban_rate','-')):>9}"
                  f"{str(v.get('max_lbc','-')):>9}{str(v.get('ud_ratio','-')):>9}  {v.get('judge','')}")
        return

    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    date = args[0] if args else datetime.date.today().strftime("%Y%m%d")

    print(f"【市场情绪监控】{date}")
    print("=" * 70)

    tc, pool = fetch_zt(date)
    if tc is None:
        print("涨停池取数失败（可能是非交易日或接口异常）")
        return

    zhaban = sum(1 for x in pool if x.get("zbc", 0) > 0)
    rate = round(zhaban / len(pool) * 100, 1) if pool else None
    lianban = sum(1 for x in pool if x.get("lbc", 0) >= 2)
    max_lbc = max((x.get("lbc", 0) for x in pool), default=0)

    from collections import Counter
    hy = Counter(x.get("hybk", "?") for x in pool).most_common(6)

    print(f"涨停家数      : {tc}")
    print(f"炸板股(曾开后跌) : {zhaban} 只")
    print(f"炸板率        : {rate}%   → {judge_zhaban(rate)}")
    print(f"连板股        : {lianban} 只 | 最高 {max_lbc} 板")
    print(f"涨停行业分布    : {hy}")

    br = fetch_breadth()
    ud = None
    if br:
        up, dn, fl = br
        ud = round(up / dn, 2) if dn else None
        print(f"涨跌家数      : 涨{up} / 跌{dn} / 平{fl}" + (f"  → 涨跌比 {ud}" if ud else ""))
    else:
        print("涨跌家数      : 取数失败（东财限流）")

    print()
    # 综合判读（样本有限，仅作参考）
    warns = []
    if rate is not None and rate > 45:
        warns.append(f"炸板率{rate}%偏高，封板资金不足")
    if tc is not None and tc < 40:
        warns.append(f"涨停仅{tc}家，赚钱效应弱")
    if max_lbc <= 3:
        warns.append(f"最高连板仅{max_lbc}板，无强势主线")
    if ud is not None and ud < 1.0:
        warns.append(f"涨跌比{ud}，下跌家数多于上涨")
    if warns:
        print("⚠ 综合警示：")
        for w in warns:
            print("  - " + w)
    else:
        print("无明显极端情绪信号")

    h = load_hist()
    h[date] = {"zt": tc, "zhaban": zhaban, "zhaban_rate": rate,
               "lianban": lianban, "max_lbc": max_lbc, "ud_ratio": ud,
               "judge": judge_zhaban(rate)}
    save_hist(h)
    print(f"\n已记录（累计{len(h)}个交易日）")

if __name__ == "__main__":
    main()