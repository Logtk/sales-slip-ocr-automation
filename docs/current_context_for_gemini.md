# Sales_slip_ocr_optim 案件コンテキスト(Gemini Pro 向け)

- 生成日: 2026-10-01(Claude Code が生成。毎回全体を再生成する)
- 情報源: `README.md`、`docs/design.md`、`docs/DATA_DICTIONARY.md`、`docs/CHANGELOG.md`、`.gitignore`、ディレクトリ構成、ルート `CLAUDE.md` の案件一覧、`docs/specs/001_slip_ocr_tariff_prototype.md`
- **本書と `02_dev_environment_context.md` が矛盾する場合は、本書を優先すること。**

---

## 1. プロジェクトの目的と既存仕様

- 「売上伝票OCR自動化 × 荷主別カスタム料金ルールエンジン」の設計デモ。GitHub Public(`Logtk/sales-slip-ocr-automation`)、GitHub Pages でデモを公開中。
- 主張: **OCR(入力自動化)は必要条件であって十分条件ではない。** 荷主ごとに異なる料金・付帯作業・チャーター条件をシステムが保持できないことが根本原因で、「売上訂正フェーズ」(後工程での人手による運賃再現)が構造的に発生している。
- 想定規模(すべて架空): 全国で日次約1万件の伝票、荷主数は1〜60社。
- 伝票の4分類(架空の構成比): 電子伝票60%(OCR対象外)/自社手書き20%/荷主仕様10%/代理店10%。OCR対象は後ろの3種類。
- **売上訂正フェーズ**: 集荷時点では重量が未確定で、付帯作業・チャーターの有無も反映されていないことが多い。後工程で「重量の訂正」「輸送方法(航空便: 初便/昼間便/最終便、トラック便: ルート別)」「集荷時・配達時チャーターの有無」「付帯作業の有無・内容」を確定させる。
- **二層レートモデル(ルールエンジンの中核)**:
  - Layer1 基本包括レートマスター: 荷主をキーに、合意済みの包括運賃・重量帯別単価・付帯/チャーターの標準条件を持つ。件数の大半はここで自動確定できる。
  - Layer2 特別適用オーバーライド: 案件ごとの個別見積・例外を、Layer1 に対する差分として持つ。件数は少ないが、人の確認はここに集中させる。
- 既存デモ(`index.html`)の6画面: 課題サマリー/OCR処理シミュレーション/売上訂正ワークフロー/荷主別ルールエンジン/ROI試算/経営オプション比較(A〜E、回収期間・NPV)。
- README の Next Steps 1番目: 「二層レートモデルを、実際のOCR抽出結果(重量・輸送方法・追加作業フラグ)と接続するプロトタイプへの発展」。**仕様書001はこれを実現するもの。**

## 2. 開発運用ルール【制約】

- **【制約】すべて合成データ。** 実在の企業名・荷主名・製品名、実際のコスト実績、実伝票は一切使わない。荷主は `荷主A`〜`荷主F`・`ロングテール(集約)`、伝票IDは `SL-000123` 形式の匿名ラベルにする。数値はすべて架空の前提値。
- **【制約】実伝票を Gemini API に送らない。** 本案件は実運用ツールではなく、ポートフォリオ用のプロトタイプとする。読み取る伝票画像は合成したものに限る。
- **【制約】公開リポジトリ。** `.env`・実行ログ・Gemini の使用量ログは Git に含めない。公開前には匿名化チェックを通す。
- **【制約】既存の `index.html`(GitHub Pages のデモ)は変更しない。** プロトタイプはサブフォルダ(`prototype/` を想定)に分けて置く。
- **確定済みの設計判断(2026-10-01、運用者が決定)**:
  - プロトタイプは新しい案件にせず、本案件の中に置く(「診断(デモ)→ 実装(プロトタイプ)」を1つのリポジトリで示すため)。
  - design.md §6 の「実OCRエンジンは統合しない」「単一index.htmlのスタックを踏襲」は、**デモ本体についての方針として維持する**。プロトタイプに限って Streamlit + Gemini を使う(方針の範囲をこのように変更した)。
- 用語: データのキー(英語)と表示名(日本語)を分ける。既存のフィールド名は `docs/DATA_DICTIONARY.md` のものを使い、新しい名前を増やさない。

## 3. システム構造

```
Sales_slip_ocr_optim/
├── index.html            # 既存デモ(Tailwind CDN + Vanilla JS + SVG、mulberry32 シード乱数)。変更しない
├── README.md / LICENSE (MIT)
├── .gitignore
└── docs/
    ├── design.md          # 設計書(§2.2 売上訂正フェーズ、§3 二層モデル、§5 合成データ設計)
    ├── DATA_DICTIONARY.md # フィールド名と表示名の対照表
    ├── strategy_options.md
    ├── reviewer_guide.md
    ├── CHANGELOG.md
    └── specs/001_slip_ocr_tariff_prototype.md  # 差し戻し中(v2)
```

- Python のコード・`config.py`・`requirements.txt` は**まだ存在しない**。仕様書では、存在する関数名を前提にしないこと。新しいモジュール名は「提案」として書く。
- 既存のデータ定義(`DATA_DICTIONARY.md`)で再利用すべきフィールド:
  - 伝票: `slip_id`、`slip_type`(`handwritten`/`shipper_format`/`agency_format`)、`shipper_id`、`extracted_weight_kg`、`confidence`、`has_charter`、`has_incidental_work`、`rate_basis`(`blanket`/`special`)、`status`(`auto_approved`/`needs_review`)、`transport_mode`(`air_first`/`air_day`/`air_last`/`truck_route`)
  - ルールマスター: `shipper_id`、`blanket_rate`、`weight_tier_rates`、`incidental_rate`、`charter_condition`、`special_override`

## 4. 技術スタック

- デモ(既存): 単一 `index.html` + Tailwind CDN + Vanilla JS + SVG。ビルドは不要。
- プロトタイプ(これから作る): Python 3.10.4、`streamlit` 1.59.2、`google-genai` 2.10.0、`pandas` 2.3.3、`pytest` 8 以上。ルートの共通スタックの範囲内で、新しいライブラリは追加しない想定。
- 参考になる他案件の知見: Gemini Vision で読み取り、人が確認してから確定する流れは別案件で実装済み。そこでは数字の読み違い(例: 095→093)への対策として、画像を高解像度で読ませる設定(`media_resolution` HIGH)を使った。

## 5. 現在の課題と直近のタスク

- デモ(6画面)は完成済み。
- 仕様書001(v2)は **returned(差し戻し)**。差し戻し事項は仕様書末尾の「Claude Code レビュー結果」を参照。v3 ではそれを反映すること。
- 前提タスク: 合成の伝票画像と合成の料金マスタがまだ無い。仕様書001に含めるか、先行する仕様として分けるかを決めること。
