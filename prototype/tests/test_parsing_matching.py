from datetime import date

from src.matching import match_destination, match_options, match_shipper
from src.parsing import parse_date, parse_dims, parse_vehicle, parse_weight


def test_parse():
    assert parse_weight("１２.５ｋｇ") == 12.5
    assert parse_weight("") is None
    assert parse_dims("80×60×50cm") == (80, 60, 50)
    assert parse_dims("80×60") is None
    assert parse_date("2026年9月28日") == date(2026, 9, 28)
    assert parse_date("2026/13/40") is None
    assert parse_vehicle("4トン車") == "4t"
    assert parse_vehicle("なし") is None


def test_match(masters):
    assert match_shipper("株式会社ダミー精密機器 御中", masters) == "荷主B"
    assert match_shipper("ダミー雑貨", masters) == "ロングテール(集約)"
    assert match_shipper("どこかの会社", masters) is None
    assert match_destination("大阪府大阪市北区1-2-3", masters) == "D27100"
    assert match_destination("北海道札幌市", masters) is None


def test_match_options(masters):
    opts, warn = match_options("開梱設置、荷揚げ(3階)・待機45分", 3, masters)
    assert dict(opts) == {"UNPACK": 3, "UPSTAIRS": 1, "WAIT": 2}
    assert warn == []
    opts, warn = match_options("冷蔵保管", 1, masters)
    assert opts == [] and len(warn) == 1
    assert match_options("なし", 1, masters) == ([], [])
