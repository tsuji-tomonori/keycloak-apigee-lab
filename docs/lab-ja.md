# 社員情報 API の認証・認可をローカルで試す

社員の部署や役職を SAML で渡し、アクセストークンに含めて API を呼び出す検証環境です。最初は、開発部の課長でログインして開発部と営業部の社員を 1 人ずつ照会してください。同じ API へのリクエストでも、参照先を変えると 200 と 403 の違いが分かります。

## 起動する

Windows では Docker Desktop の Linux コンテナと WSL2 を想定しています。x86-64、Docker Compose v2、ブラウザは Chrome または Edge を推奨します。Docker で使えるメモリは 8 GB 以上、余裕があれば 10 GB を目安にしてください。ポート 3000、4443、8180、8888 を使います。

ZIP を展開し、ルートの README.md と compose.yaml があるフォルダをターミナルで開きます。

```sh
docker compose up
```

初回は Docker Hub、Quay、Google のレジストリ、PyPI からダウンロードします。イメージの取得とビルド後、[検証画面](http://localhost:3000/) を開いてください。起動中は画面に初期化の進捗が出ます。ログに `PASS  SAML -> PKCE -> Apigee -> FastAPI` が出て「接続確認済み」になると操作できます。クラウドの契約やログイン、.env の作成、証明書の手動登録はありません。

1. 「社員ポータル」を選び、`employee:read` にチェックを入れたまま「社員アカウントでログイン」を押します。
2. 社員ログイン画面で `user02` と `Lab-pass-123` を入力します。
3. ログイン直後に `GET /hr/me` が実行されます。社員番号 E002、部署 D001、役職「課長」を確認します。
4. 「参照先」で E001 を選び「実行する」を押します。同じ開発部のため 200 です。E004 に切り替えると営業部のため 403 です。
5. 「署名を検証した JWT のクレームを確認」を開き、`employee_id`、`department_code`、`job_title`、`azp`、`scope` を確認します。
6. 「利用者・アプリを変更」でログアウトし、次の条件を試します。

## テストユーザー

全員の共通パスワードは `Lab-pass-123` です。

| ユーザー名 | 社員番号 | 氏名 | 部署 | 役職 | 社員ポータルで照会できる社員番号 |
|---|---|---|---|---|---|
| user01 | E001 | 佐藤 葵 | D001 開発部 | 一般社員 | E001 |
| user02 | E002 | 田中 蓮 | D001 開発部 | 課長 | E001〜E003 |
| user03 | E003 | 鈴木 凛 | D001 開発部 | 部長 | E001〜E003 |
| user04 | E004 | 伊藤 岳 | D002 営業部 | 課長 | E004、E005 |
| user05 | E005 | 高橋 澪 | D002 営業部 | 一般社員 | E005 |

このラボでは本人を常に許可し、課長と部長は同じ部署の全員を参照できるルールにしました。課長から同じ部署の部長への照会も許可しています。ログイン画面の一覧には練習用に全員の情報が出ます。テストデータはすべて架空です。

## どこで拒否されるか試す

| 条件 | リクエスト | 結果 | 判定した箇所 |
|---|---|---|---|
| user01、社員ポータル | /hr/employees/E001 | 200 | 本人 |
| user01、社員ポータル | /hr/employees/E002 | 403 ManagerRequired | FastAPI。一般社員による同部署の他人の照会 |
| user02、社員ポータル | /hr/employees/E004 | 403 OtherDepartment | FastAPI。他部署 |
| user02、本人照会 | /hr/me | 200 | 契約内 |
| user02、本人照会 | /hr/employees/E002 | 401 InvalidApiKeyForGivenResource | Apigee。契約外のパス |
| 別アプリの API キーと JWT | /hr/me | 403 DenyClient | Apigee。azp と App 属性の不一致 |
| 無効な API キー | /hr/me | 401 InvalidApiKey | Apigee。キーの検証 |
| JWT なし | /hr/me | 401 FailedToResolveVariable | Apigee。JWT の検証 |
| ログイン前に employee:read を外す | /hr/me | 403 DenyScope | Apigee。スコープ不足 |

API キー、JWT、クライアント、スコープの順に確認します。「別アプリの API キー」は両方の Product で利用できる /hr/me を使うと、クライアント照合だけを切り分けられます。契約外のパスでは先に API キー検証が失敗します。

## 起動時の登録内容

| Compose サービス | 役割 | 接続先 |
|---|---|---|
| identity | Keycloak 26.8.4。2 つの Realm を同一コンテナに作成 | http://localhost:8180 |
| web | Web 画面、初期登録、認可コード交換、API 呼び出しを担う FastAPI | http://localhost:3000 |
| apigee | Google 配布の Apigee Emulator 2.0.4 と内蔵 Cassandra | http://localhost:8888/hr/me |
| backend | 社員情報 API。JWT を再検証し、部署と役職を判定 | Compose 内の http://backend:8000 |

- **entra** は Entra ID 役の SAML IdP です。5 人のユーザー、署名付き SAML 応答、社員属性を登録します。
- **auth0** は Auth0 役の SAML SP 兼 OIDC 認可サーバーです。署名付き認証要求を送信し、IdP の署名を検証します。SAML 属性をユーザー属性にマッピングし、RS256 のアクセストークンに含めます。実際の Entra ID、Auth0 Actions、条件付きアクセスは対象外です。
- **web** は Authorization Code + PKCE（S256）でトークンを取得します。アクセストークンと API キーは Web サーバー内のメモリに保持します。画面には確認用のクレームだけを表示します。アクセストークンの有効期間は 15 分です。
- **apigee** は test 環境に Proxy `employee-api`、Developer `demo@example.test` と下表のリソースを登録します。キーは Emulator が発行します。Proxy は起動時に取得した公開鍵を使い、JWT の署名、期限、発行元、対象 API を検証します。API キーを取り除いてから JWT をバックエンドに渡します。
- **backend** は Keycloak の JWKS から公開鍵を取得して署名を検証します。利用者の部署や役職は検証済みの JWT から取得し、対象社員の部署と照合します。

| OIDC Client ID | Developer App | API Product | GET で試せるパス |
|---|---|---|---|
| hr-portal | hr-portal | hr-read | /hr/me、/hr/employees/{社員番号} |
| profile-portal | profile-portal | profile-read | /hr/me |
| demo-bff | demo-bff | hr-read | /hr/me、/hr/employees/{社員番号} |

クライアントと App は別々の登録です。ここでは同じ名前に揃え、Developer App のカスタム属性 `auth0_client_id` と JWT の `azp` を照合します。JWT の発行元は `http://localhost:8180/realms/auth0`、対象 API は `https://hr.example.test` です。後者は識別子で、外部への通信先ではありません。

## 設定を確認する

- [Keycloak 管理画面](http://localhost:8180/admin/) のローカル管理者は `admin`、パスワードは `local-admin-123` です。別のブラウザプロファイルを使うと利用者のテストと区別できます。entra の Users と Clients、auth0 の Identity providers と Clients を確認できます。
- Emulator の内部管理ポートはホストに公開していません。実際に登録された App 名、Product と Proxy は次のコマンドで確認できます。キーは表示しません。

```sh
docker compose exec web python -c "from app.gateway import BASE,HTTP,keys; print(list(keys())); print(HTTP.get(BASE+'/test/products').json()); print(HTTP.get(BASE+'/tree').json())"
```

| 変更したい項目 | ファイル |
|---|---|
| ユーザー、部署、役職 | config/people.json |
| SAML 属性の名前 | config/saml.json |
| アプリ・ユーザー属性、追加クレーム | [設定と管理 API](management.md) |
| SAML、OIDC、クレーム、テスト用パスワード | app/identity.py |
| 起動時の接続テスト | app/smoke.py |
| App、Product、Developer | apigee/tests/*.json |
| Proxy、検証ポリシー、転送先 | apigee/apiproxy/ |
| 登録用 ZIP の作成と送信 | app/gateway.py |
| 社員情報の認可条件 | app/backend.py |
| Web 画面とセッション | app/web.py、app/index.html、app/lab.js、app/lab.css |

検証専用の使い捨て環境です。web 起動時に、このラボが作成した 2 つの Realm を再作成します。管理画面の変更は引き継ぎません。設定を変更したら `docker compose up --build --force-recreate` で再構築してください。パスワードや初期ユーザーを変える場合は起動テストと画面の案内も合わせて更新してください。

## 自動テスト

起動時に user02 で実際に SAML フォームを送受信し、認可コードを交換して、API の成功 2 件と拒否 2 件を確認します。成功した時点で web が healthy になります。次のコマンドで、追加インストールなしに全 38 件を実行できます。

```sh
docker compose exec web python -m tests.integration
```

5 人の本人属性 5 件、社員照会 25 通り、キーの不一致や不足、JWT 不足・不正、スコープ不足、本人照会アプリの許可・拒否を含む 8 件です。最後に `PASS 38 API requests via Apigee` と出れば成功です。

任意のブラウザテストはホストで実行します。通常利用には不要です。Python と uv がある場合は次の手順で Chromium を使えます。

```sh
uv run --with playwright python -m playwright install chromium
uv run --with playwright python tests/browser.py
```

## 停止とトラブル対応

- 停止は起動したターミナルで Ctrl+C を押してから `docker compose down` を実行します。
- 初期化に失敗した場合は `docker compose ps -a` と `docker compose logs --tail=100 web identity apigee backend` を確認します。初期登録には Emulator 固有の管理 API を使うため、イメージのバージョンは固定しています。
- Apigee が起動を繰り返す場合は Docker の割当メモリと空き容量を確認します。起動直後のログには、拒否テストによるエラーも出ます。web の PASS 行とテストの結果で判断してください。
- 認証画面がループする場合は `http://localhost:3000/` を使い、localhost の古い Cookie を消すか、新しいプライベートウィンドウで開きます。ログイン中に identity や apigee だけを再起動した場合は web も再起動してください。
- すべて作り直す場合は、このフォルダで `docker compose down -v` の後に `docker compose up --build` を実行します。このラボのボリュームにある検証データは消えます。

### 利用範囲

ホストへのポート公開は 127.0.0.1 に限定しています。平文 HTTP、固定パスワード、開発モード、メモリ上のセッションを使います。ローカル PC だけで試し、実在の社員情報や本番の秘密情報を入れないでください。既存の Keycloak や Apigee に接続しないでください。

### 動作確認

[動作確認の範囲](verification.md) を参照してください。
