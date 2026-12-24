# Lead Enrichment Agent

Takes company domains, crawls their public websites in a headless browser and returns structured company intelligence as JSON.

## Architecture

```mermaid
flowchart TD
    A[Company domains] --> B[Crawler<br/>Playwright, robots.txt, retries]
    B <-->|which pages next?| N[LLM navigator<br/>2 rounds, rule fallback]
    B --> P[Preprocessor<br/>HTML to markdown, emails, links]
    P --> L[LLM extraction<br/>strict Pydantic schema]
    L --> G[Grounding checks<br/>names, emails, links]
    G --> V[Employer verification]
    V --> F{Founder found<br/>on site?}
    F -->|no| S[Founder search]
    F -->|yes| O[output.json]
    S --> O
    V <-.-> T[(Tavily search)]
    S <-.-> T
```

## Setup

Requires Python 3.10+.

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium        # Ubuntu/Debian: add --with-deps
cp .env.example .env
```

### Environment variables (`.env`)

| Variable | Required | Purpose |
|---|---|---|
| `GROQ_API_KEY` | Yes | LLM calls ([get a key](https://console.groq.com/keys)) |
| `TAVILY_API_KEY` | No | Founder search, LinkedIn lookup, employer checks |
| `LLM_BASE_URL`, `LLM_MODEL` | No | Another OpenAI-compatible provider or model |
| `PRICE_INPUT_PER_M`, `PRICE_OUTPUT_PER_M` | No | USD per 1M tokens, used for cost estimates |

## Usage

```bash
python main.py                                        # postman.com, supabase.com, vapi.ai
python main.py example.com --output result.json       # any domain
python main.py --max-chars 24000                      # more context per company
python -m unittest discover -s tests                  # tests
```

## Project structure

| File | Responsibility |
|---|---|
| `main.py` | CLI, per-domain pipeline, output writing |
| `agent/crawler.py` | Page loading, scrolling, "load more", retries, block detection |
| `agent/navigator.py` | LLM chooses further pages |
| `agent/preprocess.py` | HTML cleanup, email and link collection, token budget |
| `agent/llm.py` | Structured LLM calls, grounding, token and cost tracking |
| `agent/search.py` | Founder search, LinkedIn lookup, employer verification |
| `agent/schemas.py` | Pydantic models |

## Output

See [`output.json`](output.json) for the three test domains. Each entry has:

- `status`: `ok`, `partial` (data returned, some errors) or `failed`
- `data`: overview, target audience, contact emails, key people, confidence
- `founders_from_search`: founders found through web search, not on the site
- `unverified_people`: names removed by the employer check, with reasons
- `pages_scraped`, `errors`, `usage` (tokens and estimated cost)

The confidence score is a heuristic: the average of the model's own score and the share of fields filled, minus 0.15 if the site names no founder.

## Error handling

- Each domain is isolated and time-limited, so one failure does not stop the batch.
- 404s, timeouts and HTTP 403/429/503 or challenge pages are recorded in `errors`.
- LLM rate limits are retried with backoff.
- Results are saved after every domain.

### Getting API keys

1. **Groq (required):** sign in at https://console.groq.com/keys, click **Create API Key** and copy it.
2. **Tavily (optional):** sign in at https://tavily.com and copy the API key from your dashboard.
3. Open `.env` and paste each key after the `=`, without quotes or spaces:

       GROQ_API_KEY=your_groq_key
       TAVILY_API_KEY=your_tavily_key

The free Groq tier has a daily token limit. If you hit it, wait or set `LLM_MODEL=openai/gpt-oss-20b` in `.env`.

## Limitations

- Results can vary between runs.
- Only selected pages are read. Numbered pagination is followed only if the navigator picks it.
- Only company-domain emails are kept.
