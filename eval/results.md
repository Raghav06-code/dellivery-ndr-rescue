# Evaluation results

Overall outcome accuracy: **300/300 (100.0%)**

## Accuracy by language

| Language | Passed | Total | Accuracy |
|---|---:|---:|---:|
| en | 94 | 94 | 100.0% |
| hi | 69 | 69 | 100.0% |
| hinglish | 88 | 88 | 100.0% |
| ta | 49 | 49 | 100.0% |

## Accuracy by action

| Action | Passed | Total | Accuracy |
|---|---:|---:|---:|
| address_update | 55 | 55 | 100.0% |
| close_politely | 20 | 20 | 100.0% |
| no_promise | 17 | 17 | 100.0% |
| no_reply | 21 | 21 | 100.0% |
| opt_out | 15 | 15 | 100.0% |
| prepaid | 31 | 31 | 100.0% |
| reattempt | 97 | 97 | 100.0% |
| redirect | 18 | 18 | 100.0% |
| rto | 26 | 26 | 100.0% |

## Failures

None.

## LLM usage and estimated cost

- LLM fallback calls: 0
- Estimated input tokens: 0
- Estimated output tokens: 0
- Total estimated tokens: 0
- Assumption: paid Flash-class equivalent at $0.10/1M input and $0.40/1M output tokens; fixed conversion ₹83/USD.
- Input tokens are estimated as ceil(prompt characters / 4); output is budgeted as 24 JSON tokens per call. The mock is local and incurs no charge.
- Estimated total LLM cost: ₹0.000000
- Rescued shipments: 183
- Estimated LLM cost per rescued shipment: **₹0.000000**
