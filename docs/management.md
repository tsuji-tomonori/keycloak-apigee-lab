# Python からアプリを登録し、SAML 属性と JWT を確かめる

## まず一度通す

リポジトリのルートで実行します。Docker Compose v2 とホストの Python 3.12 を使います。起動したラボがある場合は最初の行を省略できます。

```sh
docker compose up -d --wait --wait-timeout 480
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt -r examples/management-requirements.txt
python scripts/with_management.py -- python -m tests.management
```

[結合テスト](../tests/management.py) は、次の流れでローカルのサービスと通信します。

1. auth0-python で管理用トークンを取得します。Apigee REST で専用 Proxy を ZIP からインポートし、test にデプロイします。
2. SDK で Application と Client Grant を作り、Apigee に Developer、API Product、Developer App を作ります。App の属性 `auth0_client_id` には SDK が返した `client_id` を入れます。
3. user02 でログインします。SAML Response に原価センターの属性名が含まれること、認可コードの state、ID トークンの nonce、JWT の署名・発行者・対象を検証します。
4. 新しい API キーとアクセストークンで専用 Proxy の `/me` を呼び、契約外パスと不正なキーの拒否を確認します。
5. SDK でアプリ属性を変えて再ログインし、更新前後の JWT を比較します。Client Credentials では社員属性が入らず、社員用 API が 403 を返すことも確認します。テストで変更したユーザー属性を戻し、作成したリソースを削除します。

登録した状態を残して調べる場合は次を実行します。毎回新しい名前を発行します。管理情報と鍵は web の起動ごとにリセットされます。

```sh
python scripts/with_management.py -- python -m examples.provision
```

## 既存の登録アプリにつなぐ

[登録コード](../examples/provision.py) の `management()` と `apigee()` が接続先を決める箇所です。登録処理は同じ関数を使えます。SDK の `domain` にはスキームを付けず、Apigee のベース URL には付けます。スクリプトの直接実行とテストには本番誤書き込み防止のガードがあります。

| 環境変数 | ローカル | 本番の例 |
|---|---|---|
| AUTH0_DOMAIN | localhost:4443 | tenant.jp.auth0.com |
| AUTH0_CLIENT_ID、AUTH0_CLIENT_SECRET | 起動時の管理用 M2M | テナントの管理用 M2M |
| APIGEE_BASE_URL | https://localhost:4443 | https://apigee.googleapis.com |
| APIGEE_ORG | lab | 実際の組織名 |
| APIGEE_TOKEN | 起動時のローカル用トークン | Google のアクセストークン |

管理 API のパスと SDK の呼び出しを共通にできます。接続先を変えても認証情報、組織名、許可されたコールバック、API の識別子は環境に合わせる必要があります。実際の Google トークン取得処理はラボの対象外です。Google 認証を直接呼ぶアプリではトークンの取得元も設定から注入してください。ローカルでは本番の秘密値を使いません。

[起動スクリプト](../scripts/with_management.py) は Compose の web から管理用の値と公開証明書だけを読み、上の環境変数を子プロセスに渡します。例では登録アプリの作業ディレクトリから呼びます。

```sh
python ../keycloak-apigee-lab/scripts/with_management.py -- python -m my_provisioner
```

TLS の信頼先は子プロセスの `SSL_CERT_FILE` と `REQUESTS_CA_BUNDLE` でローカル証明書に限定します。OS の信頼ストアには書き込みません。SDK の TLS 検証は有効なまま使います。この子プロセスはラボ専用です。ブラウザから TLS 入口に直接アクセスする場合、ブラウザはこの証明書を自動では信頼しません。標準の検証画面は http://localhost:3000/ を開きます。

## SAML の属性と Actions を変える

| 設定 | 内容 | 反映方法 |
|---|---|---|
| [config/people.json](../config/people.json) | ユーザーごとの値。user02 は D001、課長、CC-01 | web と backend を再起動 |
| [config/saml.json](../config/saml.json) | 左が Keycloak のユーザー属性兼 JWT 名、右が SAML の Attribute Name | web と backend を再起動 |
| [config/metadata.json](../config/metadata.json) | 既存ユーザーと追加アプリのメタデータ初期値 | web を再起動 |
| [actions/post-login.js](../actions/post-login.js) | ログイン時にアクセス・ID トークンへ追加する値 | 次のログイン |
| [actions/credentials-exchange.js](../actions/credentials-exchange.js) | M2M のアクセストークンへ追加する値 | 次の発行 |

