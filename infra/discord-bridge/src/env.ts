export {};

declare global {
  interface BridgeAi {
    run(model: string, input: Record<string, unknown>): Promise<unknown>;
  }

  interface Env {
    GITHUB_TOKEN: string;
    GITHUB_WEBHOOK_SECRET: string;
    DISCORD_BOT_TOKEN: string;
    ALLOWED_DISCORD_USER_ID: string;
    DISCORD_FORUM_CHANNEL_ID: string;
    DISCORD_DIGEST_CHANNEL_ID: string;
    DISCORD_PUBLIC_KEY: string;
    ALLOWED_REPOS: string;
    AI?: BridgeAi;
  }
}
