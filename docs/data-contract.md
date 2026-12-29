# 画面とサーバーで受け渡すデータの形

計測、提案、適用の確認の3つの画面と、エラーの表示に、サーバーが渡すデータの決まりです。
フロントは仮のデータで画面を作り、バックはこの形でデータを返せば、あとでそのままつながります。

- 型の定義：[`app/contract.py`](../app/contract.py)
- 仮のデータ：[`app/fixtures/`](../app/fixtures/)（通常、データなし、判定不可あり、元に戻す、エラーなど、全15個）
- 仮のデータでの表示：アプリを起動して `/admin/preview` を開く

**項目を変えるとき**は、型、この文書、仮のデータを一緒に直します。項目名か型がずれていると `pytest` が失敗します。
項目どうしが矛盾するデータ（差の計算が合わない、総予算が変わっているなど）は、`app/contract.py` の型が作る時点で断ります。

## 決まりごと

| 決めること | 決まり |
|---|---|
| 予算の単位 | Googleはキャンペーン、Metaは広告セット |
| 媒体の分け方 | `utm_source` が `instagram`、`facebook` ならMeta、`google`、`youtube` ならGoogle。それ以外は「対象外の媒体」。大文字と小文字は区別しない |
| 予算の額 | **1日あたり**の円（整数） |
| 広告費（`spend`） | 選んだ**期間の合計**の円（整数）。1日あたりではない |
| 日付 | 日本時間。`YYYY-MM-DD`。開始日と終了日の両方を含む |
| 日時 | 日本時間のISO 8601形式（例：`2026-11-20T10:15:00+09:00`） |
| 期間を指定しないとき | 昨日までの30日間 |
| 値がないとき | 計算できない、または未入力の値は `null`。`0` は「本当に0」のときだけ使う。一覧が空なら `[]` |
| 割合 | パーセントの数（20%なら `20`） |
| 丸め | サーバーは丸めずに渡し、画面で丸めて表示する（予算と広告費は、もともと整数） |
| 並び順 | 配分案は梅、竹、松の順に渡し、画面では松、竹、梅の順に並べる |
| 広告費の0円 | 配信していない日は、0円と記録する。記録がない日は「欠けている」とみなす |
| コードと文 | 種類を表す値は英語のコードで渡し、画面で日本語にする。理由の文（`reason`、`unjudged_title`、`unjudged_help`）だけは、サーバーが日本語で渡す |

期間とルックバックは、どの画面でも同じURLの指定で受け渡します：`?start=2026-11-01&end=2026-11-30&lookback=30`

### 計算の決まり

- 評価CPA ＝ `spend` ÷ `credited`。最後だけのCPA ＝ `spend` ÷ `last_click`。割る数が0のとき、広告費が未入力か0円のとき、広告費の記録が1日でも欠けているときは `null`
- 広告費の記録が1日でも欠けた単位は、判定不可にして予算を動かさない。購入は全期間で数えるため、欠けたまま計算すると、実際より良く見えて判定が逆になることがある
- 平均CPAは、2種類とも、評価CPAで判定できた単位だけの「広告費の合計 ÷ 購入数の合計」
- 今の予算は、適用したことがあればその額。なければ「`spend` ÷ 広告費の記録がある日数」（1円未満は切り捨て）（仮）
- 見込みの購入数は、期間の日数ぶんの推定。「予算 × 期間の日数 ÷ 評価CPA」。判定できない単位は、計測した購入数のまま

## 共通の部品

### 期間 `Period`

| 項目 | 型 | 意味 |
|---|---|---|
| `start` | 日付 | 開始日（この日を含む） |
| `end` | 日付 | 終了日（この日を含む） |
| `days` | 整数 | 日数。11/1〜11/30なら30 |

### 予算の単位 `Unit`

| 項目 | 型 | 意味 |
|---|---|---|
| `key` | 文字列 | 単位を見分ける値。画面には出さず、中身を分解して使わない |
| `platform` | `google` / `meta` / `other` | 媒体 |
| `level` | `campaign` / `adset` / `null` | キャンペーンか広告セットか。`status` が `ok` 以外なら `null` |
| `unit_id` | 文字列 / `null` | キャンペーンIDか広告セットID。`status` が `ok` 以外なら `null` |
| `name` | 文字列 / `null` | キャンペーンか広告セットの名前。分からなければ `null` で、画面では代わりに `unit_id` を出す。対象外の媒体では媒体名（`tiktok` など）が必ず入る |
| `campaign_id` | 文字列 / `null` | 属するキャンペーンのID。分からなければ `null` |
| `status` | `ok` / `unit_unknown` / `unsupported_platform` | 予算を変えられる単位かどうか |

