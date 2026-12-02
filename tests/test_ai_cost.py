"""验证缓存计价、峰谷区间、价格绑定和未知信息的处理。"""
from decimal import Decimal
import unittest

from forge.ai_cost import estimate_cost, usage_counts, USD_TO_CNY


PRICING = {"model": "test-model", "currency": "CNY", "input_per_million": "2",
           "cached_input_per_million": "0.5", "output_per_million": "8",
           "source": "https://example.com/pricing", "verified_at": "2026-12-03"}


class AICostTests(unittest.TestCase):
    def test_deepseek_517_tokens_with_cache_and_peak_range(self):
        cost = estimate_cost("deepseek", "deepseek-flash", {"prompt_tokens": 400, "completion_tokens": 117,
                             "total_tokens": 517, "prompt_cache_hit_tokens": 100, "prompt_cache_miss_tokens": 300})
        self.assertEqual(cost["status"], "estimated")
        self.assertEqual(cost["currency"], "CNY")
        self.assertEqual(Decimal(cost["minimum"]), Decimal("0.000770"))
        self.assertEqual(Decimal(cost["maximum"]), Decimal("0.001540"))
        self.assertIsNone(cost["fx"])
        self.assertEqual([row["tokens"] for row in cost["rows"]], [300, 100, 117])

    def test_openai_cached_input_is_subset_not_extra_charge(self):
        counts = usage_counts("openai", {"input_tokens": 400, "output_tokens": 117, "total_tokens": 517,
                                        "input_tokens_details": {"cached_tokens": 100}, "output_tokens_details": {"reasoning_tokens": 50}})
        cost = estimate_cost("openai", "test-model", counts, PRICING)
        self.assertEqual(Decimal(cost["minimum"]), Decimal("0.001586"))
        self.assertEqual(cost["minimum"], cost["maximum"])
        self.assertEqual(cost["currency"], "CNY")

    def test_total_tokens_alone_cannot_determine_cost(self):
        self.assertEqual(estimate_cost("deepseek", "deepseek-flash", {"total_tokens": 517})["status"], "unavailable")

    def test_usd_pricing_converts_amount_and_preserves_original_rates(self):
        cost = estimate_cost("openai", "test-model", {"input_tokens": 400, "output_tokens": 117,
                             "cached_input_tokens": 100}, PRICING | {"currency": "USD"})
        self.assertEqual(cost["currency"], "CNY")
        self.assertEqual(cost["original_currency"], "USD")
        self.assertEqual(Decimal(cost["original_minimum"]), Decimal("0.001586"))
        self.assertEqual(Decimal(cost["minimum"]), Decimal("0.001586") * USD_TO_CNY)
        self.assertEqual(cost["rows"][0]["单价下限"], "2")
        self.assertEqual(cost["fx"]["verified_at"], "2026-12-02")
        self.assertTrue(cost["fx"]["source"].startswith("https://www.ecb.europa.eu/"))

    def test_missing_cached_counts_produces_explicit_range(self):
        cost = estimate_cost("openai", "test-model", {"input_tokens": 400, "output_tokens": 117}, PRICING)
        self.assertEqual(Decimal(cost["minimum"]), Decimal("0.001136"))
        self.assertEqual(Decimal(cost["maximum"]), Decimal("0.001736"))
        self.assertIn("未返回缓存", cost["cache_note"])

    def test_cache_misses_can_determine_hits(self):
        cost = estimate_cost("deepseek", "deepseek-flash", {"prompt_tokens": 400, "completion_tokens": 117,
                                                              "prompt_cache_miss_tokens": 300})
        self.assertEqual(cost["rows"][1]["tokens"], 100)

    def test_invalid_or_inconsistent_counts_do_not_produce_money(self):
        base = {"prompt_tokens": 400, "completion_tokens": 117}
        for overrides in ({"total_tokens": 500}, {"prompt_cache_hit_tokens": 401},
                          {"prompt_cache_hit_tokens": 100, "prompt_cache_miss_tokens": 301},
                          {"prompt_cache_hit_tokens": 100, "cached_input_tokens": 101},
                          {"prompt_tokens": True}, {"completion_tokens": -1}, {"prompt_cache_hit_tokens": "100"}):
            with self.subTest(overrides=overrides):
                self.assertEqual(estimate_cost("deepseek", "deepseek-flash", base | overrides)["status"], "unavailable")

    def test_prices_must_match_model_and_have_valid_rates_and_provenance(self):
        counts = {"input_tokens": 100, "output_tokens": 10}
        for overrides in ({"model": "other"}, {"input_per_million": -1}, {"output_per_million": "NaN"},
                          {"cached_input_per_million": True}, {"currency": "EUR"}, {"source": ""}, {"verified_at": ""}):
            with self.subTest(overrides=overrides):
                self.assertEqual(estimate_cost("openai", "test-model", counts, PRICING | overrides)["status"], "unavailable")
        self.assertEqual(estimate_cost("openai", "test-model", counts)["status"], "unavailable")
        self.assertEqual(estimate_cost("deepseek", "unknown-model", {"prompt_tokens": 100, "completion_tokens": 10})["status"], "unavailable")

    def test_configured_zero_rates_are_valid_and_free_usage_is_explicit(self):
        pricing = PRICING | {key: 0 for key in ("input_per_million", "cached_input_per_million", "output_per_million")}
        cost = estimate_cost("openai", "test-model", {"input_tokens": 400, "output_tokens": 117}, pricing)
        self.assertEqual(Decimal(cost["minimum"]), Decimal(0))
        self.assertEqual(Decimal(cost["maximum"]), Decimal(0))

    def test_usage_parser_preserves_provider_cache_fields(self):
        counts = usage_counts("deepseek", {"prompt_tokens": 400, "completion_tokens": 117,
                              "prompt_cache_hit_tokens": 100, "prompt_cache_miss_tokens": 300,
                              "prompt_tokens_details": {"cached_tokens": 100}})
        self.assertEqual(counts["cached_input_tokens"], 100)
        self.assertEqual(counts["prompt_cache_hit_tokens"], 100)
        self.assertEqual(usage_counts("openai", {"input_tokens": True, "output_tokens": -1}), {})


if __name__ == "__main__":
    unittest.main()
