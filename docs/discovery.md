# Discovery note: Dellivery NDR Rescue

## Users
- NDR desk agents (40, Gurugram): need one screen, takeover, fewer manual calls.
- Fatima (desk lead): quality, language handling, abusive customers.
- Ritu (Head of Last-Mile Ops): rescue numbers and cost per rescue.
- Karan (TMS engineer): safe, idempotent, rate-limit-respecting integration.
- Brands (indirect): RTO rate, no unauthorised promises.
- End customers: want a quick fix in their own language.

## Today's process
Courier fails -> NDR lands in TMS -> desk calls from a spreadsheet -> ~35% reached, usually after the courier marked RTO -> RTO costs brand INR 150-200.

## Data findings (2,000 NDRs, 300 gold conversations)
- 5 reason codes: not reachable 37.9%, address 23.1%, future delivery 13.5%, refused 13.3%, COD not ready 12.3%.
- 51% of events are already attempt 2 (last chance), so speed matters.
- 100% COD, avg COD INR 926; one RTO = 16-22% of order value.
- 31% of customers have no preferred language: infer from city and from the script they type.
- Gold set: 61% are fixable by reschedule/address/prepaid; 7% never reply; 5% STOP; 7% abusive; 6% off-topic; 6% ask for discounts.

## Success metrics
Pilot targets (client): RTO 31% -> <24%; re-attempt success >70%; median time to resolve <2h.
Agent metrics tracked: contacted within 30 min, reply rate, rescued % of contacted, re-attempt delivery success, time to resolve, cost per rescue (<INR 10), opt-out rate, human takeover rate, wrong-write rate (target 0).
Measured on the 300 gold conversations (fake in-memory TMS): 300/300 = 100% outcome accuracy, 0 LLM calls, INR 0 LLM cost per rescued shipment (rules-first).

## Scope (built)
Poll NDRs, 5 reason-code flows, 4 languages, structured outcome, confirmation, one reminder, TMS write-back with idempotency, timeline, ops console with takeover + metrics, PII masking, STOP, eval harness, brand config, pincode check.

## Non-scope (and why)
Real WhatsApp Business API (approval time), outbound voice (week 3), refunds/discount handling (legal), multi-courier routing, auth/roles beyond one ops login.

## Risks and mitigations
- TMS flaky/rate-limited -> limiter, backoff, polling cache.
- Double booking -> idempotency key + own writebacks table + one write per conversation.
- Wrong language or misread date -> confirm back before any write; rules-first parsing.
- PII leakage -> masking + tests; only masked text to LLM.
- Brand promises -> templates only + guard.
- Customers hostile or silent -> polite close, one reminder, ops queue.
- Free-tier hosting sleeps -> keep-warm ping; documented trade-off.