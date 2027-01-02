import type { AttachmentSummarizer } from "./attachments";
import type { DiscordClient } from "./discord";
import type { GitHubClient } from "./github";
import type { SqlDatabase } from "./store";

export interface WaitUntil {
  waitUntil(promise: Promise<unknown>): void;
}

export interface BridgeDeps {
  db: SqlDatabase;
  github: GitHubClient;
  discord: DiscordClient;
  summarizer: AttachmentSummarizer | null;
  fetchBytes: (url: string) => Promise<Uint8Array>;
  allowedUserId: string;
  forumChannelId: string;
  digestChannelId: string;
  publicKey: string;
  webhookSecret: string;
  allowedRepos: readonly string[];
  quietHours: string;
  now: () => Date;
}
