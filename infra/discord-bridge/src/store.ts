import { BridgeError } from "./errors";
import { isThreadStatus, type ThreadStatus } from "./domain";

export type SqlValue = string | number | null;

export interface SqlStatement {
  bind(...values: SqlValue[]): SqlStatement;
  first(): Promise<Record<string, unknown> | null>;
  all(): Promise<{ results: Array<Record<string, unknown>> }>;
  run(): Promise<{ meta: { changes: number } }>;
}

export interface SqlDatabase {
  prepare(sql: string): SqlStatement;
}

export class D1SqlDatabase implements SqlDatabase {
  constructor(private readonly database: D1Database) {}

  prepare(sql: string): SqlStatement {
    return new D1SqlStatement(this.database.prepare(sql));
  }
}

class D1SqlStatement implements SqlStatement {
  constructor(private readonly statement: D1PreparedStatement) {}

  bind(...values: SqlValue[]): SqlStatement {
    return new D1SqlStatement(this.statement.bind(...values));
  }

  async first(): Promise<Record<string, unknown> | null> {
    return this.statement.first();
  }

  async all(): Promise<{ results: Array<Record<string, unknown>> }> {
    const result = await this.statement.all();
    return { results: result.results };
  }

  async run(): Promise<{ meta: { changes: number } }> {
    const result = await this.statement.run();
    const changes = result.meta.changes;
    if (typeof changes !== "number") throw new BridgeError("D1 の changes が不正です");
    return { meta: { changes } };
  }
}

export type ClaimResult = "work" | "reaction" | "duplicate";

export interface IssueThread {
  repo: string;
  issueNumber: number;
  threadId: string;
  lastSyncedMessageId: string | null;
  status: ThreadStatus;
  archived: boolean;
  updatedAt: string;
}

const STALE_MS = 5 * 60 * 1000;

async function changesOf(statement: SqlStatement): Promise<number> {
  const result = await statement.run();
  if (!Number.isFinite(result.meta.changes)) throw new BridgeError("D1 の changes が不正です");
  return result.meta.changes;
}

function requiredString(row: Record<string, unknown>, key: string): string {
  const value = row[key];
  if (typeof value !== "string" || value.length === 0) throw new BridgeError(`issue_threads.${key} が不正です`);
  return value;
}

function parseThread(row: Record<string, unknown>): IssueThread {
  const repo = requiredString(row, "repo");
  const threadId = requiredString(row, "thread_id");
  const updatedAt = requiredString(row, "updated_at");
  const statusText = requiredString(row, "status");
  if (!isThreadStatus(statusText)) throw new BridgeError("issue_threads.status が不正です");
  if (typeof row.issue_number !== "number" || !Number.isInteger(row.issue_number)) {
    throw new BridgeError("issue_threads.issue_number が不正です");
  }
  if (row.archived !== 0 && row.archived !== 1) throw new BridgeError("issue_threads.archived が不正です");
  const cursor = row.last_synced_message_id;
  if (cursor !== null && typeof cursor !== "string") throw new BridgeError("issue_threads.last_synced_message_id が不正です");
  return {
    repo,
    issueNumber: row.issue_number,
    threadId,
    lastSyncedMessageId: cursor,
    status: statusText,
    archived: row.archived === 1,
    updatedAt,
  };
}

export async function claimEvent(db: SqlDatabase, eventKey: string, source: string, now: Date): Promise<ClaimResult> {
  const createdAt = now.toISOString();
  const staleBefore = new Date(now.getTime() - STALE_MS).toISOString();
  const changes = await changesOf(
    db
      .prepare(
        `INSERT INTO processed_events (event_key, source, status, created_at)
         VALUES (?, ?, 'pending', ?)
         ON CONFLICT(event_key) DO UPDATE SET
           status = 'pending',
           source = excluded.source,
           created_at = excluded.created_at
         WHERE processed_events.status = 'failed'
            OR (processed_events.status = 'pending' AND processed_events.created_at <= ?)`,
      )
      .bind(eventKey, source, createdAt, staleBefore),
  );
  if (changes === 1) return "work";
  if (changes !== 0) throw new BridgeError("processed_events の changes が不正です");
  const row = await db.prepare("SELECT status FROM processed_events WHERE event_key = ?").bind(eventKey).first();
  if (!row || typeof row.status !== "string") throw new BridgeError("processed_events が見つかりません");
  if (row.status === "commented") return "reaction";
  return "duplicate";
}

export async function completeEvent(db: SqlDatabase, eventKey: string): Promise<void> {
  const changes = await changesOf(
    db
      .prepare("UPDATE processed_events SET status = 'done' WHERE event_key = ? AND status IN ('pending', 'commented')")
      .bind(eventKey),
  );
  if (changes !== 1) throw new BridgeError("processed_events を完了できません");
}

