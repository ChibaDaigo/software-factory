# Discord bridge

Factory の Issue を Discord のフォーラムへ1スレ1件で渡し、自分の返事を GitHub のコメントへ戻す Worker です。対象は `ALLOWED_REPOS` に書いた個人リポジトリだけです。

## 残りの本人対応チェックリスト（2027-01-02 時点）

Cloudflare 側の D1 作成（`49f4513d-6b98-4233-a95c-04d19345ab03`）、リモートマイグレーション（`0001_init.sql`）、初回 Workers デプロイ（`https://software-factory-discord-bridge.namihub.workers.dev`）は完了済みです。残りは以下の 5 手順です。

- [ ] **1. Discord アプリケーション作成**（Discord Developer Portal）
  - Bot を作成し **Message Content Intent** を ON にする
  - OAuth2 で自分のサーバーへ招待する（フォーラム投稿・スレッド管理・リアクション追加・スラッシュコマンド権限）
  - **Application ID**・**Public Key**・**Bot Token** を控える
- [ ] **2. Discord チャンネル作成と ID 控え**
  - 通知用フォーラムチャンネルを作成し、タグ 4 件（`方針待ち` / `停止中` / `完了報告` / `本番承認`）を完全一致で追加してチャンネル ID を控える
  - 朝ダイジェスト用テキストチャンネルを作成してチャンネル ID を控える
  - 自分の Discord ユーザー ID を控える
- [ ] **3. 公開設定（`wrangler.jsonc`）と秘密値（`wrangler secret put`）の反映**
  - `wrangler.jsonc` の `vars`（`ALLOWED_DISCORD_USER_ID` / `DISCORD_FORUM_CHANNEL_ID` / `DISCORD_DIGEST_CHANNEL_ID` / `DISCORD_PUBLIC_KEY` / `ALLOWED_REPOS`）を実値へ更新する
  - `infra/discord-bridge` で以下 3 つを登録する（`CLOUDFLARE_API_TOKEN` を外して OAuth で実行）
    - `env -u CLOUDFLARE_API_TOKEN pnpm exec wrangler secret put GITHUB_TOKEN`
    - `env -u CLOUDFLARE_API_TOKEN pnpm exec wrangler secret put GITHUB_WEBHOOK_SECRET`
    - `env -u CLOUDFLARE_API_TOKEN pnpm exec wrangler secret put DISCORD_BOT_TOKEN`
- [ ] **4. 再デプロイと Discord 側 Endpoint・コマンド登録**
  - `env -u CLOUDFLARE_API_TOKEN pnpm exec wrangler deploy` で更新後の `vars` を反映する
  - Discord Developer Portal の **Interactions Endpoint URL** に `https://software-factory-discord-bridge.namihub.workers.dev/interactions/discord` を設定して保存する（先に `DISCORD_PUBLIC_KEY` の反映と再デプロイが必要）
  - `DISCORD_BOT_TOKEN=... DISCORD_APPLICATION_ID=... pnpm run register-commands` で `/factory` コマンドを登録する
- [ ] **5. GitHub Webhook 設定**（対象の個人リポジトリごと）
  - Payload URL は `https://software-factory-discord-bridge.namihub.workers.dev/webhooks/github`
  - Content type は `application/json`、Secret は `GITHUB_WEBHOOK_SECRET` と同じ値、Events は `Issues` / `Issue comments` / `Pull requests`

## 事前に用意するもの

- Cloudflare アカウントと Wrangler にログインした状態
- Discord の自分のユーザー ID
- 通知を受けるサーバーの管理権限

## 1. Discord アプリケーションを作る

1. Discord Developer Portal でアプリケーションを作り、Bot を追加する。
2. Bot の Privileged Gateway Intents で **Message Content Intent** を有効にする。無効のままだと、1分ごとの転記が本文も添付も空で届きます。
3. OAuth2 のインストールで Bot を自分のサーバーへ入れる。権限はフォーラムへの投稿、スレッドの管理、リアクションの追加、スラッシュコマンドです。
4. General Information の **Public Key** を控える。これは秘密ではなく、後で `DISCORD_PUBLIC_KEY` に入れます。
5. Application ID も控える。コマンド登録のときだけ使います。

Interactions Endpoint URL は、デプロイ後の `https://<worker>/interactions/discord` です。先に Public Key を Worker の var へ入れてから URL を保存します。

