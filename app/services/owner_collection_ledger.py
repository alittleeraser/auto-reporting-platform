"""原内置业主收款统计台账的通用声明式定义。"""

from __future__ import annotations

from typing import Any


def build_definition() -> dict[str, Any]:
    """返回与用户自建递增台账相同的 columns/rules 结构。"""
    def c(code: str, header: str, width: int = 150, fmt: str = "number2", **extra: Any) -> dict[str, Any]:
        return {"code": code, "header": header, "type": extra.pop("type", "formula"), "format": fmt, "width": width, **extra}

    columns = [
        c("invoice_no", "发票号", 170, "text", type="field", field="invoice_no"),
        c("confirm_date", "确认日期", 110, "date", type="field", field="confirm_date"),
        c("receipt_date", "收款日期", 110, "date", type="field", field="receipt_date"),
        c("confirmed_gross_rub", "确认进度含税（卢布）", 170, type="field", field="confirmed_gross_rub"),
        c("confirm_rate", "确认汇率", 95, type="field", field="confirm_rate_frozen"),
        c("gross_cny", "确认含税人民币", 150, expression="ROUND({{confirmed_gross_rub}} * {{confirm_rate_frozen}}, 2)"),
        c("net_rub", "确认进度不含税（卢布）", 170, type="field", field="eff_net"),
        c("net_cny", "确认不含税人民币", 150, expression="ROUND({{eff_net}} * {{confirm_rate_frozen}}, 2)"),
        c("vat_rub", "增值税额（卢布）", 150, type="field", field="eff_vat"),
        c("retention_rub", "履约保证金（卢布）", 150, type="field", field="eff_retention"),
        c("prepay_ratio", "合同约定预收款比例", 130, "percent", type="field", field="prepay_ratio"),
        c("prepay_deduct_rub", "抵减预付进度款合计（卢布）", 190, expression="ROUND({{eff_prepay1}} + {{eff_prepay2}} + {{eff_prepay3}} + {{makeup_prepay_offset_rub}}, 2)"),
        c("retention_tax", "履约保证金税费", 130, expression="ROUND({{eff_retention}} * {{vat_rate}}, 2)"),
        c("prepay_vat", "抵减预付税费", 130, expression="{{eff_vat}} - {{eff_received_vat}} - {{retention_tax}}"),
        c("prepay_ad", "抵扣预付款（人民币）", 150, expression="ROUND(({{prepay_deduct_rub}} + {{prepay_vat}}) * {{historical_rate}}, 2)"),
        c("received_net_rub", "实收不含税（卢布）", 150, type="field", field="eff_received_net"),
        c("received_vat", "实收增值税（卢布）", 150, type="field", field="eff_received_vat"),
        c("received_gross_rub", "实收含税（卢布）", 150, type="field", field="eff_received_gross"),
        c("receipt_rate", "收款汇率", 95, type="field", field="receipt_rate_frozen"),
        c("received_gross_cny", "实收含税人民币", 150, expression="ROUND({{eff_received_gross}} * {{receipt_rate_frozen}}, 2)"),
        c("received_net_cny", "实收不含税人民币", 150, expression="ROUND({{eff_received_net}} * {{receipt_rate_frozen}}, 2)"),
        c("contract_progress_ratio", "合同约定进度收款比例", 120, "percent", type="constant", value="0.9"),
        c("receivable_progress", "已批复产值应收进度款", 170, expression="ROUND({{gross_cny}} * {{contract_progress_ratio}}, 2)"),
        c("outstanding_prepay", "尚未抵扣预收款", 160, expression='PREV("outstanding_prepay") + IF({{confirmed_gross_rub}} == 0, {{received_gross_cny}}, 0) - {{prepay_ad}}'),
        c("vat_out", "销项税额（人民币）", 140, expression="ROUND({{confirmed_gross_rub}} * {{confirm_rate_frozen}}, 2) - {{net_cny}}"),
        c("deferred_tax", "合同负债待转销项税额", 160, expression="ROUND({{prepay_vat}} * {{historical_rate}}, 2)"),
        c("input_tax", "进项税额", 120, expression="ROUND({{prepay_vat}} * {{confirm_rate_frozen}}, 2)"),
        c("other_receivable", "其他应收款-履约保证金", 170, expression="ROUND({{confirm_rate_frozen}} * {{eff_retention}} * (1 + {{vat_rate}}), 2)"),
        c("fine_cny", "业主罚款折人民币", 130, expression="ROUND({{owner_fine_rub}} * {{receipt_rate_frozen}}, 2)"),
        c("fx_net", "汇兑损益（不含税）", 145, expression="{{deferred_tax}} + ROUND({{receipt_rate_frozen}} * {{eff_net}}, 2) + {{vat_out}} - {{received_gross_cny}} - {{prepay_ad}} - {{input_tax}} - {{fine_cny}} - {{other_receivable}}"),
        c("fx_total", "汇兑损益含税（人民币）", 150, expression="ROUND({{fx_net}} * (1 + {{vat_rate}}), 2)"),
        c("received_total", "收款合计（人民币）", 150, expression="ROUND({{received_gross_cny}} + {{prepay_ad}} + {{fx_total}}, 2)"),
        c("ar_balance", "应收账款余额", 140, expression='PREV("ar_balance") + {{receivable_progress}} - {{received_total}}'),
        c("cum_receipt_ratio", "累计计量收款比", 130, "percent", expression='safe_divide(RUNSUM("received_total"), RUNSUM("gross_cny"))'),
        c("owner_fine_rub", "业主罚款（卢布）", 130, type="field", field="owner_fine_rub"),
    ]
    rules = {"periodField": "confirm_date", "sort": "seq", "rowMode": "one_per_invoice"}
    return {"columns": columns, "rules": rules}
