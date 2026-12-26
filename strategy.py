# -*- coding: utf-8 -*-
'''
@File    :   strategy.py
@Time    :   2026-12-26
@Desc    :   以可回放的美股日线为输入，演示低敞口、逆波动率加权的日内动量策略。
             CSV 使用 date,symbol,open,close 字段，价格以美元计，选择纽约交易日交集，
             当日开盘之前使用前一交易日及更早的收盘价决定目标权重。成交模型按当日开盘
             调仓，非强制卖出且总敞口低的微小变化可缓冲。收盘估值，计入单边滑点并
             向下取整股票数量；累计净值、交易笔数、
             最大回撤与 MPPM 指标均基于扣减后的模拟结果。默认冻结日期与模型参数，
             可选择读取本地历史数据、刷新公共历史 API、运行确定性样本或输出订单计划。
             该模拟无实盘连接，不模拟分钟量限制、部分成交、真实券商路由或比赛结算。
@Notice  :   Python 3.13 标准库。初次拉取行情需联网，随后可使用缓存全离线运行。
'''
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import re
import statistics
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_DOWN
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

SYMBOLS = ("SPY", "AAPL", "MSFT", "NVDA", "JPM", "KO", "XOM", "PG")
HISTORY_START = date(2023, 12, 20)
HISTORY_END = date(2026, 12, 22)
HOLDOUT_START = date(2026, 1, 2)
STARTING_EQUITY = 100_000.0
MAX_GROSS = 0.60
MAX_PER_STOCK = 0.20
COST_BPS = 7.0
LOOKBACK = 40
REBALANCE_BAND = 0.035
CACHE = Path(__file__).resolve().parent / "history.csv"


def epoch(day: date) -> int:
    return int(datetime.fromisoformat(day.isoformat()).replace(tzinfo=timezone.utc).timestamp())


def fetch_symbol(symbol: str, end: date) -> list[tuple[str, str, float, float]]:
    query = urlencode({
        "period1": epoch(HISTORY_START),
        "period2": epoch(end + timedelta(days=1)),
        "interval": "1d",
    })
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?{query}"
    request = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(request, timeout=20) as response:
        result = json.load(response)["chart"]["result"][0]
    bar = result["indicators"]["quote"][0]
    stamps = result["timestamp"]
    return [
        (datetime.fromtimestamp(stamp, tz=timezone.utc).date().isoformat(), symbol, opening, closing)
        for stamp, opening, closing in zip(stamps, bar["open"], bar["close"], strict=True)
        if opening and closing
    ]


