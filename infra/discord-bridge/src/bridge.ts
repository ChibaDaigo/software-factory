import { composeOwnerComment } from "./attachments";
import { isFreshDiscordTimestamp, verifyDiscordSignature, verifyGitHubSignature } from "./crypto";
import type { BridgeDeps, WaitUntil } from "./deps";
import {
  TAGS,
  QUICK_REPLIES,
  codePointLength,
  commentWithMarker,
  compareSnowflake,
  decisionComponents,
  decisionEmbed,
  decodeCustomId,
  decodeIssueRef,
  dismissalSuffix,
  encodeCustomId,
  extractPrLink,
  extractVisualLink,
  isNotifyStatus,
  isQuickReply,
  jstDateKey,
  isDigestDue,
  mentionContent,
  notifyStatusFor,
  reopenComponents,
  threadTitle,
  type LinkButtons,
  type NotifySource,
} from "./domain";
import type { SearchItem } from "./github";
import { BridgeError } from "./errors";
import { errorMessage, logError, logInfo } from "./log";
import { parseDiscordInteraction, parseGitHubEvent, type ComponentInteraction, type GitHubSnapshot } from "./payload";
import {
  acquireLease,
  claimEvent,
  completeEvent,
  failEvent,
  findThread,
  insertThread,
  listOpenThreads,
  listThreads,
  markCommented,
  releaseLease,
  updateCursor,
  updateThreadState,
  type IssueThread,
} from "./store";

const EPHEMERAL = 64;
const MESSAGES_PER_THREAD = 20;
const LEASE_MS = 50_000;

function jsonResponse(body: unknown, status: number): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function textResponse(body: string, status: number): Response {
  return new Response(body, { status, headers: { "content-type": "text/plain; charset=utf-8" } });
}

function ephemeral(content: string): Response {
  return jsonResponse({ type: 4, data: { content, flags: EPHEMERAL } }, 200);
}

function linksFor(repo: string, body: string | null, htmlUrl: string): LinkButtons {
  const text = body === null ? "" : body;
  let pr = extractPrLink(repo, text);
  if (pr === null && htmlUrl.startsWith(`https://github.com/${repo}/pull/`)) pr = htmlUrl;
  return { pr, visual: extractVisualLink(text) };
}

async function publish(deps: BridgeDeps, repo: string, snapshot: GitHubSnapshot, source: NotifySource): Promise<void> {
  let baseRef = snapshot.baseRef;
  if (snapshot.pullRequest && baseRef === null) {
    const pull = await deps.github.getPull(repo, snapshot.number);
    baseRef = pull.baseRef;
  }
  const status = notifyStatusFor(source, baseRef);
  const tagId = await deps.discord.getForumTagId(deps.forumChannelId, TAGS[status].name);
  const content = mentionContent(status, deps.now(), deps.quietHours, deps.allowedUserId);
  const embed = decisionEmbed({
    repo,
    issueNumber: snapshot.number,
    title: snapshot.title,
    body: snapshot.body,
    htmlUrl: snapshot.htmlUrl,
    status,
  });
  const components = decisionComponents(repo, snapshot.number, linksFor(repo, snapshot.body, snapshot.htmlUrl));
  const existing = await findThread(deps.db, repo, snapshot.number);
  const updatedAt = deps.now().toISOString();
  if (!existing) {
    const created = await deps.discord.createThread(deps.forumChannelId, {
      name: threadTitle(repo, snapshot.number, snapshot.title),
      content,
      embeds: [embed],
      components,
      appliedTagId: tagId,
    });
    await insertThread(deps.db, {
      repo,
      issueNumber: snapshot.number,
      threadId: created.threadId,
      lastSyncedMessageId: created.messageId,
      status,
      archived: false,
      updatedAt,
    });
  } else {
    await deps.discord.editThread(existing.threadId, { archived: false, locked: false, appliedTagId: tagId });
    await deps.discord.postMessage(existing.threadId, { content, embeds: [embed], components });
    await updateThreadState(deps.db, repo, snapshot.number, status, false, updatedAt);
  }
  logInfo("forum updated", { repo, issue: snapshot.number, status });
}

async function archiveThread(deps: BridgeDeps, repo: string, issueNumber: number, reason: "closed" | "confirmed"): Promise<void> {
  const thread = await findThread(deps.db, repo, issueNumber);
  if (!thread) return;
  const status = reason === "confirmed" ? "confirmed" : thread.status;
  const locked = reason === "closed" && thread.status === "dismissed";
  await deps.discord.editThread(thread.threadId, { archived: true, locked, appliedTagId: null });
  await updateThreadState(deps.db, repo, issueNumber, status, true, deps.now().toISOString());
}

