"""用供应商 token 明细估算费用。价格与用量不完整时不编造金额。"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Mapping

DEEPSEEK_SOURCE = "https://api-docs.deepseek.com/zh-cn/quick_start/pricing"
MILLION = Decimal(1_000_000)
# ECB reference snapshot: EUR/USD 1.0856, EUR/CNY 7.2306; not a settlement rate.
USD_TO_CNY = Decimal("7.2306") / Decimal("1.0856")
FX_SOURCE = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
FX_DATE = "2026-12-02"


def usage_counts(provider: str, data: Mapping) -> dict[str, int]:
    """保留服务商用量字段，并提取已经包含在输入总数中的缓存部分。"""
    if not isinstance(data, Mapping):
        return {}
    keys = (("prompt_tokens", "completion_tokens", "total_tokens", "prompt_cache_hit_tokens", "prompt_cache_miss_tokens")
            if provider == "deepseek" else ("input_tokens", "output_tokens", "total_tokens"))
    result = {key: value for key in keys if isinstance(value := data.get(key), int)
              and not isinstance(value, bool) and value >= 0}
    details = data.get("prompt_tokens_details" if provider == "deepseek" else "input_tokens_details")
    if isinstance(details, Mapping):
        value = details.get("cached_tokens")
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            result["cached_input_tokens"] = value
    return result


def _rate(value):
    if isinstance(value, bool) or value is None:
        raise ValueError
    try:
        rate = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError from None
    if not rate.is_finite() or rate < 0:
        raise ValueError
    return rate


def estimate_cost(provider: str, model: str, usage: Mapping, pricing: Mapping | None = None) -> dict:
    """峰谷价/未知缓存明细形成范围；自定义价格必须绑定同一模型。"""
    unknown = lambda reason: {"status": "unavailable", "reason": reason}
    input_key, output_key = (("prompt_tokens", "completion_tokens") if provider == "deepseek"
                             else ("input_tokens", "output_tokens"))
    input_count, output_count = usage.get(input_key), usage.get(output_key)
    valid_count = lambda n: isinstance(n, int) and not isinstance(n, bool) and n >= 0
    if not valid_count(input_count) or not valid_count(output_count):
        return unknown("缺少输入或输出 token 明细，不能用总 token 数推算费用。")
    total = usage.get("total_tokens")
    if total is not None and (not valid_count(total) or total != input_count + output_count):
        return unknown("token 总数与输入、输出明细不一致，暂不估算。")

    cached = usage.get("prompt_cache_hit_tokens") if provider == "deepseek" else usage.get("cached_input_tokens")
    nested = usage.get("cached_input_tokens")
    if provider == "deepseek":
        miss = usage.get("prompt_cache_miss_tokens")
        if cached is None:
            cached = nested
        elif nested is not None and nested != cached:
            return unknown("缓存命中统计相互矛盾，暂不估算。")
        if cached is not None and (not valid_count(cached) or cached > input_count):
            return unknown("缓存命中用量不合法，暂不估算。")
        if miss is not None:
            if not valid_count(miss) or miss > input_count:
                return unknown("缓存未命中用量不合法，暂不估算。")
            if cached is None:
                cached = input_count - miss
            elif cached + miss != input_count:
                return unknown("缓存用量与输入总数不一致，暂不估算。")
    if cached is not None and (not valid_count(cached) or cached > input_count):
        return unknown("缓存命中用量不合法，暂不估算。")

    if pricing is not None:
        if not isinstance(pricing, Mapping) or pricing.get("model") != model:
            return unknown("计价配置与本次模型不一致，请更新服务端价格配置。")
        try:
            currency = pricing["currency"]
            if currency not in ("USD", "CNY"):
                raise ValueError
            rates = [tuple(_rate(pricing[key]) for key in ("input_per_million", "cached_input_per_million", "output_per_million"))]
            source, date = pricing["source"], pricing["verified_at"]
            if not isinstance(source, str) or not source.startswith("https://") or not isinstance(date, str) or not date.strip():
                raise ValueError
        except (KeyError, ValueError):
            return unknown("单价配置不完整或不合法，需要币种、三种单价、来源和核对日期。")
        basis = "按管理员配置的模型单价估算"
    elif provider == "deepseek" and model == "deepseek-flash":
        # 官方人民币价快照，2026-12-03 核对。峰谷时段涉及中国公休日，不猜测具体费率。
        rates = [(Decimal('1'), Decimal('.02'), Decimal('4')),
                 (Decimal('2'), Decimal('.04'), Decimal('8'))]
        currency, source, date = "CNY", DEEPSEEK_SOURCE, "2026-12-03"
        basis = "DeepSeek 官方人民币峰谷单价区间；未判定本次实际计费时段"
    else:
        return unknown("尚未配置此模型单价，请在服务端配置后查看费用估算。")

    candidates = []
    cached_counts = [cached] if cached is not None else [0, input_count]
    for input_rate, cached_rate, output_rate in rates:
        for cached_count in cached_counts:
            candidates.append(((input_count - cached_count) * input_rate + cached_count * cached_rate + output_count * output_rate) / MILLION)
    rows = []
    for label, counts in (("输入（未命中缓存）", None if cached is None else input_count - cached),
                          ("输入（缓存命中）", cached), ("输出", output_count)):
        index = {"输入（未命中缓存）": 0, "输入（缓存命中）": 1, "输出": 2}[label]
        values = [rate[index] for rate in rates]
        rows.append({"类别": label, "tokens": counts, "单价下限": str(min(values)), "单价上限": str(max(values))})
    minimum, maximum = min(candidates), max(candidates)
    fx = None
    if currency == "USD":
        fx = {"usd_to_cny": str(USD_TO_CNY), "source": FX_SOURCE, "verified_at": FX_DATE}
        minimum, maximum = minimum * USD_TO_CNY, maximum * USD_TO_CNY
    return {"status": "estimated", "currency": "CNY", "minimum": str(minimum),
            "maximum": str(maximum), "basis": basis, "source": source, "verified_at": date,
            "original_currency": currency, "original_minimum": str(min(candidates)),
            "original_maximum": str(max(candidates)), "fx": fx,
            "cache_note": "" if cached is not None else "未返回缓存明细，区间覆盖输入全部命中到全部未命中的情况。",
            "rows": rows}
