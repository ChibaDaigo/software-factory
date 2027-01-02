import type { ComponentRow, DiscordEmbed } from "./domain";
import { assertSnowflake } from "./domain";
import { BridgeError } from "./errors";
import { isRecord, readString } from "./record";

export interface DiscordAuthor {
  id: string;
  bot: boolean;
  webhookId: string | null;
}

export interface DiscordAttachment {
  url: string;
  name: string;
  contentType: string | null;
  size: number;
  durationSecs: number | null;
}

export interface DiscordMessage {
  id: string;
  content: string;
  guildId: string | null;
  author: DiscordAuthor;
  attachments: DiscordAttachment[];
  flags: number;
}

export interface ForumThreadInput {
  name: string;
  content: string | null;
  embeds: DiscordEmbed[];
  components: ComponentRow[];
  appliedTagId: string;
}

export interface ThreadMessageInput {
  content: string | null;
  embeds: DiscordEmbed[];
  components: ComponentRow[];
}

export interface ThreadPatch {
  archived: boolean;
  locked: boolean;
  appliedTagId: string | null;
}

export interface DiscordChannel {
  guildId: string;
}

export interface DiscordClient {
  getForumTagId(forumId: string, tagName: string): Promise<string>;
  createThread(forumId: string, input: ForumThreadInput): Promise<{ threadId: string; messageId: string }>;
  postMessage(threadId: string, input: ThreadMessageInput): Promise<{ messageId: string }>;
  postChannelMessage(channelId: string, content: string): Promise<void>;
  editThread(threadId: string, patch: ThreadPatch): Promise<void>;
  editMessage(channelId: string, messageId: string, components: ComponentRow[]): Promise<void>;
  listMessages(threadId: string, after: string | null): Promise<DiscordMessage[]>;
  addReaction(threadId: string, messageId: string, emoji: string): Promise<void>;
  editOriginal(applicationId: string, token: string, body: Record<string, unknown>): Promise<void>;
  getChannel(channelId: string): Promise<DiscordChannel>;
}

async function discordRequest(token: string, path: string, method: string, body: unknown): Promise<unknown> {
  const headers = new Headers();
  headers.set("Authorization", `Bot ${token}`);
  const init: RequestInit = { method, headers };
  if (body !== null) {
    headers.set("Content-Type", "application/json");
    init.body = JSON.stringify(body);
  }
  const response = await fetch(`https://discord.com/api/v10${path}`, init);
  if (response.status === 204) return null;
  const text = await response.text();
  if (!response.ok) throw new BridgeError(`Discord API ${response.status} ${path}`);
  if (text.length === 0) return null;
  const parsed: unknown = JSON.parse(text);
  return parsed;
}

function messageBody(input: ThreadMessageInput): Record<string, unknown> {
  const body: Record<string, unknown> = { embeds: input.embeds, components: input.components };
  if (input.content !== null) body.content = input.content;
  return body;
}

export function parseDiscordMessage(value: unknown): DiscordMessage {
  if (!isRecord(value)) throw new BridgeError("Discord message が不正です");
  const id = readString(value, "id");
  const content = readString(value, "content");
  if (id === null || content === null || !isRecord(value.author)) throw new BridgeError("Discord message が不正です");
  const authorId = readString(value.author, "id");
  if (authorId === null) throw new BridgeError("Discord author が不正です");
  const webhook = value.author.webhook_id;
  if (webhook !== undefined && webhook !== null && typeof webhook !== "string") {
    throw new BridgeError("Discord webhook_id が不正です");
  }
  if (!Array.isArray(value.attachments)) throw new BridgeError("Discord attachments が不正です");
  const attachments: DiscordAttachment[] = [];
  for (const attachment of value.attachments) {
    if (!isRecord(attachment)) throw new BridgeError("Discord attachment が不正です");
    const url = readString(attachment, "url");
    const name = readString(attachment, "filename");
    if (url === null || name === null || typeof attachment.size !== "number") {
      throw new BridgeError("Discord attachment が不正です");
    }
    const contentType = attachment.content_type;
    if (contentType !== undefined && contentType !== null && typeof contentType !== "string") {
      throw new BridgeError("Discord attachment の content_type が不正です");
    }
    const duration = attachment.duration_secs;
    if (duration !== undefined && duration !== null && typeof duration !== "number") {
      throw new BridgeError("Discord attachment の duration_secs が不正です");
    }
    attachments.push({
      url,
      name,
      contentType: typeof contentType === "string" ? contentType : null,
      size: attachment.size,
      durationSecs: typeof duration === "number" ? duration : null,
    });
  }
  const guild = value.guild_id;
  if (guild !== undefined && guild !== null && typeof guild !== "string") throw new BridgeError("Discord guild_id が不正です");
  const flags = value.flags;
  if (flags !== undefined && typeof flags !== "number") throw new BridgeError("Discord flags が不正です");
  return {
    id,
    content,
    guildId: typeof guild === "string" ? guild : null,
    author: {
      id: authorId,
      bot: value.author.bot === true,
      webhookId: typeof webhook === "string" ? webhook : null,
    },
    attachments,
    flags: typeof flags === "number" ? flags : 0,
  };
}

