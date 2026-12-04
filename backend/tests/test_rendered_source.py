"""Verify browser rendering, deterministic cleaning and embedded PDFs."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from playwright.async_api import async_playwright

from backend.sources import PublicSourceRequest, SourceReadError, read_public_source
from backend.sources.rendered import (
    RenderedDocument,
    _embedded_pdf_url,
    _extract_blocks,
    _render,
)


@contextmanager
def serve(routes: dict[str, tuple[str, bytes]]) -> Generator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            content_type, body = routes.get(
                self.path, ("text/plain; charset=utf-8", b"not found")
            )
            status = 200 if self.path in routes else 404
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def request_for(url: str) -> PublicSourceRequest:
    return PublicSourceRequest.model_validate(
        {
            "url": url,
            "publisher": "测试学院",
            "scope_year": 2027,
            "timeout_seconds": 20,
        }
    )


def render(url: str) -> RenderedDocument:
    return asyncio.run(
        _render(
            url,
            request_for(url),
            time.monotonic() + 20,
            host_validator=lambda _: True,
        )
    )


def test_extract_blocks_removes_portal_noise_and_keeps_structure():
    html = """
    <html><head><title>通知</title></head><body>
    <nav>首页 新闻 通知公告 联系我们</nav>
    <div class="sidebar">热门推荐</div>
    <form action="/search">
      <main>
        <h1>2027年推免复试方案</h1>
        <p>申请材料包括成绩单、推荐信和个人陈述。所有材料须在2026年9月10日前
        提交到学院研究生办公室，逾期不再受理。</p>
        <table>
          <tr><th>材料</th><th>要求</th></tr>
          <tr><td>成绩单</td><td>加盖公章</td></tr>
        </table>
      </main>
    </form>
    <footer>版权所有</footer>
    <script>var tracking = true;</script>
    </body></html>
    """
    blocks = _extract_blocks(html, url="https://example.org/notice", max_blocks=100)
    text = "\n".join(quote for _, quote in blocks)
    assert "2027年推免复试方案" in text
    assert "申请材料包括成绩单" in text
    assert "首页" not in text
    assert "热门推荐" not in text
    assert "版权所有" not in text
    assert any(tag.startswith("td:") for tag, _ in blocks)


def test_rendered_page_includes_javascript_content():
    html = """
    <html><head><title>测试通知</title></head><body>
    <nav>首页 新闻 通知公告</nav>
    <div id="app">加载中</div>
    <script>
      setTimeout(function () {
        document.getElementById("app").innerHTML =
          "<h1>动态通知</h1><p>动态注入的申请条件。</p>";
      }, 200);
    </script>
    <footer>版权所有</footer>
    </body></html>
    """
    with serve({"/notice": ("text/html; charset=utf-8", html.encode())}) as base:
        document = render(f"{base}/notice")
        assert document.html is not None
        blocks = _extract_blocks(document.html, url=document.final_url, max_blocks=100)
        text = "\n".join(quote for _, quote in blocks)
        assert document.title == "测试通知"
        assert "动态注入的申请条件" in text
        assert "首页" not in text
        assert "版权所有" not in text


def test_rendered_page_uses_iframe_article():
    article = (
        "<html><head><title>嵌入页</title></head><body><article>"
        "<h1>嵌入通知标题</h1><p>"
        + "复试安排包括机试和面试，考生须携带身份证和准考证。" * 8
        + "</p></article></body></html>"
    )
    main = (
        "<html><head><title>通知</title></head><body>"
        "<p>主页面占位</p><iframe src='/article'></iframe></body></html>"
    )
    with serve(
        {
            "/notice": ("text/html; charset=utf-8", main.encode()),
            "/article": ("text/html; charset=utf-8", article.encode()),
        }
    ) as base:
        document = render(f"{base}/notice")
        assert document.html is not None
        blocks = _extract_blocks(document.html, url=document.final_url, max_blocks=100)
        text = "\n".join(quote for _, quote in blocks)
        assert document.title == "通知"
        assert "嵌入通知标题" in text
        assert "复试安排包括机试和面试" in text


def test_embedded_pdf_viewer_url_is_resolved():
    page_html = (
        "<html><head><title>通知</title></head><body>"
        "<h1>通知</h1><iframe src='/system/resource/pdfjs/"
        "viewer.html?file=%2Fnotice.pdf'></iframe></body></html>"
    )
    with serve({"/notice": ("text/html; charset=utf-8", page_html.encode())}) as base:

        async def detect() -> str | None:
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(
                    headless=True,
                    chromium_sandbox=False,
                    args=["--disable-dev-shm-usage", "--disable-gpu"],
                )
                try:
                    page = await browser.new_page()
                    await page.goto(f"{base}/notice")
                    await page.wait_for_load_state("load")
                    return _embedded_pdf_url(page)
                finally:
                    await browser.close()

        assert asyncio.run(detect()) == f"{base}/notice.pdf"


def test_browser_reader_rejects_private_url_before_launch():
    with pytest.raises(SourceReadError) as error:
        read_public_source(
            {
                "url": "http://127.0.0.1:1/notice",
                "publisher": "测试学院",
                "scope_year": 2027,
            }
        )
    assert error.value.code == "unsafe_url"
    assert not error.value.retryable
