from src.pipeline import evaluate, parse_extraction

BASE = {
    "slip_no": "SL-000101", "shipper_name": "ダミー電子工業", "pickup_date": "2026/09/28",
    "dest_address": "大阪府大阪市中央区9-9-9", "pieces": "1", "weight": "25kg",
    "dimensions": "", "charter_vehicle": "", "instructions": "時間指定",
    "slip_type": "handwritten", "field_confidence": {}, "raw_text": "",
}


def run(masters, **over):
    fields, warn = parse_extraction({**BASE, **over}, masters)
    return fields, evaluate(fields, masters, warn)


def test_問題なければ自動承認(masters):
    fields, r = run(masters)
    assert r["status"] == "auto_approved", r["review_reasons"]
    assert r["tariff"]["total_fee"] == 3500


def test_LLMの確信度は判定に使わない(masters):
    _, r = run(masters, field_confidence={"weight": 5})
    assert r["status"] == "auto_approved"


def test_必須欠損は要確認_計算できなくても落ちない(masters):
    _, r = run(masters, weight="")
    assert r["status"] == "needs_review"
    assert any("重量" in x for x in r["review_reasons"])


def test_範囲外_照合不可_チャーター_Layer2は要確認(masters):
    assert run(masters, weight="0kg")[1]["status"] == "needs_review"
    _, r = run(masters, shipper_name="架空でない会社")
    assert any("荷主名をマスタと照合できません" in x for x in r["review_reasons"])
    assert run(masters, charter_vehicle="4t")[1]["status"] == "needs_review"
    _, r = run(masters, shipper_name="ダミー情報システム", dest_address="東京都千代田区1-1")
    assert r["tariff"]["rate_basis"] == "special" and r["status"] == "needs_review"
    _, r = run(masters, instructions="冷蔵保管")
    assert r["status"] == "needs_review"