async function unlockThread(deps: BridgeDeps, repo: string, issueNumber: number): Promise<void> {
  const thread = await findThread(deps.db, repo, issueNumber);
  if (!thread) return;
  await deps.discord.editThread(thread.threadId, { archived: false, locked: false, appliedTagId: null });
  await updateThreadState(deps.db, repo, issueNumber, "reopened", false, deps.now().toISOString());
}

export async function handleGitHubWebhook(request: Request, deps: BridgeDeps): Promise<Response> {
  const rawBody = await request.text();
  const valid = await verifyGitHubSignature(deps.webhookSecret, request.headers.get("X-Hub-Signature-256"), rawBody);
  if (!valid) return textResponse("invalid signature", 401);
  const eventName = request.headers.get("X-GitHub-Event");
  if (eventName === null) return textResponse("missing event", 400);
  if (eventName === "ping") return textResponse("pong", 200);
  let payload: unknown;
  try {
    payload = JSON.parse(rawBody);
  } catch {
    return textResponse("invalid json", 400);
  }
  const parsed = parseGitHubEvent(eventName, payload);
  if (parsed.kind === "malformed") return textResponse("malformed", 400);
  if (parsed.kind === "ignore") return textResponse("ignored", 200);
  if (!deps.allowedRepos.includes(parsed.repo)) return textResponse("ignored", 200);
  const deliveryId = request.headers.get("X-GitHub-Delivery");
  if (deliveryId === null || deliveryId.length === 0) return textResponse("missing delivery", 400);
  const eventKey = `gh:${deliveryId}`;
  const claim = await claimEvent(deps.db, eventKey, "gh", deps.now());
  if (claim !== "work") return textResponse("duplicate", 200);
  try {
    if (parsed.kind === "notify") await publish(deps, parsed.repo, parsed.snapshot, parsed.source);
    else if (parsed.kind === "archive") await archiveThread(deps, parsed.repo, parsed.number, parsed.reason);
    else await unlockThread(deps, parsed.repo, parsed.number);
    await completeEvent(deps.db, eventKey);
    return textResponse("ok", 200);
  } catch (error) {
    logError("github webhook failed", { delivery: deliveryId, error: errorMessage(error) });
    try {
      await failEvent(deps.db, eventKey);
    } catch (failError) {
      logError("mark failed", { delivery: deliveryId, error: errorMessage(failError) });
    }
    return textResponse("failed", 500);
  }
}

function deferUpdate(ctx: WaitUntil, deps: BridgeDeps, eventKey: string, work: () => Promise<void>): Response {
  ctx.waitUntil(
    (async () => {
      try {
        await work();
        await completeEvent(deps.db, eventKey);
      } catch (error) {
        logError("interaction failed", { key: eventKey, error: errorMessage(error) });
        try {
          await failEvent(deps.db, eventKey);
        } catch (failError) {
          logError("mark failed", { key: eventKey, error: errorMessage(failError) });
        }
      }
    })(),
  );
  return jsonResponse({ type: 6 }, 200);
}

async function stateAllows(deps: BridgeDeps, action: string, repo: string, issueNumber: number): Promise<"ok" | "stale"> {
  if (!deps.allowedRepos.includes(repo)) return "stale";
  const issue = await deps.github.getIssue(repo, issueNumber);
  if (action === "confirm") return issue.labels.includes("owner-confirmed") ? "stale" : "ok";
  if (action === "adopt") {
    if (!issue.labels.includes("agent-proposal") || issue.labels.includes("agent-ready")) return "stale";
    return "ok";
  }
  if (action === "dismiss") return issue.state === "closed" ? "stale" : "ok";
  if (action === "reopen") return issue.state === "open" ? "stale" : "ok";
  if (isQuickReply(action) || action === "reject") return "ok";
  return "stale";
}

function modal(action: "modal-dismiss" | "modal-reject", repo: string, issueNumber: number, title: string): Response {
  return jsonResponse(
    {
      type: 9,
      data: {
        custom_id: encodeCustomId(action, repo, issueNumber),
        title,
        components: [
          {
            type: 1,
            components: [
              {
                type: 4,
                custom_id: "reason",
                label: "理由",
                style: 1,
                min_length: 1,
                max_length: 200,
                required: true,
                placeholder: "1行で",
              },
            ],
          },
        ],
      },
    },
    200,
  );
}

