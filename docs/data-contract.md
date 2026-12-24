# 画面とサーバーで受け渡すデータの形

計測、提案、適用の確認の3つの画面に、サーバーが渡すデータの決まりです。
フロントは仮のデータで画面を作り、バックはこの形でデータを返せば、あとでそのままつながります。

- 型の定義：[`app/contract.py`](../app/contract.py)
- 仮のデータ：[`app/fixtures/`](../app/fixtures/)（画面3つ × 通常 `normal`、データなし `empty`、判定不可あり `unjudged`）
- 仮のデータでの表示：アプリを起動して `/admin/preview` を開く

**項目を変えるとき**は、フロントとバックの両方の担当者が確認したうえで、型、この文書、仮のデータを一緒に直します。
ずれていると `pytest` が失敗します。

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
| コードと文 | 種類を表す値は英語のコードで渡し、画面で日本語にする。理由（`reason`）だけは、サーバーが日本語の文で渡す |

期間とルックバックは、どの画面でも同じURLの指定で受け渡します：`?start=2026-11-01&end=2026-11-30&lookback=30`

### 計算の決まり

- 評価CPA ＝ `spend` ÷ `credited`。最後だけのCPA ＝ `spend` ÷ `last_click`。割る数が0なら `null`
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
| `key` | 文字列 | 単位を見分ける値。画面で行を区別するときに使う。中身を分解して使わない |
| `platform` | `google` / `meta` / `other` | 媒体 |
| `level` | `campaign` / `adset` / `null` | キャンペーンか広告セットか。`status` が `ok` 以外なら `null` |
| `unit_id` | 文字列 / `null` | キャンペーンIDか広告セットID。`status` が `ok` 以外なら `null` |
| `campaign_id` | 文字列 / `null` | 属するキャンペーンのID。分からなければ `null` |
| `status` | 下の表 | 予算を変えられる単位かどうか |

| `status` | 画面での表示 | 意味 |
|---|---|---|
| `ok` | （単位の名前） | 予算を変えられる |
| `unit_unknown` | 単位が不明 | 必要なIDがURLに付いていなかった。予算は動かさない |
| `unsupported_platform` | 対象外の媒体 | GoogleでもMetaでもない。予算は動かさない |

## 1. 計測画面 `MeasurementPage`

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
| `average_last_click_cpa` | 小数 / `null` | 最後だけで数えたCPAの平均 |
| `units` | `UnitResult` の一覧 | 単位ごとの結果。`credited` の多い順 |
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
| `cpa` | 小数 / `null` | 評価CPA |
| `last_click_cpa` | 小数 / `null` | 最後だけのCPA。`null` なら画面では「計算できない」 |
| `verdict` | `good` / `bad` / `average` / `null` | 評価CPAでの判定。平均より安ければ `good`。判定できなければ `null` |
| `last_click_verdict` | 同上 | 最後だけのCPAでの判定。`verdict` が `null` か、`last_click_cpa` が `null` なら `null` |
| `unjudged_reason` | 下の表 / `null` | `verdict` が `null` の理由 |
| `inversion` | 下の表 / `null` | 2つの判定が逆になっているか |
| `ads` | `AdBreakdown` の一覧 | 中に入っている広告の内訳。合計は単位の件数と一致する |

| `unjudged_reason` | 意味 |
|---|---|
| `few_purchases` | 配った購入数が3件未満（仮） |
| `no_spend` | 広告費が未入力か0円 |
| `unit_unknown` | 単位が不明 |
| `unsupported_platform` | 対象外の媒体 |

2つ以上当てはまるときは、`unsupported_platform`、`unit_unknown`、`no_spend`、`few_purchases` の順で最初のものを入れます。

| `inversion` | 意味 |
|---|---|
| `undervalued` | 最後だけだと悪く見えるが、実際は良い（`last_click_verdict` が `bad`、`verdict` が `good`） |
| `overvalued` | 最後だけだと良く見えるが、実際は悪い（その反対） |

### 広告の内訳 `AdBreakdown`

