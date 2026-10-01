"""AC-3: 同じファイルで Gemini を二度呼ばない / CSV の重複防止。実 API は使わない。"""
from datetime import date

import src.extractor as ex
from src.export import append_settled, to_row


def test_同一ハッシュは2回目以降呼ばない(tmp_path):
    calls = []

    def fake(image, mime):
        calls.append(image)
        return {"slip_no": "SL-1"}

    cache = ex.ExtractionCache(tmp_path)
    files = [("a.png", b"img-a"), ("a_copy.png", b"img-a"), ("b.jpg", b"img-b")]
    r1 = ex.extract_many(files, fake, cache)
    assert len(calls) == 2  # 同じ中身は同一バッチ内でも1回
    r2 = ex.extract_many(files, fake, cache)  # Streamlit の再実行を想定
    assert len(calls) == 2
    assert all(v["cached"] for v in r2.values())
    assert set(r1) == set(r2)


def test_失敗しても全体を止めない(tmp_path, monkeypatch):
    monkeypatch.setattr(ex.time, "sleep", lambda s: None)

    def boom(image, mime):
        raise TimeoutError("timeout")

    r = ex.extract_many([("a.png", b"x"), ("c.pdf", b"y")], boom, ex.ExtractionCache(tmp_path))
    assert [v["ok"] for v in r.values()] == [False, False]
    assert not list(tmp_path.glob("*.json"))  # 失敗はキャッシュしない


def test_CSVは同じ伝票を2回確定しても1行(tmp_path):
    path = tmp_path / "settled.csv"
    fields = {"slip_id": "SL-1", "pickup_date": date(2026, 9, 28), "options": [("TIME_SPEC", 1)]}
    result = {"tariff": {"total_fee": 3500, "applied_overrides": []}, "status": "auto_approved"}
    assert append_settled(path, to_row(fields, result, "h1", "t")) is True
    assert append_settled(path, to_row(fields, result, "h1", "t")) is False
    assert append_settled(path, to_row(fields, result, "h2", "t")) is True  # 再スキャン(別画像)は別行
    assert len(path.read_text(encoding="utf-8-sig").strip().splitlines()) == 3


def test_429は示された秒数だけ待つ():
    assert ex._retry_wait(RuntimeError("429 ... Please retry in 27.7s."), 0) == 28.7
    assert ex._retry_wait(RuntimeError("429 retry in 300s"), 0) == ex.MAX_WAIT_SEC
    assert ex._retry_wait(TimeoutError("timeout"), 2) == 4
