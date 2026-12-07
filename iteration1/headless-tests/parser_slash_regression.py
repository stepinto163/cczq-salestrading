"""真实网关只读识别回归；不确认报价、不写业务数据库。"""
import argparse
import json
from decimal import Decimal
from pathlib import Path

from cgws_ficc_tests.transport import Gateway


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    config_path = args.config.resolve()
    config = json.loads(config_path.read_text(encoding="utf-8"))
    bid = "4.54Y + 5Y 232680014.IB 26中行二级资本债02BC 1.865/-- 1000(*)/--(*) 票面1.93% AAA/AAA 中债1.8894 到期日2036-06-16"
    offer = "57D 112691032.IB 26达州银行CD003 --/1.69 --(*)/1000(*) 票面2.02% AA/-- 中债1.6998 到期日2027-01-26"
    # 预期来自报价原文，不能从待测接口输出反推。真实券必须在测试环境基础资料中存在。
    cases = [
        ("截图买价", bid, [("1", "1.865", "1000")]),
        ("截图卖价", offer, [("2", "1.69", "1000")]),
        ("买卖批量", bid + "\n" + offer, [("1", "1.865", "1000"), ("2", "1.69", "1000")]),
        ("双边不同报量", "232680014.IB 1.865/1.875 1000(*)/2000(*)", [("1", "1.865", "1000"), ("2", "1.875", "2000")]),
        ("双边普通报量", "232680014.IB 1.865/1.875 1000/2000", [("1", "1.865", "1000"), ("2", "1.875", "2000")]),
        ("双边共享报量", "232680014.IB 1.865/1.875 1000", [("1", "1.865", "1000"), ("2", "1.875", "1000")]),
        ("缺边普通报量", "232680014.IB 1.865/-- 2000/--", [("1", "1.865", "2000")]),
        ("不借用卖量", "232680014.IB 1.865/-- --(*)/2000(*)", [("1", "1.865", None)]),
        ("不借用买量", "232680014.IB --/1.875 1000(*)/--(*)", [("2", "1.875", None)]),
        ("原显式买价", "bid 232680014.IB 1.865 1000 T+1", [("1", "1.865", "1000")]),
        ("原显式卖价", "ofr 112691032.IB 1.69 1000 T+1", [("2", "1.69", "1000")]),
        ("永续期限", "2.30Y + N 232680014.IB 1.865/-- 1000(*)/--(*) T+0 到期日2036-06-16", [("1", "1.865", "1000")]),
        ("明确到期口径", "4.54Y + 5Y 232680014.IB 1.865/-- 1000(*)/--(*) 到期收益率 T+1 到期日2036-06-16", [("1", "1.865", "1000")]),
        ("净价括号回归", "bid 232680014.IB 100.12(净) 1000 T+1", [("1", "100.12", "1000")]),
    ]
    evidence = {"cases": [], "passed": False, "uiVerified": False, "qaVerified": False,
                "writesBusinessData": False, "checks": 0}
    gateway = None

    def equal(actual, expected, label):
        evidence["checks"] += 1
        assert actual == expected, f"{label}: actual={actual!r}, expected={expected!r}"

    def number(value):
        return None if value is None or value == "" else Decimal(str(value))

    try:
        gateway = Gateway(config["gateway"], config["accounts"]["trader"], lambda event: None)
        for name, text, expected in cases:
            for server, topic in [("ParserSvr", "stc.parser.bond"), ("QuoteSvr", "ficc.quote.accurate.identify")]:
                response = gateway.request(topic, {"content": text, "raw": True,
                    "userName": config["accounts"]["trader"]["username"]}, server=server)
                equal(response.get("Code"), "0000", name + "响应码")
                raw = server == "ParserSvr"
                rows = response["Datas"]["lstQuote"] if raw else response["Data"]["Datas"]
                equal(len(rows), len(expected), name + "行数")
                observed = []
                for row, (side, price, quantity) in zip(rows, expected):
                    actual_side = {"bid": "1", "ofr": "2"}.get(row.get("Direction")) if raw else row.get("side")
                    actual_price = row.get("Price" if raw else "price")
                    actual_quantity = row.get("Volume" if raw else "qty")
                    equal(actual_side, side, name + "方向")
                    equal(number(actual_price), number(price), name + "价格")
                    equal(number(actual_quantity), number(quantity), name + "报量")
                    settlement = row.get("settlementDay" if raw else "settlType")
                    equal(settlement, ("+0" if raw else "1") if name == "永续期限" else ("+1" if raw else "2"), name + "清算速度")
                    if name == "截图买价":
                        equal("到期" in row.get("PriceTag", "") if raw else row.get("yieldType"), False if raw else "2", "到期日不覆盖行权口径")
                    if name == "明确到期口径":
                        equal("到期" in row.get("PriceTag", "") if raw else row.get("yieldType"), True if raw else "1", "明确到期口径保留")
                    if name == "净价括号回归":
                        equal(row.get("priceType"), 1 if raw else "1", "净价类型")
                    observed.append({"side": actual_side, "price": actual_price, "quantity": actual_quantity,
                                     "settlement": settlement})
                evidence["cases"].append({"name": name, "topic": topic, "rows": observed, "passed": True})
        evidence["passed"] = True
    except Exception as error:
        evidence["failure"] = str(error)
        raise
    finally:
        if gateway is not None:
            gateway.close()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"passed": evidence["passed"], "checks": evidence["checks"],
                          "requests": len(evidence["cases"])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