async function confirmIssue(
  deps: BridgeDeps,
  repo: string,
  issueNumber: number,
  channelId: string | null,
  messageId: string | null,
): Promise<void> {
  const issue = await deps.github.getIssue(repo, issueNumber);
  let production = false;
  if (issue.pullRequest) {
    const pull = await deps.github.getPull(repo, issueNumber);
    production = pull.baseRef === "main";
  }
  await deps.github.addLabel(repo, issueNumber, "owner-confirmed");
  if (!production && issue.state !== "closed") await deps.github.closeIssue(repo, issueNumber);
  const thread = await findThread(deps.db, repo, issueNumber);
  if (thread) {
    await deps.discord.editThread(thread.threadId, { archived: true, locked: false, appliedTagId: null });
    await updateThreadState(deps.db, repo, issueNumber, "confirmed", true, deps.now().toISOString());
  }
  if (channelId !== null && messageId !== null) {
    await deps.discord.editMessage(channelId, messageId, reopenComponents(repo, issueNumber));
  }
}

async function commentAndMaybeReopen(deps: BridgeDeps, repo: string, issueNumber: number, text: string, interactionId: string): Promise<void> {
  const issue = await deps.github.getIssue(repo, issueNumber);
  if (issue.state === "closed") await deps.github.reopenIssue(repo, issueNumber);
  await deps.github.comment(repo, issueNumber, commentWithMarker(text, interactionId));
}

async function dismissIssue(deps: BridgeDeps, repo: string, issueNumber: number, reason: string): Promise<void> {
  const thread = await findThread(deps.db, repo, issueNumber);
  if (!thread) throw new BridgeError("thread がありません");
  await deps.github.appendBody(repo, issueNumber, dismissalSuffix(reason));
  await deps.github.closeIssue(repo, issueNumber);
  await deps.discord.editThread(thread.threadId, { archived: true, locked: true, appliedTagId: null });
  await updateThreadState(deps.db, repo, issueNumber, "dismissed", true, deps.now().toISOString());
}

async function reopenFromDiscord(deps: BridgeDeps, repo: string, issueNumber: number, interactionId: string): Promise<void> {
  await deps.github.reopenIssue(repo, issueNumber);
  await deps.github.comment(repo, issueNumber, commentWithMarker("再開して。", interactionId));
  await unlockThread(deps, repo, issueNumber);
}

function requirePreview(fields: Record<string, string> | null, allowed: readonly string[]): { repo: string; title: string; body: string } | Response {
  if (!fields) return ephemeral("プレビューを読めません。");
  const repo = fields.repo;
  const title = fields.title;
  const body = fields.body;
  if (repo === undefined || title === undefined || body === undefined) return ephemeral("プレビューを読めません。");
  return validateDraft(repo, title, body, allowed);
}

function validateDraft(repo: string, title: string, body: string, allowed: readonly string[]): { repo: string; title: string; body: string } | Response {
  if (!allowed.includes(repo)) return ephemeral("403 この操作は許可されていません。");
  if (codePointLength(title) === 0 || codePointLength(body) === 0) return ephemeral("タイトルと本文が必要です。");
  if (codePointLength(title) > 200) return ephemeral("タイトルは200字までです。");
  if (codePointLength(body) > 1000) return ephemeral("本文は1000字までです。");
  return { repo, title, body };
}

function isResponse(value: { repo: string } | Response): value is Response {
  return value instanceof Response;
}

async function createDraft(deps: BridgeDeps, repo: string, title: string, body: string, labels: readonly string[]): Promise<void> {
  const label = labels[0];
  if (label === undefined) throw new BridgeError("label がありません");
  const created = await deps.github.createIssue(repo, title, body, labels);
  logInfo("issue created", { repo, issue: created.number, label });
}

async function bulkConfirm(deps: BridgeDeps, applicationId: string | null, token: string | null): Promise<void> {
  const targets = (await listOpenThreads(deps.db)).filter(
    (thread) => thread.status === "done" && deps.allowedRepos.includes(thread.repo),
  );
  for (const thread of targets) {
    const issue = await deps.github.getIssue(thread.repo, thread.issueNumber);
    let production = false;
    if (issue.pullRequest) production = (await deps.github.getPull(thread.repo, thread.issueNumber)).baseRef === "main";
    if (!issue.labels.includes("owner-confirmed")) {
      await deps.github.addLabel(thread.repo, thread.issueNumber, "owner-confirmed");
      if (!production && issue.state !== "closed") await deps.github.closeIssue(thread.repo, thread.issueNumber);
    }
    await deps.discord.editThread(thread.threadId, { archived: true, locked: false, appliedTagId: null });
    await updateThreadState(deps.db, thread.repo, thread.issueNumber, "confirmed", true, deps.now().toISOString());
  }
  if (applicationId !== null && token !== null) {
    await deps.discord.editOriginal(applicationId, token, { content: "完了報告を確認済みにしました。", components: [] });
  }
}

