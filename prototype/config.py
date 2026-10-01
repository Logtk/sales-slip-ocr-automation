"""プロトタイプの設定。パスは本ファイル基準の相対パスで解決する(絶対パス埋め込み禁止)。"""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
SAMPLES_DIR = DATA_DIR / "samples"
CACHE_DIR = BASE_DIR / "cache" / "extractions"
OUTPUT_DIR = BASE_DIR / "output"
SETTLED_CSV = OUTPUT_DIR / "settled_slips.csv"

DEFAULT_GEMINI_MODEL = "gemini-3.6-flash"

# 仕様書001 実装時の解釈 I9: API呼び出しの上限・リトライ・タイムアウト
MAX_CONCURRENCY = 2
MAX_RETRIES = 3
TIMEOUT_SEC = 60

# 重量の妥当範囲(これを超えたら要確認。架空の上限値)
MAX_WEIGHT_KG = 5000.0
# 容積重量の換算係数(縦×横×高さcm ÷ 6000)
VOLUMETRIC_DIVISOR = 6000
# 参考表示用: これ未満のLLM確信度を画面で強調する(判定には使わない)
LOW_CONFIDENCE_THRESHOLD = 70


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str
    gemini_model: str


def load_settings() -> Settings:
    return Settings(
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip(),
    )


def validate_settings(s: Settings) -> list[str]:
    """不足している設定の一覧を返す(空なら問題なし)。"""
    errors = []
    if not s.gemini_api_key:
        errors.append("GEMINI_API_KEY が .env に設定されていません")
    return errors
