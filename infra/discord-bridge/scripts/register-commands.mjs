const token = process.env.DISCORD_BOT_TOKEN;
const applicationId = process.env.DISCORD_APPLICATION_ID;

if (!token || !applicationId) {
  console.error("DISCORD_BOT_TOKEN と DISCORD_APPLICATION_ID を環境変数で渡してください。");
  process.exit(1);
}

const command = {
  name: "factory",
  description: "Software Factory の判断を扱う",
  options: [
    { type: 1, name: "inbox", description: "未対応のスレッドを開く" },
    { type: 1, name: "status", description: "方針・停止・作業中の件数" },
    { type: 1, name: "help", description: "使い方とボタンの意味を表示" },
    {
      type: 1,
      name: "new",
      description: "Issue の下書きを作る",
      options: [
        { type: 3, name: "repo", description: "許可したリポジトリ", required: true, autocomplete: true },
        { type: 3, name: "title", description: "タイトル（200字まで）", required: true },
        { type: 3, name: "body", description: "本文（1000字まで）", required: true },
      ],
    },
  ],
};

const response = await fetch(`https://discord.com/api/v10/applications/${applicationId}/commands`, {
  method: "PUT",
  headers: {
    Authorization: `Bot ${token}`,
    "Content-Type": "application/json",
  },
  body: JSON.stringify([command]),
});

if (!response.ok) {
  const detail = await response.text();
  console.error(`Discord API ${response.status}`);
  console.error(detail.slice(0, 500));
  process.exit(1);
}

console.log("/factory を登録しました。");