| `status` | 画面での表示 | 意味 |
|---|---|---|
| `ok` | `name`、なければ `unit_id` | 予算を変えられる |
| `unit_unknown` | 単位が不明 | 必要なIDがURLに付いていなかった。予算は動かさない |
| `unsupported_platform` | 対象外の媒体 | GoogleでもMetaでもない。予算は動かさない |

### 媒体の間で動く額 `Transfer`

| 項目 | 型 | 意味 |
|---|---|---|
| `from_platform` | `google` / `meta` / `other` | 減る媒体 |
| `to_platform` | `google` / `meta` / `other` | 増える媒体 |
| `amount` | 整数 | 動く額（1日あたり） |

## 1. 計測画面

### 画面全体 `MeasurementPage`

| 項目 | 型 | 意味 |
|---|---|---|
| `period` | `Period` | 集計した期間 |
| `lookback_days` | 整数 | 購入前の何日までの接触を数えたか |
| `has_sample` | 真偽 | 見本データ（架空）を含むか |
| `purchase_count` | 整数 | 期間内の購入数 |
| `ad_purchase_count` | 整数 | そのうち広告経由の購入数。全単位の `credited` の合計、`last_click` の合計と一致する |
| `no_touch_count` | 整数 | そのうち広告経由でない購入数 |
| `touch_count` | 整数 | 期間内の接触の数 |
| `average_cpa` | 小数 / `null` | 評価CPAの平均。判定できる単位がなければ `null` |
| `average_last_click_cpa` | 小数 / `null` | 最後だけで数えたCPAの平均。判定できる単位の `last_click` の合計が0なら `null` |
| `units` | `UnitResult` の一覧 | 単位ごとの結果。`credited` の多い順、同じなら `key` の順 |
| `journeys` | `JourneyView` の一覧 | 購入ごとの接触の流れ。新しい順に最大20件 |

### 単位ごとの結果 `UnitResult`

| 項目 | 型 | 意味 |
|---|---|---|
| `unit` | `Unit` | 予算の単位 |
| `awareness` | 小数 | 認知として配った件数 |
| `decisive` | 小数 | 決め手として配った件数 |
| `credited` | 小数 | 配った購入数（`awareness` ＋ `decisive`） |
| `last_click` | 整数 | 最後の広告だけで数えた購入数 |
| `spend` | 整数 / `null` | 期間の広告費。1日も記録がなければ `null` |
| `missing_spend_days` | 整数 | 期間のうち、広告費の記録がない日数 |
| `missing_spend_periods` | `Period` の一覧 | 広告費の記録がない日。続いた日は1つにまとめ、古い順に並べる。なければ `[]` |
| `cpa` | 小数 / `null` | 評価CPA |
| `last_click_cpa` | 小数 / `null` | 最後だけのCPA。`null` なら画面では「計算できない」 |
| `verdict` | `good` / `bad` / `average` / `null` | 評価CPAでの判定。平均より安ければ `good`。判定できなければ `null` |
| `last_click_verdict` | `good` / `bad` / `average` / `null` | 最後だけのCPAでの判定。`verdict` か `last_click_cpa` が `null` なら `null` |
| `unjudged_reason` | `unsupported_platform` / `unit_unknown` / `no_spend` / `missing_spend` / `few_purchases` / `null` | `verdict` が `null` の理由。判定できたら `null` |
| `unjudged_title` | 文字列 / `null` | 何が足りないか。太字で出す。判定できたら `null` |
| `unjudged_help` | 文字列 / `null` | どうすれば直るか。小さく出す。判定できたら `null` |
| `inversion` | `undervalued` / `overvalued` / `null` | 2つの判定が逆になっているか |
| `ads` | `AdBreakdown` の一覧 | 中に入っている広告の内訳。合計は単位の件数と一致する |

| `unjudged_reason` | 意味 |
|---|---|
| `unsupported_platform` | 対象外の媒体 |
| `unit_unknown` | 単位が不明 |
| `no_spend` | 広告費が未入力か0円 |
| `missing_spend` | 広告費の記録が1日以上欠けている |
| `few_purchases` | 配った購入数が3件未満（仮） |

