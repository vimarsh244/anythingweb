from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Tuple

import nh3
from bs4 import BeautifulSoup


ALLOWED_TAGS = nh3.ALLOWED_TAGS | {"html", "head", "meta", "title", "body", "style", "header", "nav", "main", "footer", "section", "article", "h1", "h2", "h3"}
ALLOWED_ATTRS = dict(nh3.ALLOWED_ATTRIBUTES)
ALLOWED_ATTRS.update({
	"a": {"href", "title"},
	"meta": {"charset", "name", "content"},
	"link": {"rel", "href"},
	"img": {"alt", "src", "width", "height"},
})


def sanitize_html(html: str) -> str:
    print(html)
	# cleaned = nh3.clean(
	# 	html,
	# 	tags=ALLOWED_TAGS,
	# 	attributes=ALLOWED_ATTRS,
	# 	strip_comments=True,
	# )
    cleaned = html
	# strip any script tags that slipped through textual content
	# cleaned = re.sub(r"<\s*script[^>]*>.*?<\s*/\s*script\s*>", "", cleaned, flags=re.I | re.S)
	return cleaned


def parse_metadata_and_links(html: str) -> Tuple[str, str, List[Dict[str, str]]]:
	soup = BeautifulSoup(html, "html.parser")
	title = soup.title.string.strip() if soup.title and soup.title.string else "Untitled"
	excerpt = ""
	p = soup.find("p")
	if p and p.text:
		excerpt = p.text.strip()[:280]
	# links
	links: List[Dict[str, str]] = []
	for a in soup.find_all("a"):
		href = a.get("href") or ""
		text = a.get_text(strip=True)
		if href.startswith("/") or href.startswith("http"):
			links.append({"href": href, "title": text or href})
	return title, excerpt, links


def extract_metadata_comment(html: str) -> Dict[str, Any] | None:
	m = re.search(r"<!--\s*METADATA:\s*(\{.*?\})\s*-->", html, flags=re.S)
	if not m:
		return None
	try:
		return json.loads(m.group(1))
	except Exception:
		return None