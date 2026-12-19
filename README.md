# OSS API Gateway 4製品を同じ商品 API で比べる

API Gateway はクライアントとバックエンドの間でリクエストを受け、転送先を選んだり、認証や流量制御をまとめて適用したりする。ここでは同じ商品を4つの入口から取得し、それぞれの設定を変えるとクライアントから何が見えるかを試す。

| やりたいこと | 最初に試す製品 | 実装基盤 | サンプルで観察すること |
| --- | --- | --- | --- |
| 特定の経路に認証を追加する | [Kong Gateway OSS](kong/kong.yml) | NGINX / OpenResty / Lua | キーの有無で 401 と 200 が切り替わる |
| 稼働中に転送先を変える | [Apache APISIX](apisix/routes.py) | NGINX / LuaJIT | etcd 経由でおすすめ商品を差し替える |
| 画面用に複数の API をまとめる | [KrakenD CE](krakend/krakend.json) | Go | 在庫取得に失敗しても商品情報だけが返る |
| API 全体の呼び出し回数を制限する | [Tyk Gateway OSS](tyk/apps/limited.json) | Go | 商品 ID を変えても同じ上限で 429 になる |

この表は各製品で試す機能を一つずつ選んだもの。認証やレート制限は複数の製品にある。[選定ガイド](docs/comparison.md) では、設定の配布方法、運用するデータストア、障害時の挙動、OSS と商用機能の範囲を比較する。

## 起動してまとめて試す

Docker と Docker Compose v2 以降を使う。ホスト側の Python や外部 API のアカウントは不要。手動の確認例は POSIX シェルと curl を使う。TCP ポート 18080〜18083 を空け、リポジトリのルートで実行する。

```sh
docker compose run --rm check
```

初回はイメージを取得し、必要なサービスを起動してから [5件のテスト](tests/smoke.py) を実行する。最後に `OK` と表示されれば成功。テスト用コンテナだけが消え、4製品は続けて操作できる。テストなしで起動する場合は `docker compose up -d` を使う。

1製品だけを試す場合は `docker compose up -d kong` のようにサービス名を指定する。APISIX は初期設定も行う `routes`、KrakenD は `krakend`、Tyk は `tyk` を指定すれば、必要な依存サービスも起動する。

4製品を起動したら、同じパスを順に呼び出す。

```sh
for port in 18080 18081 18082 18083; do
  printf '%s  ' "$port"
  curl -fsS "http://127.0.0.1:$port/products/42"
  printf '\n'
done
```

4つとも次の見本データを HTTP 200 で返す。末尾の ID を `999` に変えると、どの入口でも商品 API の 404 と `{"error":"not found"}` が返る。

```json
{"id": 42, "name": "Notebook", "price_yen": 480}
```

## Kong で経路ごとにキー認証を付ける

```sh
curl -sSi -w '\n' http://127.0.0.1:18080/private/products/42
curl -sSi -w '\n' -H 'X-Demo-Key: notebook-demo' http://127.0.0.1:18080/private/products/42
```

1回目は 401、2回目は 200。[宣言ファイル](kong/kong.yml) は `/private/` にだけ `key-auth` を適用する。認証後にその接頭辞とキーを取り除き、商品 API へ転送する。比較用の `/products/42` は引き続き公開しているため、商品データ自体は非公開にならない。

## APISIX でおすすめ商品を切り替える

```sh
curl -sSi -w '\n' http://127.0.0.1:18081/featured
docker compose run --rm --no-deps routes 43
curl -sSi -w '\n' http://127.0.0.1:18081/featured
docker compose run --rm --no-deps routes 42
```

同じ URL の応答が `Notebook` から `Pencil` に変わる。最後のコマンドで元に戻す。[設定スクリプト](apisix/routes.py) が Admin API に `PUT` し、`proxy-rewrite` が書き換えるパスを変更する。設定は etcd に保存され、APISIX の再起動は不要。コマンドは実際の応答が変わるまで待つ。

## KrakenD で商品と在庫を集約する

```sh
curl -sSi -w '\n' http://127.0.0.1:18082/summary/42
curl -sSi -w '\n' http://127.0.0.1:18082/summary/43
curl -sSi -w '\n' http://127.0.0.1:18082/summary/999
```

| 商品 ID | 商品 API / 在庫 API | クライアントへの応答 | `X-KrakenD-Completed` |
| --- | --- | --- | --- |
| 42 | 200 / 200 | 200、`product` と `stock.quantity: 7` | `true` |
| 43 | 200 / 503 | 200、`product` のみ | `false` |
| 999 | 404 / 404 | 500、集約できるデータなし | `false` |

[在庫 API](backend/server.py) は商品 43 に対して意図的に 503 を返す。**在庫数が欠けていたら在庫は不明**。売り切れと表示すると、在庫サービスの障害が販売機会の損失につながる。集約した応答では HTTP ステータスに加え、ヘッダーと必要な項目を確認する。

## Tyk で商品をまたぐレート制限を試す

```sh
sleep 6
for id in 42 43 42; do
  curl -sS -o /dev/null -w '%{http_code}\n' "http://127.0.0.1:18083/limited/products/$id"
done
sleep 6
curl -sSi -w '\n' http://127.0.0.1:18083/limited/products/42
```

[制限対象の API](tyk/apps/limited.json) は5秒間に2回まで。直前のテストの影響が消えてから連続で呼ぶと `200 → 200 → 429` になる。再度待つと 200 に戻る。制限を共有する単位はこの API 全体で、[通常の経路](tyk/apps/products.json) は別枠になる。

## ログの確認と終了

```sh
docker compose ps -a
docker compose logs --tail=30 routes apisix catalog inventory
docker compose down -v
```

`routes` は初期設定を書いて正常終了するので `Exited (0)` でよい。起動直後に APISIX が 404 を返す場合は `routes` の終了状態を確認する。`down -v` でこのサンプルのコンテナ、ネットワーク、匿名ボリュームを削除する。変更したルートとレート制限の状態も消える。

**ローカル学習専用。** [Compose 設定](compose.yaml) は4製品の HTTP ポートだけを `127.0.0.1` に公開する。管理ポート、etcd、Redis、バックエンドはホストに公開しない。例示用のキーはすべて公開値で、TLS、冗長化、永続化の設定も省いている。本番の鍵や実データは使わないこと。
