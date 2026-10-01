"""合成伝票画像(架空)を生成する。実在の企業名・住所番地・電話番号は含めない。

slip_type 3種(手書き/荷主様式/代理店様式)×8枚と、正解データ ground_truth.json を
data/samples/ に出力する。手書き伝票は教科書体フォント+文字ごとの揺れ・傾き・ノイズで手書き風にする。

使い方: python scripts/generate_synthetic_slips.py
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR))
from config import SAMPLES_DIR  # noqa: E402

FONT_DIR = Path("C:/Windows/Fonts")  # Windows 標準フォント(無ければ PIL 既定フォントに落とす)
PRINT_FONT = "YuGothM.ttc"
HAND_FONT = "UDDigiKyokashoN-R.ttc"

# すべて架空。期待値(expected_total)は合成マスタからの手計算値で、テストの検算にも使える
SLIPS = [
    dict(file="slip_01_handwritten.png", slip_type="handwritten", slip_no="SL-000101", shipper_name="ダミー電子工業",
         pickup_date="2026/09/28", dest_address="大阪府大阪市中央区架空町1-1", pieces="1", weight="25kg",
         dimensions="30×20×20", charter_vehicle="", instructions="時間指定(午前)", expected_total=3500,
         case="通常(重量ベース)"),
    dict(file="slip_02_shipper.png", slip_type="shipper_format", slip_no="SL-000102", shipper_name="ダミー精密機器",
         pickup_date="2026/09/28", dest_address="愛知県名古屋市中区架空町2-2", pieces="2", weight="15kg",
         dimensions="80×60×50", charter_vehicle="", instructions="なし", expected_total=8000,
         case="容積重量が実重量を上回る"),
    dict(file="slip_03_agency.png", slip_type="agency_format", slip_no="SL-000103", shipper_name="ダミー医療機器",
         pickup_date="2026/09/29", dest_address="福岡県福岡市博多区架空町3-3", pieces="12", weight="1800kg",
         dimensions="", charter_vehicle="4t", instructions="待機60分", expected_total=117850,
         case="チャーター(車格×距離、Layer2の距離単価)"),
    dict(file="slip_04_handwritten.png", slip_type="handwritten", slip_no="SL-000104", shipper_name="ダミー情報システム",
         pickup_date="2026/09/29", dest_address="東京都千代田区架空町4-4", pieces="1", weight="40kg",
         dimensions="", charter_vehicle="", instructions="", expected_total=5200,
         case="Layer2(特別適用)が効く"),
    dict(file="slip_05_shipper.png", slip_type="shipper_format", slip_no="SL-000105", shipper_name="ダミー電子工業",
         pickup_date="2026/09/30", dest_address="神奈川県横浜市西区架空町5-5", pieces="3", weight="60kg",
         dimensions="", charter_vehicle="", instructions="開梱設置、荷揚げ(3階)、時間指定", expected_total=11800,
         case="付帯作業が複数(個別単価つき)"),
    dict(file="slip_06_handwritten.png", slip_type="handwritten", slip_no="SL-000106", shipper_name="ダミー雑貨",
         pickup_date="2026/09/30", dest_address="宮城県仙台市青葉区架空町6-6", pieces="2", weight="8kg",
         dimensions="40×30×30", charter_vehicle="", instructions="", expected_total=2200,
         case="ロングテール荷主・最低運賃"),
    dict(file="slip_07_agency.png", slip_type="agency_format", slip_no="SL-000107", shipper_name="ダミー化成",
         pickup_date="2026/09/30", dest_address="埼玉県さいたま市大宮区架空町7-7", pieces="5", weight="230kg",
         dimensions="", charter_vehicle="", instructions="冷蔵保管", expected_total=17480,
         case="マスタに無い付帯指示(要確認)"),
    dict(file="slip_08_handwritten.png", slip_type="handwritten", slip_no="SL-000108", shipper_name="ダミー半導体部材",
         pickup_date="2026/10/01", dest_address="京都府京都市下京区架空町8-8", pieces="1", weight="",
         dimensions="", charter_vehicle="", instructions="", expected_total=None,
         case="重量の記入漏れ(要確認)"),
]

LAYOUT = {  # 様式ごとにタイトル・項目の並び・ラベルを変える(荷主仕様・代理店はレイアウトが異なる想定)
    "handwritten": ("集荷伝票(控)", [("slip_no", "伝票No."), ("pickup_date", "集荷日"), ("shipper_name", "荷送人"),
                                      ("dest_address", "届け先"), ("pieces", "個数"), ("weight", "重量"),
                                      ("dimensions", "サイズ(cm)"), ("charter_vehicle", "チャーター車格"),
                                      ("instructions", "特記事項")]),
    "shipper_format": ("出荷依頼書【荷主様式】", [("shipper_name", "依頼主"), ("slip_no", "管理番号"),
                                              ("pickup_date", "出荷日"), ("dest_address", "納品先住所"),
                                              ("pieces", "梱包数"), ("dimensions", "梱包寸法"), ("weight", "総重量"),
                                              ("charter_vehicle", "車両指定"), ("instructions", "作業指示")]),
    "agency_format": ("配送受託票 代理店控", [("pickup_date", "受託日"), ("slip_no", "受託番号"),
                                            ("dest_address", "配達先"), ("shipper_name", "委託者"),
                                            ("charter_vehicle", "貸切車格"), ("weight", "重量"),
                                            ("pieces", "口数"), ("dimensions", "寸法"), ("instructions", "備考")]),
}


def font(name: str, size: int):
    try:
        return ImageFont.truetype(str(FONT_DIR / name), size)
    except OSError:
        return ImageFont.load_default(size)


def draw_hand(img: Image.Image, xy: tuple[int, int], text: str, rng: random.Random) -> None:
    """1文字ずつ大きさ・位置・傾きを揺らして貼り付け、手書き風にする。"""
    x, y = xy
    for ch in text:
        size = rng.randint(30, 36)
        f = font(HAND_FONT, size)
        tile = Image.new("RGBA", (size + 12, size + 16), (0, 0, 0, 0))
        ImageDraw.Draw(tile).text((4, 2), ch, font=f, fill=(25, 35, 110, 255))  # 青ボールペン風
        tile = tile.rotate(rng.uniform(-8, 8), resample=Image.BICUBIC, expand=True)
        img.paste(tile, (int(x), int(y + rng.uniform(-3, 3))), tile)
        x += f.getlength(ch) + rng.uniform(-1, 3)


def render(slip: dict, rng: random.Random) -> Image.Image:
    title, rows = LAYOUT[slip["slip_type"]]
    W, row_h, top = 1200, 78, 130
    H = top + row_h * len(rows) + 60
    paper = (252, 250, 240) if slip["slip_type"] == "handwritten" else (255, 255, 255)
    img = Image.new("RGB", (W, H), paper)
    d = ImageDraw.Draw(img)
    line = (200, 60, 60) if slip["slip_type"] == "handwritten" else (60, 60, 60)  # 複写伝票は赤罫線
    d.text((40, 40), title, font=font(PRINT_FONT, 40), fill=line)
    d.text((W - 360, 52), "※合成データ(架空)", font=font(PRINT_FONT, 22), fill=(150, 150, 150))
    for i, (key, label) in enumerate(rows):
        y = top + i * row_h
        d.rectangle([40, y, W - 40, y + row_h], outline=line, width=2)
        d.line([300, y, 300, y + row_h], fill=line, width=2)
        d.text((56, y + 22), label, font=font(PRINT_FONT, 28), fill=line)
        value = slip[key]
        if not value:
            continue
        if slip["slip_type"] == "handwritten":
            draw_hand(img, (325, y + 14), value, rng)
        else:
            d.text((325, y + 20), value, font=font(PRINT_FONT, 32), fill=(20, 20, 20))
    # スキャン・撮影らしさ: わずかな傾き・ぼかし・ノイズ
    img = img.rotate(rng.uniform(-1.2, 1.2), resample=Image.BICUBIC, expand=True, fillcolor=(235, 235, 235))
    if slip["slip_type"] != "shipper_format":
        img = img.filter(ImageFilter.GaussianBlur(0.6))
    px = img.load()
    for _ in range(img.width * img.height // 120):
        x, y = rng.randrange(img.width), rng.randrange(img.height)
        g = rng.randint(150, 220)
        px[x, y] = (g, g, g)
    return img


def main() -> None:
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    rng = random.Random(42)  # シード固定で再現可能
    for slip in SLIPS:
        render(slip, rng).save(SAMPLES_DIR / slip["file"])
    (SAMPLES_DIR / "ground_truth.json").write_text(json.dumps(SLIPS, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(SLIPS)}枚を出力しました: {SAMPLES_DIR}")


if __name__ == "__main__":
    main()
