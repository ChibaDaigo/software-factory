const textEncoder = new TextEncoder();

export function bytesToHex(bytes: Uint8Array): string {
  let hex = "";
  for (const byte of bytes) {
    hex += byte.toString(16).padStart(2, "0");
  }
  return hex;
}

export function hexToBytes(hex: string): Uint8Array | null {
  if (hex.length % 2 !== 0 || !/^[0-9a-fA-F]+$/.test(hex)) return null;
  const bytes = new Uint8Array(hex.length / 2);
  for (let index = 0; index < bytes.length; index += 1) {
    const pair = hex.slice(index * 2, index * 2 + 2);
    bytes[index] = Number.parseInt(pair, 16);
  }
  return bytes;
}

function copyBytes(bytes: Uint8Array): Uint8Array<ArrayBuffer> {
  const copy = new Uint8Array(new ArrayBuffer(bytes.byteLength));
  copy.set(bytes);
  return copy;
}

export async function verifyDiscordSignature(
  publicKeyHex: string,
  signatureHex: string,
  timestamp: string,
  rawBody: string,
): Promise<boolean> {
  const publicKey = hexToBytes(publicKeyHex);
  const signature = hexToBytes(signatureHex);
  if (!publicKey || publicKey.byteLength !== 32 || !signature || signature.byteLength !== 64) return false;
  if (!timestamp) return false;

  const key = await crypto.subtle.importKey("raw", copyBytes(publicKey), { name: "Ed25519" }, false, ["verify"]);
  const message = textEncoder.encode(timestamp + rawBody);
  return crypto.subtle.verify({ name: "Ed25519" }, key, copyBytes(signature), message);
}

export function isFreshDiscordTimestamp(timestamp: string, nowMs: number): boolean {
  if (!/^\d+$/.test(timestamp)) return false;
  const stampMs = Number(timestamp) * 1000;
  if (!Number.isFinite(stampMs)) return false;
  return Math.abs(nowMs - stampMs) <= 5 * 60 * 1000;
}

export async function verifyGitHubSignature(
  secret: string,
  signatureHeader: string | null,
  rawBody: string,
): Promise<boolean> {
  if (!secret || !signatureHeader?.startsWith("sha256=")) return false;
  const provided = hexToBytes(signatureHeader.slice("sha256=".length));
  if (!provided || provided.byteLength !== 32) return false;

  const key = await crypto.subtle.importKey(
    "raw",
    textEncoder.encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["verify"],
  );
  return crypto.subtle.verify("HMAC", key, copyBytes(provided), textEncoder.encode(rawBody));
}
