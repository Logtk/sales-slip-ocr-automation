"""伝票画像 -> 文字列の抽出(Gemini Vision)と、ファイル SHA256 キーのディスクキャッシュ。

LLM には「伝票に書かれている文字列」を抜き出させるだけで、照合・変換・計算はさせない。
同じ画像で Gemini を二度呼ばない(Streamlit の再実行対策、仕様書001 AC-3)。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from config import CACHE_DIR, MAX_CONCURRENCY, MAX_RETRIES, TIMEOUT_SEC

FIELDS = ["slip_no", "shipper_name", "pickup_date", "dest_address", "pieces",
          "weight", "dimensions", "charter_vehicle", "instructions"]

PROMPT = """あなたは物流伝票の文字起こし担当です。画像の伝票に書かれている文字を、そのまま抜き出してください。
- 書かれている表記のまま返す(単位の換算、計算、コードへの変換、推測による補完はしない)
- 読めない・空欄の項目は空文字にする
- slip_type は伝票の様式から handwritten(自社の手書き伝票) / shipper_format(荷主指定の様式) / agency_format(代理店の様式) のいずれか
- field_confidence には各項目を正しく読めた自信を 0〜100 で入れる
- raw_text には伝票全体の文字を上から順に書き起こす
"""

RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        **{f: {"type": "STRING"} for f in FIELDS},
        "slip_type": {"type": "STRING", "enum": ["handwritten", "shipper_format", "agency_format"]},
        "field_confidence": {
            "type": "OBJECT",
            "properties": {f: {"type": "INTEGER"} for f in FIELDS},
        },
        "raw_text": {"type": "STRING"},
    },
    "required": [*FIELDS, "slip_type", "field_confidence", "raw_text"],
}

MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ExtractionCache:
    """file_sha256 -> 抽出結果 JSON。ディスクに置くのでアプリを再起動しても再呼び出ししない。"""

    def __init__(self, cache_dir: Path = CACHE_DIR):
        self.dir = cache_dir

    def _path(self, sha: str) -> Path:
        return self.dir / f"{sha}.json"

    def get(self, sha: str) -> dict | None:
        p = self._path(sha)
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None  # 壊れたキャッシュは無いものとして再抽出する

    def put(self, sha: str, data: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self._path(sha).with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._path(sha))


def make_gemini_caller(api_key: str, model: str) -> Callable[[bytes, str], dict]:
    """実 API を呼ぶ関数を作る。テストでは差し替える。"""
    from google import genai
    from google.genai import types

    from gemini_usage import record_usage

    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=TIMEOUT_SEC * 1000))

    def call(image: bytes, mime_type: str) -> dict:
        resp = client.models.generate_content(
            model=model,
            contents=[types.Part.from_bytes(data=image, mime_type=mime_type), PROMPT],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=RESPONSE_SCHEMA,
                temperature=0,
                # 手書き数字の読み違い対策で高解像度で読ませる(I8)
                media_resolution=types.MediaResolution.MEDIA_RESOLUTION_HIGH,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
            ),
        )
        record_usage(resp, model)
        return json.loads(resp.text)

    return call


_RETRY_IN = re.compile(r"retry in (\d+(?:\.\d+)?)s", re.IGNORECASE)
MAX_WAIT_SEC = 65  # 毎分の上限(無料枠は毎分5回)に引っかかっても1分強で回復する


def _retry_wait(e: Exception, attempt: int) -> float:
    """429 で API が待ち時間を示していればそれに従い、それ以外は指数バックオフ。"""
    m = _RETRY_IN.search(str(e))
    if m:
        return min(float(m.group(1)) + 1, MAX_WAIT_SEC)
    return 2 ** attempt


def _with_retry(fn: Callable[[], dict]) -> dict:
    last: Exception | None = None
    for attempt in range(MAX_RETRIES):
        try:
            return fn()
        except Exception as e:  # タイムアウト・429・JSON 不正などをまとめて再試行
            last = e
            if attempt < MAX_RETRIES - 1:
                time.sleep(_retry_wait(e, attempt))
    raise RuntimeError(f"{MAX_RETRIES}回試行しても抽出できませんでした: {last}") from last


def extract_many(files: list[tuple[str, bytes]], caller: Callable[[bytes, str], dict],
                 cache: ExtractionCache) -> dict[str, dict]:
    """[(ファイル名, バイト列)] -> {sha256: {"ok", "data" | "error", "filename", "cached"}}。

    キャッシュ済みは呼ばない。未処理分だけを同時実行数の上限つきで並列に呼ぶ。
    1件の失敗で全体を止めず、その伝票だけエラーとして返す(画面で手入力へ誘導)。
    """
    results: dict[str, dict] = {}
    todo: list[tuple[str, str, bytes, str]] = []
    seen: set[str] = set()
    for name, data in files:
        sha = sha256_bytes(data)
        if sha in seen:
            continue  # 同じ画像を2回アップロードしても1回だけ
        seen.add(sha)
        mime = MIME.get(Path(name).suffix.lower())
        if mime is None:
            results[sha] = {"ok": False, "error": "対応していない形式です(PNG/JPEG のみ)", "filename": name, "cached": False}
            continue
        hit = cache.get(sha)
        if hit is not None:
            results[sha] = {"ok": True, "data": hit, "filename": name, "cached": True}
        else:
            todo.append((sha, name, data, mime))

    def work(item):
        sha, name, data, mime = item
        try:
            out = _with_retry(lambda: caller(data, mime))
            cache.put(sha, out)
            return sha, {"ok": True, "data": out, "filename": name, "cached": False}
        except Exception as e:
            return sha, {"ok": False, "error": str(e), "filename": name, "cached": False}

    if todo:
        with ThreadPoolExecutor(max_workers=MAX_CONCURRENCY) as pool:
            for sha, res in pool.map(work, todo):
                results[sha] = res
    return results
