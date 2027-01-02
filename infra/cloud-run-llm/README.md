# Cloud Run GPU でオープンモデルを動かす

NVIDIA L4 1 枚の Cloud Run で、vLLM の OpenAI 互換 API（`/v1/chat/completions`）を出す。初期モデルは Gemma 4 26B-A4B-it の 4-bit AWQ（W4A16）である。`MODEL_ID` を変えて再デプロイすると別のチェックポイントに切り替わる。呼び出し側の `model` は常に `local` である。

L4 は Ada（24GB）なので NVFP4 は動かない。渡すチェックポイントは W4A16（AWQ または GPTQ）に限る。BF16 の 26B はインスタンスメモリ 32Gi に載らない。

プロジェクト ID、バケット名、トークン、請求先アカウント ID は、このディレクトリに書かない。引数か環境変数で渡す。`.dockerignore` はイメージのビルドコンテキストから、`.gcloudignore` は `gcloud run deploy --source` のアップロードから、手順書と `deploy.sh` と環境ファイルを外す。

## 月次クレジットの中で使う

Google AI Ultra には Google Developer Program の月次 Google Cloud クレジットが付く。請求画面に出ている額を正とする。

1. AI Studio で月次クレジットを請求し、デプロイ先プロジェクトの請求先アカウントに載っていることを Billing の Credits で確認する。
2. Billing の Budgets & alerts で予算を作る。範囲はそのプロジェクトだけ、サービスは Cloud Run だけにする。金額は請求画面の月次クレジット以下にする。Spend cap を有効にする。50%、80%、100% で課金管理者へ通知が送られる。
3. `deploy.sh` は次のフラグを常に付ける。アイドル時は GPU を課金しない。課金されるのはインスタンスが起きている間である。
   - `--no-allow-unauthenticated`
   - `--min-instances=0`
   - `--max-instances=1`
   - `--gpu=1`、`--gpu-type=nvidia-l4`、`--no-gpu-zonal-redundancy`

Spend cap が 100% に達すると Cloud Run は新規の実行を止める。止まったあとに再開するには、予算を上げるか翌月を待つ。

## 重みを Cloud Storage からマウントする

GCS バケットを Cloud Storage FUSE で読み取り専用マウントし、`MODEL_ID` をそのディレクトリにする。vLLM は Hugging Face へ重みを取りに行かない。429 レート制限は重みの取得には掛からない。

バケットの `SUBDIR/` にチェックポイント一式（config、tokenizer、重み）を置く。Cloud Run の実行サービスアカウントに、そのバケットの `roles/storage.objectViewer` を付ける。

```bash
gcloud storage ls "gs://${GCS_BUCKET}/${MODEL_SUBDIR}/**"
gcloud storage buckets add-iam-policy-binding "gs://${GCS_BUCKET}" \
  --member="serviceAccount:RUNTIME_SERVICE_ACCOUNT" \
  --role="roles/storage.objectViewer"
```

`gcloud storage ls` の出力に config と重みがあること、IAM の member が実行サービスアカウントであることを確認してからデプロイする。`RUNTIME_SERVICE_ACCOUNT` はデプロイ先の実行サービスアカウントに置き換える。

L4 があるリージョンは `asia-southeast1`、`europe-west1`、`europe-west4`、`us-central1`、`us-east4` である。`asia-south1` は招待制である。

```bash
export PROJECT_ID="your-project"
export REGION="us-central1"
bash infra/cloud-run-llm/deploy.sh \
  --gcs-bucket "your-bucket" \
  --model-subdir "gemma-4-26B-A4B-it-AWQ-4bit"
```

このコマンドは次を付ける。

- `--add-volume=name=models,type=cloud-storage,bucket=your-bucket,readonly=true`
- `--add-volume-mount=volume=models,mount-path=/models`
- `MODEL_ID=/models/gemma-4-26B-A4B-it-AWQ-4bit`

`--gcs-bucket` と `--model-subdir` は両方必要である。環境変数 `GCS_BUCKET` と `MODEL_SUBDIR` でも同じである。片方だけでは終了コード 1 になり、`gcloud` は呼ばれない。この経路では `--model` と環境変数 `MODEL_ID` を渡さない。`MODEL_ID` は `/models/` と `--model-subdir` の値になる。

`SUBDIR` はバケット内の相対パスである。`..`、先頭の `/`、空の区切りは拒否する。起動プローブの上限は 1800 秒である。バケットからの読み取りがこの時間を超えるとリビジョンは起動しない。

