# 広告クリック計測と予算配分のデモ（案A＋松竹梅）

インスタ広告のクリックをCookieで記録し、購入ごとに「最初の広告＝認知」「最後の広告＝決め手」として
0.5件ずつ配って集計し、その結果から松竹梅の3パターンで予算配分を提案し、選んだ配分を適用するデモです。

## 仕組み

広告をクリックして来た人にCookieで番号（訪問者ID）を付け、その人が購入したときに、同じ番号のクリック履歴をさかのぼります。

1. **目印を付ける**：広告の飛び先URLに、媒体や広告IDを書いておく（UTMパラメータ）
2. **クリックを記録する**：サイトに来た人に訪問者IDを発行し、URLの目印と一緒に「接触」として保存する
3. **購入を記録する**：「購入する」が押されたら、注文IDと訪問者IDを保存する
4. **貢献を数える**：訪問者IDで接触と購入をつなぎ、最初の広告を「認知」、最後の広告を「決め手」として0.5件ずつ配る
5. **配分を提案する**：広告費 ÷ 配った購入数（評価CPA）を予算の単位（Googleはキャンペーン、Metaは広告セット）ごとに出し、良い単位を増やす案を松竹梅の3つ作る
6. **適用する**：人が変更前と変更後を確認してから適用し、履歴に残す。あとで元に戻せる

期間はURLで指定します（例：`/admin?start=2026-11-01&end=2026-11-30&lookback=30`）。今日の購入は、終了日を今日にすると数えられます。

4と5は、画面を開くたびに保存済みの接触と購入から計算し直します。集計結果はDBに保存しません。

```mermaid
sequenceDiagram
    actor V as お客さん
    participant A as アプリ (FastAPI)
    participant D as DB
    actor M as 担当者

    V->>A: 広告をクリック（/lp?utm_source=...&utm_content=ad_001）
    A->>D: 接触を保存（訪問者ID、媒体、広告ID、日時）
    A-->>V: 商品ページと、訪問者IDのCookie
    Note over V,A: 別の広告をクリックすると、同じ訪問者IDで接触が増える
    V->>A: 購入する（POST /buy）
    A->>D: 購入を保存（注文ID、訪問者ID、日時）

    M->>A: 広告費のCSVを取り込む（/admin/proposal）
    A->>D: 日ごとの広告費を保存（同じ日と単位は上書き）
    A->>D: 接触、購入、広告費を読み込む
    A-->>M: 評価CPAと松竹梅の配分案
    M->>A: 案を1つ選ぶ（/admin/apply）
    A-->>M: 変更前と変更後の確認画面
    M->>A: 名前を入れて適用
    A->>D: 今の予算と適用の履歴を保存
    A-->>M: 履歴と、変更一覧のCSV
```

## システム構成図

点線は、まだ作っていない部分です。

```mermaid
flowchart TB
    visitor["お客さんのブラウザ<br/>Cookie: vid（訪問者ID）"]
    staff["担当者のブラウザ"]

    subgraph app["FastAPIアプリ"]
        tracking["tracking.py<br/>Cookieの発行と接触の記録"]
        main["main.py + templates/<br/>画面とルーティング"]
        attribution["attribution.py<br/>認知と決め手の計算"]
        proposal["proposal.py<br/>松竹梅の計算"]
        applying["applying.py<br/>適用、履歴、元に戻す"]
        connectors["connectors/<br/>適用先の切り替え"]
    end

    db[("DB<br/>SQLite / PostgreSQL")]
    csv["変更一覧のCSV"]
    adasi["Adasi.ai"]
    media["広告媒体<br/>Meta / Google"]

    visitor -->|"広告クリック、購入"| tracking
    staff -->|"/admin"| tracking
    tracking -->|"すべてのアクセスが通る"| main
    tracking -->|"接触を保存"| db
    main -->|"接触と購入"| attribution
    main -->|"配った購入数と広告費"| proposal
    main -->|"選んだ配分"| applying
    main <-->|"読み書き"| db
    applying -->|"今の予算と履歴"| db
    applying --> connectors
    main -->|"履歴から書き出す"| csv
    csv -->|"人が管理画面で変更"| media
    connectors -.->|"予算の変更"| adasi
    adasi -.-> media

    classDef todo stroke-dasharray: 5 5
    class adasi todo
```

