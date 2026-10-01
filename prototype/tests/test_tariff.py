"""AC-2: 料金計算の期待値付きテスト(期待値は合成マスタから手計算)。"""
from datetime import date

import pytest

from src.tariff import TariffError, calculate_tariff, chargeable_weight

D = date(2026, 9, 28)


def calc(m, shipper, weight, dims=None, pieces=1, charter=False, vehicle=None, options=(), dest="D27100", d=D):
    return calculate_tariff(shipper, d, weight, dims, pieces, charter, vehicle, list(options), dest, m)


def test_通常の重量ベース(masters):
    # 25kg -> 30kg以下の帯 120円/kg = 3000円、時間指定 500円
    r = calc(masters, "荷主A", 25, dims=(30, 20, 20), options=[("TIME_SPEC", 1)], d=date(2026, 6, 1))
    assert r["chargeable_weight_kg"] == 25
    assert (r["base_fee"], r["option_fee"], r["total_fee"]) == (3000, 500, 3500)
    assert r["rate_basis"] == "blanket"


def test_容積重量が実重量を上回る(masters):
    # 80×60×50÷6000 = 40kg/個 × 2個 = 80kg > 実重量15kg -> 100kg以下の帯 100円/kg
    r = calc(masters, "荷主B", 15, dims=(80, 60, 50), pieces=2)
    assert r["chargeable_weight_kg"] == 80
    assert r["base_fee"] == 8000


def test_1kg切り上げと最低運賃(masters):
    # 10.2kg -> 11kg、30kg以下の帯 125円/kg = 1375円 < 最低運賃 1600円
    r = calc(masters, "荷主B", 10.2)
    assert r["chargeable_weight_kg"] == 11
    assert r["base_fee"] == 1600


def test_チャーターは車格と距離(masters):
    # 4t: 基本 45000円 + 800円 × ceil(大阪510km/10)=51 → 85800円(重量は使わない)。待機60分 = 2単位 × 1000円
    r = calc(masters, "荷主C", 9999, charter=True, vehicle="4t", options=[("WAIT", 2)])
    assert r["chargeable_weight_kg"] is None
    assert r["charter_detail"]["distance_units_10km"] == 51
    assert (r["base_fee"], r["option_fee"], r["total_fee"]) == (85800, 2000, 87800)
    assert r["rate_basis"] == "blanket"


def test_チャーター距離単価のLayer2は該当車格だけ置換(masters):
    # 福岡1090km → 109単位。OV-004 で 4t の距離単価のみ 650円 → 45000 + 650 × 109 = 115850円
    r = calc(masters, "荷主C", 0, charter=True, vehicle="4t", dest="D40130")
    assert r["base_fee"] == 115850 and r["applied_overrides"] == ["OV-004"]
    r = calc(masters, "荷主C", 0, charter=True, vehicle="2t", dest="D40130")  # 2t は上書き対象外
    assert r["base_fee"] == 30000 + 600 * 109 and r["rate_basis"] == "blanket"


def test_Layer2が重量帯と最低運賃を置換(masters):
    # 荷主D×千代田区: 個別単価 100kg以下 130円/kg -> 40kg × 130 = 5200円
    r = calc(masters, "荷主D", 40, dest="D13101")
    assert r["base_fee"] == 5200
    assert r["rate_basis"] == "special"
    assert r["applied_overrides"] == ["OV-001", "OV-002"]


def test_Layer2の条件外は基本包括(masters):
    assert calc(masters, "荷主D", 40, dest="D13103")["base_fee"] == 40 * 96  # 仕向地が違う
    r = calc(masters, "荷主D", 40, dest="D13101", d=date(2027, 4, 1))  # 有効期間外
    assert r["rate_basis"] == "blanket"


def test_付帯作業が複数混在_個別単価つき(masters):
    # 60kg × 95 = 5700円。開梱設置 3個 × 個別単価1200(OV-003) + 荷揚げ 2000 + 時間指定 500 = 6100円
    r = calc(masters, "荷主A", 60, pieces=3, options=[("UNPACK", 3), ("UPSTAIRS", 1), ("TIME_SPEC", 1)])
    assert (r["base_fee"], r["option_fee"], r["total_fee"]) == (5700, 6100, 11800)
    assert r["applied_overrides"] == ["OV-003"]


def test_使っていない上書きは特別適用に数えない(masters):
    # OV-003 は開梱設置の単価。開梱設置が無ければ基本包括のまま
    assert calc(masters, "荷主A", 60)["rate_basis"] == "blanket"


def test_異常系(masters):
    with pytest.raises(TariffError):
        calc(masters, "荷主X", 10)
    with pytest.raises(TariffError):
        calc(masters, "荷主A", None)
    with pytest.raises(TariffError):
        calc(masters, "荷主A", 0, charter=True, vehicle="8t")
    with pytest.raises(TariffError):  # 仕向地不明では距離が決まらない
        calc(masters, "荷主A", 0, charter=True, vehicle="4t", dest=None)


def test_容積重量の浮動小数誤差で余計に切り上げない():
    assert chargeable_weight(0, (10, 10, 60), 1) == 1