| 項目 | 型 | 意味 |
|---|---|---|
| `source` | 文字列 | `utm_source` の値（`instagram` など） |
| `ad_id` | 文字列 | 広告ID |
| `awareness`、`decisive`、`credited`、`last_click` | 上と同じ | この広告の件数 |

### 購入ごとの流れ `JourneyView` と `JourneyTouch`

| 項目 | 型 | 意味 |
|---|---|---|
| `order_id` | 文字列 | 注文ID |
| `purchased_at` | 日時 | 購入した日時 |
| `touches` | `JourneyTouch` の一覧 | 接触。古い順。広告経由でなければ `[]` |
| `touches[].at` | 日時 | 接触した日時 |
| `touches[].source`、`touches[].ad_id` | 文字列 | 媒体と広告ID |
| `touches[].unit_key` | 文字列 | 属する単位の `key` |
| `touches[].role` | `awareness` / `decisive` / `both` / `middle` | 認知、決め手、両方（接触が1回だけ）、中間（0件） |

## 2. 提案画面 `ProposalPage`

| 項目 | 型 | 意味 |
|---|---|---|
| `period`、`lookback_days`、`has_sample` | 計測画面と同じ | |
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
| `platforms` | `PlatformTotal` の一覧 | 媒体ごとの予算の合計（1日あたり）。項目は `platform`、`before`、`after` |
| `transfer` | `Transfer` / `null` | 媒体の間で動く額（1日あたり）。項目は `from_platform`、`to_platform`、`amount`。動かなければ `null` で、画面では「媒体間の移動なし」 |
| `rows` | `PlanRowView` の一覧 | 単位ごとの変更。計測画面の `units` と同じ単位が、同じ順に並ぶ |

### 単位ごとの変更 `PlanRowView`

| 項目 | 型 | 意味 |
|---|---|---|
| `unit` | `Unit` | 予算の単位 |
| `action` | `up` / `down` / `keep` | 増やす、削る、動かさない |
| `before`、`after` | 整数 / `null` | 今の予算と新しい予算（1日あたり）。予算が分からない単位は両方 `null` |
| `diff` | 整数 | `after` − `before`。動かさなければ `0` |
| `at_floor` | 真偽 | 下限（今の予算の50%）まで削ったか |
| `current_purchases` | 小数 | 今の予算での購入数（期間の日数ぶん） |
| `expected_purchases` | 小数 | 見込みの購入数（推定） |
| `reason` | 文字列 | 増やす、削る、動かさない理由。必ず入る |

## 3. 適用の確認画面 `ApplyPage`

| 項目 | 型 | 意味 |
|---|---|---|
| `mode` | `apply` / `revert` | 適用か、元に戻す操作か |
| `plan_name` | `梅` / `竹` / `松` | 選んだ案 |
| `period`、`lookback_days`、`has_sample`、`already_applied` | 提案画面と同じ | |
| `updates_platform` | 真偽 | 適用すると、媒体の実際の予算まで変わるか |
| `total_before`、`total_after` | 整数 | 予算の合計（1日あたり）。必ず同じ額 |
| `transfer` | `Transfer` / `null` | 媒体の間で動く額 |
| `changes` | `ChangeView` の一覧 | 予算が変わる単位。項目は `unit`、`before`、`after`、`diff`、`reason`。変更がなければ `[]` で、適用のボタンを出さない |
| `unchanged` | `UnchangedView` の一覧 | 予算を動かさない単位。項目は `unit`、`budget`（1日あたり、分からなければ `null`）、`reason` |
| `key` | 文字列 | 二重適用を防ぐ値。画面には出さず、送信するときにそのまま返す |
| `confirmed` | 文字列 | 確認した内容の目印。画面には出さず、送信するときにそのまま返す |

適用のボタンを押したら、`key`、`confirmed`、`plan`（`plan_name` の値）、`operator`（適用する人の名前）を送ります。

## まだ決めていないもの

- 適用の履歴の画面に渡すデータ（バック-1で決める）
- 広告費CSVの取り込み結果のデータ（バック-3で決める）