async function claimThen(
  ctx: WaitUntil,
  deps: BridgeDeps,
  interactionId: string,
  work: () => Promise<void>,
): Promise<Response> {
  const eventKey = `ix:${interactionId}`;
  const claim = await claimEvent(deps.db, eventKey, "ix", deps.now());
  if (claim !== "work") return ephemeral("処理済み");
  return deferUpdate(ctx, deps, eventKey, work);
}

async function handleComponent(interaction: ComponentInteraction, deps: BridgeDeps, ctx: WaitUntil): Promise<Response> {
  if (interaction.customId === "inbox-select") return openInboxSelection(interaction, deps);
  if (interaction.customId === "bulk-confirm") {
    const targets = (await listOpenThreads(deps.db)).filter(
      (thread) => thread.status === "done" && deps.allowedRepos.includes(thread.repo),
    );
    if (targets.length === 0) return ephemeral("対象がありません。");
    return claimThen(ctx, deps, interaction.id, () => bulkConfirm(deps, interaction.applicationId, interaction.token));
  }
  if (interaction.customId === "new-ready" || interaction.customId === "new-proposal") {
    const draft = requirePreview(interaction.fields, deps.allowedRepos);
    if (isResponse(draft)) return draft;
    const labels = interaction.customId === "new-ready" ? ["agent-ready"] : ["agent-proposal"];
    return claimThen(ctx, deps, interaction.id, () => createDraft(deps, draft.repo, draft.title, draft.body, labels));
  }
  const decoded = decodeCustomId(interaction.customId);
  if (!decoded) return ephemeral("未対応の操作です。");
  if (!deps.allowedRepos.includes(decoded.repo)) return ephemeral("403 この操作は許可されていません。");
  if (decoded.action === "dismiss" || decoded.action === "reject") {
    const guard = await stateAllows(deps, decoded.action, decoded.repo, decoded.issueNumber);
    if (guard === "stale") return ephemeral("処理済み");
    const modalAction = decoded.action === "dismiss" ? "modal-dismiss" : "modal-reject";
    const title = decoded.action === "dismiss" ? "見送り" : "差し戻す";
    return modal(modalAction, decoded.repo, decoded.issueNumber, title);
  }
  const guard = await stateAllows(deps, decoded.action, decoded.repo, decoded.issueNumber);
  if (guard === "stale") return ephemeral("処理済み");
  return claimThen(ctx, deps, interaction.id, () => runButton(deps, interaction, decoded.action, decoded.repo, decoded.issueNumber));
}

async function runButton(
  deps: BridgeDeps,
  interaction: ComponentInteraction,
  action: string,
  repo: string,
  issueNumber: number,
): Promise<void> {
  if (action === "confirm") {
    await confirmIssue(deps, repo, issueNumber, interaction.channelId, interaction.messageId);
    return;
  }
  if (action === "adopt") {
    await commentAndMaybeReopen(deps, repo, issueNumber, "推奨案で着手して。", interaction.id);
    return;
  }
  if (action === "reopen") {
    await reopenFromDiscord(deps, repo, issueNumber, interaction.id);
    return;
  }
  if (isQuickReply(action)) {
    await commentAndMaybeReopen(deps, repo, issueNumber, QUICK_REPLIES[action], interaction.id);
    return;
  }
  throw new BridgeError("未対応のボタンです");
}

