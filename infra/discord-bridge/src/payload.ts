import {
  BRIDGE_MARKER_PREFIX,
  FACTORY_BLOCKED_SUMMARY,
  FACTORY_WORK_REPORT,
  REPO_PATTERN,
  type NotifySource,
} from "./domain";
import { isRecord, readString } from "./record";

export type { NotifySource };

export interface GitHubSnapshot {
  number: number;
  title: string;
  body: string | null;
  state: "open" | "closed";
  htmlUrl: string;
  labels: string[];
  pullRequest: boolean;
  baseRef: string | null;
}

export type GitHubNotification =
  | { kind: "malformed" }
  | { kind: "ignore" }
  | { kind: "notify"; repo: string; snapshot: GitHubSnapshot; source: NotifySource }
  | { kind: "archive"; repo: string; number: number; reason: "closed" | "confirmed" }
  | { kind: "reopen"; repo: string; number: number };

export interface CommandInteraction {
  kind: "command";
  id: string;
  userId: string | null;
  applicationId: string | null;
  token: string | null;
  commandName: string;
  subcommand: string;
  options: Record<string, string>;
}

export interface ComponentInteraction {
  kind: "component";
  id: string;
  userId: string | null;
  applicationId: string | null;
  token: string | null;
  customId: string;
  values: string[];
  channelId: string | null;
  messageId: string | null;
  fields: Record<string, string> | null;
}

export interface ModalInteraction {
  kind: "modal";
  id: string;
  userId: string | null;
  applicationId: string | null;
  token: string | null;
  customId: string;
  reason: string | null;
  channelId: string | null;
}

export interface AutocompleteInteraction {
  kind: "autocomplete";
  userId: string | null;
  commandName: string;
  focused: string | null;
}

export type ParsedDiscord =
  | { kind: "ping" }
  | { kind: "malformed" }
  | AutocompleteInteraction
  | CommandInteraction
  | ComponentInteraction
  | ModalInteraction;

function readLabels(value: unknown): string[] | null {
  if (!Array.isArray(value)) return null;
  const names: string[] = [];
  for (const label of value) {
    if (typeof label === "string") {
      names.push(label);
      continue;
    }
    if (!isRecord(label)) return null;
    const name = readString(label, "name");
    if (name === null) return null;
    names.push(name);
  }
  return names;
}

function readSnapshot(value: unknown, pullRequestEvent: boolean): GitHubSnapshot | null {
  if (!isRecord(value) || typeof value.number !== "number" || !Number.isInteger(value.number) || value.number <= 0) {
    return null;
  }
  const title = readString(value, "title");
  const htmlUrl = readString(value, "html_url");
  const labels = readLabels(value.labels);
  if (title === null || htmlUrl === null || labels === null) return null;
  if (value.state !== "open" && value.state !== "closed") return null;
  if (value.body !== null && value.body !== undefined && typeof value.body !== "string") return null;
  const pull = value.pull_request;
  if (pull !== undefined && pull !== null && !isRecord(pull)) return null;
  let baseRef: string | null = null;
  if (pullRequestEvent) {
    if (!isRecord(value.base)) return null;
    baseRef = readString(value.base, "ref");
    if (baseRef === null) return null;
  }
  return {
    number: value.number,
    title,
    body: typeof value.body === "string" ? value.body : null,
    state: value.state,
    htmlUrl,
    labels,
    pullRequest: pullRequestEvent || (pull !== undefined && pull !== null),
    baseRef,
  };
}

function readRepo(payload: Record<string, unknown>): string | null {
  if (!isRecord(payload.repository)) return null;
  const repo = readString(payload.repository, "full_name");
  if (repo === null || !REPO_PATTERN.test(repo)) return null;
  return repo;
}

function handledAction(eventName: string, action: string): boolean {
  if (eventName === "issue_comment") return action === "created";
  return action === "labeled" || action === "closed" || action === "reopened";
}

export function parseGitHubEvent(eventName: string, payload: unknown): GitHubNotification {
  if (eventName !== "issues" && eventName !== "issue_comment" && eventName !== "pull_request") return { kind: "ignore" };
  if (!isRecord(payload)) return { kind: "malformed" };
  const action = readString(payload, "action");
  if (action === null) return { kind: "malformed" };
  if (!handledAction(eventName, action)) return { kind: "ignore" };
  const repo = readRepo(payload);
  if (repo === null) return { kind: "malformed" };

  if (eventName === "issue_comment") {
    if (!isRecord(payload.comment)) return { kind: "malformed" };
    const body = readString(payload.comment, "body");
    const snapshot = readSnapshot(payload.issue, false);
    if (body === null || snapshot === null) return { kind: "malformed" };
    if (body.includes(BRIDGE_MARKER_PREFIX)) return { kind: "ignore" };
    const report = body.includes(FACTORY_WORK_REPORT);
    const blocked = body.includes(FACTORY_BLOCKED_SUMMARY);
    if (report === blocked) return { kind: "ignore" };
    return { kind: "notify", repo, snapshot: { ...snapshot, body }, source: report ? "report" : "blocked-summary" };
  }

  const snapshot = readSnapshot(eventName === "pull_request" ? payload.pull_request : payload.issue, eventName === "pull_request");
  if (snapshot === null) return { kind: "malformed" };
  if (action === "closed") return { kind: "archive", repo, number: snapshot.number, reason: "closed" };
  if (action === "reopened") return { kind: "reopen", repo, number: snapshot.number };
  if (!isRecord(payload.label)) return { kind: "malformed" };
  const label = readString(payload.label, "name");
  if (label === null) return { kind: "malformed" };
  if (label === "owner-confirmed") return { kind: "archive", repo, number: snapshot.number, reason: "confirmed" };
  if (label === "agent-proposal" || label === "agent-blocked" || label === "agent-done") {
    return { kind: "notify", repo, snapshot, source: label };
  }
  return { kind: "ignore" };
}

