import { summarizerFromAi } from "./ai";
import { handleAiOffload } from "./ai_offload";
import { handleDiscordInteraction, handleGitHubWebhook, runScheduled } from "./bridge";
import type { BridgeDeps } from "./deps";
import { assertSnowflake, parseAllowedRepos, parseQuietHours } from "./domain";
import { createDiscordClient } from "./discord";
import { BridgeError } from "./errors";
import { createGitHubClient } from "./github";
import { D1SqlDatabase } from "./store";

async function fetchAttachment(url: string): Promise<Uint8Array> {
  const response = await fetch(url);
  if (!response.ok) throw new BridgeError(`attachment ${response.status}`);
  return new Uint8Array(await response.arrayBuffer());
}

export function createBridgeDeps(env: Env, now: () => Date): BridgeDeps {
  if (env.GITHUB_TOKEN.length === 0) throw new BridgeError("GITHUB_TOKEN が未設定です");
  if (env.GITHUB_WEBHOOK_SECRET.length === 0) throw new BridgeError("GITHUB_WEBHOOK_SECRET が未設定です");
  if (env.DISCORD_PUBLIC_KEY.length === 0) throw new BridgeError("DISCORD_PUBLIC_KEY が未設定です");
  parseQuietHours(env.QUIET_HOURS_JST);
  assertSnowflake(env.ALLOWED_DISCORD_USER_ID, "ALLOWED_DISCORD_USER_ID");
  assertSnowflake(env.DISCORD_FORUM_CHANNEL_ID, "DISCORD_FORUM_CHANNEL_ID");
  assertSnowflake(env.DISCORD_DIGEST_CHANNEL_ID, "DISCORD_DIGEST_CHANNEL_ID");
  const ai = env.AI;
  return {
    db: new D1SqlDatabase(env.DB),
    github: createGitHubClient(env.GITHUB_TOKEN),
    discord: createDiscordClient(env.DISCORD_BOT_TOKEN),
    summarizer: ai === undefined ? null : summarizerFromAi(ai),
    fetchBytes: fetchAttachment,
    allowedUserId: env.ALLOWED_DISCORD_USER_ID,
    forumChannelId: env.DISCORD_FORUM_CHANNEL_ID,
    digestChannelId: env.DISCORD_DIGEST_CHANNEL_ID,
    publicKey: env.DISCORD_PUBLIC_KEY,
    webhookSecret: env.GITHUB_WEBHOOK_SECRET,
    allowedRepos: parseAllowedRepos(env.ALLOWED_REPOS),
    quietHours: env.QUIET_HOURS_JST,
    now,
  };
}

export interface IngressRateLimiter {
  limit(options: { key: string }): Promise<{ success: boolean }>;
}

export const MAX_BODY_BYTES = 512 * 1024;

export async function guardIngress(
  request: Request,
  pathname: string,
  limiter?: IngressRateLimiter,
): Promise<Response | null> {
  const contentType = request.headers.get("content-type");
  if (contentType === null || !contentType.toLowerCase().startsWith("application/json")) {
    return new Response("unsupported media type", { status: 415 });
  }
  const lengthHeader = request.headers.get("content-length");
  if (lengthHeader !== null) {
    const length = Number(lengthHeader);
    if (Number.isFinite(length) && length > MAX_BODY_BYTES) {
      return new Response("payload too large", { status: 413 });
    }
  }
  if (limiter !== undefined) {
    const ip = request.headers.get("cf-connecting-ip") ?? "unknown";
    const outcome = await limiter.limit({ key: `${ip}:${pathname}` });
    if (!outcome.success) {
      return new Response("too many requests", { status: 429 });
    }
  }
  return null;
}

const worker = {
  async fetch(request: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
    const url = new URL(request.url);
    if (request.method === "POST" && url.pathname === "/webhooks/github") {
      const blocked = await guardIngress(request, url.pathname, env.INGRESS_LIMITER);
      if (blocked !== null) return blocked;
      return handleGitHubWebhook(request, createBridgeDeps(env, () => new Date()));
    }
    if (request.method === "POST" && url.pathname === "/interactions/discord") {
      const blocked = await guardIngress(request, url.pathname, env.INGRESS_LIMITER);
      if (blocked !== null) return blocked;
      return handleDiscordInteraction(request, createBridgeDeps(env, () => new Date()), ctx);
    }
    if (request.method === "POST" && url.pathname === "/ai/offload") {
      const blocked = await guardIngress(request, url.pathname, env.INGRESS_LIMITER);
      if (blocked !== null) return blocked;
      return handleAiOffload(request, {
        db: new D1SqlDatabase(env.DB),
        ai: env.AI,
        token: env.AI_OFFLOAD_TOKEN ?? "",
        now: () => new Date(),
      });
    }
    return new Response("not found", { status: 404 });
  },
  scheduled(controller: ScheduledController, env: Env, ctx: ExecutionContext): void {
    ctx.waitUntil(runScheduled(createBridgeDeps(env, () => new Date(controller.scheduledTime))));
  },
} satisfies ExportedHandler<Env>;

export default worker;
