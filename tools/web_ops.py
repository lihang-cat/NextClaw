"""
NextClaw Desktop - Atomic tools: web operations (search, fetch, screenshot, http)
"""
from __future__ import annotations

import base64
import json
from typing import Any

import httpx

from .base import MCPToolBase


class WebSearchTool(MCPToolBase):
    name = "web_search"
    description = "Search the web via DuckDuckGo and return relevant page titles, URLs, and snippets"

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query keywords"},
                "max_results": {"type": "integer", "default": 10, "description": "Maximum number of results to return"},
            },
            "required": ["query"],
        }

    async def execute(self, query: str, max_results: int = 10, **_kw: Any) -> list[dict[str, str]]:
        try:
            from ddgs import DDGS
        except ImportError:
            # Fallback: scrape DuckDuckGo HTML lite via httpx
            return await self._search_via_httpx(query, max_results)

        results = []
        with DDGS() as ddgs:
            for r in ddgs.text(query, max_results=max_results):
                results.append({
                    "title": r.get("title", ""),
                    "url": r.get("href", ""),
                    "snippet": r.get("body", ""),
                })
        return results if results else [{"title": "No results found", "url": "", "snippet": ""}]

    async def _search_via_httpx(self, query: str, max_results: int) -> list[dict[str, str]]:
        """Fallback search via DuckDuckGo HTML lite endpoint when ddgs library is not installed."""
        async with httpx.AsyncClient(follow_redirects=True) as client:
            resp = await client.get(
                "https://lite.duckduckgo.com/lite/",
                params={"q": query},
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=15,
            )
        # Parse the simple HTML table format of DDG lite
        text = resp.text
        results = []
        # DDG lite uses <a class="result__a"> for titles and <td class="result__snippet"> for snippets
        import re
        title_pattern = re.compile(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.DOTALL)
        snippet_pattern = re.compile(r'class="result__snippet"[^>]*>(.*?)</td>', re.DOTALL)

        titles = title_pattern.findall(text)
        snippets = snippet_pattern.findall(text)

        for i in range(min(len(titles), max_results)):
            url, title = titles[i]
            snippet = snippets[i].strip() if i < len(snippets) else ""
            # Clean up HTML entities
            title = re.sub(r'<[^>]+>', '', title).strip()
            snippet = re.sub(r'<[^>]+>', '', snippet).strip()
            results.append({"title": title, "url": url, "snippet": snippet})

        return results if results else [{"title": "No results found", "url": "", "snippet": "ddgs library not installed, and HTML fallback yielded no results"}]


class FetchWebpageTool(MCPToolBase):
    name = "fetch_webpage"
    description = "Fetch a webpage URL and convert its HTML content to clean Markdown text"

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Webpage URL to fetch"},
                "max_length": {"type": "integer", "default": 5000, "description": "Maximum text length to return (truncated if longer)"},
            },
            "required": ["url"],
        }

    async def execute(self, url: str, max_length: int = 5000, **_kw: Any) -> str:
        async with httpx.AsyncClient(follow_redirects=True) as client:
            resp = await client.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=20)

        if resp.status_code != 200:
            return f"HTTP {resp.status_code}: failed to fetch {url}"

        html = resp.text

        try:
            from markdownify import markdownify as md
            text = md(html, heading_style="ATX")
        except ImportError:
            # Fallback: extract text using lxml (already installed)
            from lxml.html import fromstring, HtmlElement
            doc = fromstring(html)
            # Remove script/style elements
            for tag in doc.xpath("//script | //style | //noscript"):
                tag.drop_tree()
            text = doc.text_content()

        text = text.strip()
        if len(text) > max_length:
            text = text[:max_length] + f"\n... (truncated, total {len(text)} chars)"
        return text


class BrowseScreenshotTool(MCPToolBase):
    name = "browse_screenshot"
    description = "Open a webpage in a headless browser and take a screenshot, returned as base64-encoded image for VLM analysis"

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Webpage URL to screenshot"},
                "width": {"type": "integer", "default": 1280, "description": "Viewport width in pixels"},
                "height": {"type": "integer", "default": 720, "description": "Viewport height in pixels"},
                "wait_ms": {"type": "integer", "default": 2000, "description": "Milliseconds to wait for page to render before screenshot"},
            },
            "required": ["url"],
        }

    async def execute(
        self, url: str, width: int = 1280, height: int = 720,
        wait_ms: int = 2000, **_kw: Any,
    ) -> str:
        try:
            from playwright.async_api import async_playwright
        except ImportError:
            return (
                "Playwright is not installed. Install it with:\n"
                "  pip install playwright\n"
                "  playwright install chromium\n"
                "Then retry this tool."
            )

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            page = await browser.new_page(viewport={"width": width, "height": height})
            await page.goto(url, timeout=30000, wait_until="domcontentloaded")
            await page.wait_for_timeout(wait_ms)
            screenshot_bytes = await page.screenshot(type="png", full_page=False)
            await browser.close()

        b64 = base64.b64encode(screenshot_bytes).decode("ascii")
        return f"Screenshot of {url} (base64 PNG image, {len(screenshot_bytes)} bytes):\ndata:image/png;base64,{b64}"


class HttpRequestTool(MCPToolBase):
    name = "http_request"
    description = "Send a generic HTTP request (GET/POST/PUT/DELETE/PATCH) to any URL with custom headers and body"

    @property
    def input_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "method": {
                    "type": "string",
                    "enum": ["GET", "POST", "PUT", "DELETE", "PATCH"],
                    "description": "HTTP method",
                },
                "url": {"type": "string", "description": "Request URL"},
                "headers": {"type": "object", "description": "Request headers as key-value pairs"},
                "body": {"type": "string", "description": "Request body (for POST/PUT/PATCH)"},
                "timeout": {"type": "integer", "default": 30, "description": "Request timeout in seconds"},
            },
            "required": ["method", "url"],
        }

    async def execute(
        self, method: str, url: str,
        headers: dict[str, str] | None = None,
        body: str | None = None,
        timeout: int = 30, **_kw: Any,
    ) -> dict[str, Any]:
        method = method.upper()
        req_headers = headers or {}
        req_body = body or None

        async with httpx.AsyncClient(follow_redirects=True) as client:
            resp = await client.request(
                method=method,
                url=url,
                headers=req_headers,
                content=req_body,
                timeout=timeout,
            )

        resp_body = resp.text
        if len(resp_body) > 5000:
            resp_body = resp_body[:5000] + f"\n... (truncated, total {len(resp.text)} chars)"

        return {
            "status_code": resp.status_code,
            "headers": dict(resp.headers),
            "body": resp_body,
        }