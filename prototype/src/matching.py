"""抽出文字列とマスタの照合(荷主・仕向地・付帯作業)。すべて決定論的処理。"""
from __future__ import annotations

import math
import re

from .masters import Masters
from .parsing import normalize


def match_shipper(name: str | None, masters: Masters) -> str | None:
    """伝票の荷主名 -> shipper_id。最長一致の別名を採用し、照合できなければ None。"""
    t = normalize(name)
    if not t:
        return None
    best, best_len = None, 0
    for sid, info in masters.shippers.items():
        for alias in info["aliases"]:
            if alias in t and len(alias) > best_len:
                best, best_len = sid, len(alias)
    return best


def match_destination(address: str | None, masters: Masters) -> str | None:
    """住所 -> dest_code。都道府県+市区の両方を含む行のみ一致とする。"""
    t = normalize(address)
    for code, d in masters.destinations.items():
        if d["prefecture"] in t and d["city"] in t:
            return code
    return None


_SPLIT = re.compile(r"[、,，/／・\n]+")
_NONE_WORDS = {"", "なし", "無", "特になし", "-", "ー"}


def match_options(instructions: str | None, pieces: int | None, masters: Masters
                  ) -> tuple[list[tuple[str, int]], list[str]]:
    """付帯指示の自由記述 -> ([(option_code, 数量)], 警告)。

    数量: fixed=1、per_piece=個数、per_30min=記載分数を30分単位で切り上げ。
    どのコードにも該当しない断片は警告として返す(勝手に捨てない)。
    """
    found: dict[str, int] = {}
    warnings: list[str] = []
    for frag in _SPLIT.split(normalize(instructions)):
        frag = frag.strip()
        if frag in _NONE_WORDS:
            continue
        hit = None
        for code, rate in masters.incidentals.items():
            if any(a in frag for a in rate.aliases):
                hit = rate
                break
        if hit is None:
            warnings.append(f"付帯指示をマスタと照合できません: 「{frag}」")
            continue
        if hit.unit_type == "fixed":
            qty = 1
        elif hit.unit_type == "per_piece":
            if not pieces:
                warnings.append(f"{hit.display_name}: 個数が読めないため数量を決められません")
                continue
            qty = pieces
        else:  # per_30min
            m = re.search(r"(\d+)\s*分", frag)
            h = re.search(r"(\d+(?:\.\d+)?)\s*時間", frag)
            minutes = int(m.group(1)) if m else (float(h.group(1)) * 60 if h else None)
            if not minutes:
                warnings.append(f"{hit.display_name}: 時間の記載が読めません(「{frag}」)")
                continue
            qty = math.ceil(minutes / 30)
        found[hit.option_code] = found.get(hit.option_code, 0) + qty
    return list(found.items()), warnings