function discordUserId(payload: Record<string, unknown>): string | null {
  if (isRecord(payload.member) && isRecord(payload.member.user)) {
    const id = readString(payload.member.user, "id");
    if (id !== null) return id;
  }
  if (isRecord(payload.user)) return readString(payload.user, "id");
  return null;
}

function stringOptions(value: unknown): Record<string, string> {
  const options: Record<string, string> = {};
  if (!Array.isArray(value)) return options;
  for (const option of value) {
    if (!isRecord(option)) continue;
    const name = readString(option, "name");
    if (name !== null && typeof option.value === "string") options[name] = option.value;
  }
  return options;
}

function focusedRepo(value: unknown): string | null {
  if (!Array.isArray(value)) return null;
  for (const option of value) {
    if (!isRecord(option)) continue;
    if (option.name === "repo" && option.focused === true) {
      return typeof option.value === "string" ? option.value : "";
    }
    const nested = focusedRepo(option.options);
    if (nested !== null) return nested;
  }
  return null;
}

function embedFields(message: unknown): Record<string, string> | null {
  if (!isRecord(message) || !Array.isArray(message.embeds) || message.embeds.length === 0) return null;
  const embed = message.embeds[0];
  if (!isRecord(embed) || !Array.isArray(embed.fields)) return null;
  const fields: Record<string, string> = {};
  for (const field of embed.fields) {
    if (!isRecord(field)) return null;
    const name = readString(field, "name");
    const fieldValue = readString(field, "value");
    if (name === null || fieldValue === null) return null;
    fields[name] = fieldValue;
  }
  return fields;
}

function readReason(data: Record<string, unknown>): string | null {
  if (!Array.isArray(data.components)) return null;
  for (const row of data.components) {
    if (!isRecord(row) || !Array.isArray(row.components)) continue;
    for (const field of row.components) {
      if (!isRecord(field)) continue;
      if (field.custom_id === "reason" && typeof field.value === "string") return field.value;
    }
  }
  return null;
}

export function parseDiscordInteraction(payload: unknown): ParsedDiscord {
  if (!isRecord(payload) || typeof payload.type !== "number") return { kind: "malformed" };
  if (payload.type === 1) return { kind: "ping" };
  const userId = discordUserId(payload);
  const applicationId = readString(payload, "application_id");
  const token = readString(payload, "token");
  if (payload.type === 4) {
    if (!isRecord(payload.data)) return { kind: "malformed" };
    const commandName = readString(payload.data, "name");
    if (commandName === null) return { kind: "malformed" };
    return { kind: "autocomplete", userId, commandName, focused: focusedRepo(payload.data.options) };
  }
  const id = readString(payload, "id");
  if (id === null) return { kind: "malformed" };
  if (payload.type === 2) {
    if (!isRecord(payload.data)) return { kind: "malformed" };
    const commandName = readString(payload.data, "name");
    if (commandName === null) return { kind: "malformed" };
    const options = Array.isArray(payload.data.options) ? payload.data.options : [];
    const sub = options[0];
    if (!isRecord(sub)) {
      return { kind: "command", id, userId, applicationId, token, commandName, subcommand: "", options: {} };
    }
    const name = readString(sub, "name");
    return {
      kind: "command",
      id,
      userId,
      applicationId,
      token,
      commandName,
      subcommand: name === null ? "" : name,
      options: stringOptions(sub.options),
    };
  }
  if (payload.type === 3) {
    if (!isRecord(payload.data)) return { kind: "malformed" };
    const customId = readString(payload.data, "custom_id");
    if (customId === null) return { kind: "malformed" };
    const values: string[] = [];
    if (Array.isArray(payload.data.values)) {
      for (const value of payload.data.values) {
        if (typeof value !== "string") return { kind: "malformed" };
        values.push(value);
      }
    }
    const channelId = readString(payload, "channel_id");
    const messageId = isRecord(payload.message) ? readString(payload.message, "id") : null;
    return {
      kind: "component",
      id,
      userId,
      applicationId,
      token,
      customId,
      values,
      channelId,
      messageId,
      fields: embedFields(payload.message),
    };
  }
  if (payload.type === 5) {
    if (!isRecord(payload.data)) return { kind: "malformed" };
    const customId = readString(payload.data, "custom_id");
    if (customId === null) return { kind: "malformed" };
    return {
      kind: "modal",
      id,
      userId,
      applicationId,
      token,
      customId,
      reason: readReason(payload.data),
      channelId: readString(payload, "channel_id"),
    };
  }
  return { kind: "malformed" };
}
