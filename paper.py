# -*- coding: utf-8 -*-
'''
@File    :   paper.py
@Time    :   2026-12-26
@Desc    :   将本地审核后的交易动作发送到 predicted.gg 的美股纸面交易 API。
             只支持已计划的当日市价订单。预览默认只读取计划文件，显式下单时读取
             环境中的临时凭据、验证赛期及纽约常规时段，并对订单进行确定性去重，
             失败返回简短问题类别，保留原计划文件以便恢复同一批次。主判分入口
             main.py 与这个运行器完全独立。
@Notice  :   Python 3.13 标准库。--execute 须由操作者在专用纸面账户亲自授权。
'''
import argparse
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from strategy import SYMBOLS

ORIGIN = "https://api.predicted.gg"
RACE_END = datetime(2026, 12, 30, 22, 13, tzinfo=timezone.utc)
REMAINING = {date(2026, 12, day) for day in (28, 29, 30)}
RACE_NEW_YORK = timezone(timedelta(hours=-5))
ORDER_FIELDS = {"client_order_id", "symbol", "asset_class", "side", "type", "qty", "time_in_force"}


def api(key, path, order=None):
    request = Request(
        ORIGIN + path, data=None if order is None else json.dumps(order, separators=(",", ":")).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="GET" if order is None else "POST",
    )
    with urlopen(request, timeout=15) as response:
        return json.load(response)


def validate(orders, commit):
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("Expected the full lowercase Git commit SHA")
    if not isinstance(orders, list):
        raise ValueError("Plan must be a JSON list")
    seen = set()
    counter = 0
    for order in orders:
        match = re.fullmatch(rf"mf1\.{commit[:8]}\.([1-9][0-9]{{0,11}})", order["client_order_id"])
        quantity = Decimal(order["qty"])
        symbol = order["symbol"]
        if not match or int(match[1]) <= counter or symbol not in SYMBOLS or symbol in seen:
            raise ValueError("Order IDs must increase for this commit; each symbol must be unique")
        if not (
            set(order) == ORDER_FIELDS and order["asset_class"] == "stock"
            and order["side"] in {"buy", "sell"} and order["type"] == "market"
            and order["time_in_force"] == "day" and quantity.is_finite() and quantity > 0
        ):
            raise ValueError("Unrecognized paper order fields")
        seen.add(symbol)
        counter = int(match[1])


def submit(key, orders, session):
    clock = api(key, "/v1/clock")
    venue_time = datetime.fromisoformat(clock["time"])
    current = venue_time.astimezone(RACE_NEW_YORK).date()
    if current != session or current not in REMAINING or venue_time >= RACE_END:
        raise ValueError("Paper order plan is outside the selected remaining contest session")
    stock = next(row for row in clock["classes"] if row["asset_class"] == "stock")
    if not (stock["open"] and stock["session"] == "regular" and stock["takes_market_orders"]):
        raise ValueError("Regular stock market orders are closed")

    for order in orders:
        count = order["client_order_id"]
        # 每一批只针对原计划使用同一 ID，失败后用同一个文件恢复。
        result = api(key, "/v1/orders", order)
        status = result["order"]["status"]
        print(f"{count} {order['symbol']} {status}", flush=True)
        if status not in {"accepted", "partially_filled", "filled"}:
            raise ValueError("Venue did not accept this existing plan; reconcile before continuing")


def main():
    parser = argparse.ArgumentParser(description="Review or submit a prepared predicted.gg paper order plan")
    parser.add_argument("plan", type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--session", type=date.fromisoformat, required=True)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        plan = json.loads(args.plan.read_text(encoding="utf-8-sig"))
        if plan["session"] != args.session.isoformat():
            raise ValueError("Plan date does not match the requested session")
        orders = plan["orders"]
        validate(orders, args.commit)
        if not args.execute:
            print(json.dumps({"session": args.session.isoformat(), "paper_order_plan": orders}, indent=2))
            return
        key = os.environ.get("PREDICTED_API_KEY")
        if not key:
            raise ValueError("Set PREDICTED_API_KEY outside the repository")
        submit(key, orders, args.session)
    except HTTPError as error:
        raise SystemExit(f"predicted.gg returned HTTP {error.code}; inspect account status before retrying") from None
    except (URLError, KeyError, ValueError, ArithmeticError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
