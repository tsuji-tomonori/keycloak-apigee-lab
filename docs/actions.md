# GitHub Actions での使い方

## このリポジトリの CI

[ワークフロー](../.github/workflows/integration.yml) は main への push、pull request、手動実行に対応しています。GitHub ホストの Ubuntu 24.04 x64 上でテスト専用スタックを起動します。ラボ側の CI に Auth0、Microsoft、Google Cloud のシークレットを登録する必要はありません。

1. 接続先の選択とクライアント定義を検査します。
2. [Composite Action](../action.yml) が Compose をビルドし、最大 480 秒、初期登録と自動ログイン検証の終了を待ちます。
3. Apigee 経由で API の許可と拒否を 38 件確認します。
4. Chromium で検証画面の 5 人を切り替え、さらに別の FastAPI アプリからもログインします。認可リクエストの PKCE・state・nonce と、API 応答の社員属性・アプリ ID を確認します。
5. [管理 API の結合テスト](management.md) で、アプリ登録、Proxy のデプロイ、SAML 属性、Action と JWT の連携を確認します。
6. 成否にかかわらず最後のステップで、このジョブ用のコンテナとボリュームを削除します。

標準の公開リポジトリ向け Ubuntu 24.04 x64 はメモリ 16 GB、非公開向けは 8 GB です。非公開側から使うときはメモリ不足に注意してください。同じホストに複数のラボを同時に起動すると固定ポートが衝突するため、並列ジョブには別ランナーを使います。

## 別のリポジトリから使う

利用アプリ側で [テンプレート](../examples/actions/consumer.yml) を `.github/workflows/integration.yml` にコピーします。公開したラボのコミット SHA で 2 か所の `REPLACE_WITH_COMMIT_SHA` を置換し、`bash ./tests/run-integration.sh` を利用アプリのテストコマンドに変更します。ラボの CI で検証した SHA を固定してください。公開先が異なる場合は所有者とリポジトリ名も変更します。

```yaml
- uses: tsuji-tomonori/keycloak-apigee-lab@REPLACE_WITH_COMMIT_SHA
  with:
    client: inventory-bff
    clients-file: tests/clients.json
- name: Run application tests
  run: bash ./tests/run-integration.sh
- if: always()
  uses: tsuji-tomonori/keycloak-apigee-lab@REPLACE_WITH_COMMIT_SHA
  with:
    operation: down
```

`tests/clients.json` は利用アプリのリポジトリに置きます。このファイルを指定したときは標準の追加アプリ一覧を置き換えます。元の社員ポータルと本人照会は残ります。指定を省略すると demo-bff を登録します。

```json
[
  {"client_id":"inventory-bff","callback_url":"http://localhost:4100/signin","product":"profile-read"}
]
```

**起動とテストを同じジョブで実行します。** 別ジョブには localhost のコンテナや環境変数が引き継がれません。利用アプリの依存関係の導入、起動、テストは呼び出し側が担当します。ホストで実行する Linux ジョブを想定しています。`container:` を指定するジョブでは localhost が変わります。

Action はテスト用のシークレットと API キーをマスク登録し、[接続設定](applications.md) を GITHUB_ENV に書き込みます。ジョブ内の後続ステップはこれらの値を読めます。テスト直前に起動し、環境変数の全出力、認証情報を含むログや画面のアップロード、本番シークレットの同居は避けてください。停止時はスタックを削除します。環境変数の有効範囲はジョブが終わるまでです。

## 実行に失敗したとき

- スタックの起動失敗は web の初期化ログを確認します。レジストリからの取得失敗、メモリ不足、ポート競合を分けて確認します。
- 初期化の直後に失敗した場合は、追加クライアントの ID と callback URL の重複、指定した Product 名、clients-file のパスを確認します。
- 設定値を変える PR では [設定テスト](../tests/test_profiles.py) と [外部アプリテスト](../tests/consumer_browser.py) の期待値も確認します。

## 参考資料

- [GitHub Actions のランナー仕様](https://docs.github.com/en/actions/how-tos/write-workflows/choose-where-workflows-run/choose-the-runner-for-a-job)
- [Composite Action と再利用可能なワークフロー](https://docs.github.com/en/actions/concepts/workflows-and-actions/reusing-workflow-configurations)
- [環境変数とマスク登録](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands)
