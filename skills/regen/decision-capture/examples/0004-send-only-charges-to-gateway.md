# 0004: Send only `charges[]` to the gateway, with no legacy fallback

- **Status:** Accepted (2026-07-28; supersedes the dual-send option below)
- **Date:** 2026-10-14 (recorded after the fact by decision-capture)
- **Deciders:** the platform team (Payments)
- **Constraints:** `GatewayHttpClientTest` "request body contains only charges, never a legacy single-charge key"

## Context

A customer's open invoices now settle in one batch (`POST /charges` with `charges[]`), so a
retried batch cannot bill one invoice twice. The gateway gained native `charges[]` in a recent
release (`BatchChargeRequestDto.charges`). Older gateways accept only a singular `charge`.
Payments and the gateway deploy independently.

## Options considered

1. N parallel legacy calls (one per invoice) when the gateway lacks `charges[]` (the frozen contract).
2. Dual-send: `charges[]` plus the first invoice as singular `charge`.
3. Send only `charges[]`. The gateway must deploy first in every shared environment.

## Decision

Option 3. One request carries the whole batch. There is no runtime fallback; deploy order is the safeguard.

## Rejected alternatives

- **1:** no capability detection exists. Inferred, not stated: N calls per customer also multiply
  gateway load and latency against the 200 ms p99 budget.
- **2:** on an old gateway, every invoice after the first silently goes uncharged during rollout. It also broke
  the contract rule "never send singular and plural together" (adversarial review H2).

## Assumptions

- Every shared environment runs a gateway with that release before this Payments version.
- The gateway is never rolled back below that release while this version is live.
- Newer invoice schemas are additive supersets of older ones (validation uses the newest).

## What would make this wrong

- Any environment where Payments deploys ahead of the gateway. Every batch is then rejected.
  Watch the charge-failure rate per currency after each deploy.
- A gateway rollback, or a second gateway deployment, that lacks `charges[]`.
- A consumer that still needs the singular `charge` field.
