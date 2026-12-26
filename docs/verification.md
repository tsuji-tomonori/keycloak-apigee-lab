# 検証記録

2026 年 12 月 26 日。Linux x86-64 上で Keycloak 26.8.4、Apigee Emulator 2.0.4 と Cassandra、FastAPI を直接起動して検証しました。Apigee は Google 配布のイメージから展開し、起動用パス、名前解決、ポート転送を検証環境に合わせました。API 応答は実際に送受信しています。

| 対象 | 確認した結果 |
|---|---|
| 環境選択と登録内容 | 7 テスト合格。本番設定不足、設定混在、CI からの本番選択、重複 ID などを拒否 |
| API 結合テスト | 38 件合格。JWT、API キー、スコープ、契約、部署、役職を確認 |
| 検証画面 | Chromium で 5 人の利用者切り替え、許可と拒否、幅 375 px での表示を確認 |
| 追加アプリ | local と ci の両方で demo-bff からログインし、/me で E002、D001、課長、demo-bff を確認 |
| 複数アプリ | demo-bff と inventory-bff に異なるシークレットと API キーが発行され、後者に profile-read が紐付くことを確認 |
| 動的登録 | auth0-python 6.12.1、Developer・Product・App、Proxy のインポートとデプロイ、専用パスでの API 成功、契約外の拒否、削除を確認 |
| 属性連携 | SAML の原価センター、アプリ・ユーザー属性、アクセストークンと ID トークンの使い分け、更新前後の JWT、M2M を確認 |
| 静的検査 | Docker Compose v2.39.4 の config、actionlint 1.7.12、Bash、Ruff、JavaScript、JSON、XML の検査に合格 |

手元では Docker デーモンがないため、docker compose exec の部分を同じ Python モジュールの直接実行に置き換えました。Docker によるビルド、Compose での起動、コンテナ間の DNS とホストからの接続は GitHub ホストランナーで検査します。[コミット別の実行結果](https://github.com/tsuji-tomonori/keycloak-apigee-lab/actions/workflows/integration.yml) を確認してください。実際の Auth0 テナント、Entra ID、本番 Apigee への接続は行いません。

## 手元での再確認

リポジトリのルートで実行します。Docker Compose、Python 3.12、uv を使います。最後のブラウザテストでは別ターミナルで [README の手順](../README.md) に従ってサンプルを起動しておきます。

```sh
python3 -m unittest tests.test_profiles
docker compose up --build --wait --wait-timeout 480
docker compose exec -T web python -m tests.integration
uv run --no-project --with playwright==1.62.0 python -m playwright install --only-shell chromium
uv run --no-project --with playwright==1.62.0 python tests/browser.py
python3 scripts/with_lab.py -- uv run --no-project --with playwright==1.62.0 python tests/consumer_browser.py
```

動的な登録と JWT を確認する場合は [管理 API 結合テスト](management.md) も実行します。テスト後に別アプリを停止し、`docker compose down -v` を実行します。