async function handleModal(
  deps: BridgeDeps,
  ctx: WaitUntil,
  interactionId: string,
  customId: string,
  reason: string | null,
): Promise<Response> {
  const decoded = decodeCustomId(customId);
  if (!decoded || (decoded.action !== "modal-dismiss" && decoded.action !== "modal-reject")) {
    return ephemeral("未対応の操作です。");
  }
  if (!deps.allowedRepos.includes(decoded.repo)) return ephemeral("403 この操作は許可されていません。");
  if (reason === null) return ephemeral("理由を入力してください。");
  const trimmed = reason.trim();
  if (trimmed.length === 0 || trimmed.includes("\n") || codePointLength(trimmed) > 200) {
    return ephemeral("理由は1行で入力してください。");
  }
  if (decoded.action === "modal-dismiss") {
    const guard = await stateAllows(deps, "dismiss", decoded.repo, decoded.issueNumber);
    if (guard === "stale") return ephemeral("処理済み");
  }
  return claimThen(ctx, deps, interactionId, async () => {
    if (decoded.action === "modal-dismiss") await dismissIssue(deps, decoded.repo, decoded.issueNumber, trimmed);
    else await commentAndMaybeReopen(deps, decoded.repo, decoded.issueNumber, trimmed, interactionId);
  });
}

async function openInboxSelection(interaction: ComponentInteraction, deps: BridgeDeps): Promise<Response> {
  const selected = interaction.values[0];
  if (selected === undefined) return ephemeral("未対応の操作です。");
  const ref = decodeIssueRef(selected);
  if (!ref || !deps.allowedRepos.includes(ref.repo)) return ephemeral("403 この操作は許可されていません。");
  const thread = await findThread(deps.db, ref.repo, ref.issueNumber);
  if (!thread) return ephemeral("スレッドがありません。");
  const issue = await deps.github.getIssue(ref.repo, ref.issueNumber);
  const components = issue.labels.includes("owner-confirmed") || !isNotifyStatus(thread.status)
    ? reopenComponents(ref.repo, ref.issueNumber)
    : decisionComponents(ref.repo, ref.issueNumber, linksFor(ref.repo, issue.body, issue.htmlUrl));
  return jsonResponse(
    {
      type: 7,
      data: {
        content: `${ref.repo}#${ref.issueNumber}`,
        embeds: [
          decisionEmbed({
            repo: ref.repo,
            issueNumber: ref.issueNumber,
            title: issue.title,
            body: issue.body,
            htmlUrl: issue.htmlUrl,
            status: isNotifyStatus(thread.status) ? thread.status : "done",
          }),
        ],
        components,
      },
    },
    200,
  );
}

async function inbox(deps: BridgeDeps): Promise<Response> {
  const threads = (await listOpenThreads(deps.db)).filter((thread) => deps.allowedRepos.includes(thread.repo));
  if (threads.length === 0) return ephemeral("未対応はありません。");
  const shown = threads.slice(0, 25);
  const options = shown.map((thread) => ({
    label: `${thread.repo}#${thread.issueNumber}`.slice(0, 100),
    value: `${thread.repo}#${thread.issueNumber}`,
    description: thread.status,
  }));
  const components: Array<Record<string, unknown>> = [
    {
      type: 1,
      components: [
        {
          type: 3,
          custom_id: "inbox-select",
          placeholder: "1件ずつ開く",
          min_values: 1,
          max_values: 1,
          options,
        },
      ],
    },
  ];
  if (threads.some((thread) => thread.status === "done")) {
    components.push({
      type: 1,
      components: [{ type: 2, style: 1, label: "まとめて確認済み", custom_id: "bulk-confirm" }],
    });
  }
  const suffix = threads.length > shown.length ? " 先頭25件です。" : "";
  return jsonResponse(
    { type: 4, data: { flags: EPHEMERAL, content: `未対応 ${threads.length}件。${suffix}`, components } },
    200,
  );
}

const DISCORD_CONTENT_MAX = 1900;

function shortTitle(title: string, max = 50): string {
  const chars = Array.from(title.replace(/\s+/g, " ").trim());
  return chars.length <= max ? chars.join("") : `${chars.slice(0, max - 1).join("")}…`;
}

function formatStatusItem(item: SearchItem): string {
  return `- [${item.repo}#${item.number}](<${item.htmlUrl}>) ${shortTitle(item.title)}`;
}

function bucketLines(label: string, items: readonly SearchItem[]): string[] {
  const lines = [`${label} ${items.length}`];
  for (const item of items.slice(0, 5)) lines.push(formatStatusItem(item));
  return lines;
}

function clampDiscordContent(text: string): string {
  const chars = Array.from(text);
  if (chars.length <= DISCORD_CONTENT_MAX) return text;
  return `${chars.slice(0, DISCORD_CONTENT_MAX - 8).join("")}\n…(一部省略)`;
}

