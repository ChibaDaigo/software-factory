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
- [ ] **3. 設定値とトークン（計 8 件）を `wrangler secret put` で登録**
  - Public リポジトリへ個人 ID を残さないため、以下 8 件をすべて `infra/discord-bridge` で `env -u CLOUDFLARE_API_TOKEN pnpm exec wrangler secret put <名前>` により登録する
    - `ALLOWED_DISCORD_USER_ID` / `DISCORD_FORUM_CHANNEL_ID` / `DISCORD_DIGEST_CHANNEL_ID` / `DISCORD_PUBLIC_KEY` / `ALLOWED_REPOS`
    - `GITHUB_TOKEN` / `GITHUB_WEBHOOK_SECRET` / `DISCORD_BOT_TOKEN`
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

1. Discord Developer Portal でアプリケーションを作り、左メニューの Bot を開く。
2. Bot の Privileged Gateway Intents で Message Content Intent を有効にする。無効のままだと、1分ごとの転記が本文も添付も空で届きます。
3. Bot の TOKEN 欄で Reset Token を押し、1回だけ表示される Bot Token を控える。
4. 左メニューの OAuth2 → URL Generator で ギルドインストール（Guild Install）用の招待 URL を作る。SCOPES は `bot` と `applications.commands`、BOT PERMISSIONS は `View Channels`・`Send Messages`・`Send Messages in Threads`・`Create Public Threads`・`Manage Threads`・`Add Reactions`・`Read Message History`・`Embed Links` にチェックを入れ、Generated URL を開いて自分のサーバーへ招待する。
5. General Information で Public Key と Application ID を控える。

Interactions Endpoint URL は `https://software-factory-discord-bridge.namihub.workers.dev/interactions/discord` です。先に下の 8 件の Secret 登録を済ませてから保存します。なお Discord Developer Portal の Webhooks タブは設定不要です。

## 2. フォーラムとダイジェスト先を作る

通知先はフォーラムチャンネルにします。タグ名は次の4つと完全に一致させます。

- 方針待ち
- 停止中
- 完了報告
- 本番承認

朝のまとめを書くテキストチャンネルも別に作り、チャンネル ID を控えます。Discord の「ユーザー設定 → 詳細設定 → 開発者モード」を ON にし、自分のアイコンを右クリックして自分のユーザー ID（Bot ではなく本人の ID）も控えます。

## 3. D1 を作る（完了済み）

本環境では D1 データベース `software-factory-discord-bridge`（`49f4513d-6b98-4233-a95c-04d19345ab03`）の作成、`wrangler.jsonc` への反映、リモートマイグレーション `0001_init.sql` の適用まで完了済みです。別環境で作り直す場合のみ以下を実行します。

```bash
cd infra/discord-bridge
pnpm install
env -u CLOUDFLARE_API_TOKEN pnpm exec wrangler d1 create software-factory-discord-bridge
env -u CLOUDFLARE_API_TOKEN pnpm exec wrangler d1 migrations apply software-factory-discord-bridge --remote
```

`--remote` を付けないとその場のローカル DB だけが更新されます。

## 4. 秘密と設定値の登録（計 8 件）

Public リポジトリに個人 ID や許可リポ一覧を残さないため、トークンと合わせて計 8 件すべてを `wrangler secret put` で登録します。事前のシェル変数設定は不要です。

事前に以下 2 つを用意します。
- `GITHUB_TOKEN` GitHub の Settings → Developer settings → Personal access tokens → Fine-grained tokens で対象個人リポのみ選択し、`Issues`（Read and write）と `Pull requests`（Read and write）だけを付与して発行
- `GITHUB_WEBHOOK_SECRET` 手元で `openssl rand -hex 32` により任意の乱数を 1 つ生成（下の GitHub Webhook 設定でも同じ値を使用）

```bash
cd ~/dev/software-factory/infra/discord-bridge
for key in ALLOWED_DISCORD_USER_ID DISCORD_FORUM_CHANNEL_ID DISCORD_DIGEST_CHANNEL_ID DISCORD_PUBLIC_KEY ALLOWED_REPOS GITHUB_TOKEN GITHUB_WEBHOOK_SECRET DISCORD_BOT_TOKEN; do
  echo "=== $key ==="
  env -u CLOUDFLARE_API_TOKEN pnpm exec wrangler secret put "$key"
done
```

静音時間 `QUIET_HOURS_JST` は `wrangler.jsonc` の `vars` に `23-08`（23:00〜07:59 JST のみ `@メンション` を抑制しスレッド更新自体は止めない）として設定済みです。OS 側の集中モードで制御していて不要な場合は `00-00` にして無効化できます。

## 5. デプロイ・コマンド登録・Interactions Endpoint 保存

初回デプロイ済み（`https://software-factory-discord-bridge.namihub.workers.dev`）で、8 件の Secret 登録は即時反映されます。コードや `wrangler.jsonc` を変更して再デプロイするときは、シェル環境の `CLOUDFLARE_API_TOKEN`（Workers AI 用最小トークン）による認証エラー（`code: 10000`）を防ぐため、必ず `env -u CLOUDFLARE_API_TOKEN` を付けて OAuth で実行します。

```bash
cd ~/dev/software-factory/infra/discord-bridge
pnpm run types
env -u CLOUDFLARE_API_TOKEN pnpm exec wrangler deploy
```

続けて Discord Developer Portal の Interactions Endpoint URL を保存し、スラッシュコマンドを登録します。

```bash
cd ~/dev/software-factory/infra/discord-bridge
read -s "DISCORD_BOT_TOKEN?Bot Token: " && echo && read "DISCORD_APPLICATION_ID?Application ID: " && DISCORD_BOT_TOKEN="$DISCORD_BOT_TOKEN" DISCORD_APPLICATION_ID="$DISCORD_APPLICATION_ID" pnpm run register-commands && unset DISCORD_BOT_TOKEN DISCORD_APPLICATION_ID
```

`/factory` に `inbox`、`status`、`new`、`help` が付きます。コマンドを実行できるのは `ALLOWED_DISCORD_USER_ID` だけです。

## 6. GitHub Webhook（対象個人リポジトリごと）

対象リポジトリの Settings → Webhooks → Add webhook（または `jq -n` と `gh api --input -` の一括登録）で設定します。ネスト JSON のため `gh api` の `-f 'config[...]'` 形式は使わず `--input -` を使います。

- Payload URL: `https://software-factory-discord-bridge.namihub.workers.dev/webhooks/github`
- Content type: `application/json`
- Secret: `GITHUB_WEBHOOK_SECRET` と同じ値
- Events: `Issues`・`Issue comments`・`Pull requests`

許可リストに無いリポジトリは受けても何もしません。Worker 入口では非 JSON（HTTP 415）・512 KiB 超（HTTP 413）・同一 IP×パスで 60 秒 60 件超（HTTP 429）を署名検証前に遮断します。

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
