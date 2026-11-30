# Security boundary and EULA position

The project is an auction-intelligence assistant, not a game client automation tool.

## Allowed

- HTTPS requests to the official Stalzone API (`eapi.stalzone.com` / `dapi.stalzone.com`) and the public item database.
- Analysis of public auction data: lots, sale history, liquidity, fair price, risk and portfolio accounting.
- Human-in-the-loop decisions: the user buys, lists and sells inside the game manually.
- Local storage of settings and results.

## Not allowed in this repository

- Game-process access, memory reading, injection, overlays or input to the game.
- Mouse/keyboard automation, macros, or “humanized” wrappers around them.
- Building or wiring a clicker, intercepting driver, injection helper or anti-cheat bypass.
- Claiming that random delays make client automation compliant with the EULA.

## Practical rule

If a feature needs the game window to be focused, a button to be clicked, a key to be pressed, or stealth from input monitoring, it does not belong here.

If EXBO approves a write/order API for this application, it may be integrated as an explicit OAuth-authorized executor with user confirmation and a clear audit log.

## Responsible disclosure

If you believe you have found a vulnerability in STALZONE/EXENS or in the official API, report it through EXBO support or the official issue tracker. Keep proof of concept private, test only with permission, and do not use production accounts or the public economy for testing.