2つ以上当てはまるときは、上の行のものを入れます。

文は `app/unjudged.py` の `explain` で作ります。故障ではないので、赤ではなく黄色の注意として出します。
提案と適用の確認の `reason` にも、同じ文を「`unjudged_title`。`unjudged_help`」とつなげて入れます。

例：**判定不可：広告費が3日分足りません（11/3、11/10〜11/11）**
足りない日の広告費をCSVで取り込んでください。広告を出していない日は0円と書いてください。

| `inversion` | 意味 |
|---|---|
| `undervalued` | 最後だけだと悪く見えるが、実際は良い。`verdict` が `good` で、`last_click_verdict` が `bad` か、`last_click` が0件のとき |
| `overvalued` | 最後だけだと良く見えるが、実際は悪い。`verdict` が `bad` で、`last_click_verdict` が `good` のとき |

`last_click` が0件のときは、画面では「最後だけだと0件に見えるが、実際は良い」と表示します。

### 広告の内訳 `AdBreakdown`

| 項目 | 型 | 意味 |
|---|---|---|
| `source` | 文字列 | `utm_source` の値（`instagram` など） |
| `ad_id` | 文字列 | 広告ID |
| `awareness` | 小数 | 認知として配った件数 |
| `decisive` | 小数 | 決め手として配った件数 |
| `credited` | 小数 | 配った購入数（`awareness` ＋ `decisive`） |
| `last_click` | 整数 | 最後の広告だけで数えた購入数 |

### 購入ごとの流れ `JourneyView`

| 項目 | 型 | 意味 |
|---|---|---|
| `order_id` | 文字列 | 注文ID |
| `purchased_at` | 日時 | 購入した日時 |
| `touches` | `JourneyTouch` の一覧 | 接触。古い順。広告経由でなければ `[]` |

### 接触 `JourneyTouch`

| 項目 | 型 | 意味 |
|---|---|---|
| `at` | 日時 | 接触した日時 |
| `source` | 文字列 | 媒体（`utm_source` の値） |
| `ad_id` | 文字列 | 広告ID |
| `unit_key` | 文字列 | 属する単位の `key` |
| `role` | `awareness` / `decisive` / `both` / `middle` | 認知、決め手、両方（最初と最後が同じ接触）、中間（0件） |

## 2. 提案画面

### 画面全体 `ProposalPage`

| 項目 | 型 | 意味 |
|---|---|---|
| `period` | `Period` | 集計した期間 |
| `lookback_days` | 整数 | 購入前の何日までの接触を数えたか |
| `has_sample` | 真偽 | 見本データ（架空）を含むか |
| `already_applied` | 真偽 | 前に適用した配分が、今の予算になっているか |
| `total_budget` | 整数 | 今の予算の合計（1日あたり）。どの案でも変わらない |
| `current_total` | 小数 | 今の予算での購入数の合計（期間の日数ぶん） |
| `plans` | `PlanView` の一覧 | 梅、竹、松の順。提案できないときは `[]` |
| `no_plan_reason` | `no_data` / `not_comparable` / `null` | 提案できない理由。`no_data` は期間内に広告の記録がない、`not_comparable` は比べられる単位が足りない |

### 配分案 `PlanView`

| 項目 | 型 | 意味 |
|---|---|---|
| `name` | `梅` / `竹` / `松` | 案の名前 |
| `target_percent` | 整数 | 予定の増加率（20、50、100） |
| `actual_percent` | 小数 | 実際の増加率 |
| `capped` | 真偽 | 削れる額が足りず、増加率を下げたか |
| `same_as` | `梅` / `竹` / `null` | 配分が同じになった、より控えめな案 |
| `moved` | 整数 | 動かす額の合計（1日あたり） |
| `expected_total` | 小数 | 見込みの購入数の合計（推定） |
| `platforms` | `PlatformTotal` の一覧 | 媒体ごとの予算の合計 |
| `transfer` | `Transfer` / `null` | 媒体の間で動く額。動かなければ `null` で、画面では「媒体間の移動なし」 |
| `rows` | `PlanRowView` の一覧 | 単位ごとの変更。計測画面の `units` と同じ単位が、同じ順に並ぶ |

### 媒体ごとの合計 `PlatformTotal`

