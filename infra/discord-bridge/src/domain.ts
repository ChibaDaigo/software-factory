import { BridgeError } from "./errors";

export const BRIDGE_MARKER_PREFIX = "<!-- bridge:discord:";
export const FACTORY_WORK_REPORT = "<!-- factory-work-report -->";
export const FACTORY_BLOCKED_SUMMARY = "<!-- factory-blocked-summary -->";

export const REPO_PATTERN = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;
const SNOWFLAKE_PATTERN = /^\d{1,20}$/;

export type NotifySource = "agent-proposal" | "agent-blocked" | "agent-done" | "report" | "blocked-summary";
export type NotifyStatus = "proposal" | "blocked" | "done" | "production";
export type ThreadStatus = NotifyStatus | "confirmed" | "dismissed" | "reopened";

export interface TagSpec {
  name: string;
  judgement: "方針" | "停止" | "見るだけ" | "本番";
  mention: boolean;
}

export const TAGS: Record<NotifyStatus, TagSpec> = {
  proposal: { name: "方針待ち", judgement: "方針", mention: true },
  blocked: { name: "停止中", judgement: "停止", mention: true },
  done: { name: "完了報告", judgement: "見るだけ", mention: false },
  production: { name: "本番承認", judgement: "本番", mention: true },
};

const THREAD_STATUSES: readonly ThreadStatus[] = [
  "proposal",
  "blocked",
  "done",
  "production",
  "confirmed",
  "dismissed",
  "reopened",
];

export function isThreadStatus(value: string): value is ThreadStatus {
  return THREAD_STATUSES.some((status) => status === value);
}

export function isNotifyStatus(value: ThreadStatus): value is NotifyStatus {
  return value === "proposal" || value === "blocked" || value === "done" || value === "production";
}

export function assertRepo(repo: string): void {
  if (!REPO_PATTERN.test(repo)) throw new BridgeError("リポジトリ名が不正です");
}

export function assertSnowflake(value: string, name: string): void {
  if (!SNOWFLAKE_PATTERN.test(value)) throw new BridgeError(`${name} が不正です`);
}

export function assertIssueNumber(value: number): void {
  if (!Number.isInteger(value) || value <= 0) throw new BridgeError("issue 番号が不正です");
}

export function parseAllowedRepos(raw: string): string[] {
  const repos = raw
    .split(",")
    .map((item) => item.trim())
    .filter((item) => item.length > 0);
  if (repos.length === 0) throw new BridgeError("ALLOWED_REPOS が空です");
  for (const repo of repos) assertRepo(repo);
  return repos;
}

export interface QuietHours {
  start: number;
  end: number;
}

export function parseQuietHours(spec: string): QuietHours {
  const match = /^(\d{2})-(\d{2})$/.exec(spec);
  if (!match) throw new BridgeError("QUIET_HOURS_JST の形式が不正です");
  const startText = match[1];
  const endText = match[2];
  if (startText === undefined || endText === undefined) throw new BridgeError("QUIET_HOURS_JST の形式が不正です");
  const start = Number(startText);
  const end = Number(endText);
  if (!Number.isInteger(start) || !Number.isInteger(end) || start > 23 || end > 23) {
    throw new BridgeError("QUIET_HOURS_JST の時刻が不正です");
  }
  return { start, end };
}

export interface JstParts {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
}

export function jstParts(now: Date): JstParts {
  const shifted = new Date(now.getTime() + 9 * 60 * 60 * 1000);
  return {
    year: shifted.getUTCFullYear(),
    month: shifted.getUTCMonth() + 1,
    day: shifted.getUTCDate(),
    hour: shifted.getUTCHours(),
    minute: shifted.getUTCMinutes(),
  };
}

export function jstDateKey(now: Date): string {
  const parts = jstParts(now);
  const month = String(parts.month).padStart(2, "0");
  const day = String(parts.day).padStart(2, "0");
  return `${parts.year}-${month}-${day}`;
}

