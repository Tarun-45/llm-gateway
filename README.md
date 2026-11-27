# LLM gateway

Type a question like **What is an API?** The router chooses a cheap or stronger model, then that model answers your question.

Set these PowerShell environment variables for your provider.

| Variable | What to put in it |
|---|---|
| LLM_BASE_URL | The provider's OpenAI-compatible API base URL, including its version segment |
| LLM_API_KEY | Your provider API key |
| ROUTER_MODEL | The model that chooses which model should answer |
| CHEAP_MODEL | The model for simple questions |
| GREAT_MODEL | The model for harder questions |

Run `python gateway.py` and type your question. Press Enter on an empty line to quit.

## Use the web chat

Start the gateway with `python gateway.py serve`. In a second PowerShell terminal, install and run the Python-only Streamlit UI.

```powershell
python -m pip install -r requirements.txt
python -m streamlit run streamlit_app.py
```

Open `http://localhost:8501`. The sidebar lets you choose a routing policy and inspect model calls, latency, and estimated costs under **Usage**. **New chat** clears the conversation and keeps usage records for the current Streamlit session.

Set `$env:GATEWAY_URL` before starting Streamlit if the gateway runs at a different URL. The original web chat is also available at `http://127.0.0.1:8000`.

## Deploy on Render

The included `render.yaml` defines two free web services. `llm-gateway` serves the API with Groq's GPT-OSS 20B and 120B models. `llm-gateway-streamlit` serves the Streamlit UI.

Set `LLM_API_KEY` on the gateway service. The Blueprint points the Streamlit service at the existing gateway's public HTTPS URL through `GATEWAY_URL`. Update that value when deploying to a different gateway. Visitors can send questions using the gateway's Groq quota.

## Ask over HTTP

Run `python gateway.py serve`, then open a second PowerShell terminal.

```powershell
$body = @{messages = @(@{role = 'user'; content = 'What is an API?'})} | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/v1/chat -ContentType 'application/json' -Body $body
```

The response includes the answer in `message.content`, the selected tier, and the model ID. To send a follow-up, include the earlier user and assistant messages before the new question. Model calls may incur provider charges.

## Compare routing policies

```powershell
python -B -m unittest -v
python evaluate_router.py --output routing-demo-results.json
```

The benchmark runs the same 12 questions through always cheap, always great,
and automatic routing. Ten answers are scored by exact match after basic
normalization. Two code-writing answers include rubrics for human review.
Each policy starts with fresh conversation context. Fallback is disabled for
the benchmark so it measures each assigned policy. The interactive fallback
has independent automated tests.

To run the benchmark on your configured models:

```powershell
python evaluate_router.py --live --output routing-live-results.json
```

Before a live run, set MODEL_PRICES_JSON to a JSON object mapping each model
ID to [input_price, output_price] in USD per million tokens. Use your
provider's actual rates. The report shows each model requested and reported,
token usage, time, and estimated cost. Auto-routing includes both its model
calls in totals. If usage or pricing is missing, the unknown cost remains
blank and the report counts the affected attempts. Live calls may incur
provider charges.

The demo benchmark uses simulated responses and rates.
Use it to verify the reporting workflow. Use live results and human code
review to assess model quality and cost.

## LLMOps audit log

Run the interactive router with its usual model settings. Each provider
attempt appends one JSON record to llm-audit.jsonl in the current directory.
Set LLM_AUDIT_LOG to use a different file. The request ID printed by the
router links the routing decision, answer call, and any fallback.

Records include the requested and reported model IDs, route, latency, token
counts, estimated cost in USD, and outcome. Question and answer text are
omitted. Set MODEL_PRICES_JSON as described above to enable cost estimates.
Missing token counts or pricing appear as null.

To inspect the latest entries in PowerShell:

```powershell
Get-Content .\llm-audit.jsonl -Tail 3 | ConvertFrom-Json
```

### Run the live comparison on Groq

From this folder, run the PowerShell launcher:

```powershell
.\run-groq-benchmark.ps1
```

It uses GPT-OSS 20B for routing and the cheap policy and GPT-OSS 120B for
the stronger policy. It configures the published standard token rates and
runs the 12-question live comparison. If GROQ_API_KEY is unavailable, the
launcher prompts for the key with hidden input. The script restores the
previous PowerShell environment and writes routing-live-results.json beside
the launcher by default. The report includes the model outputs and cost
estimates based on standard token rates.
