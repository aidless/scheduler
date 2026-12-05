"""plan_executor 校验/解析的边界回归（2026-12-05 五问审计）。

这些用例都是「畸形 LLM 输出不能让调度器崩掉」：verify_plan 是确定性校验器，
遇到非 dict 子任务/非字符串 id/空 id 必须返回错误，而不是 AttributeError/TypeError；
extract_plan_json 必须能跳过说明文字里的无关 JSON 对象，而不是只试首个花括号。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from plan_executor import extract_plan_json, verify_plan

SUB = {"text": "t", "preset": "standard", "depends_on": []}


def test_verify_plan_non_dict_subtask_returns_error():
    errors, _ = verify_plan({"subtasks": ["oops"]})
    assert errors, "非 dict 子任务应报错，而不是让 .get 崩掉"


def test_verify_plan_unhashable_id_returns_error():
    errors, _ = verify_plan({"subtasks": [{"id": ["x"], **SUB}]})
    assert errors, "非字符串 id 应报错，而不是 set(ids) 抛 unhashable"


def test_verify_plan_empty_id_is_error():
    errors, _ = verify_plan({"subtasks": [{"id": "", **SUB}]})
    assert errors, "空 id 无法被 depends_on 引用，必须报错"


def test_verify_plan_non_dict_plan_returns_error():
    errors, _ = verify_plan("not a plan")
    assert errors, "计划本身不是 JSON 对象时应报错"


def test_extract_plan_json_scans_past_non_plan_object():
    text = (
        '先说明 {"foo": 1} 再给计划 '
        '{"subtasks": [{"id": "s1", "text": "t", "preset": "standard"}]}'
    )
    plan = extract_plan_json(text)
    assert plan is not None
    assert [s["id"] for s in plan["subtasks"]] == ["s1"]
