from __future__ import annotations

from decimal import Decimal
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


TEMPLATE_CODE = "monthly_actual"
TEMPLATE_VERSION = 1
TEMPLATE_SHEET = "月度实际完成"
TEMPLATE_COLUMNS = ["项目编码", "期间", "实际完成额（元）", "备注"]


def to_yuan(wan: str | Decimal) -> Decimal:
    return (Decimal(str(wan)) * Decimal("10000")).quantize(Decimal("0.01"))


PROJECTS: list[dict[str, Any]] = [
    {
        "project_code": "PRJ-2026-001",
        "project_name": "北岭清洁能源站一期",
        "sector_code": "S01",
        "sector_name": "能源工程",
        "manager_name": "陈知行",
        "contract_wan": "38650.00",
    },
    {
        "project_code": "PRJ-2026-002",
        "project_name": "东岚燃机联合循环项目",
        "sector_code": "S01",
        "sector_name": "能源工程",
        "manager_name": "周予安",
        "contract_wan": "74200.00",
    },
    {
        "project_code": "PRJ-2026-003",
        "project_name": "澄江分布式储能示范",
        "sector_code": "S01",
        "sector_name": "能源工程",
        "manager_name": "林书远",
        "contract_wan": "12860.00",
    },
    {
        "project_code": "PRJ-2026-004",
        "project_name": "云川化工新材料一体化",
        "sector_code": "S02",
        "sector_name": "工业建设",
        "manager_name": "顾南乔",
        "contract_wan": "96500.00",
    },
    {
        "project_code": "PRJ-2026-005",
        "project_name": "临海高端装备制造基地",
        "sector_code": "S02",
        "sector_name": "工业建设",
        "manager_name": "沈言川",
        "contract_wan": "52900.00",
    },
    {
        "project_code": "PRJ-2026-006",
        "project_name": "北辰特种材料配套工程",
        "sector_code": "S02",
        "sector_name": "工业建设",
        "manager_name": "苏映雪",
        "contract_wan": "31800.00",
    },
    {
        "project_code": "PRJ-2026-007",
        "project_name": "青禾城市更新示范区",
        "sector_code": "S03",
        "sector_name": "基础设施",
        "manager_name": "贺景明",
        "contract_wan": "61300.00",
    },
    {
        "project_code": "PRJ-2026-008",
        "project_name": "松原综合交通枢纽",
        "sector_code": "S03",
        "sector_name": "基础设施",
        "manager_name": "唐予辰",
        "contract_wan": "83500.00",
    },
    {
        "project_code": "PRJ-2026-009",
        "project_name": "河口片区市政配套",
        "sector_code": "S03",
        "sector_name": "基础设施",
        "manager_name": "温书宁",
        "contract_wan": "27600.00",
    },
    {
        "project_code": "PRJ-2026-010",
        "project_name": "澜溪流域水环境治理",
        "sector_code": "S04",
        "sector_name": "环保水务",
        "manager_name": "江晚舟",
        "contract_wan": "45700.00",
    },
    {
        "project_code": "PRJ-2026-011",
        "project_name": "南汀再生水利用工程",
        "sector_code": "S04",
        "sector_name": "环保水务",
        "manager_name": "许清和",
        "contract_wan": "22400.00",
    },
    {
        "project_code": "PRJ-2026-012",
        "project_name": "栖原固废资源化中心",
        "sector_code": "S04",
        "sector_name": "环保水务",
        "manager_name": "闻溪亭",
        "contract_wan": "18900.00",
    },
]


TARGETS_WAN: dict[str, dict[str, str]] = {
    "2026-10": {
        "PRJ-2026-001": "2950.00",
        "PRJ-2026-002": "5400.00",
        "PRJ-2026-003": "1200.00",
        "PRJ-2026-004": "7000.00",
        "PRJ-2026-005": "3900.00",
        "PRJ-2026-006": "2500.00",
        "PRJ-2026-007": "4500.00",
        "PRJ-2026-008": "5800.00",
        "PRJ-2026-009": "2200.00",
        "PRJ-2026-010": "3400.00",
        "PRJ-2026-011": "1700.00",
        "PRJ-2026-012": "1500.00",
    },
    "2026-11": {
        "PRJ-2026-001": "3200.00",
        "PRJ-2026-002": "5800.00",
        "PRJ-2026-003": "1350.00",
        "PRJ-2026-004": "7600.00",
        "PRJ-2026-005": "4250.00",
        "PRJ-2026-006": "2680.00",
        "PRJ-2026-007": "4860.00",
        "PRJ-2026-008": "6200.00",
        "PRJ-2026-009": "2400.00",
        "PRJ-2026-010": "3650.00",
        "PRJ-2026-011": "1850.00",
        "PRJ-2026-012": "1600.00",
    },
}


