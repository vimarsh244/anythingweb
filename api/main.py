from __future__ import annotations

import hashlib
import json
import re
import uuid
from pathlib import Path
from typing import Any, Dict

from fastapi import FastAPI, Response, status, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from bs4 import BeautifulSoup

from .config import settings
from .db import init_db, fetchone, fetchall, execute
from .llm import llm_client


templates = Jinja2Templates(directory="templates")
app = FastAPI(title=settings.app_name)


@app.on_event("startup")
async def _startup() -> None:
	init_db()


def _slugify(path: str) -> str:
	return path.strip("/")


def _hash_key(*parts: str) -> str:
	m = hashlib.sha256()
	for p in parts:
		m.update(p.encode())
	return m.hexdigest()


def _parse_title_excerpt_links(html: str) -> tuple[str, str, list[dict]]:
	soup = BeautifulSoup(html, "html.parser")
	title = soup.title.string.strip() if soup.title and soup.title.string else "Untitled"
	excerpt = ""
	p = soup.find("p")
	if p and p.text:
		excerpt = p.text.strip()[:280]
	links: list[dict] = []
	for a in soup.find_all("a"):
		href = a.get("href") or ""
		text = a.get_text(strip=True)
		if href:
			links.append({"href": href, "title": text or href})
	return title, excerpt, links


def _extract_fenced_html(text: str) -> str | None:
	m = re.search(r"```html\s*(.*?)\s*```", text, flags=re.S | re.I)
	if m:
		return m.group(1)
	return None


def _inject_warning_script(html: str) -> str:
	# inject a console warning script before closing body
	warning = (
		"<script>console.log(\"DO NOT enter anything here - this is an AI-generated page. \" + "
		"\"Attackers could read your browser info.\");</script>"
	)
	if "</body>" in html.lower():
		# naive case-insensitive replace preserving original case for body
		return re.sub(r"</body>", warning + "</body>", html, flags=re.I)
	return html + warning


@app.get("/robots.txt", response_class=PlainTextResponse)
async def robots() -> str:
	base = settings.app_base_url.rstrip("/")
	return (
		"User-agent: *\n"
		"Allow: /index\n"
		"Allow: /\n"
		"Disallow: /api\n"
		f"Sitemap: {base}/sitemap.xml\n"
	)


@app.get("/sitemap.xml", response_class=PlainTextResponse)
async def sitemap() -> str:
	rows = fetchall("SELECT slug, id FROM pages WHERE status = 'ready' ORDER BY created_at DESC LIMIT 1000")
	base = settings.app_base_url.rstrip("/")
	urls = [f"<url><loc>{base}/{r['slug']}</loc></url>" for r in rows]
	xml = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>" \
			+ "<urlset xmlns=\"http://www.sitemaps.org/schemas/sitemap/0.9\">" \
			+ "".join(urls) + "</urlset>"
	return xml


# add favicon handler to ignore missing icon
@app.get("/favicon.ico", include_in_schema=False)
async def favicon() -> PlainTextResponse:
	return PlainTextResponse("", status_code=204)


@app.get("/", response_class=HTMLResponse)
async def home(request: Request) -> Any:
	return templates.TemplateResponse(
		"home.html",
		{"request": request, "app_name": settings.app_name, "base": settings.app_base_url.rstrip("/")},
	)


@app.get("/index", response_class=HTMLResponse)
async def index(request: Request) -> Any:
	rows = fetchall(
		"SELECT slug, id, title, excerpt FROM pages WHERE status='ready' ORDER BY created_at DESC LIMIT 200"
	)
	return templates.TemplateResponse(
		"index.html",
		{"request": request, "app_name": settings.app_name, "rows": rows},
	)


@app.get("/{full_path:path}", response_class=HTMLResponse)
async def serve_or_generate(full_path: str, response: Response) -> Any:
	# explicit pages handled above
	if full_path in ("index", "robots.txt", "sitemap.xml"):
		return await index() if full_path == "index" else PlainTextResponse("", status_code=404)

	# support immutable snapshots when a UUID is present: /<slug>-<uuid>
	slug_candidate = _slugify(full_path)
	uuid_part: str | None = None
	if "-" in slug_candidate:
		parts = slug_candidate.rsplit("-", 1)
		if len(parts[1]) >= 8:  # naive check; treat last hyphen-part as uuid-ish
			uuid_part = parts[1]

	if uuid_part:
		row = fetchone("SELECT * FROM pages WHERE slug = ?", (slug_candidate,))
		if row and row.get("status") == "ready":
			return HTMLResponse(content=row.get("storage_key") or "", status_code=200)
		# if not found, fall through to generate a fresh snapshot for the base slug
		base_slug = slug_candidate[: -(len(uuid_part) + 1)]
		slug = base_slug
	else:
		slug = slug_candidate

	# always create a new snapshot for the base slug
	topic = slug.replace("-", " ")
	try:
		html_raw, model_id = await llm_client.generate_html(slug, topic)
	except Exception as e:
		placeholder = f"""
<!doctype html>
<html><head><meta charset="utf-8"><title>{settings.app_name} — generating</title></head>
<body>
<h1>generating “/{slug}”</h1>
<p>temporary placeholder. generation failed or is unavailable. error: {str(e)}</p>
<p><a href="/index">back to index</a></p>
</body></html>
"""
		return HTMLResponse(content=placeholder, status_code=status.HTTP_202_ACCEPTED)

	# prefer fenced HTML if present
	extracted = _extract_fenced_html(html_raw)
	html_final = extracted if extracted else html_raw

	# inject console warning
	html_final = _inject_warning_script(html_final)

	# assign an immutable UUID and store under slug-<uuid>
	page_uuid = str(uuid.uuid4())
	slug_with_uuid = f"{slug}-{page_uuid}"
	url_with_uuid = f"/{slug_with_uuid}"

	title, excerpt, links = _parse_title_excerpt_links(html_final)

	execute(
		"INSERT OR REPLACE INTO pages (id, slug, url, title, excerpt, storage_key, llm_model, prompt, parsed_links, status) "
		"VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
		(
			page_uuid,
			slug_with_uuid,
			url_with_uuid,
			title,
			excerpt,
			html_final,
			model_id,
			json.dumps({"slug": slug}),
			json.dumps(links),
			"ready",
		),
	)

	return HTMLResponse(content=html_final, status_code=200)