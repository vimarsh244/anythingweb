import itertools
import os
import asyncio
from typing import Any, Dict, List

import httpx
from google import genai
from google.genai.types import GenerateContentConfig

from .config import settings


OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
# pick a small set of generally-free models on OpenRouter; can be tuned later
OPENROUTER_MODEL_POOL = [
	"x-ai/grok-4-fast:free",
	"z-ai/glm-4.5-air:free",
	"qwen/qwen3-235b-a22b:free",
	"google/gemini-2.0-flash-exp:free",
	"openai/gpt-oss-20b:free",
	"mistralai/mistral-small-3.2-24b-instruct:free",
	"meta-llama/llama-4-maverick:free",
]

# Gemini free-tier model id (AI Studio) — 2.5 flash as per docs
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
		if not pool:
			raise RuntimeError("no LLM providers configured (set OPENROUTER_API_KEY or GOOGLE_API_KEY)")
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

	def _system_instructions(self) -> str:
		return (
			"You are an expert web author. Return a full standalone HTML5 document. "
			"Rules: valid <!doctype html>, include <meta> and <title>, inline <style> only, "
			"NO external scripts, avoid remote resources. At end include an HTML comment "
			"<!-- METADATA: {\"title\": ..., \"excerpt\": ..., \"links\": [{\"href\": ..., \"title\": ...}]} -->."
		)

	def _page_prompt(self, slug: str, topic: str) -> str:
		base = settings.app_base_url.rstrip("/")
		return (
			f"Generate a page for slug '/{slug}'. Topic: {topic}. "
			f"All internal links must be absolute paths under {base} (e.g., {base}/blog/..., {base}/games/...). "
			"Include a clear H1 title, navigation with a few internal links, and body content."
		)


llm_client = LLMClient()