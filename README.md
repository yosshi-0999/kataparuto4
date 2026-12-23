# 広告クリック計測デモ（案A：認知と決め手）

インスタ広告のクリックをCookieで記録し、購入ごとに「最初の広告＝認知」「最後の広告＝決め手」として
0.5件ずつ配って集計するデモです。

## 動かし方（手元のPC）

```powershell
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

- 商品ページ: http://127.0.0.1:8000/lp?utm_source=instagram&utm_content=ad_001
- 計測結果: http://127.0.0.1:8000/admin
- テスト用URL: http://127.0.0.1:8000/admin/links
- テスト: `pytest`

## 画面

| パス | 内容 |
|---|---|
| `/lp` | ダミー商品ページ（広告の飛び先）。`utm_*` 付きで来ると接触として記録 |
| `/buy` → `/thanks` | 購入（デモ）。訪問者IDと注文IDを記録 |
| `/me` | 自分の訪問者IDと接触履歴（デモ中の確認用） |
| `/admin` | 広告ごとの認知・決め手・最後だけで数えた件数、購入ごとの接触の流れ |
| `/admin/links` | テスト用URLと、Meta広告のURLパラメータ設定例 |
| `/admin/export.csv` | 要件の取り込み形式（購入ID、接触日時、媒体、広告ID）で書き出し |
| `POST /api/touch` | 計測API（あとで他社サイトにJavaScriptタグを入れるとき用） |

## URLの目印（UTMパラメータ）

| パラメータ | 意味 | Meta広告での書き方 |
|---|---|---|
| `utm_source` | 媒体 | `instagram` |
| `utm_campaign` | キャンペーンID | `{{campaign.id}}` |
| `utm_term` | 広告セットID | `{{adset.id}}` |
| `utm_content` | 広告ID | `{{ad.id}}` |

## インスタで試す手順

1. Renderに公開する（下記）
2. `/admin/links` のURLを、インスタのストーリーズのリンクスタンプに貼る（広告IDごとに別のストーリーズにする）
3. スマホで ad_001 → ad_003 の順にタップし、最後に「購入する」を押す
4. `/admin` に、接触の流れと認知・決め手の件数が出る

> インスタのリンクは、アプリ内ブラウザで開きます。途中でSafariに切り替えると、Cookieが別になるため別人として記録されます（既知の制限）。

## 公開（Render）

1. このフォルダをGitHubにpushする
2. Renderで「New → Blueprint」を選び、リポジトリを指定する（`render.yaml` を読み込む）
3. 環境変数 `ADMIN_PASSWORD` を設定する（管理画面がBasic認証になる。ユーザー名は何でもよい）

無料枠では、SQLiteのデータが再起動で消えます。残したいときは、Neon／SupabaseのPostgreSQLの接続URLを
`DATABASE_URL` に入れ、`requirements.txt` の `psycopg` の行を有効にしてください。

## 構成

```
app/
├ main.py         ルーティングと画面
├ tracking.py     訪問者IDのCookie発行と、接触の記録（middleware）
├ ads.py          見本の広告と、広告ごとの表示色
├ attribution.py  認知・決め手の計算（DBに依存しない純粋な関数）
├ models.py       Touch（接触）と Purchase（購入）のテーブル
├ db.py           DB接続（DATABASE_URL で切り替え）
└ templates/
tests/            計算ロジックと通しの動作のテスト
```

## 計測の仕様

確定
- 購入ごとに接触を日時順に並べ、最初の広告を「認知」、最後の広告を「決め手」とし、0.5件ずつ配る
- 接触が1回だけ、全接触が同じ広告、最初と最後が同じ広告の場合は、その広告に計1件
- 中間の接触は0件
- 同じ時刻の接触は、媒体→広告IDの順で並べる

仮（メンターに確認するまで）
- ルックバック期間は購入前30日（`/admin` の画面で変更して再計算できる）
- 同じ人が2回以上購入した場合、前回の購入より後の接触だけを今回の購入に使う
- 同じ人が同じ広告から30分以内にもう一度来た場合は、二重に数えない

Cookie
- 訪問者ID `vid` は、サーバーのレスポンスで HttpOnly・SameSite=Lax・約400日で発行する（来るたびに延長）
- HTTPSで公開されている場合は Secure を付ける

## 次にやること（このデモの外）

- 広告費CSVの取り込みと、評価CPA・最後だけで数えたCPAの表示
- 松竹梅の予算配分（良い広告を＋20%／＋50%／＋100%、下限は今の予算の50%）
- Adasi.ai連携は `connectors/` に「CSV版」と「Adasi版」を並べて差し替えられる形で追加する
- 同意バナーとプライバシーポリシー