export function isQuietHour(now: Date, spec: string): boolean {
  const hours = parseQuietHours(spec);
  const hour = jstParts(now).hour;
  if (hours.start === hours.end) return false;
  if (hours.start < hours.end) return hour >= hours.start && hour < hours.end;
  return hour >= hours.start || hour < hours.end;
}

export function isDigestDue(now: Date): boolean {
  const parts = jstParts(now);
  return parts.hour > 8 || (parts.hour === 8 && parts.minute >= 30);
}

export function clampCodePoints(text: string, max: number): string {
  const chars = [...text];
  if (chars.length <= max) return text;
  return chars.slice(0, max).join("");
}

export function codePointLength(text: string): number {
  return [...text].length;
}

export function summarize(body: string | null): string {
  const source = body === null ? "" : body;
  const stripped = source.replace(/<!--[\s\S]*?-->/g, "");
  const lines = stripped
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
  const preferred = lines.find(
    (line) => line.startsWith("結果:") || line.startsWith("停止理由:") || line.startsWith("判断事項:"),
  );
  let chosen = "";
  if (preferred !== undefined) chosen = preferred;
  else if (lines[0] !== undefined) chosen = lines[0];
  return clampCodePoints(chosen, 140);
}

export function bridgeMarker(id: string): string {
  return `<!-- bridge:discord:${id} -->`;
}

export function commentWithMarker(text: string, id: string): string {
  return `${text}\n\n${bridgeMarker(id)}`;
}

export function encodeCustomId(action: string, repo: string, issueNumber: number): string {
  assertRepo(repo);
  assertIssueNumber(issueNumber);
  const customId = `${action}|${repo}|${issueNumber}`;
  if (customId.length > 100) throw new BridgeError("custom_id が長すぎます");
  return customId;
}

export function decodeCustomId(customId: string): { action: string; repo: string; issueNumber: number } | null {
  const first = customId.indexOf("|");
  const last = customId.lastIndexOf("|");
  if (first <= 0 || last <= first) return null;
  const action = customId.slice(0, first);
  const repo = customId.slice(first + 1, last);
  const rawNumber = customId.slice(last + 1);
  if (!/^\d+$/.test(rawNumber) || !REPO_PATTERN.test(repo)) return null;
  return { action, repo, issueNumber: Number(rawNumber) };
}

export function encodeIssueRef(repo: string, issueNumber: number): string {
  assertRepo(repo);
  assertIssueNumber(issueNumber);
  return `${repo}#${issueNumber}`;
}

export function decodeIssueRef(value: string): { repo: string; issueNumber: number } | null {
  const mark = value.lastIndexOf("#");
  if (mark <= 0) return null;
  const repo = value.slice(0, mark);
  const rawNumber = value.slice(mark + 1);
  if (!/^\d+$/.test(rawNumber) || !REPO_PATTERN.test(repo)) return null;
  return { repo, issueNumber: Number(rawNumber) };
}

export function extractPrLink(repo: string, text: string): string | null {
  assertRepo(repo);
  const pattern = new RegExp(`https://github\\.com/${repo.replace("/", "\\/")}/pull/(\\d+)`);
  const match = pattern.exec(text);
  if (!match) return null;
  const number = match[1];
  if (number === undefined) return null;
  return `https://github.com/${repo}/pull/${number}`;
}

export function extractVisualLink(text: string): string | null {
  const match = /見た目:\s!?\[[^\]]*]\((https:\/\/[^)\s]+)\)/.exec(text);
  if (!match) return null;
  const url = match[1];
  if (url === undefined) return null;
  return url;
}

export function notifyStatusFor(source: NotifySource, baseRef: string | null): NotifyStatus {
  if (baseRef === "main") return "production";
  if (source === "agent-blocked" || source === "blocked-summary") return "blocked";
  if (source === "agent-done" || source === "report") return "done";
  return "proposal";
}

