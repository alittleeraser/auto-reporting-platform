"""原44列统计表的可编辑声明式列定义（模板版递增台账）。"""

from __future__ import annotations

from typing import Any


def build_definition() -> dict[str, Any]:
    def col(code: str, header: str, width: int, fmt: str = "number2", **kw: Any) -> dict[str, Any]:
        return {"code": code, "header": header, "type": kw.pop("type", "formula"), "format": fmt, "width": width, **kw}

    main = [
        col("seq_no", "序号", 64, "text", type="constant", value="", position=1),
        col("year", "年", 70, "integer", type="field", field="confirm_year", position=2),
        col("month", "月", 60, "integer", type="field", field="confirm_month", position=3),
        col("declare_amount", "申报本月金额", 130, expression="ROUND({{confirmed_gross_rub}} * {{confirm_rate_frozen}}, 2)", position=4),
        col("declare_period", "申报所属期间", 110, "date", type="field", field="prev_month_start", position=5),
        col("apply_date", "申报日期", 105, "date", type="field", field="apply_date", position=6),
        col("approve_amount", "批复本月金额", 130, expression="ROUND({{confirmed_gross_rub}} * {{confirm_rate_frozen}}, 2)", position=7),
        col("approve_period", "批复所属期间", 110, "date", type="field", field="prev_month_start", position=8),
        col("approve_date", "批复日期", 105, "date", type="field", field="confirm_date", position=9),
        col("booked_gross", "账面结算含税", 130, expression="ROUND({{confirmed_gross_rub}} * {{confirm_rate_frozen}}, 2)", position=10),
        col("booked_net", "账面结算不含税", 130, expression="ROUND({{eff_net}} * {{confirm_rate_frozen}}, 2)", position=11),
        col("finance_period", "财务所属期间", 110, "date", type="field", field="month_start", position=12),
        col("prepay_ratio", "合同约定预收款比例", 120, "percent", type="field", field="prepay_ratio", position=13),
        col("received_prepay", "实收预收款金额", 130, expression="IF({{confirmed_gross_rub}} == 0, ROUND({{eff_received_gross}} * {{receipt_rate_frozen}}, 2), 0)", position=14),
        col("outstanding_prepay", "尚未抵扣预收款", 150, expression='PREV("outstanding_prepay") + {{received_prepay}} - {{prepay_ad}}', position=15),
        col("progress_ratio", "合同约定进度收款比例", 120, "percent", type="constant", value="0.9", position=16),
        col("receivable_progress", "已批复产值应收进度款", 155, expression="ROUND({{booked_gross}} * {{progress_ratio}}, 2)", position=17),
        col("finance_receivable", "财务部应收进度款", 130, "text", type="constant", value="", position=18),
        col("invoice_method", "开票方式", 95, "text", type="constant", value="电子发票", position=19),
        col("currency", "币种", 100, "text", type="constant", value="俄罗斯卢布", position=20),
        col("invoice_rub", "开票原币金额", 140, type="field", field="confirmed_gross_rub", position=21),
        col("invoice_cny", "开票人民币金额", 140, expression="ROUND({{confirmed_gross_rub}} * {{confirm_rate_frozen}}, 2)", position=22),
        col("invoice_no", "发票号", 165, "text", type="field", field="invoice_no", position=23),
        col("invoice_date", "开票日期", 105, "date", type="field", field="confirm_date", position=24),
        col("receipt_invoice_no", "收款对应发票号", 165, "text", type="field", field="invoice_no", position=25),
        col("receipt_original", "收款原币", 135, type="field", field="eff_received_gross", position=26),
        col("receipt_rate", "收款汇率", 85, type="field", field="receipt_rate_frozen", position=27),
        col("received_cny", "收款折合人民币", 140, expression="ROUND({{eff_received_gross}} * {{receipt_rate_frozen}}, 2)", position=28),
        col("draft", "汇票", 70, "text", type="constant", value="", position=29),
        col("prepay_ad", "抵扣预付款", 130, expression="ROUND(({{helper_prepay_base}} + {{helper_prepay_vat}}) * {{historical_rate}}, 2)", position=30),
        col("advance_paid", "抵扣代垫款", 90, "text", type="constant", value="", position=31),
        col("fx_total", "汇兑损益", 135, expression="ROUND({{helper_fx_net}} * (1 + {{vat_rate}}), 2)", position=32),
        col("received_total", "收款合计", 135, expression="ROUND({{received_cny}} + {{prepay_ad}} + {{fx_total}}, 2)", position=33),
        col("receipt_date", "收款日期", 105, "date", type="field", field="receipt_date", position=34),
        col("ar_balance", "应收账款余额", 130, expression='PREV("ar_balance") + {{receivable_progress}} - {{received_total}}', position=35),
        col("retention_balance", "合同资产-质保金余额", 130, "text", type="constant", value="", position=36),
        col("monthly_revenue", "主营业务收入", 140, type="field", field="main_revenue_month", position=37),
        col("cum_receipt_ratio", "计量收款比", 110, "percent", expression='safe_divide(RUNSUM("received_total"), RUNSUM("booked_gross"))', position=38),
        col("cash_collection_ratio", "营业收现率", 110, "percent", expression='safe_divide(RUNSUM("received_total"), RUNSUM("monthly_revenue"))', position=39),
        col("next_steps", "下一步工作安排", 150, "text", type="constant", value="", position=40),
        col("declare_terms", "合同约定申报条款", 200, "text", type="constant", value="当月上报上月产值", position=41),
        col("approve_terms", "合同约定批复条款", 250, "text", type="constant", value="业主签署KC2/KS-3/KS-6a报告（当月上报上月产值，业主30个工作日完成审批并付款）", position=42),
        col("collection_terms", "合同约定收款条款", 250, "text", type="constant", value="业主签署KC2/KS-3/KS-6a报告（当月上报上月产值，业主30个工作日完成审批并付款）", position=43),
        col("ar_fx", "财务费用-汇兑损益", 140, expression="ROUND({{helper_fx_net}} * (1 + {{vat_rate}}), 2)", position=44),
    ]
    helpers = [
        col("helper_prepay_base", "辅助：抵减预付进度款合计", 150, expression="ROUND({{eff_prepay1}} + {{eff_prepay2}} + {{eff_prepay3}} + {{makeup_prepay_offset_rub}}, 2)", export=False),
        col("helper_retention_tax", "辅助：履约保证金税费", 135, expression="ROUND({{eff_retention}} * {{vat_rate}}, 2)", export=False),
        col("helper_prepay_vat", "辅助：抵减预付税费", 135, expression="{{eff_vat}} - {{eff_received_vat}} - {{helper_retention_tax}}", export=False),
        col("helper_vat_out", "辅助：销项税额", 125, expression="ROUND({{confirmed_gross_rub}} * {{confirm_rate_frozen}}, 2) - ROUND({{eff_net}} * {{confirm_rate_frozen}}, 2)", export=False),
        col("helper_input_tax", "辅助：进项税额", 125, expression="ROUND({{helper_prepay_vat}} * {{confirm_rate_frozen}}, 2)", export=False),
        col("helper_other_receivable", "辅助：其他应收-履约保证金", 155, expression="ROUND({{confirm_rate_frozen}} * {{eff_retention}} * (1 + {{vat_rate}}), 2)", export=False),
        col("helper_fine_cny", "辅助：业主罚款人民币", 135, expression="ROUND({{owner_fine_rub}} * {{receipt_rate_frozen}}, 2)", export=False),
        col("helper_deferred_tax", "辅助：合同负债待转销项税", 150, expression="ROUND({{helper_prepay_vat}} * {{historical_rate}}, 2)", export=False),
        col("helper_fx_net", "辅助：汇兑损益不含税", 145, expression="ROUND({{helper_deferred_tax}} + ROUND({{receipt_rate_frozen}} * {{eff_net}}, 2) + {{helper_vat_out}} - {{received_cny}} - {{prepay_ad}} - {{helper_input_tax}} - {{helper_fine_cny}} - {{helper_other_receivable}}, 2)", export=False),
    ]
    return {
        "columns": main + helpers,
        "rules": {"periodField": "confirm_date", "sort": "seq", "rowMode": "one_per_invoice", "templateStartRow": 7},
    }
