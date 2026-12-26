# keycloak-apigee-lab

Keycloak と Google の Apigee Emulator を使い、SAML ログインから API の認可まで手元で試すための Docker Compose 環境です。自作アプリを接続したり、GitHub Actions のテスト中だけ起動したりできます。

## まず動かす

Linux コンテナを使える Docker Compose v2 とブラウザが必要です。Windows は Docker Desktop と WSL2 を想定しています。x86-64、Docker に 8 GB 以上のメモリを推奨します。初回はコンテナイメージと Python パッケージの取得にネット接続が必要です。クラウドのアカウントや本番キーは不要です。

```sh
docker compose up
```

[検証画面](http://localhost:3000/) に「接続確認済み」と表示されたら「社員アカウントでログイン」を押します。ユーザー名は `user02`、パスワードは `Lab-pass-123` です。

- 開発部の課長として E001 を参照すると、同じ部署なので 200 が返ります。
- E004 は営業部なので、FastAPI が 403 を返します。
- 「本人照会」アプリに切り替えると、社員番号を指定する API は契約範囲外なので、Apigee が 401 を返します。

停止するには Ctrl+C を押し、`docker compose down` を実行します。管理画面の変更は保存されません。テスト専用のパスワードを使い、ホストへの公開はループバックだけに限定しています。

## ブラウザでアプリを登録して JWT と API を試す

[管理コンソール](http://localhost:3000/console) を開きます。既存のラボを更新したときは、`docker compose up --build` で再起動してください。

1. **Applications → Application を作成** で初期値のまま「作成」を押します。API Product に `hr-read` を選ぶと、Apigee の Developer App も同時に作成されます。
2. **JWT・API テスト → 社員ログイン** で `user02` と `Lab-pass-123` を入力します。Access Token と ID Token のタブで、署名検証済みのクレームを確認します。
3. **API を実行** で `/hr/me` は 200、別部署の E004 は 403、無効な API キーでは 401 を確認できます。
4. **Applications** で作ったアプリの名前を押し、Client Metadata の `tier` を `premium` に変更します。再発行するまでは元の JWT が表示されます。**Client Credentials** で再発行すると新しい値が入り、社員属性がないため社員 API は 403 を返します。

| 画面 | 試せる操作 |
|---|---|
| Applications / Users | Application 作成、client_metadata、app_metadata、user_metadata の編集 |
| SAML 属性 | 属性名の対応とユーザー別の値を確認。変更は [設定ファイル](docs/management.md) で行います |
| API proxies / API products | 同梱テンプレートから test へデプロイ、許可するリソースの登録 |
| Developers / Apps | 所有者の登録、Application・Product と App の関連付け |

[Python の管理 API](docs/management.md) と同じローカルデータを使います。別プロセスで変更した場合は「再読み込み」を押します。社員ログインを試すアプリのコールバック URL は `http://localhost:3000/console/callback` です。初期登録済みの demo-bff は別のコールバックを使うため、テスト用のアプリを新しく作成してください。

画面はローカル動作確認用です。管理 API 呼び出しと認可コード交換は web 内の FastAPI が担当し、シークレット・生のトークン・API キーを画面に渡しません。メタデータとクレームは画面に表示されるため、実データや秘密情報を入れないでください。「トークンを破棄」はこの画面のセッションだけを削除します。管理者ログインは設けていないため、ポートを外部に公開しないでください。web 再起動時にラボのデータは初期化されます。

## Python から動的にリソースを登録する

[管理 API と JWT の検証手順](docs/management.md) では、公式の auth0-python と Apigee REST API を使い、Application、Client Grant、Proxy、Developer、Product、App を登録してログインします。[登録アプリの例](examples/provision.py) と [結合テスト](tests/management.py) を同梱しています。ラボの起動後に別のターミナルで実行してください。

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt -r examples/management-requirements.txt
python scripts/with_management.py -- python -m tests.management
```

| 変更するもの | 設定 |
|---|---|
| 社員ごとの値と SAML 属性名 | [people.json](config/people.json) と [saml.json](config/saml.json) |
| ユーザーとアプリのメタデータ | [metadata.json](config/metadata.json) または管理 API |
| ログイン時の JWT | [post-login.js](actions/post-login.js) |
| Client Credentials の JWT | [credentials-exchange.js](actions/credentials-exchange.js) |

管理 API は `https://localhost:4443` にあります。スクリプトが子プロセスにローカル用の認証情報と証明書を渡します。JavaScript の処理はこの互換入口で発行した JWT に適用します。3000 番の画面と次の別アプリ例は Keycloak に直接接続します。対応する管理 API と Proxy ZIP の制約は [互換範囲](docs/management.md#互換範囲) を参照してください。

## 自作アプリから利用する

サンプルは、検証画面とは別のプロセスで動く FastAPI アプリです。ラボが起動した状態で別のターミナルを開き、リポジトリのルートで次のコマンドを実行します。Python 3.12 と uv を使います。

```sh
python3 scripts/with_lab.py -- uv run --no-project --with-requirements examples/consumer/requirements.txt python -m uvicorn examples.consumer.main:app --host 127.0.0.1 --port 3100 --no-access-log
```

[別アプリの画面](http://localhost:3100/) でログインします。先ほどの画面から切り替える場合は、先に「利用者・アプリを変更」でログアウトしてください。別のプライベートウィンドウでも試せます。user02 で成功すると社員番号 E002、部署 D001、役職「課長」、利用アプリ `demo-bff` が返ります。

| 接続先 | local と ci | production |
|---|---|---|
| ユーザー認証 | Keycloak の entra Realm | Auth0 に接続した Entra ID |
| OIDC の発行者 | `http://localhost:8180/realms/auth0` | Auth0 のテナントまたはカスタムドメイン |
| API の入口 | `http://localhost:8888/hr` | 本番 Apigee のベース URL |
| API キーとクライアントシークレット | ラボが起動時に発行 | 配備先からサーバーに注入 |

接続先は利用アプリが起動時に選びます。設定に誤りがあるときは処理を止めます。ローカルの接続失敗時に本番へ再送する処理はありません。

## 接続の流れ

```mermaid
sequenceDiagram
    participant U as ブラウザ
    participant C as 利用アプリ
    participant O as 認可サーバー
    participant I as 社員ログイン
    participant G as Apigee
    participant B as 社員API
    U->>C: ログイン
    C-->>U: 認可 URL に移動
    U->>O: 認可リクエストと PKCE
    O-->>U: SAML 認証要求
    U->>I: ログイン
    I-->>U: 社員属性を含む署名付き SAML 応答
    U->>O: SAML 応答を送信
    O-->>U: 認可コードを付けて戻す
    U->>C: コールバック
    C->>O: 認可コードと検証用の値
    O-->>C: アクセストークン
    C->>G: API キーとアクセストークン
    G->>B: 検証したアクセストークンを転送
    B-->>G: 部署と役職を判定
    G-->>C: API 応答
    C-->>U: 結果
```

## 使い方とテスト

- [社員 5 人で認可を試す](docs/lab-ja.md)
- [別アプリの登録、Auth0・本番 API への切り替え](docs/applications.md)
- [GitHub Actions で使う](docs/actions.md)
- [動作確認の範囲](docs/verification.md)

```sh
docker compose exec -T web python -m tests.integration
```

5 人の社員照会 25 通りを含む 38 件の API テストを実行します。自動テストやログインで本番の認証情報を使わないでください。Auth0 や Entra ID の管理 API、条件付きアクセス、Actions の動作は実機での確認が必要です。

## 参考資料

- [Keycloak のサーバー管理](https://www.keycloak.org/docs/latest/server_admin/)
- [Apigee Emulator](https://docs.cloud.google.com/apigee/docs/api-platform/local-development/vscode/manage-apigee-emulator)
- [Apigee のテストリソース](https://docs.cloud.google.com/apigee/docs/api-platform/local-development/vscode/build-test-resources)
- [Auth0 の OIDC Discovery](https://auth0.com/docs/get-started/applications/configure-applications-with-oidc-discovery)
- [Docker Compose の起動オプション](https://docs.docker.com/reference/cli/docker/compose/up/)