| 項目 | 型 | 意味 |
|---|---|---|
| `platform` | `google` / `meta` / `other` | 媒体 |
| `before` | 整数 | 今の予算の合計（1日あたり） |
| `after` | 整数 | 新しい予算の合計（1日あたり） |

### 単位ごとの変更 `PlanRowView`

| 項目 | 型 | 意味 |
|---|---|---|
| `unit` | `Unit` | 予算の単位 |
| `action` | `up` / `down` / `keep` | 増やす、削る、動かさない |
| `before` | 整数 / `null` | 今の予算（1日あたり）。分からなければ `null` |
| `after` | 整数 / `null` | 新しい予算（1日あたり）。`before` が `null` なら `null` |
| `diff` | 整数 | `after` − `before`。動かさなければ `0` |
| `at_floor` | 真偽 | 下限（今の予算の50%）まで削ったか |
| `current_purchases` | 小数 | 今の予算での購入数（期間の日数ぶん） |
| `expected_purchases` | 小数 | 見込みの購入数（推定） |
| `reason` | 文字列 | 増やす、削る、動かさない理由。必ず入る |

## 3. 適用の確認画面

「元に戻す」の確認にも、同じ形を使います。

### 画面全体 `ApplyPage`

| 項目 | 型 | 意味 |
|---|---|---|
| `mode` | `apply` / `revert` | 適用か、元に戻す操作か |
| `revert_job_id` | 整数 / `null` | 元に戻す適用の番号。`mode` が `apply` なら `null` |
| `plan_name` | `梅` / `竹` / `松` | 選んだ案。元に戻すときは、戻す適用の案 |
| `period` | `Period` / `null` | 集計した期間。元に戻すときは `null` |
| `lookback_days` | 整数 / `null` | ルックバックの日数。元に戻すときは `null` |
| `has_sample` | 真偽 | 見本データ（架空）を含むか |
| `already_applied` | 真偽 | 前に適用した配分が、今の予算になっているか |
| `updates_platform` | 真偽 | 適用すると、媒体の実際の予算まで変わるか |
| `total_before` | 整数 | 変更前の予算の合計（1日あたり） |
| `total_after` | 整数 | 変更後の予算の合計（1日あたり）。必ず `total_before` と同じ額 |
| `transfer` | `Transfer` / `null` | 媒体の間で動く額 |
| `changes` | `ChangeView` の一覧 | 予算が変わる単位。なければ `[]` で、適用のボタンを出さない |
| `unchanged` | `UnchangedView` の一覧 | 予算を動かさない単位 |
| `key` | 文字列 | 二重適用を防ぐ値。画面には出さず、送信するときにそのまま返す |
| `confirmed` | 文字列 | 確認した内容の目印。画面には出さず、送信するときにそのまま返す |

### 予算が変わる単位 `ChangeView`

| 項目 | 型 | 意味 |
|---|---|---|
| `unit` | `Unit` | 予算の単位 |
| `before` | 整数 | 変更前の予算（1日あたり） |
| `after` | 整数 | 変更後の予算（1日あたり） |
| `diff` | 整数 | `after` − `before` |
| `reason` | 文字列 | 変える理由 |

### 動かさない単位 `UnchangedView`

| 項目 | 型 | 意味 |
|---|---|---|
| `unit` | `Unit` | 予算の単位 |
| `budget` | 整数 / `null` | 今の予算（1日あたり）。分からなければ `null` |
| `reason` | 文字列 | 動かさない理由 |

### ボタンを押したときに送るもの

| `mode` | 送り先（POST） | 送る項目 |
|---|---|---|
| `apply` | `/admin/apply?start=…&end=…&lookback=…` | `key`、`confirmed`、`operator`（適用する人の名前）、`plan`（`plan_name` の値） |
| `revert` | `/admin/history/（revert_job_id）/revert` | `key`、`confirmed`、`operator` |

## 4. エラーの表示

期間の指定が正しくないときと、適用できないときは、画面の代わりにこれを渡します。適用や計算は行いません。

### 画面全体 `ErrorPage`

| 項目 | 型 | 意味 |
|---|---|---|
| `code` | `invalid_period` / `plan_changed` / `invalid_operator` / `not_revertable` | エラーの種類 |
| `message` | 文字列 | 利用者に見せる説明。日本語 |
| `back` | `measurement` / `proposal` / `history` | 戻る先の画面 |

