# Project: Dellivery NDR Rescue (FDE Round 2)
Stack: Python 3.11, FastAPI, httpx, SQLAlchemy, SQLite (dev) / Postgres via DATABASE_URL (prod), plain HTML+JS frontend in app/static. No frontend build step.

## Hard rules (never break)
1. Every TMS write sends an Idempotency-Key header. The key is deterministic: sha256(awb|action|normalized payload). Retries REUSE the same key.
2. Never write to the TMS before the customer has confirmed the outcome in chat. Never write twice for one conversation.
3. One shared rate limiter per TMS API key for ALL calls: max 25 requests/min. Honour Retry-After on 429. Retry 5xx with exponential backoff + jitter, max 5 tries. Do not retry other 4xx.
4. PII (phone, name, address, email) must NEVER be in logs or LLM prompts. Use safety.mask_pii() before any log line or LLM call. Rules-based parsing happens first; LLM is fallback only.
5. Agent replies come from templates in 4 languages (en, hinglish, hi in Devanagari, ta in Tamil script). Never promise refund, discount, cashback or free delivery. Run safety.no_promise_guard() on every outgoing message.
6. STOP (any language) => call TMS opt-out, confirm once, never send another message, including reminders.
7. Re-attempt dates: today (IST) to +3 days, not Sunday, slots morning|afternoon|evening.
8. Address writes need line1, landmark, 6-digit pincode that GET /v1/pincodes/{pin} says is serviceable. A 5-digit pincode is rejected in chat.
9. Test hooks exist only when EVAL_MODE=true and keep EXACT paths: POST /api/eval/conversations and POST /api/eval/conversations/{id}/messages.
10. Write simple, commented code a fresher can explain. Add pytest tests for every module. No secrets in code; use .env and .env.example.

## TMS API (Bearer auth)
GET /v1/ndr?status=open&page=1&per_page=50 (next_page null at end; ?awb=)
GET /v1/shipments/{awb}; POST /v1/shipments/{awb}/reattempt {date,slot,note}; /address {line1,landmark,city,pincode}; /payment-mode {mode:"prepaid"}; /rto {reason}; /opt-out {}
GET /v1/pincodes/{pincode}; POST /v1/webhooks; POST /v1/sandbox/ndr
Reason codes: CUSTOMER_NOT_REACHABLE, ADDRESS_ISSUE, FUTURE_DELIVERY_REQUESTED, CUSTOMER_REFUSED, COD_NOT_READY.
