# ARCHITECTURE

> Draft written from the project design. Items marked **(verify)** must be checked against the code in `app/` before submission.

## 1. Overview

Dellivery NDR Rescue contacts customers whose cash-on-delivery parcel failed its first delivery attempt, fixes the problem over a WhatsApp-style web chat, and writes the result back to the transport system (TMS). The flow is: poll open NDRs from the TMS, create a conversation per failure, run a rules-first agent that asks the right question in the customer's language, read the outcome back for confirmation, make one idempotent TMS write, record every step in a timeline, and show everything in an ops console where a human can take over.

## 2. Architecture diagram

```mermaid
flowchart LR
    TMS[(TMS sandbox)]
    ING[Ingestor / poller]
    DB[(DB: events, conversations,<br/>messages, timeline, writebacks)]
    ORC[Conversation Orchestrator<br/>state machine]
    CHAT[Customer chat UI]
    CLI[TMS Client<br/>rate limiter + retry + idempotency]
    OPS[Ops console]
    SCH[Scheduler<br/>reminder + handoff]

    TMS -- "HTTP poll /v1/ndr (paginated)" --> CLI
    CLI --> ING
    ING -- "SQL upsert" --> DB
    ING -- "new NDR" --> ORC
    CHAT -- "HTTP JSON messages" --> ORC
    ORC -- "SQL read/write" --> DB
    ORC -- "write-back request" --> CLI
    CLI -- "HTTP POST + Idempotency-Key" --> TMS
    SCH -- "SQL scan every 30s" --> DB
    SCH -- "send reminder / handoff" --> ORC
    OPS -- "HTTP JSON (Basic auth)" --> DB
    OPS -- "takeover / ops message" --> ORC
```

## 3. State machine

**(verify)** Names must match `app/agent/orchestrator.py`.

| State | Meaning | Transitions to |
|---|---|---|
| NEW | NDR ingested, nothing sent yet | OPENED |
| OPENED | Opening message sent, waiting for the customer | COLLECTING, CONFIRMING, REMINDED, CLOSED_OPT_OUT, CLOSED_ABUSE |
| COLLECTING | Some detail missing (day, slot, landmark, valid pincode) | CONFIRMING, CLOSED_OPT_OUT, CLOSED_ABUSE |
| CONFIRMING | Outcome read back, waiting for yes/no | WRITTEN or CLOSED_RTO (yes), COLLECTING (no) |
| WRITTEN | TMS write succeeded; conversation resolved | terminal |
| REMINDED | One reminder sent, still no reply | OPENED/COLLECTING (customer replies), OPS_QUEUE |
| OPS_QUEUE / HUMAN | Needs a person; bot stays silent | terminal for the bot (ops may hand back) |
| CLOSED_OPT_OUT | Customer said STOP; opt-out called | terminal, never messaged again |
| CLOSED_ABUSE | Abusive message; polite close, no write | terminal, flagged for ops |
| CLOSED_RTO | Customer insisted on return; RTO written | terminal |

## 4. Data model

**(verify)** Column names and types against `app/models.py`.

### NdrEvent
| Column | Type | Purpose |
|---|---|---|
| ndr_id | string, PK | TMS NDR id |
| awb | string | Shipment id |
| brand | string | Brand, used for config |
| reason_code | string | Decides the conversation flow |
| attempt_no | int | 1 or 2 |
| attempted_at | datetime | When the delivery failed |
| cod_amount | int | Order value in INR |
| customer_name, phone | string | Customer contact (raw, never logged) |
| language | string, null | Preferred language from TMS |
| address_json | JSON | line1, city, pincode |
| raw_json | JSON | Original event |

### Conversation
| Column | Type | Purpose |
|---|---|---|
| id | string, PK | Conversation id |
| awb, ndr_id | string | Links to shipment and event |
| brand, reason_code, language | string | Flow and reply language |
| state | string | Current state machine state |
| mode | string | `bot` or `human` |
| opted_out | bool | STOP received |
| reminder_sent_at | datetime, null | Guards the single reminder |
| created_at, resolved_at | datetime | For time-to-resolve |
| outcome_json | JSON | Structured outcome (slot, address, mode) |
| rescued | bool | Reschedule, address fix or prepaid written |
| tms_api_key | string | Key used for this conversation's calls (never logged) |

### Message
| Column | Type | Purpose |
|---|---|---|
| id | int, PK | Message id |
| conversation_id | string, FK | Parent conversation |
| sender | string | agent, customer, ops, system |
| text | text | Message body |
| created_at | datetime | Ordering |

### Timeline
| Column | Type | Purpose |
|---|---|---|
| id | int, PK | Event id |
| awb, conversation_id | string | Per-shipment history |
| ts | datetime | When it happened |
| type | string | ndr_received, msg_sent, msg_received, tms_write, reminder, takeover, opt_out, handoff |
| detail_json | JSON | Details (masked where needed) |