async function statusText(deps: BridgeDeps): Promise<string> {
  const proposal: SearchItem[] = [];
  const blocked: SearchItem[] = [];
  const progress: SearchItem[] = [];
  const production: SearchItem[] = [];
  const done: SearchItem[] = [];
  const failedRepos: string[] = [];

  const results = await Promise.all(
    deps.allowedRepos.map(async (repo) => {
      try {
        const [issues, mainPulls] = await Promise.all([
          deps.github.listOpenIssues(repo),
          deps.github.listOpenPullsToBase(repo, "main"),
        ]);
        return { repo, ok: true as const, issues, mainPulls };
      } catch (error) {
        const detail = errorMessage(error);
        const hint = detail.startsWith("GitHub API ") ? detail.split(" ").slice(0, 3).join(" ") : detail;
        return { repo, ok: false as const, error: hint };
      }
    }),
  );

  for (const entry of results) {
    if (!entry.ok) {
      failedRepos.push(`${entry.repo}（${entry.error}）`);
      continue;
    }
    for (const pull of entry.mainPulls) production.push(pull);
    for (const issue of entry.issues) {
      const item: SearchItem = { repo: entry.repo, number: issue.number, title: issue.title, htmlUrl: issue.htmlUrl };
      if (!issue.pullRequest && issue.labels.includes("agent-proposal") && !issue.labels.includes("agent-ready")) {
        proposal.push(item);
      }
      if (issue.labels.includes("agent-blocked")) blocked.push(item);
      if (issue.labels.includes("agent-in-progress")) progress.push(item);
      if (!issue.pullRequest && issue.labels.includes("agent-done") && !issue.labels.includes("owner-confirmed")) {
        done.push(item);
      }
    }
  }

  if (failedRepos.length === deps.allowedRepos.length && failedRepos.length > 0) {
    throw new BridgeError(failedRepos[0] ?? "GitHub 取得に失敗しました");
  }

  const missing: SearchItem[] = [];
  for (const item of done) {
    const thread = await findThread(deps.db, item.repo, item.number);
    if (!thread) missing.push(item);
  }
  const lines = [
    ...bucketLines("方針待ち", proposal),
    ...bucketLines("停止中", blocked),
    ...bucketLines("作業中", progress),
    ...bucketLines("本番承認", production),
    `Discord 未転記 ${missing.length}`,
  ];
  for (const item of missing.slice(0, 5)) lines.push(formatStatusItem(item));
  if (failedRepos.length > 0) {
    lines.push(`取得失敗 ${failedRepos.length}`);
    for (const failed of failedRepos.slice(0, 5)) lines.push(`- ${failed}`);
  }
  return clampDiscordContent(lines.join("\n"));
}

function helpText(): string {
  return [
    "**Software Factory Discord ガイド**",
    "",
    "**コマンド**",
    "- `/factory inbox` — 未対応スレッドを一覧表示し、選択や「まとめて確認済み」を実行",
    "- `/factory status` — 対象リポジトリの方針待ち・停止中・作業中・本番承認・未転記件数を表示",
    "- `/factory new` — Issue の下書きをプレビューし、「すぐ着手」か「方針待ちで起票」で作成",
    "- `/factory help` — この使い方を表示",
    "",
    "**フォーラムのスレッド返信**",
    "- 普通に文章・スクリーンショット・音声メモを送ると、1 分以内に GitHub コメントへ転記され ✅ が付く（画像・音声は Workers AI で要約・文字起こし）",
    "",
    "**ボタンの使い分け**",
    "- **確認済み**: `owner-confirmed` を付けて Issue クローズ＋スレッドアーカイブ（本番 `main` PR は閉じずラベルのみ）",
    "- **採用して着手**: 提案へ「推奨案で着手して。」と返信し、次サイクルで自動実行",
    "- **このまま進めて / 推奨案で着手して / 見た目はOK**: 定型コメントを返信（閉じた Issue は自動再開）",
    "- **差し戻す**: 1 行の理由をコメント返信",
    "- **見送り**: 1 行の理由を本文末尾へ追記してクローズ＋スレッドロック",
    "- **やっぱり再開**: 閉じた Issue を再オープン",
    "",
    "**通知ルール**",
    "- 毎朝 08:30 JST 過ぎにダイジェストを 1 通配信（23:00〜07:59 JST は `@メンション` のみ抑制）",
  ].join("\n");
}

function autocomplete(deps: BridgeDeps, commandName: string, focused: string | null): Response {
  if (commandName !== "factory" || focused === null) return jsonResponse({ type: 8, data: { choices: [] } }, 200);
  const query = focused.toLowerCase();
  const choices = deps.allowedRepos
    .filter((repo) => repo.toLowerCase().includes(query))
    .slice(0, 25)
    .map((repo) => ({ name: repo, value: repo }));
  return jsonResponse({ type: 8, data: { choices } }, 200);
}

