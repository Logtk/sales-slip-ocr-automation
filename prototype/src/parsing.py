"""LLM が読み取った「伝票に書かれている文字列」を、型付きの値へ決定論的に変換する。

LLM には変換させない(仕様書001 §6)。変換できない場合は None を返し、呼び出し側で警告にする。
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date


def normalize(text: str | None) -> str:
    """全角/半角ゆれを吸収し、前後空白を落とす。"""
    return unicodedata.normalize("NFKC", text or "").strip()


_NUM = r"(\d+(?:\.\d+)?)"


def parse_weight(text: str | None) -> float | None:
    """'12.5kg' / '12,5 KG' / '230' -> float。"""
    t = normalize(text).replace(",", ".").lower()
    m = re.search(_NUM, t)
    return float(m.group(1)) if m else None


def parse_pieces(text: str | None) -> int | None:
    m = re.search(r"\d+", normalize(text))
    return int(m.group()) if m else None


def parse_dims(text: str | None) -> tuple[float, float, float] | None:
    """'80×60×50' / '80x60x50cm' / '80*60*50' -> (80, 60, 50)。3辺そろわなければ None。"""
    nums = re.findall(_NUM, normalize(text).replace(",", "."))
    if len(nums) != 3:
        return None
    return tuple(float(n) for n in nums)  # type: ignore[return-value]


def parse_date(text: str | None) -> date | None:
    """'2026/09/28' / '2026-9-28' / '2026年9月28日' -> date。"""
    m = re.search(r"(\d{4})\D+(\d{1,2})\D+(\d{1,2})", normalize(text))
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def parse_vehicle(text: str | None) -> str | None:
    """'4t' / '4トン' / '4t車' -> '4t'。空欄・'なし' は None(チャーターなし)。"""
    t = normalize(text).lower()
    if not t or t in {"なし", "無", "-", "ー"}:
        return None
    m = re.search(r"(\d+)\s*(?:t|トン)", t)
    return f"{m.group(1)}t" if m else t  # 解釈できない表記はそのまま返し、マスタ照合で警告にする
