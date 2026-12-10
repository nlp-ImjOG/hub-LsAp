"""路由决策边界测试（纯函数，无 mock）。对应设计文档 §8.2 R1–R8。"""

import pytest

import config
from classifier import Route, decide_route


def test_r1_below_shopping_threshold(make_classification):
    result = make_classification(is_shopping=0.49, category="logistics", confidence=0.9)
    assert decide_route(result, 0.5, 0.6) is Route.NON_SHOPPING


def test_r2_exact_shopping_threshold_passes(make_classification):
    result = make_classification(is_shopping=0.50, category="logistics", confidence=0.9)
    assert decide_route(result, 0.5, 0.6) is Route.LOGISTICS


def test_r3_low_confidence_clarifies(make_classification):
    result = make_classification(is_shopping=0.9, category="pre_sale", confidence=0.59)
    assert decide_route(result, 0.5, 0.6) is Route.CLARIFY


def test_r4_exact_confidence_threshold_routes(make_classification):
    result = make_classification(is_shopping=0.9, category="pre_sale", confidence=0.60)
    assert decide_route(result, 0.5, 0.6) is Route.PRE_SALE


def test_r5_missing_confidence_treated_as_one(make_classification):
    result = make_classification(is_shopping=0.9, category="pre_sale", confidence=None)
    assert decide_route(result, 0.5, 0.6) is Route.PRE_SALE


def test_r6_category_outside_whitelist_clarifies(make_classification):
    result = make_classification(is_shopping=0.9, category="other", confidence=0.99)
    assert decide_route(result, 0.5, 0.6) is Route.CLARIFY


@pytest.mark.parametrize(
    ("category", "expected"),
    [
        ("pre_sale", Route.PRE_SALE),
        ("after_sale", Route.AFTER_SALE),
        ("logistics", Route.LOGISTICS),
        ("return_exchange", Route.RETURN_EXCHANGE),
    ],
)
def test_r7_four_valid_categories_route(make_classification, category, expected):
    result = make_classification(is_shopping=0.95, category=category, confidence=0.9)
    assert decide_route(result, 0.5, 0.6) is expected


def test_r8_default_thresholds_from_config(make_classification):
    # 不传阈值 → 使用 .env 配置（0.5 / 0.6）
    below = make_classification(is_shopping=config.SHOPPING_THRESHOLD - 0.01)
    assert decide_route(below) is Route.NON_SHOPPING
    above = make_classification(is_shopping=config.SHOPPING_THRESHOLD)
    assert decide_route(above) is not Route.NON_SHOPPING
