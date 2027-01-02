import type { ComponentRow } from "../src/domain";
import type { ForumThreadInput, DiscordClient, DiscordMessage, ThreadMessageInput, ThreadPatch } from "../src/discord";
import { BridgeError, SearchShapeError } from "../src/errors";
import type { CreatedIssue, GitHubClient, GitHubIssue, GitHubPull, SearchItem, SearchResult } from "../src/github";

export interface FakeIssue {
  repo: string;
  number: number;
  title: string;
  body: string | null;
  state: "open" | "closed";
  labels: string[];
  pullRequest: boolean;
  htmlUrl: string;
}

function issueKey(repo: string, number: number): string {
  return `${repo}#${number}`;
}

export class FakeGitHub implements GitHubClient {
  readonly issues = new Map<string, FakeIssue>();
  readonly pulls = new Map<string, GitHubPull>();
  readonly ops: string[] = [];
  readonly comments: Array<{ repo: string; number: number; body: string }> = [];
  readonly labelsAdded: Array<{ repo: string; number: number; label: string }> = [];
  readonly created: Array<{ repo: string; title: string; body: string; labels: string[] }> = [];
  gets = 0;
  failComment = false;
  failListError: Error | null = null;
  searchImpl: (query: string) => Promise<SearchResult> = async () => ({ totalCount: 0, incomplete: false, items: [] });

  seed(issue: FakeIssue): void {
    this.issues.set(issueKey(issue.repo, issue.number), issue);
  }

  private take(repo: string, number: number): FakeIssue {
    const issue = this.issues.get(issueKey(repo, number));
    if (!issue) throw new BridgeError("missing issue");
    return issue;
  }

  async getIssue(repo: string, number: number): Promise<GitHubIssue> {
    this.gets += 1;
    const issue = this.take(repo, number);
    return {
      number: issue.number,
      title: issue.title,
      body: issue.body,
      state: issue.state,
      htmlUrl: issue.htmlUrl,
      labels: [...issue.labels],
      pullRequest: issue.pullRequest,
    };
  }

  async getPull(repo: string, number: number): Promise<GitHubPull> {
    const pull = this.pulls.get(issueKey(repo, number));
    if (!pull) throw new BridgeError("missing pull");
    return pull;
  }

  async addLabel(repo: string, number: number, label: string): Promise<void> {
    this.ops.push(`label:${label}`);
    this.labelsAdded.push({ repo, number, label });
    const issue = this.take(repo, number);
    if (!issue.labels.includes(label)) issue.labels.push(label);
  }

  async closeIssue(repo: string, number: number): Promise<void> {
    this.ops.push("close");
    this.take(repo, number).state = "closed";
  }

  async reopenIssue(repo: string, number: number): Promise<void> {
    this.ops.push("reopen");
    this.take(repo, number).state = "open";
  }

  async comment(repo: string, number: number, body: string): Promise<void> {
    if (this.failComment) throw new BridgeError("comment failed");
    this.ops.push("comment");
    this.comments.push({ repo, number, body });
  }

  async appendBody(repo: string, number: number, suffix: string): Promise<void> {
    this.ops.push("append");
    const issue = this.take(repo, number);
    const current = issue.body === null ? "" : issue.body;
    issue.body = current + suffix;
  }

  async createIssue(repo: string, title: string, body: string, labels: readonly string[]): Promise<CreatedIssue> {
    this.ops.push("create");
    const copied = [...labels];
    this.created.push({ repo, title, body, labels: copied });
    const number = this.issues.size + 1;
    const htmlUrl = `https://github.com/${repo}/issues/${number}`;
    this.seed({ repo, number, title, body, state: "open", labels: copied, pullRequest: false, htmlUrl });
    return { number, htmlUrl };
  }

  async search(query: string): Promise<SearchResult> {
    return this.searchImpl(query);
  }

