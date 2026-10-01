"""二層レートモデルによる運賃計算(LLM 不使用・決定論的)。

計算ルール(仕様書001 実装時の解釈 I5):
- 適用重量 = max(実重量, 縦×横×高さcm÷6000×個数) を 1kg 単位で切り上げ
- 重量運賃 = 適用重量が収まる最初の重量帯の kg 単価 × 適用重量。最低運賃を下回れば最低運賃
- チャーター時は 車格の基本額 + 10km単位の距離単価 × ceil(仕向地までの距離km/10)(重量運賃は計算しない)
- Layer2 は Layer1 の項目を「項目単位で置換」する(加算・掛け率はしない)。
  車格別の項目(charter_base / charter_per_10km)は、上書き値に書かれた車格だけを置換する
- 金額は円未満切り捨て
"""
from __future__ import annotations

import math
from datetime import date

from config import VOLUMETRIC_DIVISOR
from .masters import Masters, parse_charter, parse_tiers


class TariffError(ValueError):
    """計算に必要な値・マスタが無い。呼び出し側で要確認として扱う。"""


def chargeable_weight(weight_kg: float, dims_cm: tuple[float, float, float] | None, pieces: int) -> int:
    volumetric = 0.0
    if dims_cm:
        l, w, h = dims_cm
        volumetric = l * w * h / VOLUMETRIC_DIVISOR * max(pieces, 1)
    # 浮動小数の誤差で 1kg 余計に切り上げないよう、丸めてから切り上げる
    return math.ceil(round(max(weight_kg, volumetric), 6))


def applicable_overrides(masters: Masters, shipper_id: str, dest_code: str | None, pickup_date: date) -> list:
    return [
        ov for ov in masters.overrides
        if ov.shipper_id == shipper_id
        and (not ov.dest_code or ov.dest_code == dest_code)
        and ov.valid_from <= pickup_date <= ov.valid_to
    ]


def calculate_tariff(
    shipper_id: str,
    pickup_date: date,
    weight_kg: float | None,
    dims_cm: tuple[float, float, float] | None,
    pieces: int,
    is_charter: bool,
    vehicle_class: str | None,
    options: list[tuple[str, int]],
    dest_code: str | None,
    masters: Masters,
) -> dict:
    if shipper_id not in masters.layer1:
        raise TariffError(f"Layer1 に荷主がありません: {shipper_id}")

    # Layer1 をコピーし、該当する Layer2 で項目単位に置換する
    l1 = masters.layer1[shipper_id]
    tiers = list(l1["weight_tier_rates"])
    min_charge = l1["min_charge"]
    charter_base = dict(l1["charter_base"])
    charter_per_10km = dict(l1["charter_per_10km"])
    unit_prices = {c: r.unit_price for c, r in masters.incidentals.items()}

    applied = applicable_overrides(masters, shipper_id, dest_code, pickup_date)
    for ov in applied:
        if ov.target == "weight_tier_rates":
            tiers = parse_tiers(ov.value)
        elif ov.target == "min_charge":
            min_charge = int(ov.value)
        elif ov.target == "charter_base":
            charter_base.update(parse_charter(ov.value))
        elif ov.target == "charter_per_10km":
            charter_per_10km.update(parse_charter(ov.value))
        elif ov.target.startswith("incidental:"):
            unit_prices[ov.target.split(":", 1)[1]] = int(ov.value)
        else:
            raise TariffError(f"{ov.override_id}: 未対応の上書き対象です: {ov.target}")

    cw = None
    rate_per_kg = None
    charter_detail = None
    if is_charter:
        if vehicle_class not in charter_base or vehicle_class not in charter_per_10km:
            raise TariffError(f"車格がマスタにありません: {vehicle_class}")
        if dest_code not in masters.destinations:
            raise TariffError("仕向地が不明なため、チャーターの距離を決められません")
        distance = masters.destinations[dest_code]["distance_km"]
        units = math.ceil(round(distance / 10, 6))
        base_fee = charter_base[vehicle_class] + charter_per_10km[vehicle_class] * units
        charter_detail = {
            "vehicle_class": vehicle_class, "distance_km": distance, "distance_units_10km": units,
            "charter_base": charter_base[vehicle_class], "charter_per_10km": charter_per_10km[vehicle_class],
        }
    else:
        if weight_kg is None or weight_kg <= 0:
            raise TariffError("重量が無いため運賃を計算できません")
        cw = chargeable_weight(weight_kg, dims_cm, pieces)
        rate_per_kg = next((r for upper, r in tiers if cw <= upper), None)
        if rate_per_kg is None:
            raise TariffError(f"適用重量 {cw}kg が重量帯の上限を超えています")
        base_fee = max(math.floor(cw * rate_per_kg), min_charge)

    lines = []
    for code, qty in options:
        if code not in masters.incidentals:
            raise TariffError(f"付帯コードがマスタにありません: {code}")
        price = unit_prices[code]
        lines.append({
            "option_code": code,
            "display_name": masters.incidentals[code].display_name,
            "unit_type": masters.incidentals[code].unit_type,
            "qty": qty,
            "unit_price": price,
            "amount": math.floor(price * qty),
        })
    option_fee = sum(x["amount"] for x in lines)

    # 実際に計算へ効いた上書きだけを「特別適用」とする(例: 開梱設置の個別単価は開梱設置が無ければ無関係)
    used_codes = {c for c, _ in options}

    def _used(ov) -> bool:
        if ov.target in ("weight_tier_rates", "min_charge"):
            return not is_charter
        if ov.target in ("charter_base", "charter_per_10km"):
            return is_charter and vehicle_class in parse_charter(ov.value)
        return ov.target.split(":", 1)[1] in used_codes

    applied = [ov for ov in applied if _used(ov)]

    return {
        "chargeable_weight_kg": cw,
        "rate_per_kg": rate_per_kg,
        "min_charge": min_charge,
        "charter_detail": charter_detail,
        "base_fee": base_fee,
        "option_lines": lines,
        "option_fee": option_fee,
        "total_fee": base_fee + option_fee,
        "rate_basis": "special" if applied else "blanket",
        "applied_overrides": [ov.override_id for ov in applied],
    }