ACTUALS_WAN: dict[str, dict[str, str | None]] = {
    "2026-10": {
        "PRJ-2026-001": "3020.00",
        "PRJ-2026-002": "5100.00",
        "PRJ-2026-003": "1260.00",
        "PRJ-2026-004": "7240.00",
        "PRJ-2026-005": "3680.00",
        "PRJ-2026-006": "1840.00",
        "PRJ-2026-007": "4580.00",
        "PRJ-2026-008": "6050.00",
        "PRJ-2026-009": "2080.00",
        "PRJ-2026-010": "3310.00",
        "PRJ-2026-011": "1760.00",
        "PRJ-2026-012": "1420.00",
    },
    "2026-11": {
        "PRJ-2026-001": "3460.50",
        "PRJ-2026-002": "5260.00",
        "PRJ-2026-003": "1180.25",
        "PRJ-2026-004": "8120.00",
        "PRJ-2026-005": "3520.80",
        "PRJ-2026-006": "1905.00",
        "PRJ-2026-007": "4915.00",
        "PRJ-2026-008": "5320.00",
        "PRJ-2026-009": "2150.60",
        "PRJ-2026-010": "3325.00",
        "PRJ-2026-011": "1520.00",
        "PRJ-2026-012": None,
    },
}


REVISED_ACTUALS_WAN: dict[str, str] = {
    "PRJ-2026-001": "3460.50",
    "PRJ-2026-002": "5260.00",
    "PRJ-2026-003": "1210.75",
    "PRJ-2026-004": "8265.00",
    "PRJ-2026-005": "3520.80",
    "PRJ-2026-006": "2034.50",
    "PRJ-2026-007": "4915.00",
    "PRJ-2026-008": "5320.00",
    "PRJ-2026-009": "2150.60",
    "PRJ-2026-010": "3325.00",
    "PRJ-2026-011": "1520.00",
    "PRJ-2026-012": "1498.00",
}


def _decimal_text(value: str | Decimal) -> str:
    return format(Decimal(str(value)).quantize(Decimal("0.01")), "f")


def actual_rows_for(period: str, *, revised: bool = False) -> list[dict[str, Any]]:
    source = REVISED_ACTUALS_WAN if revised else ACTUALS_WAN[period]
    name_by_code = {item["project_code"]: item["project_name"] for item in PROJECTS}
    rows: list[dict[str, Any]] = []
    for code, wan in source.items():
        if wan is None:
            continue
        rows.append(
            {
                "项目编码": code,
                "期间": period,
                "实际完成额（元）": float(to_yuan(wan)),
                "备注": name_by_code.get(code, "") + (" · 修订上报" if revised else ""),
            }
        )
    return rows


def invalid_actual_rows() -> list[dict[str, Any]]:
    return [
        {"项目编码": "PRJ-2026-001", "期间": "2026-11", "实际完成额（元）": 3360.00, "备注": "正常行"},
        {"项目编码": "PRJ-2026-002", "期间": "2026-11", "实际完成额（元）": None, "备注": "缺少金额"},
        {"项目编码": "PRJ-2026-099", "期间": "2026-11", "实际完成额（元）": 800.00, "备注": "未知项目"},
        {"项目编码": "PRJ-2026-004", "期间": "2026-10", "实际完成额（元）": 7000.00, "备注": "期间不一致"},
        {"项目编码": "PRJ-2026-001", "期间": "2026-11", "实际完成额（元）": 3500.00, "备注": "重复项目"},
        {"项目编码": "PRJ-2026-003", "期间": "2026-11", "实际完成额（元）": -20.00, "备注": "负数"},
    ]


def build_actual_workbook(rows: list[dict[str, Any]] | None = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = TEMPLATE_SHEET
    header_fill = PatternFill("solid", fgColor="1F6FEB")
    header_font = Font(name="Microsoft YaHei", color="FFFFFF", bold=True, size=11)
    body_font = Font(name="Microsoft YaHei", color="1F2D3D", size=10)
    thin = Side(style="thin", color="D9E3EF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.append(TEMPLATE_COLUMNS)
    widths = [20, 12, 23, 40]
    for index, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(index)].width = width
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border
    ws.row_dimensions[1].height = 26
    ws.freeze_panes = "A2"

    for row in rows or []:
        ws.append([row.get(column) for column in TEMPLATE_COLUMNS])
        row_index = ws.max_row
        for col_index in range(1, len(TEMPLATE_COLUMNS) + 1):
            cell = ws.cell(row=row_index, column=col_index)
            cell.font = body_font
            cell.border = border
            cell.alignment = Alignment(
                horizontal="right" if col_index == 3 else "left", vertical="center"
            )
            if col_index == 3:
                cell.number_format = "#,##0.00"
        ws.row_dimensions[row_index].height = 22

    stream = BytesIO()
    wb.save(stream)
    wb.close()
    return stream.getvalue()


def template_bytes() -> bytes:
    return build_actual_workbook([])


def baseline_bytes(period: str) -> bytes:
    return build_actual_workbook(actual_rows_for(period))


def revised_bytes() -> bytes:
    return build_actual_workbook(actual_rows_for("2026-11", revised=True))


def invalid_bytes() -> bytes:
    return build_actual_workbook(invalid_actual_rows())

