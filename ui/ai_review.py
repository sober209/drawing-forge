"""参数依据和单次调用费用的展示，不触发模型请求。"""
from decimal import Decimal
from html import escape

import streamlit as st

from forge import intake


def confirmation_markup(draft):
    rows = []
    for row in intake.confirm_rows(draft):
        value = row["值"]
        if isinstance(value, (int, float)):
            value = f"{value:g}"
        value = f"{value} {row['单位']}".strip()
        evidence = escape(str(row["依据"]), quote=True)
        rows.append(f'<tr><th scope="row">{escape(row["参数"])}</th><td>{escape(value)}</td>'
                    f'<td>{escape(row["状态"])}</td><td title="{evidence}">{evidence}</td></tr>')
    return ('<table class="df-confirm-table"><caption>待确认参数与原文依据</caption>'
            '<colgroup><col style="width:22%"><col style="width:20%"><col style="width:18%"><col style="width:40%"></colgroup>'
            '<thead><tr><th>参数</th><th>值</th><th>状态</th><th>原文依据</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>')


def render_confirmation(draft):
    st.html(confirmation_markup(draft))
    with st.expander("完整依据与提取来源"):
        for name in intake.FIELDS:
            candidate = draft.get(name)
            if candidate is None:
                continue
            # Model metadata is separate from the exact user quotation, including in narrow layouts.
            method = getattr(candidate, "extractor", "") or ("CSV 导入" if candidate.source == "CSV" else "本地规则识别")
            if candidate.status == "conflict":
                options = getattr(candidate, "_conflict", {})
                descriptions = [f"{value.raw}（{value.extractor or value.source}）" for value in options.values()]
                method = "；".join(descriptions) or "来源冲突，待人工确认"
            st.html(f'<div class="df-evidence"><strong>{escape(intake.LABEL[name])}</strong>'
                    f'<p>{escape(candidate.raw)}</p><small>来源：{escape(method)}</small></div>')


def _money(value):
    amount = Decimal(value)
    rounded = f"{amount:.8f}"
    if amount and Decimal(rounded) == 0:
        return format(amount.normalize(), "f")
    return rounded.rstrip("0").rstrip(".")


def render_usage(record):
    st.caption(f"最近一次成功提取：{record['服务']} / {record['模型']}")
    cost = record.get("费用估算") or {"status": "unavailable", "reason": "此历史调用没有费用明细。"}
    if cost["status"] == "estimated":
        low, high = _money(cost["minimum"]), _money(cost["maximum"])
        amount = low if low == high else f"{low}–{high}"
        st.markdown(f"**本次估算费用：¥{amount} 元（人民币）**")
    else:
        st.caption(f"本次费用暂不可估算：{cost['reason']}")
    with st.expander("本次用量与计价依据"):
        if cost["status"] == "estimated":
            st.caption(cost["basis"])
            currency = cost.get("original_currency", cost["currency"])
            st.caption(f"价格核对日期：{cost['verified_at']}；原始单价币种：{currency}。")
            st.markdown(f"[查看价格来源]({cost['source']})")
            if cost.get("fx"):
                fx = cost["fx"]
                st.caption(f"人民币参考折算：1 USD ≈ {_money(fx['usd_to_cny'])} CNY；汇率日期：{fx['verified_at']}，非实时结算汇率。")
                st.markdown(f"[查看 ECB 参考汇率来源]({fx['source']})")
            else:
                st.caption("直接按人民币单价估算，无需汇率换算。")
            if cost["cache_note"]:
                st.caption(cost["cache_note"])
            rows = []
            for row in cost["rows"]:
                tokens = "未返回" if row["tokens"] is None else str(row["tokens"])
                price = row["单价下限"] if row["单价下限"] == row["单价上限"] else f"{row['单价下限']}–{row['单价上限']}"
                rows.append(f'<tr><th scope="row">{escape(row["类别"])}</th><td>{tokens}</td><td>{escape(price)}</td></tr>')
            st.html('<table class="df-confirm-table"><caption>计费用量与单价</caption>'
                    '<colgroup><col style="width:38%"><col style="width:22%"><col style="width:40%"></colgroup>'
                    f'<thead><tr><th>类别</th><th>tokens</th><th>单价 / 百万 tokens（{escape(currency)}）</th></tr></thead>'
                    f'<tbody>{"".join(rows)}</tbody></table>')
            st.caption("计算方式：（未缓存输入 × 输入单价 + 缓存输入 × 缓存单价 + 输出 × 输出单价）÷ 1,000,000。")
        st.json({key: value for key, value in record.items() if key != "费用估算"})
        st.caption("仅估算本次成功提取的模型 token 费用，不是账单或累计支出；折扣、税费及失败请求可能产生的费用以服务商账单为准。")
