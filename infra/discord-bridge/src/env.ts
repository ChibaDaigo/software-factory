export {};

declare global {
  interface BridgeAi {
    run(model: string, input: Record<string, unknown>): Promise<unknown>;
  }

  interface Env {
    GITHUB_TOKEN: string;
    GITHUB_WEBHOOK_SECRET: string;
    DISCORD_BOT_TOKEN: string;
    AI?: BridgeAi;
  }
}