## 2. フォーラムとダイジェスト先を作る

通知先はフォーラムチャンネルにします。タグ名は次の4つと完全に一致させます。

- 方針待ち
- 停止中
- 完了報告
- 本番承認

朝のまとめを書くテキストチャンネルも別に作り、チャンネル ID を控えます。

## 3. D1 を作る

```bash
cd infra/discord-bridge
pnpm install
pnpm exec wrangler d1 create software-factory-discord-bridge
```

表示された `database_id` を `wrangler.jsonc` の `database_id` に入れます。初期値の `00000000-0000-0000-0000-000000000000` は仮の値です。

```bash
pnpm exec wrangler d1 migrations apply software-factory-discord-bridge --remote
```

`--remote` を付けないとその場のローカル DB だけが更新されます。

## 4. 秘密と公開設定

秘密は次の3つだけです。`wrangler.jsonc` やソースには書きません。

```bash
pnpm exec wrangler secret put GITHUB_TOKEN
pnpm exec wrangler secret put GITHUB_WEBHOOK_SECRET
pnpm exec wrangler secret put DISCORD_BOT_TOKEN
```

`GITHUB_TOKEN` は Issue の読み書きとコメントができる personal access token です。`GITHUB_WEBHOOK_SECRET` は GitHub の Webhook に入れる秘密と同じ文字列です。`DISCORD_BOT_TOKEN` は Bot のトークンです。

`wrangler.jsonc` の `vars` は秘密ではない値です。自分の ID とチャンネル ID、Public Key、許可する `owner/repo` のカンマ区切り、静音時間に直します。静音時間の初期値は `23-08` で、23:00 から 08:00 直前までメンションしません。スレッドの更新自体は止まりません。

## 5. デプロイとコマンド登録

```bash
pnpm run types
pnpm exec wrangler deploy
DISCORD_BOT_TOKEN=... DISCORD_APPLICATION_ID=... pnpm run register-commands
```

`/factory` に `inbox`、`status`、`new` が付きます。コマンドを実行できるのは `ALLOWED_DISCORD_USER_ID` だけです。

## 6. GitHub Webhook

リポジトリの Webhook を次のように作ります。

- Payload URL: `https://<worker>/webhooks/github`
- Content type: `application/json`
- Secret: `GITHUB_WEBHOOK_SECRET` と同じ値
- Events: Issues、Issue comments、Pull requests

許可リストに無いリポジトリは受けても何もしません。

## ボタン

- **確認済み** は `owner-confirmed` を付けて Issue を閉じます。コメントは書きません。`base` が `main` の PR はラベルとスレッドのアーカイブだけ行い、PR は閉じません。
- **採用して着手** は `推奨案で着手して。` というコメントを1つ書きます。`agent-ready` は付けません。
- **見送り** は1行の理由を Issue 本文の末尾に足して閉じ、Discord のスレッドをロックします。
- **このまま進めて**、**推奨案で着手して**、**見た目はOK** は同じ文面のコメントを1つ書きます。閉じている Issue は先に reopen します。
- **差し戻す** は1行の理由をコメントにします。
- 閉じたあとに残る **やっぱり再開** は Issue を reopen します。

Bridge が書いたコメントには `<!-- bridge:discord:... -->` が付きます。Webhook はこの印を含むコメントを無視するので、Discord と GitHub の間でループしません。

## 転記と朝のまとめ

1分ごとに、開いているスレッドへ自分のユーザー ID から届いたメッセージだけを GitHub へ1コメントにまとめます。他の人、Bot、Webhook は無視します。画像と音声は CDN の URL を書かず、Discord のメッセージリンクと短い説明にします。Workers AI は `wrangler.jsonc` にバインドしていません。バインドが無いときは「文字起こし待ち」「スクリーンショット: 説明待ち」とメッセージリンクになります。転送できてから ✅ を付けます。失敗したメッセージはリアクションしないので、次の分で同じメッセージをやり直します。

08:30 JST を過ぎた最初の実行で、その日のまとめを1通だけダイジェストチャンネルへ送ります。先頭は `方針 N / 停止 N / 見るだけ N` です。

## ローカルの確認

```bash
pnpm run typecheck
pnpm test
```

秘密の値は `.dev.vars` に置けます。このファイルはリポジトリに入れません。
