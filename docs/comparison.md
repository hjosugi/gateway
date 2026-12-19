# API Gateway の選定ガイド

[サンプルの実行手順](../README.md) では、商品 API の手前に4製品を並べ、入口を切り替えて比較する。実際に選ぶときは、**誰がどの設定をどれくらいの頻度で変えるか**と、**一部の処理が失敗したときにクライアントへ何を返すか**を先に決める。

## 設定と状態の置き場所

リクエストを処理する部分をデータプレーン、ルートや認証ルールを管理する部分をコントロールプレーンと呼ぶ。設定を配る仕組みと、呼び出し回数などの実行中に変わるデータを保存する仕組みは分けて考える。

| 検証した製品 | この構成での設定元 | ゲートウェイ用の外部ストア | 運用で確認すること |
| --- | --- | --- | --- |
| Kong Gateway OSS 3.9.5 | 起動時に宣言的 YAML を読み込む | なし。各ノードがメモリに保持 | 全ノードに同じ定義が届いたか |
| Apache APISIX 3.21.0 | Admin API でルート単位に更新 | etcd 3.6.18 に設定を保存 | 更新を受け付けた後、実際の転送先がいつ変わったか |
| KrakenD CE 3.0.7 | エンドポイントと集約方法を JSON で定義 | なし。各インスタンスが独立 | 更新時に古い応答形式と新しい形式が混在してもよいか |
| Tyk Gateway OSS 5.13.9 | Gateway 設定と API ごとの JSON を読み込む | Redis 7.2.17。セッションや制限の状態に利用 | 上限を API 単位、利用者単位、複数ノード全体のどこに置くか |

ここでの「なし」はこのサンプルに必要な構成を指す。例えば Kong でも複数ノードでレート制限のカウンターを共有するなら、その状態をどこに持つかを別途決める。

## 既存の API に認証を足すなら Kong

