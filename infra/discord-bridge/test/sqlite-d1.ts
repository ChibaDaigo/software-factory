import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import type { SqlDatabase, SqlStatement, SqlValue } from "../src/store";

class SqliteStatement implements SqlStatement {
  constructor(
    private readonly database: DatabaseSync,
    private readonly sql: string,
    private readonly values: SqlValue[],
  ) {}

  bind(...values: SqlValue[]): SqlStatement {
    return new SqliteStatement(this.database, this.sql, values);
  }

  async first(): Promise<Record<string, unknown> | null> {
    const row = this.database.prepare(this.sql).get(...this.values);
    if (row === undefined) return null;
    return row;
  }

  async all(): Promise<{ results: Array<Record<string, unknown>> }> {
    return { results: this.database.prepare(this.sql).all(...this.values) };
  }

  async run(): Promise<{ meta: { changes: number } }> {
    const result = this.database.prepare(this.sql).run(...this.values);
    const changes = typeof result.changes === "bigint" ? Number(result.changes) : result.changes;
    if (typeof changes !== "number") throw new Error("sqlite changes");
    return { meta: { changes } };
  }
}

class SqliteDatabase implements SqlDatabase {
  constructor(private readonly database: DatabaseSync) {}

  prepare(sql: string): SqlStatement {
    return new SqliteStatement(this.database, sql, []);
  }
}

export function openTestDb(): SqlDatabase {
  const database = new DatabaseSync(":memory:");
  database.exec(readFileSync(new URL("../migrations/0001_init.sql", import.meta.url), "utf8"));
  database.exec(readFileSync(new URL("../migrations/0002_ai_offload.sql", import.meta.url), "utf8"));
  return new SqliteDatabase(database);
}