| テーブル | 保存する内容 |
|---|---|
| `Touch` | 接触：訪問者ID、媒体、キャンペーンID、広告セットID、広告ID、来たページ、日時 |
| `Purchase` | 購入：注文ID、訪問者ID、日時 |
| `DailySpend` | 1日ごとの広告費：日付、予算の単位、名前、金額 |
| `CurrentBudget` | 適用したあとの今の予算：予算の単位、金額（1日あたり） |
| `ApplyJob` | 適用1回分：日時、適用した人、配分の名前、適用先、元に戻したかどうか |
| `ApplyItem` | 適用の中の、予算の単位ごとの記録：変更前、変更後、結果 |

## 動かし方（手元のPC）

Windowsでは、パスが長いとライブラリの読み込みに失敗します。`C:\dev` のような短い場所に置いてください。

```powershell
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

- 商品ページ: http://127.0.0.1:8000/lp?utm_source=instagram&utm_content=ad_001
- 計測結果: http://127.0.0.1:8000/admin
- 予算配分の提案: http://127.0.0.1:8000/admin/proposal （「見本データを入れる」ですぐ試せる）
- テスト用URL: http://127.0.0.1:8000/admin/links
- テスト: `pytest`

## 画面

| パス | 内容 |
|---|---|
| `/lp` | ダミー商品ページ（広告の飛び先）。`utm_source` 付きで来ると接触として記録 |
| `/buy` → `/thanks` | 購入（デモ）。訪問者IDと注文IDを記録 |
| `/me` | 自分の訪問者IDと接触履歴（デモ中の確認用） |
| `/admin` | 広告ごとの認知・決め手・最後だけで数えた件数、購入ごとの接触の流れ |
| `/admin/proposal` | 広告費CSVの取り込み、評価CPA、松竹梅の配分案と見込みの購入数（推定） |
| `POST /admin/spend` | 広告費CSVを取り込み、結果（保存した件数か、間違いの行番号と理由）を表示 |
| `/admin/spend/sample.csv` | 見本の広告費CSV |
| `/admin/apply` | 選んだ配分の変更前と変更後を確認し、名前を入れて適用 |
| `/admin/history` | いつ・誰が・どの配分を適用したかの履歴、変更一覧のCSV、元に戻す |
| `/admin/links` | テスト用URLと、Meta広告のURLパラメータ設定例 |
| `/admin/preview` | 仮のデータで計測、提案、適用の確認の画面を表示する（開発用。DBは使わない） |
| `/admin/preview/measurement/normal` | 広告効果ダッシュボード。最終クリックのみのCPAと評価CPAを棒グラフで比較し、評価の逆転や計算不可を表示する（開発用） |
| `/admin/preview/proposal/normal` | 松竹梅の予算配分案。変更前後の予算、増額・減額・維持の理由、推定購入数と計算の前提をカード形式で表示する（開発用） |
| `/admin/preview/apply/normal` | 予算配分の適用確認画面。変更前後の予算と変更・維持の理由をカード形式で表示する（開発用） |
| `/admin/export.csv` | 要件の取り込み形式（購入ID、接触日時、媒体、広告ID）に、キャンペーンIDと広告セットIDを足して書き出し |
| `POST /api/touch` | 計測API（あとで他社サイトにJavaScriptタグを入れるとき用） |

## URLの目印（UTMパラメータ）

| パラメータ | 意味 | Meta広告での書き方 | Google広告での書き方 |
|---|---|---|---|
| `utm_source` | 媒体 | `instagram` か `facebook` | `google` か `youtube` |
| `utm_campaign` | キャンペーンID | `{{campaign.id}}` | `{campaignid}`（必須） |
| `utm_term` | 広告セットID | `{{adset.id}}`（必須） | `{adgroupid}` |
| `utm_content` | 広告ID | `{{ad.id}}` | `{creative}` |

`utm_source` がないと記録しません。`utm_content` がないと、広告IDは「(未設定)」になります。
「必須」のIDがないクリックは「単位が不明」になり、その分の予算は動かせません。

## インスタで試す手順

1. Renderに公開する（下記）
2. `/admin/links` のURLを、インスタのストーリーズのリンクスタンプに貼る（広告IDごとに別のストーリーズにする）
3. スマホで ad_001 → ad_003 の順にタップし、最後に「購入する」を押す
4. `/admin` で終了日を今日にすると、接触の流れと、認知・決め手の件数が出る

> インスタのリンクは、アプリ内ブラウザで開きます。途中でSafariに切り替えると、Cookieが別になるため別人として記録されます（既知の制限）。

## 公開（Render）

1. このフォルダをGitHubにpushする
2. Renderで「New → Blueprint」を選び、リポジトリを指定する（`render.yaml` を読み込む）
3. 環境変数 `ADMIN_PASSWORD` を設定する（管理画面がBasic認証になる。ユーザー名は何でもよい）

無料枠では、SQLiteのデータが再起動で消えます。残したいときは、Neon／SupabaseのPostgreSQLの接続URLを
`DATABASE_URL` に入れ、`requirements.txt` の `psycopg` の行を有効にしてください。

## 環境変数

どれも省略できます。

| 名前 | 内容 | 省略したとき |
|---|---|---|
| `DATABASE_URL` | DBの接続先 | `demo.db`（SQLite） |
| `ADMIN_PASSWORD` | 管理画面のパスワード | 認証なし。公開するときは必ず設定する |
| `COOKIE_SECURE` | `1` でCookieに常にSecureを付け、それ以外の値では付けない | HTTPSのときだけ付ける |
| `BUDGET_APPLIER` | 予算の適用先。今は `csv` だけ | `csv` |

## ファイル構成

```
app/
├ main.py         ルーティングと画面
├ tracking.py     訪問者IDのCookie発行と、接触の記録（middleware）
├ ads.py          見本の広告と、広告ごとの表示色
├ period.py       集計する期間（DBに依存しない純粋な関数）
├ attribution.py  認知・決め手の計算（DBに依存しない純粋な関数）
├ units.py        クリックを予算の単位に分け、件数を合計する（DBに依存しない純粋な関数）
├ spend_csv.py    広告費CSVの読み取り（DBに依存しない純粋な関数）
├ spend.py        日ごとの広告費を期間ごとに合計し、足りない日を調べる（DBに依存しない純粋な関数）
├ reasons.py      増やす、削る、動かさない理由の文（DBに依存しない純粋な関数）
├ proposal.py     松竹梅の予算配分の計算（DBに依存しない純粋な関数）
├ applying.py     適用、履歴、元に戻す処理
├ connectors/     予算の適用先（今はCSV版だけ。Adasi.ai版をここに足す）
├ contract.py     画面に渡すデータの形（説明は docs/data-contract.md）
├ preview.py      仮のデータで画面を表示する（開発用）
├ fixtures/       仮のデータ
├ sample_data.py  提案を試すための見本データ（架空）
├ models.py       Touch（接触）、Purchase（購入）、DailySpend（日ごとの広告費）、CurrentBudget（今の予算）、ApplyJob・ApplyItem（適用の履歴）のテーブル
├ db.py           DB接続（DATABASE_URL で切り替え）
└ templates/
tests/            計算ロジック、通しの動作、CPA比較グラフ、予算配分の提案理由と適用確認画面の表示テスト
docs/             チーム向けの説明ページ（HTML）
```

## 計測の仕様

確定
- 購入ごとに接触を日時順に並べ、最初の広告を「認知」、最後の広告を「決め手」とし、0.5件ずつ配る
- 接触が1回だけ、全接触が同じ広告、最初と最後が同じ広告の場合は、その広告に計1件
- 選んだ期間（日本時間。開始日と終了日を含む）の購入だけを数える。指定しないときは昨日までの30日間。計測、提案、適用、CSV書き出しで同じ期間を使う
- 期間より前の接触でも、購入前のルックバック期間内なら数える
- 中間の接触は0件（真ん中の広告にも配るかどうかは、メンターに確認中）
- 同じ時刻の接触は、媒体→広告IDの順で並べる
- 直前の接触と同じ広告からすぐにまた来た場合は、再読み込みとみなして記録しない。間に別の広告をはさんだ場合（A → B → A）は記録し、最後のAが決め手になる

仮（メンターに確認するまで）
- ルックバック期間は購入前30日（`/admin` の画面で変更して再計算できる）
- 同じ人が2回以上購入した場合、前回の購入より後の接触だけを今回の購入に使う
- 再読み込みとみなす時間は30分以内

Cookie
- 訪問者ID `vid` は、サーバーのレスポンスで HttpOnly・SameSite=Lax・約400日で発行する（来るたびに延長）
- HTTPSで公開されている場合は Secure を付ける（`COOKIE_SECURE` で変更できる）

## 広告費の仕様

- 広告費は、1日ごと、予算の単位ごとのCSVで取り込む。列や書き方は [`docs/data-contract.md`](docs/data-contract.md) の「広告費CSVの取り込み」にある
- 同じ日と単位は上書きする。間違いが1つでもあれば、行番号と理由を表示して、1行も保存しない
- 選んだ期間の広告費を合計して、評価CPAに使う
- 期間の中に記録がない日が1日でもある単位は「判定不可」とし、予算を動かさない。配信していない日は0円と書く
- GoogleとMetaの管理画面から書き出したCSVを、そのままの形で読み込むことはできない

## 予算配分の仕様

予算の単位
- 媒体で実際に予算を変えられる単位で提案し、適用する。Googleはキャンペーン、Metaは広告セット
- 認知と決め手は広告ごとに数え、単位へ合計する。InstagramとFacebookの両方に出している同じ広告セットは、1つにまとめる
- 必要なIDがないクリックは「単位が不明」、GoogleでもMetaでもないクリックは「対象外の媒体」とし、どちらも予算を動かさない
- Metaのキャンペーン単位の予算（CBO）には対応していない
- 広告ごとに入力していたころの広告費と適用の履歴は引き継がない。前の表（`adbudget`、`currentbudget`、`applyjob`、`applyitem`）は、DBに残るが使わない。予算を期間の合計で持っていたころの表（`unit_spend`、`unit_current_budget`、`unit_apply_job`、`unit_apply_item`）も同じ
- 予算の額は1日あたりの円。広告費と購入数は、期間の合計

決めたルール
- 評価CPA ＝ 広告費 ÷ 配った購入数。平均より良い単位を、梅＋20%・竹＋50%・松＋100% 増やす
- 増やす分は、評価CPAが悪い単位から順に削る。各単位は今の予算の50%を下限にし、総予算は変えない
- 削れる額が足りないときは増加率を下げ、画面に実際の率を表示する

判定の逆転と理由
- 「最後の広告だけで数えたCPA」と評価CPAを、それぞれの平均と比べ、2つの判定が逆になる単位に目印を付ける
- 最後だけだと0件の単位は、最後だけのCPAを「計算できない」とする。評価CPAが平均より良ければ「最後だけだと0件に見えるが、実際は良い」と表示する
- すべての単位に、増やす、削る、動かさない理由の文を付ける（`app/reasons.py`）
- 判定不可の単位には、足りないものと直し方を、計測、提案、適用の確認で同じ文で出す（`app/unjudged.py`）

仮（メンターに確認するまで）
- 配った購入数が3件未満の単位は「判定不可」として動かさない
- 平均CPAは、判定できた単位だけで計算する
- 一度も適用していない単位の「今の予算」は、「期間の広告費 ÷ 記録がある日数」とみなす（1円未満は切り捨て）
- 見込みの購入数は「新しい予算 × 期間の日数 ÷ 評価CPA」の単純計算（推定）

## 適用の仕様

- 必ず確認画面を通す。確認したあとに計測結果や予算が変わり、変更内容（単位ごとの変更前と変更後の額）が確認画面と違うものになったら適用しない
- 同じ確認画面から2回送信されても、適用は1回だけ
- 適用した額は「今の予算」として、計測した期間の広告費とは分けて持つ。適用しても評価CPAは変わらない
- 一部の単位だけ失敗した場合、成功した単位だけ「今の予算」を更新し、結果を履歴に残す
- 元に戻せるのは、まだ戻していない適用のうち最も新しいもの。戻す操作も履歴に残る
- 「誰が」は自己申告の名前。ログイン機能はまだない

今の適用先はCSV版で、広告の実際の予算は変わりません。Adasi.aiにつなぐときは、`app/connectors/base.py` の
`BudgetApplier` と同じ形のクラスを作って `app/connectors/__init__.py` に登録し、環境変数 `BUDGET_APPLIER` で切り替えます。

## 次にやること（このデモの外）

- ログインと権限（見るだけの人と、適用できる人）
- Adasi.ai版の適用先（APIの仕様を確認してから）
- 同意バナーとプライバシーポリシー