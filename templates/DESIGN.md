---
version: "alpha"
name: "Project Design System Template"
description: "Google Labs DESIGN.md (Apache-2.0) に準拠したコーディングエージェント向けデザイン正本テンプレート"
colors:
  primary: "#1A1C1E"
  secondary: "#6C7278"
  tertiary: "#B8422E"
  neutral: "#F7F5F2"
typography:
  h1:
    fontFamily: "system-ui, -apple-system, sans-serif"
    fontSize: "2rem"
  body-md:
    fontFamily: "system-ui, -apple-system, sans-serif"
    fontSize: "1rem"
  label-caps:
    fontFamily: "ui-monospace, SFMono-Regular, monospace"
    fontSize: "0.75rem"
rounded:
  sm: "4px"
  md: "8px"
spacing:
  sm: "8px"
  md: "16px"
---

# DESIGN.md テンプレート

出典は Google Labs `google-labs-code/design.md`（Apache-2.0）の仕様に基づく。
新規プロダクト立ち上げ時や既存プロダクトの視覚規約固定時に、ルートまたは `docs/DESIGN.md` へ配置してコーディングエージェントへ一貫したトークンと意図を伝える。

## Overview

プロダクトの視覚的な質感・トーン・情報密度の方針を 2〜3 文で記述する。
既存プロダクトに固有のデザイン規約（Tailwind トークンやコンポーネント規約）がある場合は、それと矛盾しない値をフロントマターの正本に揃える。

## Colors

- Primary（`#1A1C1E`） 見出しと本文の主テキスト
- Secondary（`#6C7278`） 補足テキスト・メタデータ・境界線
- Tertiary（`#B8422E`） 主要アクションに絞って使うアクセント色
- Neutral（`#F7F5F2`） 画面の基調背景

## Typography and Spacing

- 本文最小サイズは 14px〜16px、補助ラベルでも 12px 未満を避ける
- 余白は 4px / 8px / 16px の規則的な段階を使い、画面幅 360px のモバイルでも横はみ出しを起こさない

## 機械検証とトークン変換

```bash
npx @google/design.md lint DESIGN.md
npx @google/design.md diff DESIGN.md DESIGN-v2.md
npx @google/design.md export --format css-tailwind DESIGN.md
```

- `lint` は未解決トークン参照・WCAG AA コントラスト比（4.5:1）・未使用トークン・セクション順を JSON で検査する
- `export --format css-tailwind` は Tailwind v4 の `@theme` CSS 変数ブロックを生成する
