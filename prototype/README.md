# OCR × 二層レート 接続プロトタイプ

デモ本体(リポジトリ直下の `index.html`)では、OCR を意図的に対象外にしていました。このプロトタイプは、その「次の一歩」を実装したものです。伝票画像から読み取った値を二層レート(Layer1 基本包括 + Layer2 特別適用)に流し込み、大半の伝票は自動で確定し、人が確認するのは特別適用と要確認の項目だけになることを確かめます。

> ⚠️ 伝票・荷主・料金・距離はすべて合成(架空)データです。実在の伝票はアップロードしないでください。

## 何をどこで処理するか

| 処理 | 担当 | 理由 |
|---|---|---|
| 伝票画像から文字を抜き出す | Gemini(Vision) | 手書きや様式の違いを読むのは LLM が得意 |
| 住所 → 仕向地コード、付帯指示 → 付帯コード | Python(マスタ照合) | 決定論的に処理でき、照合できないものは警告にできる |
| 適用重量・運賃・付帯料金の計算 | Python(`src/tariff.py`) | 計算に LLM を使わない |
| 自動承認 / 要確認の判定 | Python(`src/pipeline.py`) | LLM の自己申告の確信度は使わない(画面での強調表示のみ) |
| 確定 | 人 | 画面で確認・修正してから CSV に出力 |

## 計算ルール(合成)

- 適用重量 = max(実重量, 縦×横×高さcm÷6000×個数) を 1kg 単位で切り上げ
- 重量運賃 = 適用重量が収まる重量帯の kg 単価 × 適用重量。最低運賃を下回る場合は最低運賃
- チャーター = 車格ごとの基本額 + 10km 単位の距離単価 × ceil(仕向地までの距離km ÷ 10)。重量運賃は計算しない
- Layer2 は Layer1 の項目(重量帯単価・最低運賃・チャーター基本額・距離単価・付帯単価)を項目単位で置換する
- 金額は円未満切り捨て

## 使い方

```
pip install -r prototype/requirements.txt
copy prototype\.env.example prototype\.env     # GEMINI_API_KEY を記入(Gemini で読み取る場合)
streamlit run prototype/app.py --server.address localhost
```

- サイドバーの「同梱の合成伝票8枚を読み込む」で、サンプルの伝票8枚を取り込みます。
- API キーがなくても、「(API なし)正解データを抽出結果として使う」で照合・計算・確定までの流れを確かめられます。
- 確定した伝票は `prototype/output/settled_slips.csv` に出力されます。同じ伝票番号・同じ画像は二重に出力しません。

## 構成

```
prototype/
├── app.py                 # Streamlit 画面
├── config.py              # パス・同時呼び出し上限(2)・リトライ(3回)・タイムアウト(60秒)
├── gemini_usage.py        # Gemini の使用量を logs/gemini_usage.jsonl に記録
├── src/
│   ├── extractor.py       # Gemini 呼び出し + SHA256 キャッシュ(同じ画像で二度呼ばない)
│   ├── parsing.py         # 読み取った文字列 → 数値・日付・寸法
│   ├── matching.py        # 荷主・仕向地・付帯作業のマスタ照合
│   ├── tariff.py          # 二層レートによる運賃計算
│   ├── pipeline.py        # 検証と要確認の判定
│   └── export.py          # 確定 CSV(重複防止)
├── data/                  # 合成マスタ CSV と合成伝票(samples/)
├── scripts/generate_synthetic_slips.py   # 合成伝票画像と正解データを生成
└── tests/                 # pytest(実 API を使わない)
```

テスト: `python -m pytest -q prototype/tests`

仕様書: [docs/specs/001_slip_ocr_tariff_prototype.md](../docs/specs/001_slip_ocr_tariff_prototype.md)
