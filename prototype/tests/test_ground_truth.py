"""合成伝票の正解文字列を「完璧に読めた」前提で流し、期待運賃と一致するか(OCR を除いた E2E)。"""
import json
from pathlib import Path

import pytest

from src.pipeline import evaluate, parse_extraction

GT = json.loads((Path(__file__).resolve().parents[1] / "data/samples/ground_truth.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("slip", GT, ids=[s["case"] for s in GT])
def test_正解データで期待運賃になる(slip, masters):
    fields, warn = parse_extraction(slip, masters)
    r = evaluate(fields, masters, warn)
    total = r["tariff"]["total_fee"] if r["tariff"] else None
    assert total == slip["expected_total"], r["review_reasons"]


def test_自動承認されるのは通常系だけ(masters):
    status = {}
    for s in GT:
        fields, warn = parse_extraction(s, masters)
        status[s["slip_no"]] = evaluate(fields, masters, warn)["status"]
    auto = {k for k, v in status.items() if v == "auto_approved"}
    assert auto == {"SL-000101", "SL-000102", "SL-000106"}
