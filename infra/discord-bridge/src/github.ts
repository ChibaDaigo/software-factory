import { assertIssueNumber, assertRepo } from "./domain";
import { BridgeError, SearchShapeError } from "./errors";
import { isRecord, readString } from "./record";

export interface GitHubIssue {
  number: number;
  title: string;
  body: string | null;
  state: "open" | "closed";
  htmlUrl: string;
  labels: string[];
  pullRequest: boolean;
}

export interface GitHubPull {
  baseRef: string;
}

export interface SearchItem {
  repo: string;
  number: number;
  title: string;
  htmlUrl: string;
}

export interface SearchResult {
  totalCount: number;
  incomplete: boolean;
  items: SearchItem[];
}

export interface CreatedIssue {
  number: number;
  htmlUrl: string;
}

export interface GitHubClient {
  getIssue(repo: string, number: number): Promise<GitHubIssue>;
  getPull(repo: string, number: number): Promise<GitHubPull>;
  addLabel(repo: string, number: number, label: string): Promise<void>;
  closeIssue(repo: string, number: number): Promise<void>;
  reopenIssue(repo: string, number: number): Promise<void>;
  comment(repo: string, number: number, body: string): Promise<void>;
  appendBody(repo: string, number: number, suffix: string): Promise<void>;
  createIssue(repo: string, title: string, body: string, labels: readonly string[]): Promise<CreatedIssue>;
  search(query: string): Promise<SearchResult>;
  listOpenIssues(repo: string): Promise<GitHubIssue[]>;
  listOpenPullsToBase(repo: string, base: string): Promise<SearchItem[]>;
}

function repoPath(repo: string): string {
  assertRepo(repo);
  const slash = repo.indexOf("/");
  const owner = repo.slice(0, slash);
  const name = repo.slice(slash + 1);
  return `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(name)}`;
}

function issuePath(repo: string, number: number): string {
  assertIssueNumber(number);
  return `${repoPath(repo)}/issues/${number}`;
}

async function githubRequest(
  token: string,
  path: string,
  method: string,
  body: unknown,
  allowedStatuses: readonly number[],
): Promise<unknown> {
  const headers = new Headers();
  headers.set("Authorization", `Bearer ${token}`);
  headers.set("Accept", "application/vnd.github+json");
  headers.set("X-GitHub-Api-Version", "2022-11-28");
  headers.set("User-Agent", "software-factory-discord-bridge");
  const init: RequestInit = { method, headers };
  if (body !== null) {
    headers.set("Content-Type", "application/json");
    init.body = JSON.stringify(body);
  }
  const response = await fetch(`https://api.github.com${path}`, init);
  if (allowedStatuses.some((status) => status === response.status)) return null;
  const text = await response.text();
  if (!response.ok) throw new BridgeError(`GitHub API ${response.status} ${path}`);
  if (text.length === 0) return null;
  const parsed: unknown = JSON.parse(text);
  return parsed;
}

function readLabels(value: unknown): string[] {
  if (!Array.isArray(value)) throw new BridgeError("GitHub labels が不正です");
  const names: string[] = [];
  for (const label of value) {
    if (typeof label === "string") {
      names.push(label);
      continue;
    }
    if (!isRecord(label)) throw new BridgeError("GitHub labels が不正です");
    const name = readString(label, "name");
    if (name === null) throw new BridgeError("GitHub labels が不正です");
    names.push(name);
  }
  return names;
}

export function parseIssue(value: unknown): GitHubIssue {
  if (!isRecord(value)) throw new BridgeError("GitHub issue が不正です");
  if (typeof value.number !== "number") throw new BridgeError("GitHub issue 番号が不正です");
  assertIssueNumber(value.number);
  const title = readString(value, "title");
  const htmlUrl = readString(value, "html_url");
  if (title === null || htmlUrl === null) throw new BridgeError("GitHub issue が不正です");
  if (value.state !== "open" && value.state !== "closed") throw new BridgeError("GitHub issue の state が不正です");
  if (value.body !== null && typeof value.body !== "string" && value.body !== undefined) {
    throw new BridgeError("GitHub issue の body が不正です");
  }
  const body = typeof value.body === "string" ? value.body : null;
  const pull = value.pull_request;
  const pullRequest = pull !== undefined && pull !== null;
  if (pullRequest && !isRecord(pull)) throw new BridgeError("GitHub pull_request が不正です");
  return {
    number: value.number,
    title,
    body,
    state: value.state,
    htmlUrl,
    labels: readLabels(value.labels),
    pullRequest,
  };
}

export function parsePull(value: unknown): GitHubPull {
  if (!isRecord(value) || !isRecord(value.base)) throw new BridgeError("GitHub pull が不正です");
  const baseRef = readString(value.base, "ref");
  if (baseRef === null) throw new BridgeError("GitHub pull の base が不正です");
  return { baseRef };
}

