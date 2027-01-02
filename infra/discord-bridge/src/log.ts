export function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message;
  return "unknown error";
}

export function logInfo(message: string, fields: Record<string, string | number | boolean | null>): void {
  console.log(JSON.stringify({ level: "info", message, ...fields }));
}

export function logError(message: string, fields: Record<string, string | number | boolean | null>): void {
  console.error(JSON.stringify({ level: "error", message, ...fields }));
}
