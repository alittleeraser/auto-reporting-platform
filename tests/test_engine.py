from __future__ import annotations

from decimal import Decimal

import pytest

from app.engine.errors import EngineError, PipelineFailure
from app.engine.frames import Frame
from app.engine.operators import derive_frame, filter_frame, join_frames, sort_frame
from app.engine.pipeline import execute_pipeline
from app.services.runtime import validate_readonly_sql


def frame(rows, columns=None, lineage=None):
    return Frame(columns or list(rows[0].keys()), rows, lineage or [])


def test_left_join_keeps_unmatched_and_skips_right_key():
    left = frame(
        [
            {"code": "A", "name": "甲", "target": Decimal("100")},
            {"code": "B", "name": "乙", "target": Decimal("200")},
            {"code": "C", "name": "丙", "target": Decimal("300")},
        ]
    )
    right = frame([{"code": "A", "actual": Decimal("80")}, {"code": "B", "actual": Decimal("230")}])
    merged, message = join_frames(left, right, how="left", on=[["code", "code"]])
    assert [row["code"] for row in merged.rows] == ["A", "B", "C"]
    assert [row["actual"] for row in merged.rows] == [Decimal("80"), Decimal("230"), None]
    assert "匹配 2 行" in message
    assert merged.columns == ["code", "name", "target", "actual"]


def test_derive_handles_decimal_zero_and_missing():
    source = frame(
        [
            {"actual": Decimal("100"), "target": Decimal("80")},
            {"actual": Decimal("50"), "target": Decimal("100")},
            {"actual": Decimal("10"), "target": Decimal("0")},
            {"actual": None, "target": Decimal("100")},
        ]
    )
    derived, _ = derive_frame(
        source,
        [
            {"name": "rate", "op": "ratio", "numerator": "actual", "denominator": "target"},
            {"name": "gap", "op": "subtract", "left": "actual", "right": "target"},
            {
                "name": "status",
                "op": "classify",
                "input": "rate",
                "missing": "待上报",
                "rules": [{"gte": "1", "label": "超额"}, {"gte": "0.8", "label": "正常"}],
                "default": "关注",
            },
        ],
    )
    assert [row["rate"] for row in derived.rows] == [Decimal("1.250000"), Decimal("0.500000"), None, None]
    assert [row["gap"] for row in derived.rows] == [Decimal("20"), Decimal("-50"), Decimal("10"), None]
    assert [row["status"] for row in derived.rows] == ["超额", "关注", "待上报", "待上报"]


def test_sort_puts_nulls_last_in_both_directions():
    source = frame(
        [
            {"sector": "B", "rate": Decimal("0.9")},
            {"sector": "A", "rate": None},
            {"sector": "A", "rate": Decimal("0.8")},
            {"sector": "A", "rate": Decimal("1.1")},
        ]
    )
    ordered, _ = sort_frame(
        source,
        [{"field": "sector", "direction": "asc"}, {"field": "rate", "direction": "desc"}],
    )
    assert [(row["sector"], row["rate"]) for row in ordered.rows] == [
        ("A", Decimal("1.1")),
        ("A", Decimal("0.8")),
        ("A", None),
        ("B", Decimal("0.9")),
    ]


def test_filter_is_case_insensitive_contains_and_skips_empty_param():
    source = frame(
        [
            {"code": "PRJ-001", "name": "North Plant"},
            {"code": "PRJ-002", "name": "South Plant"},
            {"code": "PRJ-003", "name": None},
        ]
    )
    condition = [{"fields": ["name", "code"], "op": "contains", "param": "keyword"}]
    all_rows, _ = filter_frame(source, condition, {"keyword": "   "})
    assert len(all_rows.rows) == 3
    matched, _ = filter_frame(source, condition, {"keyword": "north"})
    assert [row["code"] for row in matched.rows] == ["PRJ-001"]
    by_code, _ = filter_frame(source, condition, {"keyword": "002"})
    assert [row["code"] for row in by_code.rows] == ["PRJ-002"]


def test_sql_allowlist_accepts_select_and_rejects_writes():
    validate_readonly_sql("SELECT a FROM dbo.t WHERE x = 1;")
    validate_readonly_sql("WITH q AS (SELECT 1 AS a) SELECT * FROM q")
    for unsafe in (
        "UPDATE t SET a=1",
        "SELECT 1; DROP TABLE t",
        "SELECT * INTO hacked FROM t",
        "DELETE FROM t",
        "SELECT 1 -- comment",
        "EXEC sp_who",
    ):
        with pytest.raises(EngineError):
            validate_readonly_sql(unsafe)


class FakeRuntime:
    def __init__(self, fail_on=None):
        self.fail_on = fail_on

    def sql_query(self, source, sql):
        if self.fail_on == "sql":
            raise EngineError("模拟数据库不可用", "SQL_SOURCE_FAILED")
        return frame(
            [{"code": "A", "target": Decimal("100")}, {"code": "B", "target": Decimal("200")}],
            lineage=[{"kind": "sql", "name": "projects", "detail": "fake"}],
        )

    def excel_batch(self, template, period):
        return frame(
            [{"code": "A", "actual": Decimal("110")}],
            lineage=[{"kind": "excel", "name": "actuals", "detail": "fake"}],
        )


def test_pipeline_executes_steps_and_keeps_lineage_without_mutating_inputs():
    spec = {
        "steps": [
            {"id": "p", "title": "项目", "op": "sql_query", "source": "x", "sql": "SELECT 1"},
            {"id": "a", "title": "实际", "op": "excel_batch", "template": "t", "period_param": "period"},
            {"id": "j", "title": "关联", "op": "join", "left": "p", "right": "a", "how": "left", "on": [["code", "code"]]},
            {
                "id": "d",
                "title": "计算",
                "op": "derive",
                "input": "j",
                "calculations": [
                    {"name": "rate", "op": "ratio", "numerator": "actual", "denominator": "target"}
                ],
            },
        ],
        "output": ["code", "actual", "rate"],
    }
    outcome = execute_pipeline(spec, {"period": "2026-11"}, FakeRuntime())
    assert outcome.frame.columns == ["code", "actual", "rate"]
    assert [row["actual"] for row in outcome.frame.rows] == [Decimal("110"), None]
    assert [item["kind"] for item in outcome.lineage] == ["sql", "excel"]
    assert [step["status"] for step in outcome.steps] == ["success"] * 4
    assert outcome.steps[-1]["output_rows"] == 2


def test_failure_returns_partial_step_logs():
    spec = {
        "steps": [
            {"id": "p", "title": "项目", "op": "sql_query", "source": "x", "sql": "SELECT 1"},
            {"id": "a", "title": "实际", "op": "excel_batch", "template": "t"},
        ]
    }
    with pytest.raises(PipelineFailure) as caught:
        execute_pipeline(spec, {"period": "2026-11"}, FakeRuntime(fail_on="sql"))
    failure = caught.value
    assert failure.failed_step_id == "p"
    assert failure.public_message.startswith("「项目」失败")
    assert failure.step_logs[-1]["status"] == "failed"


def test_missing_join_key_is_reported():
    left = frame([{"code": "A"}])
    right = frame([{"project_code": "A"}])
    with pytest.raises(EngineError, match="关联键不存在"):
        join_frames(left, right, on=[["code", "code"]])