デプロイ後、ボリュームと `MODEL_ID` を確認する。

```bash
gcloud run services describe software-factory-llm \
  --project "$PROJECT_ID" \
  --region "$REGION" \
  --format='yaml(spec.template.spec.containers)'
```

`mountPath` が `/models`、バケット名が渡した値、`MODEL_ID` が `/models/SUBDIR` であればマウント経路である。

## Hugging Face から取得する

バケット用のフラグと環境変数を両方とも渡さないときは、`MODEL_ID` の Hugging Face repo id を使う。省略時は `cyankiwi/gemma-4-26B-A4B-it-AWQ-4bit` である。起動のたびに重みを取得し、その間も L4 は課金される。連続して冷えたインスタンスを起こさない。

ゲート付きのチェックポイントだけ、`HF_TOKEN` を環境変数で渡す。値は Cloud Run の環境変数に保存され、プロジェクトを閲覧できる人から見える。トークンをファイルに置かない。

```bash
export PROJECT_ID="your-project"
export REGION="us-central1"
bash infra/cloud-run-llm/deploy.sh \
  --project "$PROJECT_ID" \
  --region "$REGION" \
  --model "your-org/your-checkpoint"
```

`MAX_MODEL_LEN` の既定は `32768` である。サービス名の既定は `software-factory-llm` で、`--service` か `SERVICE` で変える。

差し替えられる 4-bit の例は次のとおりである。

| 用途 | MODEL_ID |
| --- | --- |
| 標準の Gemma 4 26B-A4B-it | `cyankiwi/gemma-4-26B-A4B-it-AWQ-4bit` |
| 検閲なし版 | `louismuk/gemma-4-26B-A4B-heretic-AWQ` |
| Qwen 3.8 27B | `axteam/Qwen3.8-27B-AWQ-4bit` |

Qwen 3.8 27B の AWQ は重みが約 21GB ある。L4 の 24GB では文脈 32768 が載らず起動に失敗することがある。そのときは再デプロイで `MAX_MODEL_LEN` を `8192` などへ下げる。

```bash
MAX_MODEL_LEN=8192 bash infra/cloud-run-llm/deploy.sh \
  --project "$PROJECT_ID" \
  --region "$REGION" \
  --model "axteam/Qwen3.8-27B-AWQ-4bit"
```

`CHAT_TEMPLATE` は任意である。2026-07-09 以降の Gemma 4 正規チャットテンプレートを同梱しているチェックポイントでは未設定のままにする。それより前のチェックポイントや、テンプレート欠落で chat が失敗するものだけ、イメージ内の jinja パスか 1 行のテンプレートを渡す。値に `|` は入れない。

```bash
CHAT_TEMPLATE="/templates/gemma4-2026-07.jinja" bash infra/cloud-run-llm/deploy.sh \
  --project "$PROJECT_ID" \
  --region "$REGION"
```

コンテナは `MODEL_ID`、`MAX_MODEL_LEN`、設定したときだけ `CHAT_TEMPLATE` を読む。量子化方式はチェックポイント側の設定に従い、起動時に 4-bit へ変換し直さない。

## 呼び出し権限

`--no-allow-unauthenticated` のため、呼ぶ本人に `roles/run.invoker` が要る。

```bash
gcloud run services add-iam-policy-binding software-factory-llm \
  --project "$PROJECT_ID" \
  --region "$REGION" \
  --member="user:EMAIL" \
  --role="roles/run.invoker"
```

`EMAIL` は呼び出し元のアカウントに置き換える。

## OIDC で疎通する

```bash
URL="$(gcloud run services describe software-factory-llm \
  --project "$PROJECT_ID" \
  --region "$REGION" \
  --format='value(status.url)')"
TOKEN="$(gcloud auth print-identity-token --audiences="$URL")"
curl -sS "$URL/v1/chat/completions" \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"model":"local","messages":[{"role":"user","content":"Task: say ready.\nOutput: one JSON object with keys ok. value is true.\nJSON only."}],"temperature":0,"max_tokens":64,"seed":0,"chat_template_kwargs":{"enable_thinking":false}}'
```

`/health` が通るまで curl は待たされる。トークンの audience はサービスの URL そのものとする。マウント経路でも、初回はバケットからの読み取りで起動プローブの上限近くまでかかることがある。
