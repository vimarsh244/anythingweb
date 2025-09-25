from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from typing import Any, Dict

from fastapi import FastAPI, Response, status
from fastapi.responses import HTMLResponse, PlainTextResponse
from bs4 import BeautifulSoup

from .config import settings
from .db import init_db, fetchone, fetchall, execute
from .llm import llm_client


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


@app.get("/robots.txt", response_class=PlainTextResponse)
async def robots() -> str:
	base = settings.app_base_url.rstrip("/")
	return (
		"User-agent: *\n"
		"Allow: /index\n"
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


@app.get("/index", response_class=HTMLResponse)
async def index() -> str:
	rows = fetchall(
		"SELECT slug, id, title, excerpt FROM pages WHERE status='ready' ORDER BY created_at DESC LIMIT 200"
	)
	items = "\n".join(
		f"<li><a href='/{r['slug']}'>{r['title'] or r['slug']}</a><br><small>{(r['excerpt'] or '')}</small></li>"
		for r in rows
	)
	html = f"""
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>{settings.app_name} — index</title>
<style>
body {{ font-family: system-ui, -apple-system, Segoe UI, Roboto, Arial, sans-serif; margin: 2rem; }}
header {{ margin-bottom: 1rem; }}
ul {{ list-style: none; padding: 0; }}
li {{ margin: 1rem 0; }}
</style>
</head>
<body>
<header>
	<h1>{settings.app_name}</h1>
	<p>ai-generated pages snapshot. request any path to create it.</p>
</header>
<main>
	<ul>
	{items}
	</ul>
</main>
</body>
</html>
"""
	return html


@app.get("/{full_path:path}", response_class=HTMLResponse)
async def serve_or_generate(full_path: str, response: Response) -> Any:
	# normalize and skip internal routes already defined
	if full_path in ("", "index", "robots.txt", "sitemap.xml"):
		return await index() if full_path == "index" else PlainTextResponse("", status_code=404)

	slug = _slugify(full_path)
	row = fetchone("SELECT * FROM pages WHERE slug = ?", (slug,))
	if row and row.get("status") == "ready":
		# serve stored HTML
		html = row.get("storage_key") or ""
		return HTMLResponse(content=html, status_code=200)

	# miss: generate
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

	html_final = html_raw  # no sanitization for now
	title, excerpt, links = _parse_title_excerpt_links(html_final)

	page_id = str(uuid.uuid4())
	storage_key = html_final
	execute(
		"INSERT OR REPLACE INTO pages (id, slug, url, title, excerpt, storage_key, llm_model, prompt, parsed_links, status) "
		"VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
		(
			page_id,
			slug,
			f"/{slug}",
			title,
			excerpt,
			storage_key,
			model_id,
			json.dumps({"slug": slug, "topic": topic}),
			json.dumps(links),
			"ready",
		),
	)
	return HTMLResponse(content=html_final, status_code=200)