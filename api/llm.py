import itertools
import os
import asyncio
from typing import Any, Dict, List

import httpx
from google import genai
from google.genai.types import GenerateContentConfig

from .config import settings

try:
	from cerebras.cloud.sdk import Cerebras  # type: ignore
except Exception:  # pragma: no cover
	Cerebras = None  # pyright: ignore[reportAssignmentType]


OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
# pick a small set of generally-free models on OpenRouter; can be tuned later
OPENROUTER_MODEL_POOL = [
    "openai/gpt-oss-20b:free",
	"x-ai/grok-4-fast:free",
	"z-ai/glm-4.5-air:free",
	"qwen/qwen3-235b-a22b:free",
	"google/gemini-2.0-flash-exp:free",
	"mistralai/mistral-small-3.2-24b-instruct:free",
	"meta-llama/llama-4-maverick:free",
]

# Cerebras models (free tier per docs)
CEREBRAS_MODEL_POOL = [
	"gpt-oss-120b",
	"llama-4-scout-17b-16e-instruct",
	"qwen-3-235b-a22b-instruct-2507",
    "qwen-3-235b-a22b-thinking-2507",
    "llama-3.3-70b",
    "qwen-3-coder-480b",
]

# Gemini free-tier model id (AI Studio)
GEMINI_MODEL_ID = "gemini-2.5-flash"


class RoundRobin:
	def __init__(self, items: List[str]):
		self._cycle = itertools.cycle(items)

	def next(self) -> str:
		return next(self._cycle)


class LLMClient:
	def __init__(self) -> None:
		pool: List[str] = []
		if settings.openrouter_api_key:
			pool.extend([f"openrouter:{m}" for m in OPENROUTER_MODEL_POOL])
		if settings.google_api_key:
			pool.append("gemini:gemini-2.5-flash")
		if settings.cerebras_api_key and Cerebras is not None:
			pool.extend([f"cerebras:{m}" for m in CEREBRAS_MODEL_POOL])
		if not pool:
			raise RuntimeError("no LLM providers configured (set OPENROUTER_API_KEY, GOOGLE_API_KEY, or CEREBRAS_API_KEY)")
		self.rr = RoundRobin(pool)

	async def generate_html(self, slug: str, topic: str) -> tuple[str, str]:
		provider = self.rr.next()
		if provider.startswith("openrouter:"):
			model = provider.split(":", 1)[1]
			content = await self._via_openrouter(model, slug, topic)
			return content, f"openrouter:{model}"
		if provider.startswith("gemini:"):
			model = provider.split(":", 1)[1]
			content = await self._via_gemini(model, slug, topic)
			return content, f"gemini:{model}"
		if provider.startswith("cerebras:"):
			model = provider.split(":", 1)[1]
			content = await self._via_cerebras(model, slug, topic)
			return content, f"cerebras:{model}"
		raise RuntimeError("unknown provider")

	async def _via_openrouter(self, model: str, slug: str, topic: str) -> str:
		headers = {
			"Authorization": f"Bearer {settings.openrouter_api_key}",
			"Content-Type": "application/json",
			"HTTP-Referer": settings.app_base_url,
			"X-Title": settings.app_name,
		}
		prompt = self._page_prompt(slug, topic)
		payload: Dict[str, Any] = {
			"model": model,
			"messages": [
				{"role": "system", "content": self._system_instructions()},
				{"role": "user", "content": prompt},
			],
			"max_tokens": 4000,
			"temperature": 0.6,
		}
		async with httpx.AsyncClient(timeout=60) as client:
			resp = await client.post(OPENROUTER_URL, json=payload, headers=headers)
			resp.raise_for_status()
			data = resp.json()
			return data["choices"][0]["message"]["content"]

	async def _via_gemini(self, model: str, slug: str, topic: str) -> str:
		prompt = self._page_prompt(slug, topic)

		def _call_blocking() -> str:
			client = genai.Client(api_key=settings.google_api_key)
			resp = client.models.generate_content(
				model=model,
				contents=[
					self._system_instructions(),
					prompt,
				],
				config=GenerateContentConfig(
					response_modalities=["TEXT"],
					max_output_tokens=4000,
				),
			)
			return resp.text or ""

		loop = asyncio.get_running_loop()
		return await loop.run_in_executor(None, _call_blocking)

	async def _via_cerebras(self, model: str, slug: str, topic: str) -> str:
		prompt = self._page_prompt(slug, topic)

		def _call_blocking() -> str:
			client = Cerebras(api_key=settings.cerebras_api_key)
			resp = client.chat.completions.create(
				model=model,
				messages=[
					{"role": "system", "content": self._system_instructions()},
					{"role": "user", "content": prompt},
				],
			)
			return resp.choices[0].message.content  # type: ignore[attr-defined]

		loop = asyncio.get_running_loop()
		return await loop.run_in_executor(None, _call_blocking)

	def _system_instructions(self) -> str:
		return (
			"Return only a complete standalone HTML5 document. "
            "Understand from the given topic what the page is about. if it is game then make a fully featured game, or if it is a blog then make a blog post, or if it is a news article then make a news article, etc."
			"Make the document visually distinctive and tasteful, not generic. very important that the CSS and design is very tasteful and unique to the page."
			"No code fences, no markdown, no explanations, no comments. "
			"Must include <!doctype html>, <html>, <head> with <meta charset> and <title>, and <body>. "
			"Use inline <style> and <script> only."
		)

	def _page_prompt(self, slug: str, topic: str) -> str:
		base = settings.app_base_url.rstrip("/")
		return (
			f"Generate a page for slug '/{slug}'. Topic: {topic}. - Make it have good tastefuly UI, again {slug} "
			f"All internal links must be absolute paths under /<relevant to {slug}>/...,  "
			"Output only the HTML document."
		)


llm_client = LLMClient()