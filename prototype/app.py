"""売上伝票OCR × 二層レート 接続プロトタイプ(Streamlit)。すべて合成データ。

起動: streamlit run prototype/app.py
流れ: 伝票画像 → Gemini で文字列だけ抽出(SHA256 でキャッシュ)→ Python でマスタ照合・運賃計算
     → 人が確認・修正(売上訂正フェーズ)→ 確定 → CSV(重複なし)
"""
from __future__ import annotations

import json
from datetime import date, datetime

import pandas as pd
import streamlit as st

from config import (DATA_DIR, LOW_CONFIDENCE_THRESHOLD, MAX_CONCURRENCY, SAMPLES_DIR, SETTLED_CSV,
                    load_settings, validate_settings)
from src.export import append_settled, existing_keys, to_row
from src.extractor import ExtractionCache, extract_many, make_gemini_caller, sha256_bytes
from src.masters import MasterError, load_masters
from src.parsing import parse_dims
from src.pipeline import SLIP_TYPES, evaluate, parse_extraction

st.set_page_config(page_title="伝票OCR×二層レート", layout="wide")

SLIP_TYPE_LABEL = {"handwritten": "自社手書き伝票", "shipper_format": "荷主仕様伝票", "agency_format": "代理店伝票"}
STATUS_LABEL = {"auto_approved": "✅ 自動承認", "needs_review": "⚠️ 要確認"}


@st.cache_resource
def get_masters():
    return load_masters(DATA_DIR)


try:
    masters = get_masters()
except MasterError as e:
    st.error(f"マスタの読み込みに失敗しました: {e}")
    st.stop()

settings = load_settings()
setting_errors = validate_settings(settings)
ss = st.session_state
ss.setdefault("slips", {})  # sha -> {filename, bytes, extraction, error, source}
ss.setdefault("settled", set())


# ---------- サイドバー: 取り込み ----------
with st.sidebar:
    st.header("伝票の取り込み")
    st.caption("※ 合成伝票のみ。実在の伝票はアップロードしないでください。")
    uploads = st.file_uploader("伝票画像(PNG/JPEG、複数可)", type=["png", "jpg", "jpeg"], accept_multiple_files=True)
    incoming = [(f.name, f.getvalue()) for f in uploads or []]
    if st.button("同梱の合成伝票8枚を読み込む"):
        incoming += [(p.name, p.read_bytes()) for p in sorted(SAMPLES_DIR.glob("*.png"))]
    for name, data in incoming:
        ss.slips.setdefault(sha256_bytes(data), {"filename": name, "bytes": data, "extraction": None,
                                                 "error": None, "source": None})

    pending = [s for s, v in ss.slips.items() if v["extraction"] is None]
    st.write(f"取り込み済み {len(ss.slips)} 件 / 未抽出 {len(pending)} 件")

    if setting_errors:
        st.warning(" / ".join(setting_errors) + "。Gemini 抽出は使えません。")
    if st.button("未抽出の伝票を Gemini で読み取る", type="primary", disabled=bool(setting_errors or not pending)):
        caller = make_gemini_caller(settings.gemini_api_key, settings.gemini_model)
        with st.spinner(f"{len(pending)}件を読み取り中(同時{MAX_CONCURRENCY}件まで)..."):
            res = extract_many([(ss.slips[s]["filename"], ss.slips[s]["bytes"]) for s in pending],
                               caller, ExtractionCache())
        for sha, r in res.items():
            slot = ss.slips[sha]
            slot["extraction"] = r["data"] if r["ok"] else {}
            slot["error"] = None if r["ok"] else r["error"]
            slot["source"] = "キャッシュ" if r.get("cached") else "Gemini"
        st.rerun()

    gt_path = SAMPLES_DIR / "ground_truth.json"
    if pending and gt_path.exists() and st.button("(API なし)正解データを抽出結果として使う"):
        gt = {g["file"]: g for g in json.loads(gt_path.read_text(encoding="utf-8"))}
        for sha in pending:
            g = gt.get(ss.slips[sha]["filename"])
            if g:
                ss.slips[sha].update(extraction={**g, "field_confidence": {}, "raw_text": ""}, source="正解データ")
        st.rerun()

st.title("売上伝票OCR × 二層レート 接続プロトタイプ")
st.caption("LLM は伝票の文字を抜き出すだけ。照合・運賃計算・要確認の判定はすべてコード(決定論)で行う。すべて合成データ。")

ready = {s: v for s, v in ss.slips.items() if v["extraction"] is not None}
if not ready:
    st.info("左のサイドバーから伝票を取り込み、読み取りを実行してください。")
    st.stop()


# ---------- 各伝票の評価(画面で修正された値を優先) ----------
def field_key(sha: str, name: str) -> str:
    return f"{sha[:12]}_{name}"