例として `config/saml.json` に `"office_code": "urn:example:hr:office"` を追加し、`config/people.json` の user02 に `"office_code": "GIFU"` を追加します。`docker compose restart backend web` を実行して再ログインすると `office_code` が入ります。[初期登録処理](../app/identity.py) が IdP、受信側、OIDC の各マッパーを作ります。単一の文字列属性に対応します。登録した属性は短い名前でもアクセストークンに載るため、機微情報は追加しないでください。名前空間付きのクレームにもしたい場合は Post Login 関数の中に次を追加します。

```js
if (event.user.office_code) {
  api.accessToken.setCustomClaim('https://hr.example.test/office_code', event.user.office_code);
}
```

社員 API は employee_id、department_code、job_title を必須とします。部署・役職の種類を増やすときは [認可条件](../app/backend.py) と [期待結果](../tests/integration.py) も変更してください。起動時の [疎通テスト](../app/smoke.py) は user02 が D001 の課長である設定を使います。

### JWT の値の出どころ

次のサンプルは `auth0-python==6.12.1` を使用します。管理クライアントと登録したアプリの ID は別の値です。

```python
from examples.provision import management

auth = management()
auth.clients.update(client_id, client_metadata={"system_code": "HR01", "tier": "premium"})
auth.users.update("samlp|entra|user02", app_metadata={"approval_limit": 80000})
auth.users.update("samlp|entra|user02", user_metadata={"language": "ja"})
```

| 入力 | Action 内の参照 | サンプルの出力 |
|---|---|---|
| SAML の urn:example:hr:cost-center | event.user.cost_center | Access Token の cost_center |
| Application の client_metadata | event.client.metadata | Access Token の system_code、tier |
| 管理者が設定した app_metadata | event.user.app_metadata | Access Token の region、approval_limit |
| 本人の設定 user_metadata | event.user.user_metadata | ID Token の language |

Action が発行する項目の接頭辞は `https://hr.example.test/` です。例として `https://hr.example.test/approval_limit` は数値です。本人が変更できる属性は認可判断に使いません。既に発行した JWT は更新されません。M2M では user はありません。

## 互換範囲

- **Auth0** は `/api/v2/clients` の作成・取得・一覧・部分更新・削除、`/api/v2/client-grants` の作成・一覧・スコープ更新・削除、ユーザー取得とメタデータ更新、`/authorize`、`/oauth/token`、Discovery、JWKS、userinfo の一部を提供します。regular_web、non_interactive、localhost または 127.0.0.1 のポート付き固定コールバックに対応します。管理用 audience は `https://localhost:4443/api/v2/`、社員 API は `https://hr.example.test` です。認可コード交換にはクライアントシークレットと PKCE S256 の両方を送るため、テストではこの交換だけ requests を使います。公開クライアント、Refresh Token、任意の検索・ページングや権限モデルは対象外です。
- **発行者** は互換入口で `https://localhost:4443/` です。Keycloak の署名と対象を検証し、Action の結果を加えてラボの鍵で RS256 署名します。既存の 3000 番画面と demo-bff は Keycloak 直結で、追加の JavaScript を実行しません。Action の検証は互換入口からログインしてください。
- **Actions** はローカルの信頼できる JS を Node.js で実行します。event の一部、setCustomClaim と access.deny に対応します。隔離されたサンドボックスではありません。任意のコードの API 登録、外部パッケージ、Auth0 の Secrets、トリガー管理機能は提供しません。
- **Apigee** は `/v1/organizations/lab` 以下の developers、apiproducts、developers/{email}/apps の登録・取得・一覧・更新・削除、apis の ZIP import と test への deploy・解除・削除を扱います。Proxy は [同梱テンプレート](../app/bundle.py) の名前と単一階層の BasePath の変更に限定します。独自ポリシー・任意の外部 URL は受け付けません。例は [結合テスト](../tests/management.py) にあります。Product は test、auto、proxies と apiResources の明示指定が必要です。App 名はラボ内で一意にし、auth0_client_id を設定します。課金、IAM、割当量や手動承認は再現しません。
- **API 呼び出し** はホストの `http://localhost:8888/<BasePath>/me` に GET で Bearer と x-api-key を送ります。Emulator が一括登録でキーを振り直すため、8888 番が発行済みキーを最新の内部キーに対応付けます。実際のキー・JWT 検証と契約判定は Emulator が行います。登録とテストは順番に実行してください。エラーコードや返却フィールドの完全一致は保証しません。

参考資料は [Auth0 Python SDK](https://github.com/auth0/auth0-python)、[Post Login](https://auth0.com/docs/customize/actions/explore-triggers/signup-and-login-triggers/login-trigger/post-login-event-object)、[Apigee の import](https://cloud.google.com/apigee/docs/reference/apis/apigee/rest/v1/organizations.apis/create)、[deploy](https://cloud.google.com/apigee/docs/reference/apis/apigee/rest/v1/organizations.environments.apis.revisions.deployments/deploy) です。
