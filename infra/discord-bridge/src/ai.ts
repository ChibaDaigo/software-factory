import type { AttachmentSummarizer } from "./attachments";
import { BridgeError } from "./errors";
import { isRecord, readString } from "./record";

const WHISPER = "@cf/openai/whisper-large-v3-turbo";
const VISION = "@cf/meta/llama-3.2-11b-vision-instruct";

function textFromAi(result: unknown): string {
  if (typeof result === "string") return result;
  if (!isRecord(result)) throw new BridgeError("AI の応答が不正です");
  const text = readString(result, "text");
  if (text !== null) return text;
  const response = readString(result, "response");
  if (response !== null) return response;
  throw new BridgeError("AI の応答が不正です");
}

export interface BridgeAi {
  run(model: string, input: Record<string, unknown>): Promise<unknown>;
}

function bytesToBase64(bytes: Uint8Array): string {
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

export function summarizerFromAi(ai: BridgeAi): AttachmentSummarizer {
  return {
    async transcribe(bytes: Uint8Array, _contentType: string): Promise<string> {
      return textFromAi(await ai.run(WHISPER, { audio: bytesToBase64(bytes) }));
    },
    async describeImage(bytes: Uint8Array, _contentType: string): Promise<string> {
      return textFromAi(
        await ai.run(VISION, {
          image: Array.from(bytes),
          prompt: "画面の要点を日本語で1文にしてください。",
        }),
      );
    },
  };
}