### Writeback
| Column | Type | Purpose |
|---|---|---|
| idempotency_key | string, unique | Deterministic key sent to the TMS |
| awb, action | string | Which shipment and operation |
| payload_json | JSON | Normalized payload |
| status | string | pending, ok, failed |
| attempts | int | Retry count |
| last_response | JSON | Stored result, replayed if called again |
| created_at | datetime | Audit |

Other models: **(verify)** list any extra tables in `app/models.py` here.

## 5. The five reason-code flows

| Reason code | Goal | Customer must provide | TMS endpoint |
|---|---|---|---|
| CUSTOMER_NOT_REACHABLE | New delivery attempt | Day (today to +3, not Sunday) and slot | POST /v1/shipments/{awb}/reattempt |
| FUTURE_DELIVERY_REQUESTED | Deliver on the customer's chosen date | Date and slot | POST /v1/shipments/{awb}/reattempt |
| ADDRESS_ISSUE | Correct the address | House/line1, landmark, serviceable 6-digit pincode | GET /v1/pincodes/{pin}, then POST /v1/shipments/{awb}/address |
| COD_NOT_READY | Switch to online payment | A "yes" to prepaid (TMS sends the payment link) | POST /v1/shipments/{awb}/payment-mode |
| CUSTOMER_REFUSED | Do not argue; return if they insist | Confirmation that they want the return | POST /v1/shipments/{awb}/rto |

STOP in any flow calls POST /v1/shipments/{awb}/opt-out.

## 6. Rate limiting and retries

All TMS calls go through `app/tms_client.py`. One token bucket per API key (25 requests per minute, under the TMS limit of 30) is shared by reads and writes. A 5xx, timeout or network error is retried with exponential backoff and jitter. A 429 waits for the `Retry-After` header. Any other 4xx is not retried and raises an error. The maximum is 5 attempts per call. Listing NDRs follows pagination until `next_page` is null.

## 7. Idempotency design

Every write sends an `Idempotency-Key` of `sha256(awb|action|normalized payload)`, so the same intent always produces the same key, and every retry reuses it. Before sending, the client inserts a row in `writebacks` as pending; if a row with the same key is already `ok`, the stored result is returned and the TMS is not called again. If all retries fail (for example the TMS applied the write but lost the response), the client calls `GET /v1/shipments/{awb}` to check whether the change landed and marks the row `ok` if it did. On top of this, the orchestrator allows only one write per conversation, so a repeated "yes" cannot trigger a second booking.

## 8. PII and safety

`safety.mask_pii` replaces phone numbers, emails, the customer name and address text with tokens such as `[PHONE]`. It runs on every log record (through a logging filter) and on every prompt sent to the LLM. `no_promise_guard` checks every outgoing message and blocks refund, discount, cashback or free-delivery wording, in all four languages. Replies come from templates. STOP in any language calls the opt-out endpoint, sends one confirmation and sets `opted_out`; every send path, including reminders and ops tools, checks that flag. The LLM fallback runs only when the rules extract nothing, and only on masked text.

## 9. Trade-offs

- **Rules-first** — LLM-first — cost, safety and determinism; the sample data had only 140 unique customer sentences in 300 conversations, so rules cover most turns and the LLM handles the long tail.
- **Polling** — webhook-only — the TMS drops webhook events, so polling is the source of truth; the webhook is an optional speed-up.
- **SQLite locally, Neon Postgres in production** — Postgres everywhere — SQLite is faster for local dev; Render free disks are wiped on redeploy, so production needs an external database.
- **Free Render tier** — paid always-on instance — free instances sleep, so an UptimeRobot ping every 5 minutes keeps it warm; a cold start is a documented, accepted risk.
- **One write per conversation** — retry-friendly multiple writes — the state machine guarantees no second write even if the customer repeats "yes", which protects couriers from double bookings.
- **Templates** — generated replies — templates cannot promise discounts or refunds; generated text could hallucinate a promise.
- **Plain HTML + JS** — React — no build step means fewer deploy bugs, and the code is easy to read and explain.

## 10. What was NOT built and why

- Outbound voice calls: bonus item; one reminder plus the ops queue covers silent customers first.
- Real WhatsApp or Twilio: needs business approval; the web chat is a thin channel that can be swapped.
- Multi-user auth and roles: one Basic-auth ops login was enough for the pilot.
- Refund or discount handling: legally and commercially off limits; the agent only refuses and offers re-attempt or return.
- Multi-courier routing: outside the pilot scope.

## 11. Measured results

From `eval/results.md`: 300/300 = 100% outcome accuracy on the 300 gold conversations against a fake in-memory TMS; 0 LLM fallback calls; ₹0.000000 LLM cost per rescued shipment.

Hidden / live tests may include unseen phrasings and real TMS failures; the LLM fallback path is implemented and tested for that long tail.
