import { bridgeMarker } from "./domain";
import { BridgeError } from "./errors";
import { errorMessage, logError } from "./log";
import type { DiscordAttachment, DiscordMessage } from "./discord";

export interface AttachmentSummarizer {
  transcribe(bytes: Uint8Array, contentType: string): Promise<string>;
  describeImage(bytes: Uint8Array, contentType: string): Promise<string>;
}

export interface ComposeInput {
  message: DiscordMessage;
  threadId: string;
  summarizer: AttachmentSummarizer | null;
  fetchBytes: (url: string) => Promise<Uint8Array>;
}

const MAX_BYTES = 1_000_000;
const MAX_AUDIO_SECONDS = 60;
const VOICE_FLAG = 1 << 13;

function permalink(message: DiscordMessage, threadId: string): string {
  if (message.guildId === null) throw new BridgeError("Discord guild_id がありません");
  return `https://discord.com/channels/${message.guildId}/${threadId}/${message.id}`;
}

function visibleText(content: string): string {
  return content.replaceAll("<!-- factory-work-report -->", "").replaceAll("<!-- factory-blocked-summary -->", "").trim();
}

function isAudio(message: DiscordMessage, attachment: DiscordAttachment): boolean {
  if ((message.flags & VOICE_FLAG) !== 0) return true;
  return attachment.contentType !== null && attachment.contentType.startsWith("audio/");
}

function isImage(attachment: DiscordAttachment): boolean {
  return attachment.contentType !== null && attachment.contentType.startsWith("image/");
}

async function audioLine(
  message: DiscordMessage,
  attachment: DiscordAttachment,
  input: ComposeInput,
  link: string,
): Promise<string> {
  if (attachment.durationSecs !== null && attachment.durationSecs > MAX_AUDIO_SECONDS) {
    return `音声メモ: 60秒を超えるため省略\n${link}`;
  }
  if (attachment.size > MAX_BYTES) return `音声メモ: サイズ上限を超えるため省略\n${link}`;
  if (input.summarizer === null) return `文字起こし待ち\n${link}`;
  const contentType = attachment.contentType === null ? "audio/ogg" : attachment.contentType;
  try {
    const bytes = await input.fetchBytes(attachment.url);
    const text = (await input.summarizer.transcribe(bytes, contentType)).trim();
    if (text.length === 0) throw new BridgeError("文字起こし結果が空です");
    return `音声メモ: ${text}\n${link}`;
  } catch (error) {
    logError("audio summary failed", { message: message.id, error: errorMessage(error) });
    return `文字起こし待ち\n${link}`;
  }
}

async function imageLine(
  message: DiscordMessage,
  attachment: DiscordAttachment,
  input: ComposeInput,
  link: string,
): Promise<string> {
  if (attachment.size > MAX_BYTES || input.summarizer === null || attachment.contentType === null) {
    const label = attachment.size > MAX_BYTES ? "スクリーンショット: サイズ上限を超えるため省略" : "スクリーンショット: 説明待ち";
    return `${label}\n${link}`;
  }
  try {
    const bytes = await input.fetchBytes(attachment.url);
    const text = (await input.summarizer.describeImage(bytes, attachment.contentType)).trim();
    if (text.length === 0) throw new BridgeError("画像説明が空です");
    return `スクリーンショット: ${text}\n${link}`;
  } catch (error) {
    logError("image summary failed", { message: message.id, error: errorMessage(error) });
    return `スクリーンショット: 説明待ち\n${link}`;
  }
}

export async function composeOwnerComment(input: ComposeInput): Promise<string | null> {
  const link = permalink(input.message, input.threadId);
  const parts: string[] = [];
  const text = visibleText(input.message.content);
  if (text.length > 0) parts.push(text);
  for (const attachment of input.message.attachments) {
    if (isAudio(input.message, attachment)) {
      parts.push(await audioLine(input.message, attachment, input, link));
    } else if (isImage(attachment)) {
      parts.push(await imageLine(input.message, attachment, input, link));
    } else {
      parts.push(`添付: ${attachment.name}\n${link}`);
    }
  }
  if (parts.length === 0) return null;
  parts.push(bridgeMarker(input.message.id));
  return parts.join("\n\n");
}
