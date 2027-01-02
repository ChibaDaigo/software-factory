export class BridgeError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "BridgeError";
  }
}

export class SearchShapeError extends BridgeError {
  constructor() {
    super("GitHub 検索の応答が不正です");
    this.name = "SearchShapeError";
  }
}
