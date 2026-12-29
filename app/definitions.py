"""版本化的报表与逻辑数据集定义（种子版本）。

定义属于受控配置，不从前端接收加工代码。每次发布产生新版本，已发布版本不原地修改。
"""

from __future__ import annotations

DATASET_SPEC = {
    "code": "project_monthly_output",
    "version": 1,
    "name": "项目月度产值执行数据集",
    "description": "将项目合同基础、手工月度目标和固定模板实际上报按项目编码关联，得到带完成率和差额的项目级逻辑数据集。",
    "parameters": [
        {
            "name": "period",
            "label": "归属期间",
            "type": "period",
            "required": True,
            "default": "2026-11",
        },
        {
            "name": "keyword",
            "label": "项目",
            "type": "text",
            "required": False,
            "default": "",
            "placeholder": "项目名称或编码",
            "max_length": 80,
        },
    ],
    "steps": [
        {
            "id": "projects",
            "title": "读取项目与合同基础信息",
            "op": "sql_query",
            "source": "demo_sql",
            "sql": (
                "SELECT project_code, project_name, sector_code, sector_name, "
                "manager_name, contract_amount_yuan FROM dbo.project_master "
                "WHERE is_active = 1"
            ),
        },
        {
            "id": "targets",
            "title": "读取本期手工目标",
            "op": "manual_targets",
            "period_param": "period",
        },
        {
            "id": "actuals",
            "title": "读取本期实际完成批次",
            "op": "excel_batch",
            "template": "monthly_actual",
            "period_param": "period",
        },
        {
            "id": "with_targets",
            "title": "按项目编码关联月度目标",
            "op": "join",
            "left": "projects",
            "right": "targets",
            "how": "left",
            "on": [["project_code", "project_code"]],
        },
        {
            "id": "joined",
            "title": "按项目编码关联实际完成",
            "op": "join",
            "left": "with_targets",
            "right": "actuals",
            "how": "left",
            "on": [["project_code", "project_code"]],
        },
        {
            "id": "calculated",
            "title": "计算完成率、差额与执行状态",
            "op": "derive",
            "input": "joined",
            "calculations": [
                {
                    "name": "completion_rate",
                    "op": "ratio",
                    "numerator": "actual_amount_yuan",
                    "denominator": "target_amount_yuan",
                },
                {
                    "name": "variance_yuan",
                    "op": "subtract",
                    "left": "actual_amount_yuan",
                    "right": "target_amount_yuan",
                },
                {
                    "name": "status",
                    "op": "classify",
                    "input": "completion_rate",
                    "missing": "待上报",
                    "rules": [
                        {"gte": "1", "label": "超额完成"},
                        {"gte": "0.8", "label": "正常推进"},
                    ],
                    "default": "需关注",
                },
            ],
        },
        {
            "id": "sorted",
            "title": "按业务板块和完成率排序",
            "op": "sort",
            "input": "calculated",
            "order_by": [
                {"field": "sector_code", "direction": "asc"},
                {"field": "completion_rate", "direction": "desc"},
            ],
        },
        {
            "id": "filtered",
            "title": "应用项目筛选条件",
            "op": "filter",
            "input": "sorted",
            "conditions": [
                {
                    "fields": ["project_name", "project_code"],
                    "op": "contains",
                    "param": "keyword",
                }
            ],
        },
    ],
    "output": [
        "project_code",
        "project_name",
        "sector_code",
        "sector_name",
        "manager_name",
        "contract_amount_yuan",
        "target_amount_yuan",
        "actual_amount_yuan",
        "completion_rate",
        "variance_yuan",
        "status",
    ],
}


REPORT_SPEC = {
    "code": "project_monthly_output",
    "version": 1,
    "name": "项目月度产值执行表",
    "category": "经营分析",
    "eyebrow": "月度经营 · 执行分析",
    "description": "融合项目合同基础、手工月度目标与实际上报批次，按业务板块查看当月产值完成进度。",
    "owner": "经营管理部",
    "dataset_code": "project_monthly_output",
    "dataset_version": 1,
    "group_by": "sector_name",
    "subtotal_label": "板块小计",
    "total_label": "合计",
    "columns": [
        {"key": "seq", "label": "序号", "type": "index", "width": 56, "align": "center"},
        {
            "key": "project_code",
            "label": "项目编码",
            "type": "link",
            "width": 142,
            "group": "项目信息",
        },
        {
            "key": "project_name",
            "label": "项目名称",
            "type": "text",
            "width": 218,
            "group": "项目信息",
        },
        {
            "key": "sector_name",
            "label": "业务板块",
            "type": "text",
            "width": 104,
            "group": "项目信息",
        },
        {
            "key": "manager_name",
            "label": "项目经理",
            "type": "text",
            "width": 96,
            "group": "项目信息",
        },
        {
            "key": "contract_amount_yuan",
            "label": "合同额",
            "type": "wan",
            "width": 132,
            "align": "right",
            "group": "合同与目标",
            "total": "sum",
        },
        {
            "key": "target_amount_yuan",
            "label": "月度目标",
            "type": "wan",
            "width": 132,
            "align": "right",
            "group": "合同与目标",
            "total": "sum",
        },
        {
            "key": "actual_amount_yuan",
            "label": "实际完成",
            "type": "wan",
            "width": 132,
            "align": "right",
            "group": "月度执行",
            "total": "sum",
        },
        {
            "key": "completion_rate",
            "label": "完成率",
            "type": "percent",
            "width": 106,
            "align": "right",
            "group": "月度执行",
            "total": "ratio",
            "ratio_of": ["actual_amount_yuan", "target_amount_yuan"],
        },
        {
            "key": "variance_yuan",
            "label": "差额",
            "type": "wan",
            "width": 132,
            "align": "right",
            "group": "月度执行",
            "total": "sum",
        },
        {
            "key": "status",
            "label": "执行状态",
            "type": "tag",
            "width": 106,
            "align": "center",
        },
    ],
}
