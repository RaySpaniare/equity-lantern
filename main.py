# -*- coding: utf-8 -*-
'''
@File    :   main.py
@Time    :   2026-12-26
@Desc    :   make.fun 隔离判分入口。读取由参赛者创建的 predicted.gg 订单回执原文件，
             检查显示名、订单对象、绑定 ID、回执签名字段与字节上限，然后按字节复制到
             判分输出目录。服务端独立验证签名及交易窗口，本入口无需网络或交易凭据。
@Notice  :   Python 3.13 标准库。PREDICTED.json 由参赛者以真实绑定交易生成。
'''
import json
import os
import re
from pathlib import Path


def main():
    source = Path(__file__).resolve().with_name("PREDICTED.json")
    if not source.is_file():
        raise SystemExit("PREDICTED.json missing: add the real venue-issued binding before submission")
    raw = source.read_bytes()
    if len(raw) > 16_384:
        raise SystemExit("PREDICTED.json exceeds the grader limit")
    data = json.loads(raw.decode("utf-8"))
    if not (
        isinstance(data.get("handle"), str) and data["handle"]
        and re.fullmatch(r"mf1:[a-z2-7]{40}", data["order"]["client_order_id"])
        and isinstance(data["receipt"]["signature"], str)
        and data["receipt"]["signature"]
    ):
        raise SystemExit("PREDICTED.json does not match the binding schema")
    destination = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")) / source.name
    destination.write_bytes(raw)


if __name__ == "__main__":
    main()
