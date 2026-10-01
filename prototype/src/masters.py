"""合成マスタ(CSV)の読み込みと、マスタ内の文字列表現のパース。

すべて架空の合成データ。Layer1=荷主別の基本包括レート、Layer2=特別適用オーバーライド。
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path


class MasterError(ValueError):
    """マスタの形式不正。起動時に検出して画面に出す(サイレントに欠落させない)。"""


@dataclass(frozen=True)
class IncidentalRate:
    option_code: str
    display_name: str
    unit_type: str  # fixed / per_piece / per_30min
    unit_price: int
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class Override:
    override_id: str
    shipper_id: str
    dest_code: str  # 空文字なら仕向地を問わない
    valid_from: date
    valid_to: date
    target: str  # weight_tier_rates / min_charge / charter_base / charter_per_10km / incidental:<code>
    value: str
    note: str


@dataclass
class Masters:
    shippers: dict[str, dict] = field(default_factory=dict)  # shipper_id -> {display_name, aliases}
    layer1: dict[str, dict] = field(default_factory=dict)  # shipper_id -> {weight_tier_rates, min_charge, charter_base, charter_per_10km}
    incidentals: dict[str, IncidentalRate] = field(default_factory=dict)
    overrides: list[Override] = field(default_factory=list)
    destinations: dict[str, dict] = field(default_factory=dict)  # dest_code -> {prefecture, city, distance_km}


UNIT_TYPES = {"fixed", "per_piece", "per_30min"}
OVERRIDE_TARGETS = {"weight_tier_rates", "min_charge", "charter_base", "charter_per_10km"}


def parse_tiers(text: str) -> list[tuple[float, int]]:
    """'10:150|30:120' -> [(10.0, 150), (30.0, 120)](上限kg昇順)。"""
    tiers = []
    for part in text.split("|"):
        try:
            upper, rate = part.split(":")
            tiers.append((float(upper), int(rate)))
        except ValueError as e:
            raise MasterError(f"重量帯の形式が不正です: {text!r}") from e
    if not tiers or tiers != sorted(tiers):
        raise MasterError(f"重量帯は上限kgの昇順で書いてください: {text!r}")
    return tiers


def parse_charter(text: str) -> dict[str, int]:
    """車格別の金額 '2t:28000|4t:42000' -> {'2t': 28000, '4t': 42000}。"""
    try:
        return {k: int(v) for k, v in (p.split(":") for p in text.split("|"))}
    except ValueError as e:
        raise MasterError(f"チャーター料金の形式が不正です: {text!r}") from e


def _read(path: Path, required: set[str]) -> list[dict]:
    if not path.exists():
        raise MasterError(f"マスタが見つかりません: {path.name}")
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise MasterError(f"{path.name} に列がありません: {sorted(missing)}")
        return [{k: (v or "").strip() for k, v in row.items()} for row in reader]


def load_masters(data_dir: Path) -> Masters:
    m = Masters()
    for r in _read(data_dir / "shippers.csv", {"shipper_id", "display_name", "aliases"}):
        m.shippers[r["shipper_id"]] = {
            "display_name": r["display_name"],
            "aliases": tuple(a for a in r["aliases"].split("|") if a),
        }
    for r in _read(data_dir / "layer1_blanket.csv",
                   {"shipper_id", "weight_tier_rates", "min_charge", "charter_base", "charter_per_10km"}):
        m.layer1[r["shipper_id"]] = {
            "weight_tier_rates": parse_tiers(r["weight_tier_rates"]),
            "min_charge": int(r["min_charge"]),
            # チャーター = 車格ごとの基本額 + 10km単位の距離単価 × ceil(距離km/10)(I5、2026-10-01 運用者指示)
            "charter_base": parse_charter(r["charter_base"]),
            "charter_per_10km": parse_charter(r["charter_per_10km"]),
        }
    for r in _read(data_dir / "incidental_rates.csv", {"option_code", "display_name", "unit_type", "unit_price", "aliases"}):
        if r["unit_type"] not in UNIT_TYPES:
            raise MasterError(f"unit_type が不正です: {r['option_code']} {r['unit_type']}")
        m.incidentals[r["option_code"]] = IncidentalRate(
            r["option_code"], r["display_name"], r["unit_type"], int(r["unit_price"]),
            tuple(a for a in r["aliases"].split("|") if a),
        )
    for r in _read(data_dir / "layer2_override.csv",
                   {"override_id", "shipper_id", "dest_code", "valid_from", "valid_to", "target", "value"}):
        m.overrides.append(Override(
            r["override_id"], r["shipper_id"], r["dest_code"],
            date.fromisoformat(r["valid_from"]), date.fromisoformat(r["valid_to"]),
            r["target"], r["value"], r.get("note", ""),
        ))
    for r in _read(data_dir / "destinations.csv", {"dest_code", "prefecture", "city", "distance_km"}):
        m.destinations[r["dest_code"]] = {
            "prefecture": r["prefecture"], "city": r["city"], "distance_km": float(r["distance_km"]),
        }

    # 参照整合性: Layer1 が無い荷主・存在しない付帯コードへの上書きは起動時に止める
    for sid in m.shippers:
        if sid not in m.layer1:
            raise MasterError(f"Layer1 に荷主がありません: {sid}")
    for ov in m.overrides:
        if ov.target.startswith("incidental:"):
            if ov.target.split(":", 1)[1] not in m.incidentals:
                raise MasterError(f"{ov.override_id}: 存在しない付帯コードです: {ov.target}")
        elif ov.target not in OVERRIDE_TARGETS:
            raise MasterError(f"{ov.override_id}: 未対応の上書き対象です: {ov.target}")
    return m