export async function markCommented(db: SqlDatabase, eventKey: string): Promise<void> {
  const changes = await changesOf(
    db.prepare("UPDATE processed_events SET status = 'commented' WHERE event_key = ? AND status = 'pending'").bind(eventKey),
  );
  if (changes !== 1) throw new BridgeError("processed_events を commented にできません");
}

export async function failEvent(db: SqlDatabase, eventKey: string): Promise<void> {
  const changes = await changesOf(
    db.prepare("UPDATE processed_events SET status = 'failed' WHERE event_key = ? AND status = 'pending'").bind(eventKey),
  );
  if (changes !== 1) throw new BridgeError("processed_events を failed にできません");
}

export async function acquireLease(
  db: SqlDatabase,
  name: string,
  ownerId: string,
  expiresAt: number,
  nowMs: number,
): Promise<boolean> {
  const changes = await changesOf(
    db
      .prepare(
        `INSERT INTO cron_leases (lease_name, owner_id, expires_at)
         VALUES (?, ?, ?)
         ON CONFLICT(lease_name) DO UPDATE SET
           owner_id = excluded.owner_id,
           expires_at = excluded.expires_at
         WHERE cron_leases.expires_at <= ?`,
      )
      .bind(name, ownerId, expiresAt, nowMs),
  );
  if (changes === 1) return true;
  if (changes === 0) return false;
  throw new BridgeError("cron_leases の changes が不正です");
}

export async function releaseLease(db: SqlDatabase, name: string, ownerId: string): Promise<void> {
  await db.prepare("DELETE FROM cron_leases WHERE lease_name = ? AND owner_id = ?").bind(name, ownerId).run();
}

export async function findThread(db: SqlDatabase, repo: string, issueNumber: number): Promise<IssueThread | null> {
  const row = await db
    .prepare(
      `SELECT repo, issue_number, thread_id, last_synced_message_id, status, archived, updated_at
       FROM issue_threads WHERE repo = ? AND issue_number = ?`,
    )
    .bind(repo, issueNumber)
    .first();
  if (!row) return null;
  return parseThread(row);
}

export async function insertThread(db: SqlDatabase, thread: IssueThread): Promise<void> {
  const changes = await changesOf(
    db
      .prepare(
        `INSERT INTO issue_threads
           (repo, issue_number, thread_id, last_synced_message_id, status, archived, updated_at)
         VALUES (?, ?, ?, ?, ?, ?, ?)`,
      )
      .bind(
        thread.repo,
        thread.issueNumber,
        thread.threadId,
        thread.lastSyncedMessageId,
        thread.status,
        thread.archived ? 1 : 0,
        thread.updatedAt,
      ),
  );
  if (changes !== 1) throw new BridgeError("issue_threads に追加できません");
}

export async function updateThreadState(
  db: SqlDatabase,
  repo: string,
  issueNumber: number,
  status: ThreadStatus,
  archived: boolean,
  updatedAt: string,
): Promise<void> {
  const changes = await changesOf(
    db
      .prepare(
        `UPDATE issue_threads SET status = ?, archived = ?, updated_at = ? WHERE repo = ? AND issue_number = ?`,
      )
      .bind(status, archived ? 1 : 0, updatedAt, repo, issueNumber),
  );
  if (changes !== 1) throw new BridgeError("issue_threads を更新できません");
}

export async function updateCursor(
  db: SqlDatabase,
  repo: string,
  issueNumber: number,
  messageId: string,
  updatedAt: string,
): Promise<void> {
  const changes = await changesOf(
    db
      .prepare(
        `UPDATE issue_threads SET last_synced_message_id = ?, updated_at = ? WHERE repo = ? AND issue_number = ?`,
      )
      .bind(messageId, updatedAt, repo, issueNumber),
  );
  if (changes !== 1) throw new BridgeError("同期カーソルを更新できません");
}

const THREAD_COLUMNS = `repo, issue_number, thread_id, last_synced_message_id, status, archived, updated_at`;

export async function listOpenThreads(db: SqlDatabase): Promise<IssueThread[]> {
  const result = await db
    .prepare(`SELECT ${THREAD_COLUMNS} FROM issue_threads WHERE archived = 0 ORDER BY updated_at ASC`)
    .all();
  return result.results.map((row) => parseThread(row));
}

export async function listThreads(db: SqlDatabase): Promise<IssueThread[]> {
  const result = await db.prepare(`SELECT ${THREAD_COLUMNS} FROM issue_threads ORDER BY updated_at ASC`).all();
  return result.results.map((row) => parseThread(row));
}