  async listOpenIssues(repo: string): Promise<GitHubIssue[]> {
    if (this.failListError !== null) throw this.failListError;
    const items: GitHubIssue[] = [];
    for (const entry of this.issues.values()) {
      if (entry.repo === repo && entry.state === "open") {
        items.push({
          number: entry.number,
          title: entry.title,
          body: entry.body,
          state: entry.state,
          htmlUrl: entry.htmlUrl,
          labels: [...entry.labels],
          pullRequest: entry.pullRequest,
        });
      }
    }
    return items;
  }

  async listOpenPullsToBase(repo: string, base: string): Promise<SearchItem[]> {
    if (this.failListError !== null) throw this.failListError;
    const items: SearchItem[] = [];
    for (const entry of this.issues.values()) {
      if (entry.repo === repo && entry.state === "open" && entry.pullRequest) {
        const pull = this.pulls.get(issueKey(repo, entry.number));
        if (pull?.baseRef === base) {
          items.push({ repo, number: entry.number, title: entry.title, htmlUrl: entry.htmlUrl });
        }
      }
    }
    return items;
  }
}

export class FakeDiscord implements DiscordClient {
  readonly created: Array<ForumThreadInput & { forumId: string }> = [];
  readonly posts: Array<ThreadMessageInput & { threadId: string }> = [];
  readonly patches: Array<ThreadPatch & { threadId: string }> = [];
  readonly editedMessages: Array<{ channelId: string; messageId: string; components: unknown }> = [];
  readonly reactions: Array<{ threadId: string; messageId: string; emoji: string }> = [];
  readonly channelMessages: string[] = [];
  readonly originals: Array<Record<string, unknown>> = [];
  listCalls = 0;
  reactionFailures = 0;
  guildId = "999999999999999999";
  listImpl: (threadId: string, after: string | null) => Promise<DiscordMessage[]> = async () => [];
  tags: Record<string, string> = { 方針待ち: "11", 停止中: "12", 完了報告: "13", 本番承認: "14" };
  private nextId = 1000;

  async getForumTagId(_forumId: string, tagName: string): Promise<string> {
    const id = this.tags[tagName];
    if (id === undefined) throw new BridgeError(`missing tag ${tagName}`);
    return id;
  }

  async createThread(forumId: string, input: ForumThreadInput): Promise<{ threadId: string; messageId: string }> {
    this.created.push({ forumId, ...input });
    this.nextId += 1;
    return { threadId: String(this.nextId), messageId: String(this.nextId + 1) };
  }

  async postMessage(threadId: string, input: ThreadMessageInput): Promise<{ messageId: string }> {
    this.posts.push({ threadId, ...input });
    this.nextId += 1;
    return { messageId: String(this.nextId) };
  }

  async postChannelMessage(_channelId: string, content: string): Promise<void> {
    this.channelMessages.push(content);
  }

  async editThread(threadId: string, patch: ThreadPatch): Promise<void> {
    this.patches.push({ threadId, ...patch });
  }

  async editMessage(channelId: string, messageId: string, components: ComponentRow[]): Promise<void> {
    this.editedMessages.push({ channelId, messageId, components });
  }

  async listMessages(threadId: string, after: string | null): Promise<DiscordMessage[]> {
    this.listCalls += 1;
    return this.listImpl(threadId, after);
  }

  async addReaction(threadId: string, messageId: string, emoji: string): Promise<void> {
    this.reactions.push({ threadId, messageId, emoji });
    if (this.reactionFailures > 0) {
      this.reactionFailures -= 1;
      throw new BridgeError("reaction failed");
    }
  }

  async editOriginal(_applicationId: string, _token: string, body: Record<string, unknown>): Promise<void> {
    this.originals.push(body);
  }

  async getChannel(_channelId: string): Promise<{ guildId: string }> {
    return { guildId: this.guildId };
  }
}

export function throwingSearch(): Promise<SearchResult> {
  return Promise.reject(new SearchShapeError());
}
