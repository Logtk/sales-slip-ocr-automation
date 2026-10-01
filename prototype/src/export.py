"""確定済み伝票の CSV 出力。(slip_id, file_sha256) が既にあれば書き込まない(I10)。"""
from __future__ import annotations

import csv
from pathlib import Path

COLUMNS = [
    "slip_id", "file_sha256", "slip_type", "shipper_id", "pickup_date", "dest_code",
    "pieces", "weight_kg", "dims_cm", "is_charter", "vehicle_class", "chargeable_weight_kg",
    "base_fee", "option_fee", "total_fee", "options", "rate_basis", "applied_overrides",
    "status", "settlement_status", "settled_at",
]


def existing_keys(path: Path) -> set[tuple[str, str]]:
    if not path.exists():
        return set()
    with path.open(encoding="utf-8-sig", newline="") as f:
        return {(r["slip_id"], r["file_sha256"]) for r in csv.DictReader(f)}


def append_settled(path: Path, row: dict) -> bool:
    """1行追記する。重複キーなら書かずに False を返す。"""
    key = (str(row["slip_id"]), str(row["file_sha256"]))
    if key in existing_keys(path):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists()
    # Excel で開いても文字化けしないよう BOM 付き UTF-8
    with path.open("a", encoding="utf-8-sig" if new_file else "utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        if new_file:
            w.writeheader()
        w.writerow(row)
    return True


def to_row(fields: dict, result: dict, file_sha256: str, settled_at: str) -> dict:
    t = result["tariff"] or {}
    dims = fields.get("dims_cm")
    return {
        **{k: fields.get(k) for k in ("slip_id", "slip_type", "shipper_id", "dest_code", "pieces",
                                       "weight_kg", "is_charter", "vehicle_class")},
        "file_sha256": file_sha256,
        "pickup_date": fields["pickup_date"].isoformat() if fields.get("pickup_date") else "",
        "dims_cm": "x".join(f"{d:g}" for d in dims) if dims else "",
        "chargeable_weight_kg": t.get("chargeable_weight_kg"),
        "base_fee": t.get("base_fee"),
        "option_fee": t.get("option_fee"),
        "total_fee": t.get("total_fee"),
        "options": "|".join(f"{c}:{q}" for c, q in fields.get("options") or []),
        "rate_basis": t.get("rate_basis"),
        "applied_overrides": "|".join(t.get("applied_overrides") or []),
        "status": result["status"],
        "settlement_status": "settled",
        "settled_at": settled_at,
    }
