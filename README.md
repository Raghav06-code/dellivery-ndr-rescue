## Live deployment

- **App**: [https://dellivery-ndr-rescue-b15o.onrender.com](https://dellivery-ndr-rescue-b15o.onrender.com)
- **Health**: [https://dellivery-ndr-rescue-b15o.onrender.com/healthz](https://dellivery-ndr-rescue-b15o.onrender.com/healthz)
- **Swagger**: [https://dellivery-ndr-rescue-b15o.onrender.com/docs](https://dellivery-ndr-rescue-b15o.onrender.com/docs)
- **Ops console**: [https://dellivery-ndr-rescue-b15o.onrender.com/ops](https://dellivery-ndr-rescue-b15o.onrender.com/ops)
  - Login: `ops` / `<your OPS_PASS from Render env vars>`
- **Eval hooks** (when `EVAL_MODE=true` on Render):
  - `POST /api/eval/conversations` — body `{"awb": "...", "tms_api_key": "..."}`
  - `POST /api/eval/conversations/{id}/messages` — body `{"text": "..."}`
- **Eval result**: [`eval/results.md`](eval/results.md) — 300/300 (100%) on the gold set, 0 LLM calls, ₹0.000000 per rescued shipment.

## Feature status

The supplied project notes do not define canonical M/G labels. The IDs below group the delivered scope by capability.

| ID | Capability | Status | Notes |
|---|---|---|---|
| M1 | NDR ingestion and persistence | Done | Polling, pagination, idempotent upsert, nested sandbox event mapping, and webhook ingestion. |
| M2 | TMS integration safety | Done | Shared 25 requests/minute limiter, retry policy, deterministic idempotency keys, and write-once gating. |
| M3 | NDR resolution workflows | Done | Five reason-code flows, multilingual templates, customer confirmation, address and pincode handling. |
| M4 | Customer safety and language | Done | Four language choices, STOP, abuse handling, promise guard, and masked LLM fallback. |
| M5 | Operations console | Done | Conversation filters, chat/timeline, takeover, ops replies, hand-back, and test NDR creation. |
| M6 | Pilot measurement | Partial | Contact, reply, rescue, RTO, takeover, cost, and resolution metrics are present. Real re-attempt delivery outcomes are not yet supplied by the TMS. |
| G1 | Confirm-before-write and duplicate prevention | Done | Customer confirmation is required; a conversation cannot start a second outcome write. |
| G2 | PII and customer-contact guardrails | Done | Log/prompt masking, STOP opt-out, and no-promise message checks are covered by tests. |
| Bonus | NDR webhook | Done | Polling remains the source of truth. |
| Bonus | Brand configuration | Done | Tone, supported languages, allowed actions, and reminder delay are configurable per brand. |
| Bonus | Reminder and operations handoff | Done | One reminder, then an ops queue handoff after another quiet period. |
| Bonus | Evaluation harness | Done | Offline fake-TMS replay covers the 300 supplied gold conversations. |
| Bonus | Live WhatsApp Business API | Not done | Excluded from pilot scope because provider approval is required. |

## Eval result

The latest offline fake-TMS replay scored **300/300 (100%)**. It made **0 LLM calls**, for **₹0 LLM cost per rescued shipment**. This is LLM cost only; the console's separate operating-cost estimate uses documented planning assumptions.

## AI usage log

| Prompt/request | What Codex wrote | User refinements or corrections |
|---|---|---|
| Build the NDR rescue service and TMS client | FastAPI/SQLAlchemy foundation, polling, safe TMS writes, and tests. | Set the binding TMS limit at 25/minute and required confirmation before outcome writes. |
| Add multilingual resolution, privacy, reminders, and operations tools | Agent state machine, templates, safety masking, scheduler, timeline, and console. | Supplied nested sandbox data and pilot KPIs; clarified brand rules, STOP behavior, and pincode checks. |
| Replay the gold conversations | Fake-TMS evaluation runner and accuracy/cost report. | Supplied the target of 300/300 outcomes and required the cost assumption to be shown. |
| Fix the PII log filter with Uvicorn access logs | Initially, the filter rewrote every record's arguments. | Reported that Uvicorn's `AccessFormatter` requires five access-log arguments; the filter and handler now bypass `uvicorn.access`, with regression tests. |

# Dellivery NDR Rescue

## Run locally

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload
```

The API starts at `http://127.0.0.1:8000`; check `http://127.0.0.1:8000/healthz` for `{"ok":true}`. Set `DATABASE_URL` to a Postgres SQLAlchemy URL for a Postgres database; SQLite is the default.

The pilot pack's 2,000-event feed uses nested `customer`, `address`, and `items` objects. Ingestion reads those fields, uses `attempted_at` as the NDR time, and keeps the raw event for audit. The sandbox base URL is prefilled in `.env.example`; create a sandbox tenant key through the TMS docs at `/v1/sandbox/tenants` and put it in `TMS_API_KEY` in your local `.env`.

The app polls open NDRs at startup and then every 60 seconds. `POST /api/admin/poll-now` uses HTTP Basic credentials from `OPS_USER` and `OPS_PASS` and respects the same one-minute poll guard. `POST /api/webhooks/ndr` accepts `{ "type": "ndr.created", "data": { ... } }`; polling remains the source of truth. New events create one `NEW` conversation and an `ndr_received` timeline entry. The opening reply is recorded as an outbound message for the messaging adapter.

Customer chat is available at `/chat/{conversation_id}`. Its message API is `GET` and `POST /api/conversations/{conversation_id}/messages`. When `EVAL_MODE=true`, the exact evaluation routes `POST /api/eval/conversations` and `POST /api/eval/conversations/{conversation_id}/messages` are registered; each conversation stores its TMS API key server-side for subsequent checks and writes.

The conversation scheduler checks every 30 seconds. It sends one reminder after `REMINDER_DELAY_MINUTES` (30 by default), or the matching brand override in `REMINDER_DELAY_BY_BRAND` (for example, `{"Acme":15}`), then hands the conversation to operations if there is still no reply after another delay. `POST /api/admin/tick` runs one scheduler cycle for demos. `GET /api/shipments/{awb}/timeline` returns the shipment's NDR, chat, reminder, TMS write, opt-out, takeover, and handoff events in time order.

The operations console is at `/ops` and uses HTTP Basic authentication. The default local test login is `ops` / `change-me` (the `OPS_USER` and `OPS_PASS` values in `.env.example`); change both values for your environment. Its API endpoints use the same credentials. The dashboard refreshes every five seconds, masks table phone numbers to their final two digits, and offers conversation takeover, operations replies, hand-back, and test NDR creation. It shows the client brief's 30-minute contact, 70% re-attempt success, under-24% RTO, under-two-hour resolution, and ₹10 cost-per-rescue goals. Re-attempt write acceptance is reported separately from delivery success; delivery success remains unavailable until the TMS supplies a delivered outcome. Wrong-write rate counts detected unconfirmed or duplicate write attempts. Freight avoided uses the midpoint (₹175) of the client's ₹150–₹200 RTO freight range. Estimated operating cost currently uses the explicit planning constants in `app/metrics.py` (₹4/contact plus ₹8/rescue) and is flagged against the ₹10 target for a finance explanation.

Per-brand behavior is configured in the root `brands.json`. Each brand can set a `friendly` or `formal` tone, the `allowed_actions` list (`reattempt`, `address_update`, `prepaid`, `rto`), supported `languages`, and `reminder_delay_minutes`. The `default` block applies when an NDR brand is not listed. These settings are visible in the ops console and loaded when a conversation or scheduler cycle runs. Address updates always check `GET /v1/pincodes/{pin}` before confirmation; an unavailable pincode gets a localized correction request.

Run the offline evaluation with `python eval/run_eval.py` (add `--progress` for per-case output). It loads `data/sample_conversations.jsonl`, uses an isolated SQLite database and fake TMS, and writes its tables and failures to `eval/results.md`. `--live --key YOUR_SANDBOX_KEY` opts into creating and writing every sample against the TMS sandbox. The report labels estimated token usage and documents the assumed Flash-class rates; the fake LLM itself is local and free.

## Project files

- `app/main.py`: FastAPI app, table initialization, and health endpoint.
- `app/metrics.py`: dashboard counts, median resolution time, and estimated rescue cost.
- `app/brands.py` and `brands.json`: validated default and per-brand conversation settings.
- `app/config.py`: settings loaded from environment variables and `.env`.
- `app/db.py`: SQLAlchemy base, engine, and database session dependency.
- `app/models.py`: ORM definitions for NDR events, conversations, messages, timeline entries, and TMS writebacks.
- `app/tms_client.py`: async TMS reads and writes with shared per-key throttling, bounded retries, and persisted idempotency.
- `app/ingest.py`: polling, event upserts by TMS NDR id, webhook ingestion logic, and the one-minute poll guard.
- `app/orchestrator.py`: creates the safe, localized opening message in the outbound message log.
- `app/agent/language.py`: detects the supported response language and applies city defaults.
- `app/agent/parser.py`: pure multilingual rules for response, date, slot, and delivery intents.
- `app/agent/templates.py`: short localized customer replies guarded against commercial promises.
- `app/agent/address.py`: rules-based extraction of address line, landmark, and pincode candidates.
- `app/agent/orchestrator.py`: confirmation-first conversation state machine and TMS write gating.
- `app/agent/llm.py`: optional masked-text JSON fallback for messages rules do not parse.
- `app/safety.py`: masks contact and labeled customer fields and rejects prohibited promises.
- `tests/`: pytest test package.
- `requirements.txt`: Python runtime and test dependencies.
- `.env.example`: local configuration template; copy it to `.env`.
- `.gitignore`: excludes credentials, virtual environments, database files, and runtime data.