def current_fields(sha: str) -> tuple[dict, list[str]]:
    """抽出値を初期値に、画面の修正値で上書きした項目と、照合警告を返す。"""
    parsed, warnings = parse_extraction(ss.slips[sha]["extraction"], masters)
    edited = ss.get(field_key(sha, "edited"))
    if edited:
        parsed = {**parsed, **edited}
    if ss.get(field_key(sha, "ack_warnings")):
        warnings = []
    return parsed, warnings


rows, results = [], {}
settled_keys = existing_keys(SETTLED_CSV)  # CSV は1回だけ読む
for sha, v in ready.items():
    fields, warnings = current_fields(sha)
    r = evaluate(fields, masters, warnings)
    if v["error"]:
        r["review_reasons"].insert(0, f"読み取り失敗: {v['error']}(手入力してください)")
        r["status"] = "needs_review"
    results[sha] = (fields, r)
    settled = (str(fields.get("slip_id")), sha) in settled_keys
    rows.append({
        "伝票番号": fields.get("slip_id"), "ファイル": v["filename"],
        "様式": SLIP_TYPE_LABEL.get(fields.get("slip_type"), "?"), "荷主": fields.get("shipper_id"),
        "判定": STATUS_LABEL[r["status"]], "運賃区分": (r["tariff"] or {}).get("rate_basis", "-"),
        "合計(円)": (r["tariff"] or {}).get("total_fee"), "売上訂正": "確定済み" if settled else "未確定",
        "要確認の理由": " / ".join(r["review_reasons"]), "_sha": sha,
    })

df = pd.DataFrame(rows)
n = len(df)
auto = int((df["判定"] == STATUS_LABEL["auto_approved"]).sum())
c1, c2, c3, c4 = st.columns(4)
c1.metric("読み取り済み", f"{n}件")
c2.metric("自動承認率", f"{auto / n:.0%}", help="決定論チェックだけで判定。LLM の確信度は判定に使わない")
c3.metric("要確認", f"{n - auto}件")
c4.metric("確定済み", f"{int((df['売上訂正'] == '確定済み').sum())}件")
st.dataframe(df.drop(columns=["_sha"]), hide_index=True, width="stretch")


# ---------- 1件ずつの確認・修正 ----------
st.subheader("売上訂正(確認・修正・確定)")
labels = {r["_sha"]: f"{r['判定']}  {r['伝票番号'] or '(番号なし)'}  {r['ファイル']}" for r in rows}
# 判定が変わると表示ラベルも変わるため、固定キーで選択を保持する(無いと修正のたびに先頭の伝票へ戻る)
sha = st.selectbox("伝票を選ぶ", list(labels), format_func=labels.get, key="selected_slip")
slot = ss.slips[sha]
parsed, warnings = current_fields(sha)
conf = (slot["extraction"] or {}).get("field_confidence") or {}

left, right = st.columns([1, 1])
with left:
    st.image(slot["bytes"], caption=f"{slot['filename']}(抽出元: {slot['source']})", width="stretch")
    with st.expander("LLM が読み取った生の文字列"):
        st.json({k: v for k, v in (slot["extraction"] or {}).items() if k != "raw_text"})
        st.text((slot["extraction"] or {}).get("raw_text") or "(なし)")


def label(text: str, conf_key: str | None = None) -> str:
    # 空欄に対しても LLM は確信度0を返すため、読み取った値がある項目だけ強調する
    if not conf_key or not (slot["extraction"] or {}).get(conf_key):
        return text
    c = conf.get(conf_key)
    return f"{text}  ⚠️確信度{c}" if c is not None and c < LOW_CONFIDENCE_THRESHOLD else text


