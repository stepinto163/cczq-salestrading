import json
import time
import xml.etree.ElementTree as ET
from collections import Counter
from .database import json_default


class Blocked(Exception):
    pass


class Report:
    def __init__(self, directory, run_id):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=False)
        self.run_id = run_id
        self.cases = []
        self.gaps = []
        self.plan = []
        self.current = None
        self.trace = (directory / "evidence.jsonl").open("w", encoding="utf-8")

    def evidence(self, record):
        self.trace.write(json.dumps({"caseId": self.current, **record}, ensure_ascii=False, default=json_default) + "\n")
        self.trace.flush()

    def case(self, identifier, page, description, action):
        if self.plan and identifier not in {item["id"] for item in self.plan}:
            raise ValueError("用例未登记到执行计划：" + identifier)
        if len(self.cases) >= 299 or any(item["id"] == identifier for item in self.cases):
            raise ValueError("用例超限或ID重复，不能截断后报告通过")
        self.current = identifier
        start = time.monotonic()
        status, detail = "PASS", ""
        try:
            action()
        except Blocked as error:
            status, detail = "BLOCKED", str(error)
        except Exception as error:
            status, detail = "FAIL", str(error)
        result = {"id": identifier, "page": page, "description": description, "status": status,
                  "elapsedMs": round((time.monotonic() - start) * 1000, 2), "detail": detail}
        definition = next((item for item in self.plan if item["id"] == identifier), {})
        result.update({key: definition[key] for key in ("purpose", "inputs", "expected", "preconditions") if key in definition})
        self.cases.append(result)
        print(f"{status:7} {identifier}: {description}" + (f" — {detail[:220]}" if detail else ""), flush=True)
        if len(self.cases) == 1 or len(self.cases) % 20 == 0 or status == "FAIL":
            self.save()
        self.current = None
        return status == "PASS"

    def complete_plan(self):
        completed = {case["id"] for case in self.cases}
        for item in self.plan:
            if item["id"] not in completed:
                self.cases.append({**item, "page": "未执行",
                                   "status": "BLOCKED", "elapsedMs": 0, "detail": "前置未通过或配置未满足，未执行"})

    def gap(self, identifier, reason, status="BLOCKED"):
        self.gaps.append({"id": identifier, "status": status, "reason": reason})

    def save(self):
        counts = Counter(case["status"] for case in self.cases)
        summary = {"runId": self.run_id, "plannedCount": len(self.plan), "counts": dict(counts), "coverageComplete": not self.gaps and not counts["BLOCKED"],
                   "cases": self.cases, "coverageGaps": self.gaps, "uiTested": False,
                   "allPassed": not self.gaps and not counts["BLOCKED"] and not counts["FAIL"] and bool(self.cases)}
        (self.directory / "report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=json_default), encoding="utf-8")
        lines = ["# FICC无界面功能回归", "", f"运行：{self.run_id}", "", f"通过 {counts['PASS']}；失败 {counts['FAIL']}；阻塞 {counts['BLOCKED']}；覆盖缺口 {len(self.gaps)}。UI未测试。", "",
                 "| 用例 | 页面/功能 | 状态 | 结果 |", "|---|---|---|---|"]
        for case in self.cases:
            detail = case["detail"].replace("|", "/").replace("\n", " ")
            lines.append(f"| {case['id']} | {case['page']} | {case['status']} | {detail or case['description']} |")
        lines += ["", "## 覆盖缺口", ""] + [f"- {gap['id']}：{gap['reason']}" for gap in self.gaps]
        lines += ["", "## 逐例说明", ""]
        for case in self.cases:
            lines += ["### " + case["id"], ""]
            for key, label in (("purpose", "测试目的"), ("inputs", "测试输入"), ("expected", "预期输出"), ("preconditions", "测试前提")):
                if key in case:
                    lines.append(f"- {label}：{case[key]}")
            lines += [f"- 实际结果：{case['status']}；{case['detail'] or case['description']}", ""]
        fields = {}
        for case in self.cases:
            parts = case["id"].split(".")
            if parts[0] == "filter" and len(parts) >= 5:
                fields.setdefault(parts[2], {}).setdefault(parts[1], Counter())[case["status"]] += 1
        if fields:
            pages = ["today", "history", "creditAll", "creditBest", "rateAll", "rateBest"]
            matrix = ["# 筛选字段实测矩阵", "", "单元格为通过/失败/阻塞数量；—表示本次未执行。", "",
                      "| 字段 | " + " | ".join(pages) + " |", "|---|" + "---|" * len(pages)]
            for field, results in sorted(fields.items()):
                counts_by_page = ["/".join(str(results[page][status]) for status in ("PASS", "FAIL", "BLOCKED")) if page in results else "—" for page in pages]
                matrix.append("| " + field + " | " + " | ".join(counts_by_page) + " |")
            (self.directory / "filters.md").write_text("\n".join(matrix), encoding="utf-8")
        (self.directory / "report.md").write_text("\n".join(lines), encoding="utf-8")
        suite = ET.Element("testsuite", name="FICC headless", tests=str(len(self.cases)), failures=str(counts["FAIL"]), skipped=str(counts["BLOCKED"]))
        for case in self.cases:
            node = ET.SubElement(suite, "testcase", name=case["id"], classname=case["page"], time=str(case["elapsedMs"] / 1000))
            if case["status"] != "PASS":
                ET.SubElement(node, "failure" if case["status"] == "FAIL" else "skipped", message=case["detail"])
        ET.ElementTree(suite).write(self.directory / "junit.xml", encoding="utf-8", xml_declaration=True)
        return summary

    def close(self):
        self.trace.close()
