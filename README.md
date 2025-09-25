# anythingweb (prototype)

- FastAPI app that generates full HTML pages on-demand via LLMs.
- Round-robin across OpenRouter and Google Gemini 2.5 Flash (AI Studio) if keys provided.
- Sanitizes output with nh3; stores pages in SQLite; lists at `/index`; `robots.txt` allows `/index`; `sitemap.xml`.

## Setup

1. Create and fill `.env`:

```
OPENROUTER_API_KEY=...
GOOGLE_API_KEY=...
APP_BASE_URL=http://localhost:8000
APP_NAME=anythingweb
```

2. Install deps:

```
pip install -r requirements.txt
```

3. Run:

```
python app.py
```

Open `http://localhost:8000/index` then visit any path like `/blog/why-we-adopted-ethereum` to generate.

## Notes

- OpenRouter Chat Completions API per docs: `https://openrouter.ai/docs/api-reference/chat-completion`.
- Gemini 2.5 Flash via Google GenAI SDK (`google-genai`) per AI Studio quickstart.
- Sanitization uses nh3 (ammonia) instead of deprecated bleach.

## Security

- Scripts are stripped; only inline CSS is allowed; consider CSP headers at proxy layer.