export function createDiscordClient(token: string): DiscordClient {
  if (token.length === 0) throw new BridgeError("DISCORD_BOT_TOKEN が未設定です");
  return {
    async getForumTagId(forumId: string, tagName: string): Promise<string> {
      assertSnowflake(forumId, "DISCORD_FORUM_CHANNEL_ID");
      const channel = await discordRequest(token, `/channels/${forumId}`, "GET", null);
      if (!isRecord(channel) || !Array.isArray(channel.available_tags)) throw new BridgeError("Forum タグを取得できません");
      const matches: string[] = [];
      for (const tag of channel.available_tags) {
        if (!isRecord(tag)) throw new BridgeError("Forum タグが不正です");
        if (tag.name === tagName) {
          const id = readString(tag, "id");
          if (id === null) throw new BridgeError("Forum タグ id が不正です");
          matches.push(id);
        }
      }
      if (matches.length !== 1) throw new BridgeError(`Forum タグ「${tagName}」が見つかりません`);
      const tagId = matches[0];
      if (tagId === undefined) throw new BridgeError(`Forum タグ「${tagName}」が見つかりません`);
      return tagId;
    },
    async createThread(forumId: string, input: ForumThreadInput): Promise<{ threadId: string; messageId: string }> {
      assertSnowflake(forumId, "DISCORD_FORUM_CHANNEL_ID");
      const created = await discordRequest(token, `/channels/${forumId}/threads`, "POST", {
        name: input.name,
        applied_tags: [input.appliedTagId],
        message: messageBody(input),
      });
      if (!isRecord(created)) throw new BridgeError("Forum スレッドの応答が不正です");
      const threadId = readString(created, "id");
      if (threadId === null || !isRecord(created.message)) throw new BridgeError("Forum スレッドの応答が不正です");
      const messageId = readString(created.message, "id");
      if (messageId === null) throw new BridgeError("Forum スレッドの応答が不正です");
      return { threadId, messageId };
    },
    async postMessage(threadId: string, input: ThreadMessageInput): Promise<{ messageId: string }> {
      assertSnowflake(threadId, "thread_id");
      const created = await discordRequest(token, `/channels/${threadId}/messages`, "POST", messageBody(input));
      if (!isRecord(created)) throw new BridgeError("Discord message の応答が不正です");
      const messageId = readString(created, "id");
      if (messageId === null) throw new BridgeError("Discord message の応答が不正です");
      return { messageId };
    },
    async postChannelMessage(channelId: string, content: string): Promise<void> {
      assertSnowflake(channelId, "DISCORD_DIGEST_CHANNEL_ID");
      await discordRequest(token, `/channels/${channelId}/messages`, "POST", { content });
    },
    async editThread(threadId: string, patch: ThreadPatch): Promise<void> {
      assertSnowflake(threadId, "thread_id");
      const body: Record<string, unknown> = { archived: patch.archived, locked: patch.locked };
      if (patch.appliedTagId !== null) body.applied_tags = [patch.appliedTagId];
      await discordRequest(token, `/channels/${threadId}`, "PATCH", body);
    },
    async editMessage(channelId: string, messageId: string, components: ComponentRow[]): Promise<void> {
      assertSnowflake(channelId, "channel_id");
      assertSnowflake(messageId, "message_id");
      await discordRequest(token, `/channels/${channelId}/messages/${messageId}`, "PATCH", { components });
    },
    async listMessages(threadId: string, after: string | null): Promise<DiscordMessage[]> {
      assertSnowflake(threadId, "thread_id");
      const query = after === null ? "limit=100" : `limit=100&after=${encodeURIComponent(after)}`;
      const payload = await discordRequest(token, `/channels/${threadId}/messages?${query}`, "GET", null);
      if (!Array.isArray(payload)) throw new BridgeError("Discord messages が不正です");
      return payload.map((item) => parseDiscordMessage(item));
    },
    async addReaction(threadId: string, messageId: string, emoji: string): Promise<void> {
      assertSnowflake(threadId, "thread_id");
      assertSnowflake(messageId, "message_id");
      await discordRequest(
        token,
        `/channels/${threadId}/messages/${messageId}/reactions/${encodeURIComponent(emoji)}/@me`,
        "PUT",
        null,
      );
    },
    async editOriginal(applicationId: string, tokenValue: string, body: Record<string, unknown>): Promise<void> {
      assertSnowflake(applicationId, "application_id");
      await discordRequest(token, `/webhooks/${applicationId}/${encodeURIComponent(tokenValue)}/messages/@original`, "PATCH", body);
    },
    async getChannel(channelId: string): Promise<DiscordChannel> {
      assertSnowflake(channelId, "channel_id");
      const channel = await discordRequest(token, `/channels/${channelId}`, "GET", null);
      if (!isRecord(channel)) throw new BridgeError("Discord channel が不正です");
      const guildId = readString(channel, "guild_id");
      if (guildId === null) throw new BridgeError("Discord guild_id がありません");
      return { guildId };
    },
  };
}