[Kong の設定](../kong/kong.yml) は、転送先の Service、入口を選ぶ Route、処理を追加する Plugin、利用者を表す Consumer に分かれる。1つの Service に公開用と認証用の Route を結び、片方だけに [Key Auth](https://developer.konghq.com/plugins/key-auth/) を付けた。キーを URL に残さないようクエリからの認証を無効にし、上流へ転送する前に認証情報を除く。

[DB-less モード](https://developer.konghq.com/gateway/db-less-mode/) は、設定一式の変更を Git でレビューして各ノードへ配る運用に向く。個々のエンティティを通常の Admin API で逐次更新する運用や、DB に保存する前提のプラグインには制約がある。このサンプルは管理リスナーを無効にしている。Kubernetes では [Kong Ingress Controller](https://developer.konghq.com/kubernetes-ingress-controller/) で Ingress や Gateway API のリソースから設定を作る選択肢もある。

**採用前の確認**　必要なプラグインが OSS 版で利用でき、選んだ構成に対応しているかを確かめる。保護するデータへ別の公開経路から到達できないかもテストする。

## 配信中のルートを頻繁に変えるなら APISIX

[Traditional モード](../apisix/config.yaml) では、[Admin API](https://apisix.apache.org/docs/apisix/admin-api/) が受け付けた変更を etcd に保存し、APISIX が設定の変更を監視する。サンプルでは [proxy-rewrite](https://apisix.apache.org/docs/apisix/plugins/proxy-rewrite/) で `/featured` を `/products/42` または `/products/43` に変える。これならバックエンドの実装も、クライアントの URL も変わらない。

管理 API の成功とトラフィックへの反映は別々に確認する。[更新処理](../apisix/routes.py) は設定を書いたあと、実際の `GET /featured` で商品 ID を確認する。管理 API はコンテナ内のループバックでのみ待ち受け、設定とテスト用のコンテナがこのネットワークを共有する。

**採用前の確認**　etcd のバックアップ、障害復旧、管理 API へのアクセス制御を誰が担うかを決める。設定一式をファイルで渡せるなら、etcd が不要な [Standalone モード](https://apisix.apache.org/docs/apisix/deployment-modes/) も検討できる。サンプルの単一 etcd では冗長性を評価できない。

## 画面用のデータを一度に取得するなら KrakenD

画面やクライアントに合わせて専用の API を設ける設計を BFF（Backend for Frontend）と呼ぶ。[KrakenD の設定](../krakend/krakend.json) では、同じ商品 API を2通りで使う。

- `/products/{id}` は [no-op](https://www.krakend.io/docs/endpoints/no-op/) で1つの応答を中継し、商品が存在しないときの 404 も維持する。
- `/summary/{id}` は商品と在庫を並列に呼び、[集約](https://www.krakend.io/docs/endpoints/response-manipulation/) した JSON を返す。`group` で `product` と `stock` に分けるため、同じ名前の項目があっても上書きし合わない。

一覧画面なら在庫が分からなくても商品名と価格を表示できる。一方、注文確定には最新の在庫確認が要る。後者では部分応答を成功条件にせず、注文サービス側で在庫を確保する。集約の完了を表す `X-KrakenD-Completed` は、単純中継の成否の判定には使わない。

**採用前の確認**　集約に必要な項目、待ち時間の上限、部分応答の扱いをクライアントと合意する。設定を更新するときは、[KrakenD 3 系の設定形式](https://www.krakend.io/blog/krakend-3.0-release-notes/) が `"version": 4` である点にも注意する。

## API や利用者ごとの利用量を管理するなら Tyk

[Tyk の Gateway 設定](../tyk/tyk.conf) は Redis の接続先と API 定義の置き場所を指定する。[制限付き API](../tyk/apps/limited.json) の `global_rate_limit` は全商品で共有する API 全体の上限。この例は認証を省いているため、特定の利用者が枠を使い切ると他の利用者も待つことになる。利用者別の契約がある場合は認証を導入し、[キー単位の制限やクォータ](https://tyk.io/docs/api-management/rate-limit) を検討する。

この例は設定項目を直接比較できる [Classic 形式](https://tyk.io/docs/api-management/gateway-config-tyk-classic) を使う。既存の OpenAPI 定義を活用する場合は [Tyk OAS](https://tyk.io/docs/api-management/gateway-config-tyk-oas) も候補になる。

**採用前の確認**　[OSS Gateway](https://tyk.io/docs/apim/open-source/installation) は認証とレート制限を提供する。分析データを外部に転送する [Tyk Pump](https://github.com/TykTechnologies/tyk-pump) は別プロセスで、[Dashboard と Developer Portal](https://github.com/TykTechnologies/tyk/blob/v5.13.9/README.md) は商用プラットフォームの構成要素。このサンプルは分析データの収集を無効にしている。

## 導入前に追加で試すこと

1. **負荷**　同じマシンとリソース上限で、応答サイズ、同時接続数、TLS、認証、ログの条件をそろえる。単純中継と2サービスの集約は別に測り、毎秒の成功件数、遅延の p95 と p99、エラー率、CPU とメモリを記録する。今回の機能テストから速度の順位は決められない。
2. **障害**　上流の 503、タイムアウト、データストアの停止を区別し、応答の本文、ヘッダー、復旧後の挙動まで確認する。今回の在庫障害は 503 を即座に返すケースに限っている。
3. **運用**　複数ノードで設定を更新し、一部のノードだけ反映に失敗したときの切り戻しと、ノードをまたいだ呼び出し上限の整合性を試す。

## 参照した版とライセンス

2026-12-19 に [Compose で固定した版](../compose.yaml) を確認。各プロジェクトのルートのライセンス表記は [Kong](https://github.com/Kong/kong/blob/3.9.5/LICENSE)、[APISIX](https://github.com/apache/apisix/blob/3.21.0/LICENSE)、[KrakenD CE](https://github.com/krakend/krakend-ce/blob/v3.0.7/LICENSE) が Apache-2.0、[Tyk](https://github.com/TykTechnologies/tyk/blob/v5.13.9/LICENSE.md) は `ee/` を除き MPL-2.0。`ee/` は商用ライセンス。追加プラグインや配布イメージの同梱物は個別に確認する。
