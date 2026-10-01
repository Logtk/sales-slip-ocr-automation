"""抽出結果(文字列) -> 型付き項目 -> 検証 -> 運賃計算、の流れをまとめる。

status(auto_approved / needs_review)は決定論的チェックだけで決める(仕様書001 実装時の解釈 I3)。
LLM の field_confidence は画面での強調表示にのみ使い、判定には使わない。
"""
from __future__ import annotations

from config import MAX_WEIGHT_KG
from .masters import Masters
from .matching import match_destination, match_options, match_shipper
from .parsing import normalize, parse_date, parse_dims, parse_pieces, parse_vehicle, parse_weight
from .tariff import TariffError, calculate_tariff

SLIP_TYPES = ("handwritten", "shipper_format", "agency_format")


def parse_extraction(ext: dict, masters: Masters) -> tuple[dict, list[str]]:
    """LLM の抽出文字列を、画面で編集できる型付き項目に変換する。"""
    warnings: list[str] = []
    pieces = parse_pieces(ext.get("pieces"))
    vehicle = parse_vehicle(ext.get("charter_vehicle"))
    options, opt_warn = match_options(ext.get("instructions"), pieces, masters)
    warnings += opt_warn

    fields = {
        "slip_id": normalize(ext.get("slip_no")) or None,
        "slip_type": ext.get("slip_type") if ext.get("slip_type") in SLIP_TYPES else None,
        "shipper_id": match_shipper(ext.get("shipper_name"), masters),
        "pickup_date": parse_date(ext.get("pickup_date")),
        "dest_code": match_destination(ext.get("dest_address"), masters),
        "pieces": pieces,
        "weight_kg": parse_weight(ext.get("weight")),
        "dims_cm": parse_dims(ext.get("dimensions")),
        "is_charter": vehicle is not None,
        "vehicle_class": vehicle,
        "options": options,
    }
    # 読み取れた文字列があるのにマスタ照合・変換できなかったものは、欠損と区別して警告する
    if ext.get("shipper_name") and not fields["shipper_id"]:
        warnings.append(f"荷主名をマスタと照合できません: 「{ext.get('shipper_name')}」")
    if ext.get("dest_address") and not fields["dest_code"]:
        warnings.append(f"届け先住所を仕向地マスタと照合できません: 「{ext.get('dest_address')}」")
    if ext.get("dimensions") and not fields["dims_cm"]:
        warnings.append(f"寸法を縦×横×高さとして読めません: 「{ext.get('dimensions')}」")
    return fields, warnings


def evaluate(fields: dict, masters: Masters, parse_warnings: list[str] | None = None) -> dict:
    """検証して運賃を計算する。計算できない場合も例外にせず、要確認として返す。

    parse_warnings(照合できなかった付帯指示など)は、運賃の取りこぼしにつながるため要確認に含める。
    """
    reasons: list[str] = list(parse_warnings or [])
    required = {
        "slip_id": "伝票番号", "shipper_id": "荷主", "pickup_date": "集荷日",
        "dest_code": "仕向地", "pieces": "個数",
    }
    if not fields.get("is_charter"):
        required["weight_kg"] = "重量"
    for key, label in required.items():
        if fields.get(key) in (None, ""):
            reasons.append(f"必須項目が未入力: {label}")

    w = fields.get("weight_kg")
    if w is not None and (w <= 0 or w > MAX_WEIGHT_KG):
        reasons.append(f"重量が範囲外です: {w}kg(0超〜{MAX_WEIGHT_KG:g}kg)")
    if fields.get("pieces") is not None and fields["pieces"] <= 0:
        reasons.append("個数が0以下です")
    if fields.get("is_charter"):
        reasons.append("チャーター便(車格・条件を確認)")

    tariff = None
    can_calc = fields.get("shipper_id") and fields.get("pickup_date") and fields.get("pieces")
    if can_calc and not any(r.startswith("重量が範囲外") for r in reasons):
        try:
            tariff = calculate_tariff(
                fields["shipper_id"], fields["pickup_date"], fields.get("weight_kg"),
                fields.get("dims_cm"), fields["pieces"], bool(fields.get("is_charter")),
                fields.get("vehicle_class"), fields.get("options") or [], fields.get("dest_code"), masters,
            )
        except TariffError as e:
            reasons.append(f"運賃を計算できません: {e}")
    if tariff and tariff["rate_basis"] == "special":
        reasons.append(f"特別適用(Layer2)あり: {', '.join(tariff['applied_overrides'])}")

    # 重複除去(順序維持)
    reasons = list(dict.fromkeys(reasons))
    return {
        "tariff": tariff,
        "review_reasons": reasons,
        "status": "needs_review" if reasons or tariff is None else "auto_approved",
    }
