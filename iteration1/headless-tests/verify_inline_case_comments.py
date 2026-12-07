"""检查逐例说明是否与实际执行清单一一对应；不登录，不访问数据库，不写报价。

测试目的：防止只在独立文档写说明、源码遗漏具体用例。
测试输入：当前catalog计划和suite.py用例调用旁的中文注释。
预期输出：219个用例ID均唯一出现，目的/输入/预期/前提均与该用例对应，源码可编译。
运行：python -X utf8 verify_inline_case_comments.py
"""
from pathlib import Path
import re
from cgws_ficc_tests.catalog import plan


def main():
    source_path = Path(__file__).resolve().parent / "cgws_ficc_tests" / "suite.py"
    source = source_path.read_text(encoding="utf-8")
    compile(source, str(source_path), "exec")
    blocks = {}
    current = None
    for line in source.splitlines():
        match = re.match(r"\s*# 用例 ID：(\S+)", line)
        if match:
            current = match.group(1)
            if "<" in current:
                current = None
                continue
            if current in blocks:
                raise AssertionError("源码注释用例ID重复：" + current)
            blocks[current] = []
        elif current and line.lstrip().startswith("#"):
            blocks[current].append(line.strip())
        else:
            current = None
    cases = plan("functional", {})
    if set(blocks) != {case["id"] for case in cases}:
        raise AssertionError("源码注释与执行用例清单不一致")
    for case in cases:
        comments = "\n".join(blocks[case["id"]])
        for key, label in (("purpose", "测试目的"), ("inputs", "测试输入"), ("expected", "预期输出"), ("preconditions", "测试前提")):
            if "# " + label + "：" + case[key] not in comments:
                raise AssertionError(case["id"] + " 缺少或错配 " + label)
    print(f"通过：{len(cases)}个用例的ID/目的/输入/预期/前提均位于实际测试源码中；未执行业务测试。")


if __name__ == "__main__":
    main()