function preview(draft: { repo: string; title: string; body: string }): Response {
  return jsonResponse(
    {
      type: 4,
      data: {
        flags: EPHEMERAL,
        content: "この内容で Issue を作ります。",
        embeds: [
          {
            title: draft.title,
            description: "プレビュー",
            fields: [
              { name: "repo", value: draft.repo },
              { name: "title", value: draft.title },
              { name: "body", value: draft.body },
            ],
          },
        ],
        components: [
          {
            type: 1,
            components: [
              { type: 2, style: 3, label: "すぐ着手", custom_id: "new-ready" },
              { type: 2, style: 2, label: "提案として残す", custom_id: "new-proposal" },
            ],
          },
        ],
      },
    },
    200,
  );
}

export async function handleDiscordInteraction(request: Request, deps: BridgeDeps, ctx: WaitUntil): Promise<Response> {
  const rawBody = await request.text();
  const signature = request.headers.get("X-Signature-Ed25519");
  const timestamp = request.headers.get("X-Signature-Timestamp");
  if (signature === null || timestamp === null) return textResponse("invalid signature", 401);
  const valid = await verifyDiscordSignature(deps.publicKey, signature, timestamp, rawBody);
  if (!valid) return textResponse("invalid signature", 401);
  if (!isFreshDiscordTimestamp(timestamp, deps.now().getTime())) return textResponse("stale", 401);
  let payload: unknown;
  try {
    payload = JSON.parse(rawBody);
  } catch {
    return textResponse("invalid json", 400);
  }
  const interaction = parseDiscordInteraction(payload);
  if (interaction.kind === "malformed") return textResponse("malformed", 400);
  if (interaction.kind === "ping") return jsonResponse({ type: 1 }, 200);
  if (interaction.kind === "autocomplete") {
    if (interaction.userId !== deps.allowedUserId) return jsonResponse({ type: 8, data: { choices: [] } }, 200);
    return autocomplete(deps, interaction.commandName, interaction.focused);
  }
  if (interaction.userId !== deps.allowedUserId) return ephemeral("403 この操作は許可されていません。");
  if (interaction.kind === "command") {
    if (interaction.commandName !== "factory") return ephemeral("未対応の操作です。");
    if (interaction.subcommand === "inbox") return inbox(deps);
    if (interaction.subcommand === "help") return ephemeral(helpText());
    if (interaction.subcommand === "status") {
      if (interaction.applicationId === null || interaction.token === null) return ephemeral("操作を続行できません。");
      const applicationId = interaction.applicationId;
      const token = interaction.token;
      ctx.waitUntil(
        (async () => {
          try {
            const content = await statusText(deps);
            await deps.discord.editOriginal(applicationId, token, { content });
          } catch (error) {
            const detail = errorMessage(error);
            logError("status failed", { error: detail });
            const safeHint = detail.replace(/https?:\/\/\S+/g, "").slice(0, 80).trim();
            const hint = safeHint.length > 0 ? `（${safeHint}）` : "";
            await deps.discord.editOriginal(applicationId, token, { content: `状況を取得できませんでした。${hint}` });
          }
        })(),
      );
      return jsonResponse({ type: 5, data: { flags: EPHEMERAL } }, 200);
    }
    if (interaction.subcommand === "new") {
      const repo = interaction.options.repo;
      const title = interaction.options.title;
      const body = interaction.options.body;
      if (repo === undefined || title === undefined || body === undefined) return ephemeral("repo と title と body が必要です。");
      const draft = validateDraft(repo, title, body, deps.allowedRepos);
      if (isResponse(draft)) return draft;
      return preview(draft);
    }
    return ephemeral("未対応の操作です。");
  }
  if (interaction.kind === "component") return handleComponent(interaction, deps, ctx);
  return handleModal(deps, ctx, interaction.id, interaction.customId, interaction.reason);
}

async function syncThread(deps: BridgeDeps, thread: IssueThread): Promise<void> {
  if (!deps.allowedRepos.includes(thread.repo)) return;
  const messages = await deps.discord.listMessages(thread.threadId, thread.lastSyncedMessageId);
  const ordered = [...messages].sort((left, right) => compareSnowflake(left.id, right.id));
  let handled = 0;
  for (const message of ordered) {
    if (handled >= MESSAGES_PER_THREAD) return;
    handled += 1;
    const owner = message.author.id === deps.allowedUserId && !message.author.bot && message.author.webhookId === null;
    const advance = async (): Promise<void> => {
      await updateCursor(deps.db, thread.repo, thread.issueNumber, message.id, deps.now().toISOString());
    };
    if (!owner) {
      await advance();
      continue;
    }
    const body = await composeOwnerComment({
      message,
      threadId: thread.threadId,
      summarizer: deps.summarizer,
      fetchBytes: deps.fetchBytes,
    });
    if (body === null) {
      await advance();
      continue;
    }
    const eventKey = `msg:${message.id}`;
    const claim = await claimEvent(deps.db, eventKey, "msg", deps.now());
    if (claim === "duplicate") {
      await advance();
      continue;
    }
    if (claim === "reaction") {
      await deps.discord.addReaction(thread.threadId, message.id, "✅");
      await completeEvent(deps.db, eventKey);
      await advance();
      continue;
    }
    try {
      await deps.github.comment(thread.repo, thread.issueNumber, body);
    } catch (error) {
      logError("forward failed", { repo: thread.repo, issue: thread.issueNumber, message: message.id, error: errorMessage(error) });
      await failEvent(deps.db, eventKey);
      return;
    }
    await markCommented(deps.db, eventKey);
    try {
      await deps.discord.addReaction(thread.threadId, message.id, "✅");
    } catch (error) {
      logError("reaction failed", { repo: thread.repo, issue: thread.issueNumber, message: message.id, error: errorMessage(error) });
      return;
    }
    await completeEvent(deps.db, eventKey);
    await advance();
  }
}

async function sectionLines(deps: BridgeDeps, title: string, threads: IssueThread[]): Promise<string[]> {
  if (threads.length === 0) return [];
  const lines = [title];
  const shown = threads.slice(0, 10);
  for (const thread of shown) {
    const channel = await deps.discord.getChannel(thread.threadId);
    lines.push(`- ${thread.repo}#${thread.issueNumber} https://discord.com/channels/${channel.guildId}/${thread.threadId}`);
  }
  if (threads.length > shown.length) lines.push(`- 他 ${threads.length - shown.length} 件`);
  return lines;
}

async function digestText(deps: BridgeDeps): Promise<string> {
  const threads = (await listThreads(deps.db)).filter((thread) => deps.allowedRepos.includes(thread.repo));
  const proposal = threads.filter((thread) => thread.status === "proposal" && !thread.archived);
  const blocked = threads.filter((thread) => thread.status === "blocked" && !thread.archived);
  const done = threads.filter((thread) => thread.status === "done");
  const production = threads.filter((thread) => thread.status === "production" && !thread.archived);
  const lines = [`方針 ${proposal.length} / 停止 ${blocked.length} / 見るだけ ${done.length}`];
  lines.push(...(await sectionLines(deps, "方針", proposal)));
  lines.push(...(await sectionLines(deps, "停止", blocked)));
  lines.push(...(await sectionLines(deps, "見るだけ", done)));
  lines.push(...(await sectionLines(deps, "本番", production)));
  return lines.join("\n");
}

async function postDigest(deps: BridgeDeps): Promise<void> {
  const now = deps.now();
  if (!isDigestDue(now)) return;
  const eventKey = `digest:${jstDateKey(now)}`;
  const claim = await claimEvent(deps.db, eventKey, "digest", now);
  if (claim !== "work") return;
  try {
    await deps.discord.postChannelMessage(deps.digestChannelId, await digestText(deps));
    await completeEvent(deps.db, eventKey);
  } catch (error) {
    await failEvent(deps.db, eventKey);
    throw error;
  }
}

export async function runScheduled(deps: BridgeDeps): Promise<void> {
  const owner = crypto.randomUUID();
  const nowMs = deps.now().getTime();
  const acquired = await acquireLease(deps.db, "thread-sync", owner, nowMs + LEASE_MS, nowMs);
  if (!acquired) {
    logInfo("cron lease busy", { lease: "thread-sync" });
    return;
  }
  try {
    for (const thread of await listOpenThreads(deps.db)) {
      try {
        await syncThread(deps, thread);
      } catch (error) {
        logError("thread sync failed", { repo: thread.repo, issue: thread.issueNumber, error: errorMessage(error) });
      }
    }
    try {
      await postDigest(deps);
    } catch (error) {
      logError("digest failed", { error: errorMessage(error) });
    }
  } finally {
    await releaseLease(deps.db, "thread-sync", owner);
  }
}