export function parseSearch(value: unknown): SearchResult {
  if (!isRecord(value) || typeof value.total_count !== "number" || typeof value.incomplete_results !== "boolean") {
    throw new SearchShapeError();
  }
  if (!Array.isArray(value.items)) throw new SearchShapeError();
  const items: SearchItem[] = [];
  for (const item of value.items) {
    if (!isRecord(item)) throw new SearchShapeError();
    const title = readString(item, "title");
    const htmlUrl = readString(item, "html_url");
    if (title === null || htmlUrl === null || typeof item.number !== "number") throw new SearchShapeError();
    const match = /^https:\/\/github\.com\/([^/\s]+)\/([^/\s]+)\/(?:issues|pull)\/(\d+)$/.exec(htmlUrl);
    if (!match) throw new SearchShapeError();
    const owner = match[1];
    const name = match[2];
    const rawNumber = match[3];
    if (owner === undefined || name === undefined || rawNumber === undefined) throw new SearchShapeError();
    items.push({ repo: `${owner}/${name}`, number: Number(rawNumber), title, htmlUrl });
  }
  return { totalCount: value.total_count, incomplete: value.incomplete_results, items };
}

export function createGitHubClient(token: string): GitHubClient {
  if (token.length === 0) throw new BridgeError("GITHUB_TOKEN が未設定です");
  return {
    async getIssue(repo: string, number: number): Promise<GitHubIssue> {
      return parseIssue(await githubRequest(token, issuePath(repo, number), "GET", null, []));
    },
    async getPull(repo: string, number: number): Promise<GitHubPull> {
      assertIssueNumber(number);
      return parsePull(await githubRequest(token, `${repoPath(repo)}/pulls/${number}`, "GET", null, []));
    },
    async addLabel(repo: string, number: number, label: string): Promise<void> {
      await githubRequest(token, `${issuePath(repo, number)}/labels`, "POST", { labels: [label] }, [422]);
    },
    async closeIssue(repo: string, number: number): Promise<void> {
      await githubRequest(token, issuePath(repo, number), "PATCH", { state: "closed" }, []);
    },
    async reopenIssue(repo: string, number: number): Promise<void> {
      await githubRequest(token, issuePath(repo, number), "PATCH", { state: "open" }, []);
    },
    async comment(repo: string, number: number, body: string): Promise<void> {
      await githubRequest(token, `${issuePath(repo, number)}/comments`, "POST", { body }, []);
    },
    async appendBody(repo: string, number: number, suffix: string): Promise<void> {
      const issue = parseIssue(await githubRequest(token, issuePath(repo, number), "GET", null, []));
      const current = issue.body === null ? "" : issue.body;
      await githubRequest(token, issuePath(repo, number), "PATCH", { body: current + suffix }, []);
    },
    async createIssue(repo: string, title: string, body: string, labels: readonly string[]): Promise<CreatedIssue> {
      const created = parseIssue(
        await githubRequest(token, `${repoPath(repo)}/issues`, "POST", { title, body, labels: [...labels] }, []),
      );
      return { number: created.number, htmlUrl: created.htmlUrl };
    },
    async search(query: string): Promise<SearchResult> {
      const path = `/search/issues?per_page=20&q=${encodeURIComponent(query)}`;
      return parseSearch(await githubRequest(token, path, "GET", null, []));
    },
    async listOpenIssues(repo: string): Promise<GitHubIssue[]> {
      const raw = await githubRequest(token, `${repoPath(repo)}/issues?state=open&per_page=100`, "GET", null, []);
      if (!Array.isArray(raw)) throw new BridgeError("GitHub issues 一覧が不正です");
      return raw.map((item) => parseIssue(item));
    },
    async listOpenPullsToBase(repo: string, base: string): Promise<SearchItem[]> {
      const raw = await githubRequest(
        token,
        `${repoPath(repo)}/pulls?state=open&base=${encodeURIComponent(base)}&per_page=100`,
        "GET",
        null,
        [],
      );
      if (!Array.isArray(raw)) throw new BridgeError("GitHub pulls 一覧が不正です");
      const items: SearchItem[] = [];
      for (const item of raw) {
        if (!isRecord(item) || typeof item.number !== "number") throw new BridgeError("GitHub pull 一覧要素が不正です");
        const title = readString(item, "title");
        const htmlUrl = readString(item, "html_url");
        if (title === null || htmlUrl === null) throw new BridgeError("GitHub pull 一覧要素が不正です");
        items.push({ repo, number: item.number, title, htmlUrl });
      }
      return items;
    },
  };
}
