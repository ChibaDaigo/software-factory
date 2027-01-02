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

export function summarizerFromAi(ai: BridgeAi): AttachmentSummarizer {
  return {
    async transcribe(bytes: Uint8Array, contentType: string): Promise<string> {
      return textFromAi(await ai.run(WHISPER, { audio: bytes, contentType }));
    },
    async describeImage(bytes: Uint8Array, contentType: string): Promise<string> {
      return textFromAi(
        await ai.run(VISION, {
          image: bytes,
          prompt: "画面の要点を日本語で1文にしてください。",
          contentType,
        }),
      );
    },
  };
}
