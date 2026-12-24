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

The operations console is at `/ops` and uses HTTP Basic authentication. The default local test login is `ops` / `change-me` (the `OPS_USER` and `OPS_PASS` values in `.env.example`); change both values for your environment. Its API endpoints use the same credentials. The dashboard refreshes every five seconds, masks table phone numbers to their final two digits, and offers conversation takeover, operations replies, hand-back, and test NDR creation. It shows the client brief's 30-minute contact, 70% re-attempt success, under-24% RTO, under-two-hour resolution, and ₹10 cost-per-rescue goals. Freight avoided uses the midpoint (₹175) of the client's ₹150–₹200 RTO freight range. Estimated operating cost currently uses the explicit planning constants in `app/metrics.py` (₹4/contact plus ₹8/rescue) and is flagged against the ₹10 target for a finance explanation.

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
