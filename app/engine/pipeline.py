from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from .errors import EngineError, PipelineFailure, StepFailure
from .frames import Frame
from . import operators


@dataclass
class ExecutionOutcome:
    frame: Frame
    steps: list[dict[str, Any]]
    lineage: list[dict[str, Any]]


def execute_pipeline(spec: dict[str, Any], params: dict[str, Any], runtime: Any) -> ExecutionOutcome:
    frames: dict[str, Frame] = {}
    logs: list[dict[str, Any]] = []
    steps = spec.get("steps", [])
    for sequence, step in enumerate(steps, start=1):
        step_id = str(step.get("id") or f"step_{sequence}")
        title = str(step.get("title") or step_id)
        operator = str(step.get("op") or "")
        started = time.perf_counter()
        input_rows: int | None = None
        status = "success"
        message = ""
        try:
            if operator == "sql_query":
                frame = runtime.sql_query(step["source"], step["sql"])
            elif operator == "manual_targets":
                period = str(params.get(step.get("period_param", "period"), ""))
                frame = runtime.manual_targets(period)
            elif operator == "excel_batch":
                period = str(params.get(step.get("period_param", "period"), ""))
                frame = runtime.excel_batch(step["template"], period)
            elif operator == "join":
                left = _frame(frames, step.get("left"), "左表")
                right = _frame(frames, step.get("right"), "右表")
                input_rows = len(left) + len(right)
                frame, message = operators.join_frames(
                    left, right, how=step.get("how", "left"), on=step.get("on")
                )
            elif operator == "derive":
                source = _frame(frames, step.get("input"), "输入")
                input_rows = len(source)
                frame, message = operators.derive_frame(source, step.get("calculations", []))
            elif operator == "sort":
                source = _frame(frames, step.get("input"), "输入")
                input_rows = len(source)
                frame, message = operators.sort_frame(source, step.get("order_by", []))
            elif operator == "filter":
                source = _frame(frames, step.get("input"), "输入")
                input_rows = len(source)
                frame, message = operators.filter_frame(source, step.get("conditions", []), params)
            else:
                raise EngineError(f"不支持的加工算子：{operator}", "UNSUPPORTED_OPERATOR")
            elapsed = max(0, round((time.perf_counter() - started) * 1000))
            frames[step_id] = frame
            logs.append(
                {
                    "seq": sequence,
                    "step_id": step_id,
                    "title": title,
                    "operator": operator,
                    "input_rows": input_rows,
                    "output_rows": len(frame),
                    "duration_ms": elapsed,
                    "message": message or None,
                    "status": status,
                }
            )
        except Exception as exc:
            elapsed = max(0, round((time.perf_counter() - started) * 1000))
            if isinstance(exc, EngineError):
                message = exc.public_message
                code = exc.code
            else:
                message = "加工步骤执行失败，请检查来源数据格式或服务端日志。"
                code = "STEP_INTERNAL_ERROR"
            logs.append(
                {
                    "seq": sequence,
                    "step_id": step_id,
                    "title": title,
                    "operator": operator,
                    "input_rows": input_rows,
                    "output_rows": 0,
                    "duration_ms": elapsed,
                    "message": message,
                    "status": "failed",
                }
            )
            raise PipelineFailure(
                code=code,
                message=f"「{title}」失败：{message}",
                step_logs=logs,
                failed_step_id=step_id,
                failed_step_title=title,
            ) from exc

    if not steps or steps[-1].get("id") not in frames:
        raise PipelineFailure(
            code="NO_OUTPUT",
            message="数据集定义没有产生输出。",
            step_logs=logs,
        )
    output_fields = spec.get("output") or frames[str(steps[-1]["id"])].columns
    final = frames[str(steps[-1]["id"])]
    projected = [{field: row.get(field) for field in output_fields} for row in final.rows]
    output = Frame(
        columns=list(output_fields), rows=projected, lineage=final.lineage, notes=final.notes
    )
    return ExecutionOutcome(frame=output, steps=logs, lineage=final.lineage)


def _frame(frames: dict[str, Frame], name: Any, role: str) -> Frame:
    if name not in frames:
        raise EngineError(f"{role}步骤不存在：{name}", "FRAME_MISSING")
    return frames[str(name)]