export function mentionContent(status: NotifyStatus, now: Date, quietHours: string, userId: string): string | null {
  if (!TAGS[status].mention) return null;
  if (isQuietHour(now, quietHours)) return null;
  assertSnowflake(userId, "ALLOWED_DISCORD_USER_ID");
  return `<@${userId}>`;
}

export interface LinkButtons {
  pr: string | null;
  visual: string | null;
}

export interface ButtonComponent {
  type: 2;
  style: 1 | 2 | 3 | 4 | 5;
  label: string;
  custom_id?: string;
  url?: string;
}

export interface SelectOption {
  label: string;
  value: string;
  description?: string;
}

export interface SelectComponent {
  type: 3;
  custom_id: string;
  placeholder: string;
  min_values: number;
  max_values: number;
  options: SelectOption[];
}

export interface ComponentRow {
  type: 1;
  components: ButtonComponent[] | SelectComponent[];
}

export interface DiscordEmbed {
  title: string;
  description: string;
  url?: string;
  fields?: Array<{ name: string; value: string }>;
}

function actionButton(
  label: string,
  style: 1 | 2 | 3 | 4,
  action: string,
  repo: string,
  issueNumber: number,
): ButtonComponent {
  return { type: 2, style, label, custom_id: encodeCustomId(action, repo, issueNumber) };
}

function linkButton(label: string, url: string): ButtonComponent {
  return { type: 2, style: 5, label, url };
}

export function decisionComponents(repo: string, issueNumber: number, links: LinkButtons): ComponentRow[] {
  const rows: ComponentRow[] = [
    {
      type: 1,
      components: [
        actionButton("確認済み", 1, "confirm", repo, issueNumber),
        actionButton("採用して着手", 3, "adopt", repo, issueNumber),
        actionButton("見送り", 4, "dismiss", repo, issueNumber),
      ],
    },
    {
      type: 1,
      components: [
        actionButton("このまま進めて", 2, "proceed", repo, issueNumber),
        actionButton("推奨案で着手して", 2, "recommend", repo, issueNumber),
        actionButton("見た目はOK", 2, "looks", repo, issueNumber),
        actionButton("差し戻す", 4, "reject", repo, issueNumber),
      ],
    },
  ];
  const linksRow: ButtonComponent[] = [];
  if (links.pr) linksRow.push(linkButton("PR", links.pr));
  if (links.visual) linksRow.push(linkButton("画面", links.visual));
  if (linksRow.length > 0) rows.push({ type: 1, components: linksRow });
  return rows;
}

export function reopenComponents(repo: string, issueNumber: number): ComponentRow[] {
  return [{ type: 1, components: [actionButton("やっぱり再開", 1, "reopen", repo, issueNumber)] }];
}

export function decisionEmbed(input: {
  repo: string;
  issueNumber: number;
  title: string;
  body: string | null;
  htmlUrl: string;
  status: NotifyStatus;
}): DiscordEmbed {
  const tag = TAGS[input.status];
  return {
    title: clampCodePoints(`${input.repo}#${input.issueNumber} ${input.title}`, 256),
    description: `判断: ${tag.judgement}\n${summarize(input.body)}`,
    url: input.htmlUrl,
  };
}

export function threadTitle(repo: string, issueNumber: number, title: string): string {
  return clampCodePoints(`${repo}#${issueNumber} ${title}`, 100);
}

export function compareSnowflake(left: string, right: string): number {
  if (!/^\d+$/.test(left) || !/^\d+$/.test(right)) throw new BridgeError("message id が不正です");
  const a = BigInt(left);
  const b = BigInt(right);
  if (a < b) return -1;
  if (a > b) return 1;
  return 0;
}

export function dismissalSuffix(reason: string): string {
  return `\n\n---\n見送り: ${reason}\n`;
}

export const QUICK_REPLIES: Record<"proceed" | "recommend" | "looks", string> = {
  proceed: "このまま進めて",
  recommend: "推奨案で着手して",
  looks: "見た目はOK",
};

export function isQuickReply(action: string): action is keyof typeof QUICK_REPLIES {
  return action === "proceed" || action === "recommend" || action === "looks";
}
