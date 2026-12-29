from __future__ import annotations


class EngineError(Exception):
    """可直接展示给使用者的、与具体步骤无关的失败。"""

    def __init__(self, message: str, code: str = "ENGINE_ERROR"):
        super().__init__(message)
        self.code = code
        self.public_message = message


class StepFailure(EngineError):
    def __init__(self, step_id: str, title: str, message: str, code: str = "STEP_FAILED"):
        super().__init__(message, code)
        self.step_id = step_id
        self.title = title


class PipelineFailure(Exception):
    def __init__(
        self,
        *,
        code: str,
        message: str,
        step_logs: list[dict],
        failed_step_id: str | None = None,
        failed_step_title: str | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.public_message = message
        self.step_logs = step_logs
        self.failed_step_id = failed_step_id
        self.failed_step_title = failed_step_title