def download(path: Path, end: date) -> None:
    with ThreadPoolExecutor(max_workers=4) as executor:
        rows = sorted(row for batch in executor.map(lambda symbol: fetch_symbol(symbol, end), SYMBOLS) for row in batch)
    for symbol in SYMBOLS:
        dates = [date.fromisoformat(row[0]) for row in rows if row[1] == symbol]
        if not dates or (end - dates[-1]).days > 4:
            raise ValueError(f"History does not reach the expected cutoff for {symbol}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".csv.tmp")
    try:
        with temporary.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(("date", "symbol", "open", "close"))
            writer.writerows(rows)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def market_data(path: Path) -> dict[date, dict[str, tuple[float, float]]]:
    days: dict[date, dict[str, tuple[float, float]]] = {}
    with path.open(newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if row["symbol"] in SYMBOLS:
                day = date.fromisoformat(row["date"])
                prices = float(row["open"]), float(row["close"])
                if not all(math.isfinite(price) and price > 0 for price in prices):
                    raise ValueError(f"Invalid price on {day} for {row['symbol']}")
                day_prices = days.setdefault(day, {})
                if row["symbol"] in day_prices:
                    raise ValueError(f"Duplicate price on {day} for {row['symbol']}")
                day_prices[row["symbol"]] = prices
    complete = {day: prices for day, prices in sorted(days.items()) if len(prices) == len(SYMBOLS)}
    if len(complete) <= LOOKBACK:
        raise ValueError(f"Need more than {LOOKBACK} complete sessions")
    return complete


def demo_data() -> dict[date, dict[str, tuple[float, float]]]:
    rng = random.Random(362)
    levels = {symbol: 55 + 30 * index for index, symbol in enumerate(SYMBOLS)}
    days = {}
    day = HOLDOUT_START - timedelta(days=100)
    for index in range(250):
        day += timedelta(days=1)
        if day.weekday() >= 5:
            continue
        shock = rng.gauss(0.0004, 0.004)
        prices = {}
        for offset, symbol in enumerate(SYMBOLS):
            opening = levels[symbol] * (1 + rng.gauss(0.0001, 0.003))
            closing = opening * (1 + shock + rng.gauss(offset * 0.00012, 0.005))
            prices[symbol] = opening, closing
            levels[symbol] = closing
        days[day] = prices
    return days


def weights(closes: list[dict[str, float]]) -> dict[str, float]:
    if len(closes) < LOOKBACK:
        raise ValueError("Insufficient price history")
    # 权重只看已完成的交易日，避免用当日价格构造信号。
    market = [row["SPY"] for row in closes[-LOOKBACK:]]
    gross = MAX_GROSS if market[-1] > statistics.mean(market) else MAX_GROSS / 3
    ranking = []
    for symbol in SYMBOLS[1:]:
        recent = [row[symbol] for row in closes[-21:]]
        momentum = 0.65 * (recent[-1] / recent[0] - 1) + 0.35 * (recent[-1] / recent[-6] - 1)
        volatility = max(0.004, statistics.stdev(b / a - 1 for a, b in zip(recent, recent[1:])))
        if momentum > 0:
            ranking.append((momentum / volatility, symbol, volatility))
    selected = sorted(ranking, reverse=True)[:3]
    if not selected:
        return {}
    inverse_total = sum(1 / volatility for _, _, volatility in selected)
    return {
        symbol: min(MAX_PER_STOCK, gross / (volatility * inverse_total))
        for _, symbol, volatility in selected
    }


def mppm(returns: list[float], gamma: float = 10.0) -> float:
    # 比赛公式，设无风险现金日收益为零，使用稳定的 log-sum-exp。
    logs = [(1 - gamma) * math.log1p(ret) for ret in returns]
    largest = max(logs)
    return 252 / (1 - gamma) * (
        largest + math.log(sum(math.exp(value - largest) for value in logs) / len(logs))
    )


def retained(held_weight: float, target_weight: float) -> bool:
    return target_weight > 0 and abs(held_weight - target_weight) < REBALANCE_BAND


def simulate(days: dict, start: date, stop: date, cost_bps: float, baseline: bool = False) -> dict:
    equity = peak = STARTING_EQUITY
    cash = equity
    shares = dict.fromkeys(SYMBOLS, 0)
    drawdown = 0.0
    fills = 0
    previous: list[dict[str, float]] = []
    daily = []
    cost = cost_bps / 10_000
    for day, prices in sorted(days.items()):
        if day > stop:
            break
        if day >= start and len(previous) >= LOOKBACK:
            allocations = {"SPY": MAX_GROSS} if baseline else weights(previous)
            at_open = cash + sum(shares[symbol] * prices[symbol][0] for symbol in SYMBOLS)
            moves = []
            for symbol in SYMBOLS:
                opening = prices[symbol][0]
                fraction = allocations.get(symbol, 0)
                held = shares[symbol]
                held_weight = held * opening / at_open
                if retained(held_weight, fraction):
                    continue
                target = int(at_open * fraction / opening)
                if target != held:
                    moves.append((target - held, symbol))
            # 先卖后买，并按收盘价计价仍然持有的全部头寸。
            for change, symbol in sorted(moves):
                opening = prices[symbol][0]
                execution = opening * (1 + cost if change > 0 else 1 - cost)
                cash -= change * execution
                shares[symbol] += change
                fills += 1
            invested = sum(shares[symbol] * prices[symbol][1] for symbol in SYMBOLS)
            close_equity = cash + invested
            gain = close_equity / equity - 1
            equity = close_equity
            peak = max(peak, equity)
            drawdown = max(drawdown, 1 - equity / peak)
            daily.append((day.isoformat(), gain, invested / equity))
        previous.append({symbol: price[1] for symbol, price in prices.items()})
    if not daily:
        raise ValueError("Selected evaluation window has no sessions after warmup")
    returns = [row[1] for row in daily]
    windows = [mppm(returns[index:index + 5]) for index in range(len(returns) - 4)]
    return {
        "start": daily[0][0], "end": daily[-1][0], "sessions": len(daily),
        "ending_equity": round(equity, 2),
        "total_return_pct": round(100 * (equity / STARTING_EQUITY - 1), 4),
        "max_close_drawdown_pct": round(100 * drawdown, 4),
        "mppm_gamma10": round(mppm(returns), 6),
        "mppm_gamma10_positive_5d_pct": round(100 * sum(score > 0 for score in windows) / len(windows), 2)
        if windows else None,
        "mean_gross_pct": round(100 * statistics.mean(row[2] for row in daily), 2),
        "simulated_fills": fills,
    }


def planned_orders(days: dict, snapshot: dict, commit: str, counter: int) -> list[dict]:
    if not re.fullmatch("[0-9a-f]{8,40}", commit) or counter < 1:
        raise ValueError("Pass a lowercase hexadecimal commit and positive --counter")
    as_of = date.fromisoformat(snapshot["session"])
    closes = [
        {symbol: price[1] for symbol, price in row.items()}
        for day, row in sorted(days.items()) if day < as_of
    ]
    # 先限制总股票配置，再按账户净值生成交易所可接受的指令字段。
    equity = Decimal(str(snapshot["equity"]))
    if not equity.is_finite() or equity <= 0:
        raise ValueError("Account equity must be positive and finite")
    positions = {key: Decimal(str(value)) for key, value in snapshot.get("positions", {}).items()}
    if any(key not in SYMBOLS or not value.is_finite() or value < 0 for key, value in positions.items()):
        raise ValueError("Use a dedicated long-only account with positions from the configured universe")
    allocations = {} if snapshot.get("flatten", False) else weights(closes)
    orders = []
    for symbol in sorted(set(positions) | set(allocations)):
        held = positions.get(symbol, Decimal(0))
        fraction = allocations.get(symbol, 0)
        if fraction:
            price = Decimal(str(snapshot["prices"][symbol]))
            if not price.is_finite() or price <= 0:
                raise ValueError(f"Invalid market price for {symbol}")
            if retained(float(held * price / equity), fraction):
                continue
            target = (equity * Decimal(str(fraction)) / price).to_integral_value(rounding=ROUND_DOWN)
        else:
            target = Decimal(0)
        delta = target - held
        if delta:
            orders.append((delta > 0, symbol, abs(delta)))
    return [
        {
            "client_order_id": f"mf1.{commit[:8]}.{counter + index}", "symbol": symbol,
            "asset_class": "stock", "side": "buy" if buy else "sell", "type": "market",
            "qty": format(quantity, "f"), "time_in_force": "day",
        }
        for index, (buy, symbol, quantity) in enumerate(sorted(orders))
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Replay Equity Lantern or generate local paper-order plans")
    parser.add_argument("--history", type=Path, default=CACHE)
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--history-end", type=date.fromisoformat, default=HISTORY_END)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--start", type=date.fromisoformat, default=HOLDOUT_START)
    parser.add_argument("--end", type=date.fromisoformat, default=HISTORY_END)
    parser.add_argument("--cost-bps", type=float, default=COST_BPS)
    parser.add_argument("--plan", type=Path, help="Read a JSON paper account and price snapshot")
    parser.add_argument("--commit", default="")
    parser.add_argument("--counter", type=int, default=1)
    args = parser.parse_args()
    if not 0 <= args.cost_bps < 1000 or args.start > args.end:
        parser.error("Invalid transaction cost or date window")
    if args.demo and (args.refresh or args.plan):
        parser.error("Demo mode cannot refresh historical data or generate orders")
    if args.refresh:
        download(args.history, args.history_end)
    if not args.demo and not args.history.is_file():
        parser.error("History missing. Use --refresh --history PATH, or run an offline --demo")
    data = demo_data() if args.demo else market_data(args.history)
    if args.plan:
        snapshot = json.loads(args.plan.read_text(encoding="utf-8-sig"))
        output = {
            "session": date.fromisoformat(snapshot["session"]).isoformat(),
            "orders": planned_orders(data, snapshot, args.commit, args.counter),
        }
    else:
        output = {
            "source": "synthetic demo" if args.demo else str(args.history.name),
            "cost_bps_each_side": args.cost_bps,
            "start_equity_usd": STARTING_EQUITY,
            "strategy": simulate(data, args.start, args.end, args.cost_bps),
            "60pct_spy_banded": simulate(data, args.start, args.end, args.cost_bps, baseline=True),
        }
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
