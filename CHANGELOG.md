# Changelog

## [Unreleased]

## [1.8.1] - 2026-12-30

- fix(plugins): resolve PrestaShop 8/9 canConfigure tab names and unblock Python/Java/LearnPress autorelease
- fix(plugins,sdks): harden webhook env parity, retry storms, SSRF, redirects & release scripts (Waves 3-10)

## [1.8.0] - 2026-12-27

- feat(merchant-api): add discovery, rates, payout estimate/controls, project payment window, SDK/MCP/docs/Elsa parity

## [1.7.4] - 2026-12-08

- fix(wave4b1): connect poll recovery, SDK redirect/HTTPS/cursor-cycle guards, release provenance & ops docs (BUG-1180, BUG-1215, BUG-1216, BUG-1226)

## [1.7.3] - 2026-11-30

- fix(plugins): fix PHP 8.5 SplObjectStorage deprecation, ruff/mypy python-sdk fallback, and isolated mirror preflight paths
- fix(plugins): harden all 12 CMS plugins, SDKs, and WordPress live CI gate to 10/10
- docs(plugins): add 6-language READMEs (EN/zh-CN/ru/es/de/tr) and YouTube walkthrough previews across all 25 Paymos-labs repos

## [1.7.2] - 2026-11-22

- fix(plugins,sdk,ci): fix PrestaShop/Shopware6/CMS locale & scalar bugs, Python webhook digits, atomic mirror pushes, token redaction, and release CI reliability (BUG-1434..1437, BUG-1461..1467, BUG-1478..1481)

## [1.7.1] - 2026-11-17

- refactor(checkout): remove product images from invoice products

## [1.7.0] - 2026-11-16

- docs(sdk,drupal): document invoice products[] and update OpenAPI snapshot
- feat(sdk): support invoice products in TypeScript and Python SDKs (7.2)
- feat(sdk): add products wire conformance fixtures (7.1)

## [1.6.1] - 2026-11-13

- fix(sdk): Go refunds do not follow redirects; Python timeout semantics documented
- fix(plugins,publicweb): SDK webhook credit recipes, CMS recovery, redirects and CSP logs (audit 2026-11-13)
- docs(sdk): backfill published mirror changelogs across SDKs and MCP

## [1.6.0] - 2026-11-03

- fix(sdk): resolve preflight lint and conformance vector count for autorelease
- feat(refunds): finalize clean merchant refunds spec, SDKs, CMS plugins, and targeted test scripts
- wip: snapshot shared working tree before merging main
- fix(merge): keep both sides for 126 conflicting files (union / semantic JSON merge); Balance.razor keeps ClickToCopy ID column
- wip(refunds): merchant refund plugin work (CMS adapters, PHP SDK, tests) - unverified WIP snapshot

- **403 is no longer reported as an authentication failure.** `PermissionError` (a subclass of `AuthenticationError`, so existing `except` blocks keep working) now carries every 403 — wrong key type, blocked IP, or plain account state such as `whitelist_required`.
- **Base URL must use HTTPS.** Plain HTTP is accepted only against a loopback host, which is what a local integration test points at. The API secret signs every request, so a plaintext base URL put that credential on the wire.

## [1.5.1] - 2026-11-01

- refactor(invoices): remove the multiple-payment toggle

- **403 is no longer reported as an authentication failure.** `PermissionError` (a subclass of `AuthenticationError`, so existing `except` blocks keep working) now carries every 403 — wrong key type, blocked IP, or plain account state such as `whitelist_required`.
- **Base URL must use HTTPS.** Plain HTTP is accepted only against a loopback host, which is what a local integration test points at. The API secret signs every request, so a plaintext base URL put that credential on the wire.

## [1.5.0] - 2026-10-29

- fix(sdk): preserve current refund contracts in TON conformance
- fix(ton): return friendly addresses with existing webhook schema
- feat(sdk-python): add refund create, get, list and iterate

- **403 is no longer reported as an authentication failure.** `PermissionError` (a subclass of `AuthenticationError`, so existing `except` blocks keep working) now carries every 403 — wrong key type, blocked IP, or plain account state such as `whitelist_required`.
- **Base URL must use HTTPS.** Plain HTTP is accepted only against a loopback host, which is what a local integration test points at. The API secret signs every request, so a plaintext base URL put that credential on the wire.

## [1.4.0] - 2026-10-14

- Make the SDK CI tier green
- Fix invoice-late-payment audit findings (tasks 4.1-4.8)
- feat(invoices): accept full late payments without reopening invoices
- fix(sdk-conformance): восемь копий контракта разошлись с каноном — 403 снова permission
- fix(sdk): HTTPS обязателен, а 403 перестал притворяться ошибкой ключа

- **403 is no longer reported as an authentication failure.** `PermissionError` (a subclass of `AuthenticationError`, so existing `except` blocks keep working) now carries every 403 — wrong key type, blocked IP, or plain account state such as `whitelist_required`.
- **Base URL must use HTTPS.** Plain HTTP is accepted only against a loopback host, which is what a local integration test points at. The API secret signs every request, so a plaintext base URL put that credential on the wire.

## [1.3.0] - 2026-08-28

- release: the changelog rot had a cause, and it was not the one I named
- docs(sdk): the READMEs say static wallets, not payment channels
- feat(sdk): payment-channel webhooks and the flow in every README
- feat(python-sdk): payment channels, and a feed reader that cannot stop early
- feat(sdk-conformance): declare the payment-channel operations
- docs(api): pin the empty-body signing rule and fix the published POST vector

## [1.2.0] - 2026-08-28

- release: the changelog rot had a cause, and it was not the one I named
- docs(sdk): the READMEs say static wallets, not payment channels
- feat(sdk): payment-channel webhooks and the flow in every README
- feat(python-sdk): payment channels, and a feed reader that cannot stop early
- feat(sdk-conformance): declare the payment-channel operations
- docs(api): pin the empty-body signing rule and fix the published POST vector

## [1.1.1] - 2026-08-02

- fix(ecosystem): recover SDK releases

## [1.1.0] - 2026-07-21

- feat(docs): make the developer surface consumable by LLM agents

## [1.0.1] - 2026-07-19

- fix: align SDK problem details semantics

## [1.0.0]

- Initial official SDK.