with right:
    k = lambda name: field_key(sha, "w_" + name)  # noqa: E731
    shipper_ids = list(masters.shippers)
    dest_codes = list(masters.destinations)
    vehicles = sorted(next(iter(masters.layer1.values()))["charter_base"])

    slip_id = st.text_input(label("伝票番号", "slip_no"), value=parsed["slip_id"] or "", key=k("slip_id"))
    slip_type = st.selectbox("様式", SLIP_TYPES, format_func=SLIP_TYPE_LABEL.get,
                             index=SLIP_TYPES.index(parsed["slip_type"]) if parsed["slip_type"] else 0, key=k("slip_type"))
    shipper = st.selectbox(label("荷主", "shipper_name"), shipper_ids,
                           index=shipper_ids.index(parsed["shipper_id"]) if parsed["shipper_id"] else None,
                           placeholder="(未照合)選んでください",
                           format_func=lambda s: f"{s} {masters.shippers[s]['display_name']}", key=k("shipper"))
    pickup = st.date_input(label("集荷日", "pickup_date"), value=parsed["pickup_date"], key=k("pickup"))
    dest = st.selectbox(label("仕向地", "dest_address"), dest_codes,
                        index=dest_codes.index(parsed["dest_code"]) if parsed["dest_code"] else None,
                        placeholder="(未照合)選んでください",
                        format_func=lambda d: f"{d} {masters.destinations[d]['prefecture']}{masters.destinations[d]['city']}"
                        f"({masters.destinations[d]['distance_km']:g}km)",
                        key=k("dest"))
    a, b, c = st.columns(3)
    pieces = a.number_input(label("個数", "pieces"), min_value=0, step=1, value=parsed["pieces"], key=k("pieces"))
    weight = b.number_input(label("実重量(kg)", "weight"), min_value=0.0, step=0.5, value=parsed["weight_kg"], key=k("weight"))
    dims_text = c.text_input(label("寸法 cm(縦x横x高)", "dimensions"),
                             value="x".join(f"{d:g}" for d in parsed["dims_cm"]) if parsed["dims_cm"] else "", key=k("dims"))
    a, b = st.columns(2)
    is_charter = a.checkbox("チャーター", value=parsed["is_charter"], key=k("charter"))
    vehicle = None
    if is_charter:  # 車格はチャーターのときだけ入力する
        vehicle = b.selectbox(label("車格", "charter_vehicle"), vehicles,
                              index=vehicles.index(parsed["vehicle_class"]) if parsed["vehicle_class"] in vehicles else None,
                              placeholder="車格を選ぶ", key=k("vehicle"))

    opt_df = pd.DataFrame(parsed["options"] or [], columns=["option_code", "qty"])
    opt_edit = st.data_editor(
        opt_df, num_rows="dynamic", key=k("options"), width="stretch",
        column_config={
            "option_code": st.column_config.SelectboxColumn(
                "付帯作業", options=list(masters.incidentals), required=True,
                help=" / ".join(f"{c}={r.display_name}({r.unit_type})" for c, r in masters.incidentals.items())),
            "qty": st.column_config.NumberColumn("数量", min_value=1, step=1, required=True),
        },
    )
    if warnings or ss.get(field_key(sha, "ack_warnings")):
        st.checkbox("照合できなかった記載は確認済み(付帯作業の表に反映した、または不要)", key=field_key(sha, "ack_warnings"))

    # 画面の値を「修正値」として保持し、次の再実行で評価に使う
    edited = {
        "slip_id": slip_id.strip() or None, "slip_type": slip_type, "shipper_id": shipper,
        "pickup_date": pickup, "dest_code": dest, "pieces": int(pieces) if pieces is not None else None,
        "weight_kg": float(weight) if weight is not None else None, "dims_cm": parse_dims(dims_text),
        "is_charter": is_charter, "vehicle_class": vehicle if is_charter else None,
        "options": [(r.option_code, int(r.qty)) for r in opt_edit.itertuples() if r.option_code and pd.notna(r.qty)],
    }
    if ss.get(field_key(sha, "edited")) != edited:
        ss[field_key(sha, "edited")] = edited
        st.rerun()

    fields, result = results[sha]
    for reason in result["review_reasons"]:
        st.warning(reason)
    t = result["tariff"]
    if t:
        st.markdown(f"**合計 {t['total_fee']:,} 円**(基本運賃 {t['base_fee']:,} + 付帯 {t['option_fee']:,})  "
                    f"/ 運賃区分: {'特別適用(Layer2)' if t['rate_basis'] == 'special' else '基本包括(Layer1)'}")
        if t["charter_detail"]:
            cd = t["charter_detail"]
            st.caption(f"チャーター {cd['vehicle_class']}: 基本 {cd['charter_base']:,} + "
                       f"{cd['charter_per_10km']:,}円 × {cd['distance_units_10km']}(={cd['distance_km']:g}km÷10 切上げ)")
        else:
            st.caption(f"適用重量 {t['chargeable_weight_kg']}kg × {t['rate_per_kg']}円/kg(最低運賃 {t['min_charge']:,}円)")
        if t["option_lines"]:
            st.dataframe(pd.DataFrame(t["option_lines"]), hide_index=True, width="stretch")

    already = (str(fields.get("slip_id")), sha) in settled_keys
    if st.button("この内容で確定する(CSVへ出力)", type="primary", disabled=t is None or already or not fields.get("slip_id")):
        ok = append_settled(SETTLED_CSV, to_row(fields, result, sha, datetime.now().isoformat(timespec="seconds")))
        st.toast("確定しました。" if ok else "同じ伝票番号・同じ画像は確定済みのため、書き込みませんでした。")
        st.rerun()
    if already:
        st.success("確定済みです(同じ伝票番号・同じ画像は二重に出力しません)。")

if SETTLED_CSV.exists():
    st.download_button("確定済みCSVをダウンロード", SETTLED_CSV.read_bytes(), file_name="settled_slips.csv", mime="text/csv")
