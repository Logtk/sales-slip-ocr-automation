"""Gemini APIの使用量(トークン数)を1呼び出し1行のJSONLで記録する。

開発領域共通の _ops/gemini_usage/daily_report.py(このリポジトリ外) が全案件分を集計し、案件別の推定コストを
Discordへ通知する(案件間の直接依存は作らず、ファイルを置くだけの疎結合)。
記録の失敗で本処理を止めないよう、例外はすべて握りつぶす。
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_NAME = "Sales_slip_ocr_optim"
_LOG_PATH = Path(__file__).resolve().parents[0] / "logs" / "gemini_usage.jsonl"
_JST = timezone(timedelta(hours=9))


def _search_query_count(response) -> int:
    try:
        meta = response.candidates[0].grounding_metadata
        return len(meta.web_search_queries or []) if meta else 0
    except Exception:
        return 0


def record_usage(response, model: str, grounded: bool = False) -> None:
    # テスト実行中はモックの応答で実運用ログを汚さないよう記録しない
    if "pytest" in sys.modules:
        return
    try:
        u = getattr(response, "usage_metadata", None)
        rec = {
            "ts": datetime.now(_JST).isoformat(timespec="seconds"),
            "project": PROJECT_NAME,
            # エイリアス(gemini-flash-latest等)の実体を単価計算に使うため、応答側のモデル名を優先する
            "model": getattr(response, "model_version", None) or model,
            "input_tokens": getattr(u, "prompt_token_count", None) or 0,
            "tool_input_tokens": getattr(u, "tool_use_prompt_token_count", None) or 0,
            "thought_tokens": getattr(u, "thoughts_token_count", None) or 0,
            "output_tokens": getattr(u, "candidates_token_count", None) or 0,
            "grounded": grounded,
            "search_queries": _search_query_count(response) if grounded else 0,
        }
        _LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with _LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass
