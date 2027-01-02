import { beforeAll, describe, expect, it } from "vitest";
import { composeOwnerComment } from "../src/attachments";
import { handleAiOffload } from "../src/ai_offload";
import { handleDiscordInteraction, handleGitHubWebhook, runScheduled } from "../src/bridge";
import { guardIngress, MAX_BODY_BYTES } from "../src/index";
import { bytesToHex, verifyDiscordSignature, verifyGitHubSignature } from "../src/crypto";
import type { BridgeDeps, WaitUntil } from "../src/deps";
import { isDigestDue, isQuietHour, encodeCustomId } from "../src/domain";
import type { DiscordMessage } from "../src/discord";
import { parseDiscordMessage } from "../src/discord";
import { parseIssue, parseSearch } from "../src/github";
import { BridgeError, SearchShapeError } from "../src/errors";
import { insertThread, type IssueThread, type SqlDatabase } from "../src/store";
import type { ThreadStatus } from "../src/domain";
import { FakeDiscord, FakeGitHub, type FakeIssue } from "./fakes";
import { openTestDb } from "./sqlite-d1";

const OWNER = "123456789012345678";
const OTHER = "999999999999999999";
const REPO = "owner/repo";
const SECRET = "topsecret";
const FORUM = "111111111111111111";
const DIGEST = "222222222222222222";
const APP = "333333333333333333";

const keys: { privateKey: CryptoKey | null; publicKeyHex: string } = { privateKey: null, publicKeyHex: "" };

function isCryptoKeyPair(value: CryptoKey | CryptoKeyPair): value is CryptoKeyPair {
  return "privateKey" in value && "publicKey" in value;
}

beforeAll(async () => {
  const generated = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
  if (!isCryptoKeyPair(generated)) throw new Error("Ed25519 key pair");
  keys.privateKey = generated.privateKey;
  const exported = await crypto.subtle.exportKey("raw", generated.publicKey);
  if (!(exported instanceof ArrayBuffer)) throw new Error("Ed25519 public key");
  keys.publicKeyHex = bytesToHex(new Uint8Array(exported));
});

class TestContext implements WaitUntil {
  readonly jobs: Promise<unknown>[] = [];
  waitUntil(promise: Promise<unknown>): void {
    this.jobs.push(promise);
  }
  async drain(): Promise<void> {
    await Promise.all(this.jobs);
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

async function readJson(response: Response): Promise<Record<string, unknown>> {
  const payload: unknown = await response.json();
  if (!isRecord(payload)) throw new Error("json");
  return payload;
}

function contentOf(payload: Record<string, unknown>): string {
  if (!isRecord(payload.data) || typeof payload.data.content !== "string") throw new Error("content");
  return payload.data.content;
}

function issue(number: number, state: "open" | "closed", labels: string[], pullRequest: boolean): FakeIssue {
  const kind = pullRequest ? "pull" : "issues";
  return {
    repo: REPO,
    number,
    title: `題${number}`,
    body: "本文",
    state,
    labels,
    pullRequest,
    htmlUrl: `https://github.com/${REPO}/${kind}/${number}`,
  };
}

function threadId(issueNumber: number): string {
  return `800000000000000${String(issueNumber).padStart(3, "0")}`;
}

async function seedThread(db: SqlDatabase, issueNumber: number, status: ThreadStatus, archived: boolean): Promise<IssueThread> {
  const thread: IssueThread = {
    repo: REPO,
    issueNumber,
    threadId: threadId(issueNumber),
    lastSyncedMessageId: null,
    status,
    archived,
    updatedAt: `2027-01-02T00:00:${String(issueNumber).padStart(2, "0")}.000Z`,
  };
  await insertThread(db, thread);
  return thread;
}

function message(id: string, authorId: string, content: string, bot: boolean): DiscordMessage {
  return {
    id,
    content,
    guildId: "999999999999999999",
    author: { id: authorId, bot, webhookId: null },
    attachments: [],
    flags: 0,
  };
}

function harness(iso: string): {
  db: SqlDatabase;
  github: FakeGitHub;
  discord: FakeDiscord;
  ctx: TestContext;
  deps: BridgeDeps;
  clock: { now: Date };
} {
  const clock = { now: new Date(iso) };
  const db = openTestDb();
  const github = new FakeGitHub();
  const discord = new FakeDiscord();
  const ctx = new TestContext();
  const deps: BridgeDeps = {
    db,
    github,
    discord,
    summarizer: null,
    fetchBytes: async () => {
      throw new Error("fetchBytes");
    },
    allowedUserId: OWNER,
    forumChannelId: FORUM,
    digestChannelId: DIGEST,
    publicKey: keys.publicKeyHex,
    webhookSecret: SECRET,
    allowedRepos: [REPO],
    quietHours: "23-08",
    now: () => clock.now,
  };
  return { db, github, discord, ctx, deps, clock };
}

async function hmac(secret: string, body: string): Promise<string> {
  const encoder = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", encoder.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", key, encoder.encode(body)));
  return `sha256=${bytesToHex(mac)}`;
}

async function githubRequest(event: string, delivery: string, payload: unknown): Promise<Request> {
  const raw = JSON.stringify(payload);
  return new Request("https://bridge.example.invalid/webhooks/github", {
    method: "POST",
    headers: {
      "X-Hub-Signature-256": await hmac(SECRET, raw),
      "X-GitHub-Delivery": delivery,
      "X-GitHub-Event": event,
    },
    body: raw,
  });
}

async function discordRequest(body: unknown, now: Date, signature: string | null): Promise<Request> {
  const raw = JSON.stringify(body);
  const timestamp = String(Math.floor(now.getTime() / 1000));
  let header = signature;
  if (header === null) {
    const privateKey = keys.privateKey;
    if (!privateKey) throw new Error("key");
    const signed = new Uint8Array(
      await crypto.subtle.sign({ name: "Ed25519" }, privateKey, new TextEncoder().encode(timestamp + raw)),
    );
    header = bytesToHex(signed);
  }
  return new Request("https://bridge.example.invalid/interactions/discord", {
    method: "POST",
    headers: { "X-Signature-Ed25519": header, "X-Signature-Timestamp": timestamp },
    body: raw,
  });
}

function labeled(label: string, number: number): Record<string, unknown> {
  return {
    action: "labeled",
    label: { name: label },
    repository: { full_name: REPO },
    issue: {
      number,
      title: "方針",
      body: "結果: こうする\n見た目: [画面](https://example.invalid/shot.png)",
      state: "open",
      html_url: `https://github.com/${REPO}/issues/${number}`,
      labels: [{ name: label }],
    },
  };
}

function button(id: string, customId: string, userId: string): Record<string, unknown> {
  return {
    type: 3,
    id,
    application_id: APP,
    token: "token",
    channel_id: "444444444444444444",
    member: { user: { id: userId } },
    message: { id: "555555555555555555" },
    data: { custom_id: customId, component_type: 2 },
  };
}

async function eventStatus(db: SqlDatabase, key: string): Promise<string | null> {
  const row = await db.prepare("SELECT status FROM processed_events WHERE event_key = ?").bind(key).first();
  if (!row) return null;
  if (typeof row.status !== "string") throw new Error("status");
  return row.status;
}

describe("signatures", () => {
  it("accepts a valid Ed25519 signature and rejects a tampered one", async () => {
    const privateKey = keys.privateKey;
    if (!privateKey) throw new Error("key");
    const timestamp = "1700000000";
    const body = "{\"type\":1}";
    const signature = new Uint8Array(
      await crypto.subtle.sign({ name: "Ed25519" }, privateKey, new TextEncoder().encode(timestamp + body)),
    );
    const hex = bytesToHex(signature);
    expect(await verifyDiscordSignature(keys.publicKeyHex, hex, timestamp, body)).toBe(true);
    const tampered = `${hex.slice(0, -1)}${hex.endsWith("a") ? "b" : "a"}`;
    expect(await verifyDiscordSignature(keys.publicKeyHex, tampered, timestamp, body)).toBe(false);
    expect(await verifyDiscordSignature(keys.publicKeyHex, "zz", timestamp, body)).toBe(false);
  });

  it("accepts a valid HMAC-SHA256 signature and rejects a mismatch", async () => {
    const body = "{\"zen\":\"ok\"}";
    const header = await hmac(SECRET, body);
    expect(await verifyGitHubSignature(SECRET, header, body)).toBe(true);
    expect(await verifyGitHubSignature("other", header, body)).toBe(false);
    expect(await verifyGitHubSignature(SECRET, header, `${body} `)).toBe(false);
    expect(await verifyGitHubSignature(SECRET, null, body)).toBe(false);
    expect(await verifyGitHubSignature(SECRET, "sha1=abcd", body)).toBe(false);
  });
});

describe("quiet hours", () => {
  it("suppresses mentions from 23:00 through 07:59 JST and allows them at 08:00", () => {
    expect(isQuietHour(new Date("2027-01-02T22:59:00+09:00"), "23-08")).toBe(false);
    expect(isQuietHour(new Date("2027-01-02T23:00:00+09:00"), "23-08")).toBe(true);
    expect(isQuietHour(new Date("2027-01-02T23:30:00+09:00"), "23-08")).toBe(true);
    expect(isQuietHour(new Date("2027-01-03T07:59:00+09:00"), "23-08")).toBe(true);
    expect(isQuietHour(new Date("2027-01-03T08:00:00+09:00"), "23-08")).toBe(false);
    expect(isDigestDue(new Date("2027-01-03T08:29:00+09:00"))).toBe(false);
    expect(isDigestDue(new Date("2027-01-03T08:30:00+09:00"))).toBe(true);
  });
});

describe("github webhook", () => {
  it("rejects a bad signature without writing D1", async () => {
    const { db, deps } = harness("2027-01-02T08:10:00+09:00");
    const response = await handleGitHubWebhook(
      new Request("https://bridge.example.invalid/webhooks/github", {
        method: "POST",
        headers: { "X-Hub-Signature-256": "sha256=abcd", "X-GitHub-Delivery": "d1", "X-GitHub-Event": "issues" },
        body: "{}",
      }),
      deps,
    );
    expect(response.status).toBe(401);
    expect(await eventStatus(db, "gh:d1")).toBeNull();
  });

  it("ignores comments that contain the bridge marker", async () => {
    const { deps, discord } = harness("2027-01-02T08:10:00+09:00");
    const response = await handleGitHubWebhook(
      await githubRequest("issue_comment", "loop", {
        action: "created",
        repository: { full_name: REPO },
        issue: { number: 4, title: "t", body: "本文", state: "open", html_url: `https://github.com/${REPO}/issues/4`, labels: [] },
        comment: { body: "了解\n<!-- bridge:discord:abc -->\n<!-- factory-work-report -->" },
      }),
      deps,
    );
    expect(response.status).toBe(200);
    expect(discord.created).toHaveLength(0);
    expect(await eventStatus(deps.db, "gh:loop")).toBeNull();
  });

  it("opens one forum thread for a factory report and dedupes the delivery", async () => {
    const { deps, discord } = harness("2027-01-02T08:10:00+09:00");
    const payload = {
      action: "created",
      repository: { full_name: REPO },
      issue: { number: 4, title: "完了", body: "本文", state: "open", html_url: `https://github.com/${REPO}/issues/4`, labels: [] },
      comment: { body: "結果: できた\n<!-- factory-work-report -->" },
    };
    const first = await handleGitHubWebhook(await githubRequest("issue_comment", "report-1", payload), deps);
    const second = await handleGitHubWebhook(await githubRequest("issue_comment", "report-1", payload), deps);
    expect(first.status).toBe(200);
    expect(await second.text()).toBe("duplicate");
    expect(discord.created).toHaveLength(1);
    expect(discord.created[0]?.content).toBeNull();
    expect(discord.created[0]?.appliedTagId).toBe("13");
    expect(discord.created[0]?.embeds[0]?.description).toBe("判断: 見るだけ\n結果: できた");
  });

  it("mentions outside quiet hours and stays silent inside them", async () => {
    const quiet = harness("2027-01-02T23:30:00+09:00");
    await handleGitHubWebhook(await githubRequest("issues", "quiet", labeled("agent-proposal", 7)), quiet.deps);
    expect(quiet.discord.created[0]?.content).toBeNull();
    const morning = harness("2027-01-03T08:00:00+09:00");
    await handleGitHubWebhook(await githubRequest("issues", "morning", labeled("agent-proposal", 7)), morning.deps);
    expect(morning.discord.created[0]?.content).toBe(`<@${OWNER}>`);
    expect(morning.discord.created[0]?.appliedTagId).toBe("11");
  });

  it("ignores a repository outside the allowlist", async () => {
    const { deps, discord } = harness("2027-01-02T08:10:00+09:00");
    const payload = labeled("agent-proposal", 7);
    payload.repository = { full_name: "other/repo" };
    const response = await handleGitHubWebhook(await githubRequest("issues", "other", payload), deps);
    expect(response.status).toBe(200);
    expect(discord.created).toHaveLength(0);
  });
});

describe("discord interactions", () => {
  it("answers a ping and rejects every other user", async () => {
    const { deps, ctx, github } = harness("2027-01-02T08:10:00+09:00");
    const ping = await handleDiscordInteraction(await discordRequest({ type: 1 }, deps.now(), null), deps, ctx);
    expect((await readJson(ping)).type).toBe(1);
    const denied = await handleDiscordInteraction(
      await discordRequest(button("nope", encodeCustomId("confirm", REPO, 7), OTHER), deps.now(), null),
      deps,
      ctx,
    );
    expect(denied.status).toBe(200);
    expect(contentOf(await readJson(denied)).startsWith("403")).toBe(true);
    expect(github.gets).toBe(0);
    const direct = await handleDiscordInteraction(
      await discordRequest({ type: 3, id: "u", data: { custom_id: "confirm|owner/repo|7" }, user: { id: OTHER } }, deps.now(), null),
      deps,
      ctx,
    );
    expect(contentOf(await readJson(direct)).startsWith("403")).toBe(true);
  });

  it("確認済み adds owner-confirmed and closes without a comment", async () => {
    const { db, deps, ctx, github, discord } = harness("2027-01-02T08:10:00+09:00");
    github.seed(issue(7, "open", ["agent-done"], false));
    await seedThread(db, 7, "done", false);
    const response = await handleDiscordInteraction(
      await discordRequest(button("confirm-1", encodeCustomId("confirm", REPO, 7), OWNER), deps.now(), null),
      deps,
      ctx,
    );
    expect((await readJson(response)).type).toBe(6);
    await ctx.drain();
    expect(github.ops).toEqual(["label:owner-confirmed", "close"]);
    expect(github.comments).toHaveLength(0);
    expect(discord.patches[0]?.locked).toBe(false);
    expect(discord.patches[0]?.archived).toBe(true);
    expect(JSON.stringify(discord.editedMessages[0]?.components)).toContain("やっぱり再開");
  });

  it("does not close a production pull request on 確認済み", async () => {
    const { db, deps, ctx, github } = harness("2027-01-02T08:10:00+09:00");
    github.seed(issue(9, "open", ["agent-done"], true));
    github.pulls.set(`${REPO}#9`, { baseRef: "main" });
    await seedThread(db, 9, "production", false);
    await handleDiscordInteraction(
      await discordRequest(button("confirm-pr", encodeCustomId("confirm", REPO, 9), OWNER), deps.now(), null),
      deps,
      ctx,
    );
    await ctx.drain();
    expect(github.ops).toEqual(["label:owner-confirmed"]);
    expect(github.comments).toHaveLength(0);
  });

  it("採用して着手 comments without agent-ready or a reopen", async () => {
    const { deps, ctx, github } = harness("2027-01-02T08:10:00+09:00");
    github.seed(issue(8, "open", ["agent-proposal"], false));
    const response = await handleDiscordInteraction(
      await discordRequest(button("adopt-1", encodeCustomId("adopt", REPO, 8), OWNER), deps.now(), null),
      deps,
      ctx,
    );
    await ctx.drain();
    expect((await readJson(response)).type).toBe(6);
    expect(github.ops).toEqual(["comment"]);
    expect(github.labelsAdded).toHaveLength(0);
    expect(github.comments[0]?.body).toBe("推奨案で着手して。\n\n<!-- bridge:discord:adopt-1 -->");
    expect(github.comments[0]?.body.includes("<!-- factory-work-report -->")).toBe(false);
  });

  it("treats a repeated interaction id as already handled", async () => {
    const { deps, ctx, github } = harness("2027-01-02T08:10:00+09:00");
    github.seed(issue(8, "open", ["agent-proposal"], false));
    const request = await discordRequest(button("adopt-1", encodeCustomId("adopt", REPO, 8), OWNER), deps.now(), null);
    await handleDiscordInteraction(request, deps, ctx);
    await ctx.drain();
    const again = await handleDiscordInteraction(
      await discordRequest(button("adopt-1", encodeCustomId("adopt", REPO, 8), OWNER), deps.now(), null),
      deps,
      ctx,
    );
    await ctx.drain();
    expect(contentOf(await readJson(again))).toBe("処理済み");
    expect(github.comments).toHaveLength(1);
  });

  it("見送り appends the reason, closes, and locks without a comment", async () => {
    const { db, deps, ctx, github, discord } = harness("2027-01-02T08:10:00+09:00");
    github.seed(issue(7, "open", ["agent-proposal"], false));
    await seedThread(db, 7, "proposal", false);
    const opened = await handleDiscordInteraction(
      await discordRequest(button("dismiss-open", encodeCustomId("dismiss", REPO, 7), OWNER), deps.now(), null),
      deps,
      ctx,
    );
    expect((await readJson(opened)).type).toBe(9);
    expect(await eventStatus(db, "ix:dismiss-open")).toBeNull();
    const submitted = await handleDiscordInteraction(
      await discordRequest(
        {
          type: 5,
          id: "dismiss-1",
          application_id: APP,
          token: "token",
          member: { user: { id: OWNER } },
          data: {
            custom_id: encodeCustomId("modal-dismiss", REPO, 7),
            components: [{ type: 1, components: [{ type: 4, custom_id: "reason", value: "高い" }] }],
          },
        },
        deps.now(),
        null,
      ),
      deps,
      ctx,
    );
    expect((await readJson(submitted)).type).toBe(6);
    await ctx.drain();
    expect(github.ops).toEqual(["append", "close"]);
    expect(github.comments).toHaveLength(0);
    expect(github.issues.get(`${REPO}#7`)?.body).toBe("本文\n\n---\n見送り: 高い\n");
    expect(discord.patches[0]?.locked).toBe(true);
    expect(discord.patches[0]?.archived).toBe(true);
  });

  it("reopens a closed issue for a quick reply and does not add agent-ready", async () => {
    const { deps, ctx, github } = harness("2027-01-02T08:10:00+09:00");
    github.seed(issue(7, "closed", ["agent-done"], false));
    await handleDiscordInteraction(
      await discordRequest(button("proceed-1", encodeCustomId("proceed", REPO, 7), OWNER), deps.now(), null),
      deps,
      ctx,
    );
    await ctx.drain();
    expect(github.ops).toEqual(["reopen", "comment"]);
    expect(github.comments[0]?.body).toBe("このまま進めて\n\n<!-- bridge:discord:proceed-1 -->");
    expect(github.labelsAdded).toHaveLength(0);
  });

  it("bulk-confirms only 完了報告 threads", async () => {
    const { db, deps, ctx, github } = harness("2027-01-02T08:10:00+09:00");
    github.seed(issue(1, "open", ["agent-done"], false));
    github.seed(issue(2, "open", ["agent-proposal"], false));
    github.seed(issue(3, "open", ["agent-done"], true));
    github.pulls.set(`${REPO}#3`, { baseRef: "main" });
    await seedThread(db, 1, "done", false);
    await seedThread(db, 2, "proposal", false);
    await seedThread(db, 3, "done", false);
    await handleDiscordInteraction(
      await discordRequest(button("bulk-1", "bulk-confirm", OWNER), deps.now(), null),
      deps,
      ctx,
    );
    await ctx.drain();
    expect(github.issues.get(`${REPO}#1`)?.state).toBe("closed");
    expect(github.issues.get(`${REPO}#1`)?.labels).toContain("owner-confirmed");
    expect(github.issues.get(`${REPO}#2`)?.labels).toEqual(["agent-proposal"]);
    expect(github.issues.get(`${REPO}#3`)?.state).toBe("open");
    expect(github.issues.get(`${REPO}#3`)?.labels).toContain("owner-confirmed");
    expect(github.comments).toHaveLength(0);
  });

  it("previews /factory new and creates the issue only from the button", async () => {
    const { deps, ctx, github, discord } = harness("2027-01-02T08:10:00+09:00");
    const preview = await handleDiscordInteraction(
      await discordRequest(
        {
          type: 2,
          id: "new-1",
          application_id: APP,
          token: "token",
          member: { user: { id: OWNER } },
          data: {
            name: "factory",
            options: [
              {
                type: 1,
                name: "new",
                options: [
                  { type: 3, name: "repo", value: REPO },
                  { type: 3, name: "title", value: "題" },
                  { type: 3, name: "body", value: "本文" },
                ],
              },
            ],
          },
        },
        deps.now(),
        null,
      ),
      deps,
      ctx,
    );
    expect(github.created).toHaveLength(0);
    expect(JSON.stringify(await readJson(preview))).toContain("すぐ着手");
    await handleDiscordInteraction(
      await discordRequest(
        {
          ...button("new-ready-1", "new-ready", OWNER),
          message: {
            id: "555555555555555555",
            embeds: [{ fields: [{ name: "repo", value: REPO }, { name: "title", value: "題" }, { name: "body", value: "本文" }] }],
          },
        },
        deps.now(),
        null,
      ),
      deps,
      ctx,
    );
    await ctx.drain();
    expect(github.created[0]?.labels).toEqual(["agent-ready"]);
    expect(discord.created).toHaveLength(0);
    const kept = harness("2027-01-02T08:10:00+09:00");
    await handleDiscordInteraction(
      await discordRequest(
        {
          ...button("new-proposal-1", "new-proposal", OWNER),
          message: {
            id: "555555555555555555",
            embeds: [{ fields: [{ name: "repo", value: REPO }, { name: "title", value: "題" }, { name: "body", value: "本文" }] }],
          },
        },
        kept.deps.now(),
        null,
      ),
      kept.deps,
      kept.ctx,
    );
    await kept.ctx.drain();
    expect(kept.github.created[0]?.labels).toEqual(["agent-proposal"]);
  });

  it("rejects an overlong /factory new title before creating an issue", async () => {
    const { deps, ctx, github } = harness("2027-01-02T08:10:00+09:00");
    const response = await handleDiscordInteraction(
      await discordRequest(
        {
          type: 2,
          id: "new-long",
          application_id: APP,
          token: "token",
          member: { user: { id: OWNER } },
          data: {
            name: "factory",
            options: [
              {
                type: 1,
                name: "new",
                options: [
                  { type: 3, name: "repo", value: REPO },
                  { type: 3, name: "title", value: "あ".repeat(201) },
                  { type: 3, name: "body", value: "本文" },
                ],
              },
            ],
          },
        },
        deps.now(),
        null,
      ),
      deps,
      ctx,
    );
    expect(contentOf(await readJson(response))).toContain("200");
    expect(github.created).toHaveLength(0);
  });

  it("shows まとめて確認済み only when a 完了報告 thread is open", async () => {
    const { db, deps, ctx } = harness("2027-01-02T08:10:00+09:00");
    await seedThread(db, 2, "proposal", false);
    const command = {
      type: 2,
      id: "inbox-1",
      application_id: APP,
      token: "token",
      member: { user: { id: OWNER } },
      data: { name: "factory", options: [{ type: 1, name: "inbox" }] },
    };
    const proposalOnly = await handleDiscordInteraction(await discordRequest(command, deps.now(), null), deps, ctx);
    expect(JSON.stringify(await readJson(proposalOnly)).includes("まとめて確認済み")).toBe(false);
    await seedThread(db, 1, "done", false);
    const withDone = await handleDiscordInteraction(await discordRequest({ ...command, id: "inbox-2" }, deps.now(), null), deps, ctx);
    expect(JSON.stringify(await readJson(withDone))).toContain("まとめて確認済み");
  });

  it("says when GitHub status listing fails and reports counts when it succeeds", async () => {
    const { deps, ctx, discord, github } = harness("2027-01-02T08:10:00+09:00");
    github.failListError = new BridgeError("GitHub API 403 /repos/owner/repo/issues");
    const response = await handleDiscordInteraction(
      await discordRequest(
        {
          type: 2,
          id: "status-1",
          application_id: APP,
          token: "token",
          member: { user: { id: OWNER } },
          data: { name: "factory", options: [{ type: 1, name: "status" }] },
        },
        deps.now(),
        null,
      ),
      deps,
      ctx,
    );
    expect((await readJson(response)).type).toBe(5);
    await ctx.drain();
    expect(String(discord.originals[0]?.content ?? "")).toContain("状況を取得できませんでした。");

    github.failListError = null;
    github.seed(issue(1, "open", ["agent-proposal"], false));
    github.seed(issue(2, "open", ["agent-done"], false));
    await handleDiscordInteraction(
      await discordRequest(
        {
          type: 2,
          id: "status-2",
          application_id: APP,
          token: "token",
          member: { user: { id: OWNER } },
          data: { name: "factory", options: [{ type: 1, name: "status" }] },
        },
        deps.now(),
        null,
      ),
      deps,
      ctx,
    );
    await ctx.drain();
    const okText = String(discord.originals[1]?.content ?? "");
    expect(okText).toContain("方針待ち 1");
    expect(okText).toContain("Discord 未転記 1");
    expect(Array.from(okText).length).toBeLessThanOrEqual(2000);
  });

  it("returns an ephemeral usage guide for /factory help within 2000 chars", async () => {
    const { deps, ctx } = harness("2027-01-02T08:10:00+09:00");
    const response = await handleDiscordInteraction(
      await discordRequest(
        {
          type: 2,
          id: "help-1",
          application_id: APP,
          token: "token",
          member: { user: { id: OWNER } },
          data: { name: "factory", options: [{ type: 1, name: "help" }] },
        },
        deps.now(),
        null,
      ),
      deps,
      ctx,
    );
    const body = contentOf(await readJson(response));
    expect(body).toContain("/factory inbox");
    expect(body).toContain("/factory status");
    expect(body).toContain("/factory new");
    expect(body).toContain("/factory help");
    expect(body).toContain("確認済み");
    expect(Array.from(body).length).toBeLessThanOrEqual(2000);
  });
});

describe("cron", () => {
  it("forwards the owner, ignores other users and bots, and reacts with a check", async () => {
    const { db, deps, github, discord } = harness("2027-01-02T08:10:00+09:00");
    await seedThread(db, 4, "proposal", false);
    discord.listImpl = async () => [
      message("30", OWNER, "bot", true),
      message("20", OTHER, "他人", false),
      message("15", OWNER, "次", false),
      message("10", OWNER, "進めて", false),
    ];
    await runScheduled(deps);
    expect(github.comments.map((comment) => comment.body)).toEqual([
      "進めて\n\n<!-- bridge:discord:10 -->",
      "次\n\n<!-- bridge:discord:15 -->",
    ]);
    expect(discord.reactions).toEqual([
      { threadId: threadId(4), messageId: "10", emoji: "✅" },
      { threadId: threadId(4), messageId: "15", emoji: "✅" },
    ]);
  });

  it("does not comment twice for a message that is already done", async () => {
    const { db, deps, github, discord } = harness("2027-01-02T08:10:00+09:00");
    await seedThread(db, 4, "proposal", false);
    const messages = [message("10", OWNER, "進めて", false)];
    discord.listImpl = async () => messages;
    await runScheduled(deps);
    await db.prepare("UPDATE issue_threads SET last_synced_message_id = NULL WHERE issue_number = ?").bind(4).run();
    await runScheduled(deps);
    expect(github.comments).toHaveLength(1);
    expect(discord.reactions).toHaveLength(1);
  });

  it("does not react when the GitHub comment fails", async () => {
    const { db, deps, github, discord } = harness("2027-01-02T08:10:00+09:00");
    await seedThread(db, 4, "proposal", false);
    github.failComment = true;
    discord.listImpl = async () => [message("10", OWNER, "進めて", false)];
    await runScheduled(deps);
    expect(github.comments).toHaveLength(0);
    expect(discord.reactions).toHaveLength(0);
    expect(await eventStatus(db, "msg:10")).toBe("failed");
  });

  it("retries the reaction without a second GitHub comment", async () => {
    const { db, deps, github, discord } = harness("2027-01-02T08:10:00+09:00");
    await seedThread(db, 4, "proposal", false);
    discord.reactionFailures = 1;
    discord.listImpl = async () => [message("10", OWNER, "進めて", false)];
    await runScheduled(deps);
    expect(await eventStatus(db, "msg:10")).toBe("commented");
    await runScheduled(deps);
    expect(github.comments).toHaveLength(1);
    expect(discord.reactions).toHaveLength(2);
    expect(await eventStatus(db, "msg:10")).toBe("done");
  });

  it("posts one digest per JST day and keeps the head counts", async () => {
    const { db, deps, discord, clock } = harness("2027-01-02T08:10:00+09:00");
    await seedThread(db, 1, "proposal", false);
    await seedThread(db, 2, "blocked", false);
    await seedThread(db, 3, "done", true);
    await seedThread(db, 4, "production", false);
    await runScheduled(deps);
    expect(discord.channelMessages).toHaveLength(0);
    clock.now = new Date("2027-01-02T08:30:00+09:00");
    await runScheduled(deps);
    await runScheduled(deps);
    expect(discord.channelMessages).toHaveLength(1);
    const lines = discord.channelMessages[0]?.split("\n") ?? [];
    expect(lines[0]).toBe("方針 1 / 停止 1 / 見るだけ 1");
    expect(discord.channelMessages[0]).toContain("本番");
    const empty = harness("2027-01-02T08:31:00+09:00");
    await runScheduled(empty.deps);
    expect(empty.discord.channelMessages).toEqual(["方針 0 / 停止 0 / 見るだけ 0"]);
  });

  it("does not poll twice while a lease is held", async () => {
    const { db, deps, discord } = harness("2027-01-02T08:10:00+09:00");
    await seedThread(db, 4, "proposal", false);
    const gate: { release: ((messages: DiscordMessage[]) => void) | null } = { release: null };
    let markEntered: () => void = () => {};
    const entered = new Promise<void>((resolve) => {
      markEntered = resolve;
    });
    discord.listImpl = () => {
      markEntered();
      return new Promise((resolve) => {
        gate.release = resolve;
      });
    };
    const first = runScheduled(deps);
    await entered;
    await runScheduled(deps);
    expect(discord.listCalls).toBe(1);
    const release = gate.release;
    if (release === null) throw new Error("lease did not enter");
    release([]);
    await first;
  });
});

describe("attachments", () => {
  it("puts audio and images in one comment without Discord CDN urls", async () => {
    const { db, deps, github, discord } = harness("2027-01-02T08:10:00+09:00");
    await seedThread(db, 4, "proposal", false);
    const note = message("10", OWNER, "見て", false);
    note.attachments = [
      { url: "https://cdn.discordapp.com/attachments/1/2/a.png", name: "a.png", contentType: "image/png", size: 20, durationSecs: null },
      { url: "https://cdn.discordapp.com/attachments/1/2/a.ogg", name: "a.ogg", contentType: "audio/ogg", size: 20, durationSecs: 3 },
    ];
    discord.listImpl = async () => [note];
    await runScheduled(deps);
    const body = github.comments[0]?.body ?? "";
    expect(body).toContain("見て");
    expect(body).toContain("スクリーンショット: 説明待ち");
    expect(body).toContain("文字起こし待ち");
    expect(body).toContain("https://discord.com/channels/999999999999999999/");
    expect(body).toContain("<!-- bridge:discord:10 -->");
    expect(body.includes("cdn.discordapp.com")).toBe(false);
  });

  it("skips transcription past 60 seconds and uses the model when it is available", async () => {
    let fetches = 0;
    const long = await composeOwnerComment({
      message: {
        ...message("11", OWNER, "", false),
        attachments: [{ url: "https://cdn.discordapp.com/x.ogg", name: "x.ogg", contentType: "audio/ogg", size: 10, durationSecs: 90 }],
      },
      threadId: threadId(4),
      summarizer: {
        async transcribe() {
          throw new Error("should not transcribe");
        },
        async describeImage() {
          return "unused";
        },
      },
      fetchBytes: async () => {
        fetches += 1;
        return new Uint8Array([1]);
      },
    });
    expect(fetches).toBe(0);
    expect(long).toContain("60秒を超えるため省略");
    const described = await composeOwnerComment({
      message: {
        ...message("12", OWNER, "", false),
        attachments: [
          { url: "https://cdn.discordapp.com/a.png", name: "a.png", contentType: "image/png", size: 10, durationSecs: null },
          { url: "https://cdn.discordapp.com/a.ogg", name: "a.ogg", contentType: "audio/ogg", size: 10, durationSecs: 4 },
        ],
      },
      threadId: threadId(4),
      summarizer: {
        async transcribe() {
          return "こんにちは";
        },
        async describeImage() {
          return "赤いボタン";
        },
      },
      fetchBytes: async () => new Uint8Array([1, 2]),
    });
    expect(described).toContain("音声メモ: こんにちは");
    expect(described).toContain("スクリーンショット: 赤いボタン");
    expect(described?.includes("cdn.discordapp.com")).toBe(false);
  });
});

describe("parsers", () => {
  it("reads a GitHub issue and rejects a search payload without total_count", () => {
    const parsed = parseIssue({
      number: 3,
      title: "t",
      body: null,
      state: "open",
      html_url: "https://github.com/owner/repo/issues/3",
      labels: [{ name: "agent-done" }],
    });
    expect(parsed.labels).toEqual(["agent-done"]);
    expect(parsed.body).toBeNull();
    expect(() => parseSearch({ items: [] })).toThrow(SearchShapeError);
    const omitted = parseDiscordMessage({
      id: "1",
      content: "hi",
      author: { id: OWNER },
      attachments: [],
    });
    expect(omitted.author.bot).toBe(false);
    expect(() => parseDiscordMessage({ id: "1", author: { id: OWNER }, attachments: [] })).toThrow();
  });
});

describe("ingress spam guard", () => {
  it("rejects non-json (415), oversized content-length (413), and rate-limited requests (429)", async () => {
    const nonJson = new Request("https://example.invalid/webhooks/github", {
      method: "POST",
      headers: { "content-type": "text/plain" },
      body: "hi",
    });
    expect((await guardIngress(nonJson, "/webhooks/github"))?.status).toBe(415);

    const huge = new Request("https://example.invalid/webhooks/github", {
      method: "POST",
      headers: { "content-type": "application/json", "content-length": String(MAX_BODY_BYTES + 1) },
      body: "{}",
    });
    expect((await guardIngress(huge, "/webhooks/github"))?.status).toBe(413);

    const okReq = new Request("https://example.invalid/interactions/discord", {
      method: "POST",
      headers: { "content-type": "application/json; charset=utf-8", "cf-connecting-ip": "203.0.113.1" },
      body: "{}",
    });
    const keys: string[] = [];
    const denyLimiter = {
      async limit(opts: { key: string }) {
        keys.push(opts.key);
        return { success: false };
      },
    };
    expect((await guardIngress(okReq, "/interactions/discord", denyLimiter))?.status).toBe(429);
    expect(keys).toEqual(["203.0.113.1:/interactions/discord"]);

    const allowLimiter = {
      async limit() {
        return { success: true };
      },
    };
    expect(await guardIngress(okReq, "/interactions/discord", allowLimiter)).toBeNull();
  });
});

describe("ai offload endpoint", () => {
  it("enforces bearer auth, records neurons in D1, and returns 429 at daily cap", async () => {
    const db = openTestDb();
    const fakeAi = {
      async run() {
        return {
          choices: [{ message: { content: '{"summary":"要約OK"}' } }],
          usage: { neurons: 40 },
        };
      },
    };
    const deps = { db, ai: fakeAi, token: "offload-secret", now: () => new Date("2027-01-02T10:00:00Z"), cap: 60 };

    const unauth = await handleAiOffload(
      new Request("https://example.invalid/ai/offload", {
        method: "POST",
        headers: { "content-type": "application/json", authorization: "Bearer wrong" },
        body: JSON.stringify({ prompt: "hello" }),
      }),
      deps,
    );
    expect(unauth.status).toBe(401);

    const ok1 = await handleAiOffload(
      new Request("https://example.invalid/ai/offload", {
        method: "POST",
        headers: { "content-type": "application/json", authorization: "Bearer offload-secret" },
        body: JSON.stringify({ prompt: "summarize this" }),
      }),
      deps,
    );
    expect(ok1.status).toBe(200);
    const body1 = await readJson(ok1);
    expect(body1.ok).toBe(true);
    expect(body1.neurons_used).toBe(40);

    const ok2 = await handleAiOffload(
      new Request("https://example.invalid/ai/offload", {
        method: "POST",
        headers: { "content-type": "application/json", authorization: "Bearer offload-secret" },
        body: JSON.stringify({ prompt: "second call" }),
      }),
      deps,
    );
    expect(ok2.status).toBe(200);
    expect((await readJson(ok2)).neurons_used).toBe(80);

    const capped = await handleAiOffload(
      new Request("https://example.invalid/ai/offload", {
        method: "POST",
        headers: { "content-type": "application/json", authorization: "Bearer offload-secret" },
        body: JSON.stringify({ prompt: "third call" }),
      }),
      deps,
    );
    expect(capped.status).toBe(429);
    expect((await readJson(capped)).escalation).toBe("neon");
  });
});