| `code` | HTTPの番号 | 意味 |
|---|---|---|
| `invalid_period` | 400 | 開始日が終了日より後、または日付の形でない |
| `plan_changed` | 409 | 確認画面を開いたあとに、計測結果か予算が変わった |
| `invalid_operator` | 400 | 適用する人の名前がない、または長すぎる |
| `not_revertable` | 409 | 元に戻せる適用ではない |

## 5. 適用の履歴の画面

ほかの画面と違い、サーバーの処理とつながっているので、仮のデータはありません。見本データで適用すると表示できます。

### 画面全体 `HistoryPage`

| 項目 | 型 | 意味 |
|---|---|---|
| `jobs` | `HistoryJob` の一覧 | 適用と、元に戻した操作。新しい順。なければ `[]` |

### 適用1回分 `HistoryJob`

| 項目 | 型 | 意味 |
|---|---|---|
| `id` | 整数 | 適用の番号 |
| `created_at` | 日時 | 適用した日時 |
| `operator` | 文字列 | 適用した人の名前（自己申告） |
| `plan_name` | `梅` / `竹` / `松` | 選んだ案。元に戻す操作では、戻した適用の案 |
| `connector` | 文字列 | 適用先。`csv` なら、媒体の実際の予算は変わっていない |
| `reverts_id` | 整数 / `null` | 元に戻す操作のとき、戻した適用の番号 |
| `reverted` | 真偽 | あとで元に戻したか |
| `revertable` | 真偽 | 今、元に戻せるか。`true` になるのは1つだけ |
| `items` | `HistoryItem` の一覧 | 単位ごとの変更と結果 |

### 単位ごとの変更と結果 `HistoryItem`

| 項目 | 型 | 意味 |
|---|---|---|
| `unit` | `Unit` | 予算の単位 |
| `before` | 整数 | 変更前の予算（1日あたり） |
| `after` | 整数 | 変更後の予算（1日あたり） |
| `diff` | 整数 | `after` − `before` |
| `status` | `done` / `failed` / `waiting` | 成功、失敗、待ち（結果を記録する前に止まった） |
| `message` | 文字列 | 結果の補足。なければ空の文字列 |

## 6. 広告費CSVの取り込み

履歴の画面と同じく、サーバーの処理とつながっているので、仮のデータはありません。

### 送るもの

| 送り先 | 送る項目 | 意味 |
|---|---|---|
| `POST /admin/spend` | `file`（CSVファイル。`multipart/form-data`） | 広告費を取り込む。成功はHTTPの200、間違いがあれば400で、どちらも下の `SpendImportPage` を渡す |
| `GET /admin/spend/sample.csv` | なし | 見本のCSVをダウンロードする |

### CSVの決まり

- 列：`日付, 媒体, キャンペーンID, キャンペーン名, 広告セットID, 広告セット名, 費用`。見出しの行が必要。順番は自由
- 日付は `2026-11-01` か `2026/11/1`、媒体は `google` か `meta`、費用は0以上の整数（1日の額）
- キャンペーンIDは必ず書く。広告セットIDは、Metaでは必ず書く。名前の2列は空でもよい
- 1つのファイルで、同じ日と予算の単位は1行だけ。Googleの広告グループごとの行は、キャンペーンごとに1行へまとめる
- 前に取り込んだ日と単位が同じなら、上書きする（名前も含む）
- 文字コードはUTF-8（BOM付きも）かShift_JIS。大きさは5MBまで
- 間違いが1つでもあれば、1行も保存しない

### 取り込みの結果 `SpendImportPage`

| 項目 | 型 | 意味 |
|---|---|---|
| `saved_rows` | 整数 | 保存した行の数。間違いがあれば `0` |
| `unit_count` | 整数 | 保存した予算の単位の数 |
| `period` | `Period` / `null` | 保存した日付の、最初の日から最後の日まで。保存しなければ `null` |
| `error_count` | 整数 | 間違いの件数。`0` なら成功 |
| `errors` | `SpendImportError` の一覧 | 間違い。最初の100件まで。なければ `[]` |

### 間違い `SpendImportError`

| 項目 | 型 | 意味 |
|---|---|---|
| `line` | 整数 / `null` | CSVの行番号（見出しが1行目）。ファイル全体の間違いなら `null` |
| `message` | 文字列 | 間違いの理由。日本語 |