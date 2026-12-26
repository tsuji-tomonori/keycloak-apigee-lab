# 自作アプリを接続する

アプリが見る接続先は「OIDC の発行者」と「API の入口」の 2 つです。社員ログインの SAML 設定は認可サーバーが担当します。アプリは Entra ID の SAML 応答を直接解析する必要がありません。

アプリ自体を動的に作る場合や JWT にアプリ属性を追加する場合は、[Python の管理 API 連携](management.md) を使用してください。以下は設定ファイルで事前登録し、Keycloak へ直接つなぐ方法です。

## 1. ローカル用のアプリを登録する

例として在庫アプリを登録します。ラボの [clients.json](../clients.json) に配列の要素を追加します。

```json
[
  {"client_id":"demo-bff","callback_url":"http://localhost:3100/callback","product":"hr-read"},
  {"client_id":"inventory-bff","callback_url":"http://localhost:4100/signin","product":"profile-read"}
]
```

```sh
docker compose up -d --wait --wait-timeout 480 --force-recreate
```

クライアントごとに Keycloak のクライアント、Apigee の Developer App、Product との紐付けを作ります。シークレットと API キーはラボから取得します。設定ファイルに値を書く必要はありません。追加アプリは検証画面のプルダウンには出ません。利用アプリからログインしてください。

| 項目 | 設定 |
|---|---|
| client_id | 先頭は英小文字。英小文字、数字、ハイフンで 2〜45 文字。既存アプリと重複不可 |
| callback_url | ブラウザが戻る完全な URL。http://localhost でポートとパスを指定。3000、4443、8180、8888 はラボ用 |
| product | hr-read は本人と社員照会、profile-read は本人属性のみ |

この登録で使えるのは付属の社員 API です。別業務の API を提供する場合は、[Proxy](../apigee/apiproxy/)、[Product](../apigee/tests/products.json)、[転送先](../app/gateway.py)、[API 実装](../app/backend.py) とテストを合わせて拡張します。

## 2. 自分のプロセスへ設定を渡す

例えば、ラボと在庫アプリのリポジトリが同じ親フォルダにある場合は、在庫アプリ側のルートで実行します。`--` の後ろは在庫アプリ本来の起動コマンドです。

```sh
python3 ../keycloak-apigee-lab/scripts/with_lab.py --client inventory-bff -- uv run uvicorn main:app --port 4100 --no-access-log
```

この例では在庫アプリが /signin を実装し、下表の環境変数を読む必要があります。付属のサンプルは 3100 と /callback に限定しています。シェル全体には書き出さず、子プロセスへ渡します。web を再起動したら利用アプリも再起動してください。

| 環境変数 | ローカルでの値と役割 |
|---|---|
| APP_ENV | ヘルパーでは local、GitHub Actions では ci |
| OIDC_ISSUER | http://localhost:8180/realms/auth0 |
| OIDC_CLIENT_ID | clients.json で指定した名前 |
| OIDC_CLIENT_SECRET | Keycloak の機密クライアント用。サーバーだけで使用 |
| OIDC_REDIRECT_URI | 登録したコールバック URL |
| OIDC_AUDIENCE | https://hr.example.test 。API を表す識別子 |
| API_BASE_URL | http://localhost:8888/hr |
| APIGEE_API_KEY | Developer App に発行された Consumer Key |

[FastAPI のサンプル](../examples/consumer/main.py) は、Authlib で Discovery、Authorization Code + PKCE、state、nonce、ID トークンの検証を行います。認可リクエストでは `openid employee:read` を要求します。ローカルでだけ `kc_idp_hint=entra` を指定し、JWT の aud は Keycloak 側の Mapper で設定します。

API の呼び出しで使うのはアクセストークンです。ログイン先を切り替えても API 呼び出しのコードは共通です。

```python
headers = {
    "Authorization": f"Bearer {access_token}",
    "x-api-key": settings.key,
}
response = await client.get(f"{settings.api}/me", headers=headers)
```

BFF はブラウザに代わって認可コードを交換し、API を呼ぶサーバーです。クライアントシークレットや API キーを JavaScript、VITE_*、NEXT_PUBLIC_* に含めないでください。SPA から直接ログインする場合は公開クライアント、PKCE、CORS、API キーの扱いを別途設計してください。付属の追加登録はサーバーアプリ用です。

## 3. 本番は Auth0 と本番 Apigee を使う

本番に配置するのは利用アプリです。ラボの初期化プログラムは配備しません。Auth0 や本番 Apigee に設定を書き込む処理は含みません。

1. Auth0 で Regular Web Application を作り、Allowed Callback URLs に本番の https URL を完全一致で登録します。サンプルは末尾が /callback の URL、トークンエンドポイント認証は POST（client_secret_post）、Authorization Code + PKCE を使います。
2. Auth0 の API で Identifier と employee:read を登録します。認可リクエストの audience に Identifier を渡します。ログイン接続をこの Application で有効にします。
3. SAML から属性を取り込み、必要な社員属性をアクセストークンに追加します。名前空間付きクレームを使う場合は受け手のマッピングを合わせます。ラボの業務属性は employee_id、department_code、job_title です。
4. 本番 Apigee に Developer App と API Product の契約を設定します。App の auth0_client_id は Auth0 が発行した実際の Client ID です。Consumer Key と Client ID は別々の値です。
5. 本番の Proxy と API は Auth0 の発行者、対象 API、署名、期限、スコープを検証します。公開鍵のローテーションに追従できるよう JWKS を使います。Auth0 の標準プロファイルは azp、RFC 9068 は client_id を使うため、採用するプロファイルと照合の実装を揃えます。ラボ用の固定公開鍵と Keycloak 固有の typ 判定を本番にコピーしないでください。
6. [環境変数の見本](../examples/consumer/production.env.example) の名前を使い、実行環境で APP_ENV=production と PROD_ 付きの値を渡します。シークレットはサーバー側の秘密情報ストアから取得します。見本ファイルを自動で読む仕組みはありません。

[接続先を選ぶコード](../examples/consumer/settings.py) は APP_ENV の未指定、設定漏れ、ローカルと本番の混在を拒否します。Auth0 は発行者 URL の末尾の / を含めて Discovery の issuer と照合します。本番のサンプルは認可・トークン・JWKS の各エンドポイントが発行者と同じ HTTPS ホストにある構成を想定しています。専用のステージング環境で実テナントの動作を検証してください。

サンプルはログイン直後に /me を 1 回だけ呼びます。署名付き Cookie は暗号化されないため、実データを扱う運用では認可フローの状態や応答の保存をサーバー側セッションに移し、失効、監査、ログアウトを設計してください。

## 4. Docker から使うとき

このサンプルと CI は利用アプリをホスト上で実行します。コンテナ内の localhost はそのコンテナ自身です。別コンテナに移す場合、同じ Compose ネットワークから API は http://apigee:8998/hr に到達します。認証ではブラウザとサーバー双方が同じ発行者 URL を解決できるようにし、Keycloak の hostname、JWT の iss、認可コードのコールバック、接続設定を合わせてください。接続できない場合も issuer 検証は有効にします。

## 参考資料

- [Auth0 でのアプリとコールバックの設定](https://auth0.com/docs/get-started/authentication-and-authorization-flow/authorization-code-flow/add-login-auth-code-flow)
- [Auth0 のアクセストークンプロファイル](https://auth0.com/docs/get-started/apis/configure-access-token-profile)
- [Apigee の VerifyJWT](https://docs.cloud.google.com/apigee/docs/api-platform/reference/policies/verify-jwt-policy)
