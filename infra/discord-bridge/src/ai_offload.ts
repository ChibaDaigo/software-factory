import type { BridgeAi } from "./ai";
import { isRecord, readString } from "./record";
import type { SqlDatabase } from "./store";

function readNumber(record: Record<string, unknown>, key: string): number | null {
  const value = record[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export const DAILY_NEURON_CAP = 8500;
export const GEMMA_MODEL = "@cf/google/gemma-4-26b-a4b-it";
export const MAX_PROMPT_CHARS = 12000;
export const DEFAULT_MAX_TOKENS = 2560;
const FALLBACK_NEURONS_PER_CALL = 25;

const textEncoder = new TextEncoder();

function jsonResponse(body: unknown, status: number): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

async function sha256Bytes(value: string): Promise<Uint8Array> {
  const digest = await crypto.subtle.digest("SHA-256", textEncoder.encode(value));
  return new Uint8Array(digest);
}

export async function verifyBearerToken(expected: string, authHeader: string | null): Promise<boolean> {
  if (expected.length === 0 || authHeader === null || !authHeader.startsWith("Bearer ")) return false;
  const provided = authHeader.slice("Bearer ".length);
  if (provided.length === 0) return false;
  const [a, b] = await Promise.all([sha256Bytes(expected), sha256Bytes(provided)]);
  if (a.byteLength !== b.byteLength) return false;
  let diff = 0;
  for (let i = 0; i < a.byteLength; i += 1) {
    const av = a[i];
    const bv = b[i];
    if (av === undefined || bv === undefined) return false;
    diff |= av ^ bv;
  }
  return diff === 0;
}

export function utcDayKey(now: Date): string {
  return now.toISOString().slice(0, 10);
}

function extractTextAndNeurons(result: unknown): { content: string; neurons: number } | null {
  if (typeof result === "string") {
    return { content: result, neurons: FALLBACK_NEURONS_PER_CALL };
  }
  if (!isRecord(result)) return null;

  let neurons = FALLBACK_NEURONS_PER_CALL;
  if (isRecord(result.usage)) {
    const reported = readNumber(result.usage, "neurons");
    if (reported !== null && reported >= 0) neurons = Math.ceil(reported);
  }

  const direct = readString(result, "response");
  if (direct !== null && direct.trim().length > 0) return { content: direct, neurons };

  if (Array.isArray(result.choices) && result.choices.length > 0 && isRecord(result.choices[0])) {
    const first = result.choices[0];
    if (isRecord(first.message)) {
      const content = readString(first.message, "content");
      if (content !== null && content.trim().length > 0) return { content, neurons };
    }
  }
  return null;
}

export interface AiOffloadDeps {
  db: SqlDatabase;
  ai: BridgeAi;
  token: string;
  now: () => Date;
  cap?: number;
}

export async function handleAiOffload(request: Request, deps: AiOffloadDeps): Promise<Response> {
  if (deps.token.length === 0) {
    return jsonResponse({ ok: false, escalation: "neon", reason: "AI_OFFLOAD_TOKEN is not configured" }, 503);
  }
  const authorized = await verifyBearerToken(deps.token, request.headers.get("authorization"));
  if (!authorized) {
    return jsonResponse({ ok: false, error: "unauthorized" }, 401);
  }

  let body: unknown;
  try {
    body = JSON.parse(await request.text());
  } catch {
    return jsonResponse({ ok: false, error: "invalid json" }, 400);
  }
  if (!isRecord(body)) return jsonResponse({ ok: false, error: "invalid payload" }, 400);

  const prompt = readString(body, "prompt");
  if (prompt === null || prompt.trim().length === 0 || prompt.length > MAX_PROMPT_CHARS) {
    return jsonResponse({ ok: false, error: "prompt must be 1..12000 chars" }, 400);
  }
  const system = readString(body, "system") ?? "JSON のみを簡潔な日本語で返してください。";
  const requestedMax = readNumber(body, "max_tokens");
  const maxTokens =
    requestedMax !== null && Number.isInteger(requestedMax) && requestedMax >= 64 && requestedMax <= DEFAULT_MAX_TOKENS
      ? requestedMax
      : DEFAULT_MAX_TOKENS;

  const cap = deps.cap ?? DAILY_NEURON_CAP;
  const now = deps.now();
  const dayKey = utcDayKey(now);
  const currentRow = await deps.db
    .prepare("SELECT neurons_used FROM ai_daily_usage WHERE day_utc = ?")
    .bind(dayKey)
    .first();
  let usedBefore = 0;
  if (currentRow !== null) {
    const parsedUsed = readNumber(currentRow, "neurons_used");
    if (parsedUsed === null) {
      return jsonResponse({ ok: false, escalation: "neon", reason: "corrupt usage ledger row" }, 500);
    }
    usedBefore = parsedUsed;
  }
  if (usedBefore >= cap) {
    return jsonResponse(
      {
        ok: false,
        escalation: "neon",
        reason: "daily neuron budget reached",
        day_utc: dayKey,
        neurons_used: usedBefore,
        cap,
      },
      429,
    );
  }

  const rawResult = await deps.ai.run(GEMMA_MODEL, {
    messages: [
      { role: "system", content: system },
      { role: "user", content: prompt },
    ],
    max_tokens: maxTokens,
  });
  const extracted = extractTextAndNeurons(rawResult);
  if (extracted === null) {
    return jsonResponse({ ok: false, escalation: "neon", reason: "empty or malformed model output" }, 502);
  }

  await deps.db
    .prepare(
      `INSERT INTO ai_daily_usage (day_utc, neurons_used, calls, updated_at)
       VALUES (?, ?, 1, ?)
       ON CONFLICT(day_utc) DO UPDATE SET
         neurons_used = neurons_used + excluded.neurons_used,
         calls = calls + 1,
         updated_at = excluded.updated_at`,
    )
    .bind(dayKey, extracted.neurons, now.toISOString())
    .run();

  return jsonResponse(
    {
      ok: true,
      model: GEMMA_MODEL,
      content: extracted.content,
      day_utc: dayKey,
      delta_neurons: extracted.neurons,
      neurons_used: usedBefore + extracted.neurons,
      cap,
    },
    200,
  );
}
