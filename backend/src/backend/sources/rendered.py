"""Render public sources with Chromium and extract their readable text."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
import time
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit

from lxml import html as lxml_html
from playwright.async_api import (
    Browser,
    BrowserContext,
    Download,
    Page,
    Route,
    async_playwright,
)
from playwright.async_api import (
    Error as PlaywrightError,
)
from playwright.async_api import (
    TimeoutError as PlaywrightTimeoutError,
)

from .reader import (
    PublicSourceRequest,
    PublicSourceResult,
    SourceReadError,
    _canonical_url,
    _HtmlBlocks,
    _normalize_text,
    _open_public_response,
    _pdf_byte_limit,
    _read_body,
    _request_model,
    _resolve_public_url,
    _result_from_blocks,
    _TooManyFragments,
    parse_public_pdf,
)

_HTML_TYPES = frozenset({"text/html", "application/xhtml+xml"})
_PDF_TYPES = frozenset({"application/pdf", "application/octet-stream"})
_BLOCKED_RESOURCE_TYPES = frozenset({"image", "media", "font", "manifest"})
_CHALLENGE_MARKERS = (
    "just a moment",
    "attention required",
    "cf-challenge",
    "请完成安全验证",
    "访问验证",
    "验证码",
)
_MIN_EXTRACTED_TEXT = 80
_NOISE_ATTR_RE = re.compile(
    r"(?:^|[\s_-])(?:nav|navigation|topnav|menu|footer|copyright|share|"
    r"related|recommend|breadcrumb|cookie|banner|sidebar|toolbar|search|"
    r"login|qrcode)(?:$|[\s_-])|导航|页脚|页头|版权|分享|推荐|相关|面包屑|二维码",
    re.IGNORECASE,
)
_BLOCKED_TAGS = frozenset(
    {
        "script",
        "style",
        "noscript",
        "template",
        "svg",
        "canvas",
        "nav",
        "footer",
        "aside",
        "button",
        "input",
        "select",
        "textarea",
        "iframe",
    }
)
_BLOCKED_ROLES = frozenset(
    {"navigation", "banner", "contentinfo", "complementary", "search", "dialog"}
)


@dataclass(frozen=True, slots=True)
class RenderedDocument:
    final_url: str
    content_type: str
    title: str = ""
    html: str | None = None
    body: bytes | None = None


async def aread_public_source(
    request: PublicSourceRequest | dict[str, Any],
) -> PublicSourceResult:
    """Render a public page or download its PDF and return versioned evidence."""
    request_model = _request_model(request)
    deadline = time.monotonic() + request_model.timeout_seconds
    canonical_url, _, _ = _resolve_public_url(str(request_model.url), deadline=deadline)
    rendered = await _render(canonical_url, request_model, deadline)
    fetched_at = datetime.now(UTC)
    if rendered.body is not None:
        pdf_request = request_model
        if not request_model.title and rendered.title:
            pdf_request = request_model.model_copy(update={"title": rendered.title})
        return parse_public_pdf(
            rendered.body,
            final_url=rendered.final_url,
            request=pdf_request,
            fetched_at=fetched_at,
        )
    if not rendered.html:
        raise SourceReadError("empty_content", "source returned an empty document")
    blocks = _extract_blocks(
        rendered.html,
        url=rendered.final_url,
        max_blocks=request_model.max_fragments,
    )
    if not blocks:
        raise SourceReadError("empty_content", "source contains no readable text")
    title = request_model.title or rendered.title or _document_title(rendered.html)
    if not title:
        title = next(
            (text for tag, text in blocks if tag.startswith("h")),
            "未命名公开来源",
        )
    final_url, _ = _canonical_url(rendered.final_url)
    return _result_from_blocks(
        blocks,
        request_model=request_model,
        final_url=final_url,
        media_type="text/html",
        title=title,
        fetched_at=fetched_at,
    )


async def _render(
    url: str,
    request: PublicSourceRequest,
    deadline: float,
    *,
    host_validator: Callable[[str], bool] | None = None,
) -> RenderedDocument:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            headless=True,
            chromium_sandbox=False,
            args=["--disable-dev-shm-usage", "--disable-gpu"],
            timeout=_remaining_ms(deadline),
        )
        try:
            context = await browser.new_context(
                **_context_options(browser),
            )
            blocked = await _install_guards(context, deadline, host_validator)
            page = await context.new_page()
            downloads: list[Download] = []
            page.on("download", lambda download: downloads.append(download))
            page.on("popup", lambda popup: asyncio.create_task(popup.close()))
            try:
                response = await page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=_remaining_ms(deadline),
                )
            except PlaywrightTimeoutError as error:
                raise SourceReadError(
                    "network_error",
                    "source request timed out",
                    retryable=True,
                ) from error
            except PlaywrightError as error:
                if downloads:
                    body = await _download_body(downloads, _pdf_byte_limit(request))
                    return RenderedDocument(
                        final_url=_safe_final_url(page.url, url),
                        content_type="application/pdf",
                        body=body,
                    )
                if blocked:
                    raise SourceReadError(
                        "unsafe_url",
                        "source URL must resolve to a public address",
                    ) from error
                raise SourceReadError(
                    "network_error",
                    "source could not be reached",
                    retryable=True,
                ) from error
            if response is None:
                if downloads:
                    body = await _download_body(downloads, _pdf_byte_limit(request))
                    return RenderedDocument(
                        final_url=_safe_final_url(page.url, url),
                        content_type="application/pdf",
                        body=body,
                    )
                raise SourceReadError(
                    "network_error",
                    "source could not be reached",
                    retryable=True,
                )
            if response.status >= 400:
                raise SourceReadError(
                    "http_error",
                    f"source returned HTTP {response.status}",
                    retryable=response.status >= 500,
                )
            header_type = response.headers.get("content-type", "")
            media_type = header_type.split(";", 1)[0].strip().lower()
            final_url = _safe_final_url(page.url, url)
            if media_type in _PDF_TYPES:
                body = await _read_pdf_body(
                    response, context, downloads, _pdf_byte_limit(request), deadline
                )
                if not body.startswith(b"%PDF-"):
                    code = (
                        "pdf_parse_error"
                        if media_type == "application/pdf"
                        else "unsupported_content_type"
                    )
                    message = (
                        "source has an invalid PDF header"
                        if media_type == "application/pdf"
                        else "source is not a supported document"
                    )
                    raise SourceReadError(code, message)
                return RenderedDocument(
                    final_url=final_url,
                    content_type="application/pdf",
                    body=body,
                )
            if media_type not in _HTML_TYPES:
                raise SourceReadError(
                    "unsupported_content_type", "source is not a supported document"
                )
            title = await _page_title(page)
            await _wait_for_network_idle(page, deadline)
            pdf_url = _embedded_pdf_url(page)
            if pdf_url is not None:
                body = await asyncio.to_thread(
                    _fetch_embedded_pdf,
                    pdf_url,
                    deadline,
                    _pdf_byte_limit(request),
                )
                if body.startswith(b"%PDF-"):
                    return RenderedDocument(
                        final_url=final_url,
                        content_type="application/pdf",
                        title=title,
                        body=body,
                    )
            html = await _rendered_html(page, request, deadline)
            return RenderedDocument(
                final_url=final_url,
                content_type="text/html",
                title=title,
                html=html,
            )
        finally:
            await browser.close()


def _context_options(browser: Browser) -> dict[str, Any]:
    version = browser.version.split(".", 1)[0]
    return {
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            f"Chrome/{version}.0.0.0 Safari/537.36"
        ),
        "locale": "zh-CN",
        "timezone_id": "Asia/Shanghai",
        "viewport": {"width": 1440, "height": 900},
        "service_workers": "block",
        "accept_downloads": True,
        "java_script_enabled": True,
        "ignore_https_errors": False,
    }


async def _install_guards(
    context: BrowserContext,
    deadline: float,
    host_validator: Callable[[str], bool] | None,
) -> set[str]:
    cache: dict[str, tuple[str, ...]] = {}
    blocked: set[str] = set()
    dns_slots = asyncio.Semaphore(4)

    async def guard(route: Route) -> None:
        request_url = route.request.url
        parsed = _split_http_url(request_url)
        if parsed is None:
            if request_url.startswith(("data:", "blob:", "about:")):
                await route.continue_()
            else:
                await route.abort()
            return
        if route.request.resource_type in _BLOCKED_RESOURCE_TYPES:
            await route.abort()
            return
        host, port = parsed
        try:
            addresses = await _public_addresses(
                host,
                port,
                cache,
                dns_slots,
                deadline,
                host_validator or _is_public_address,
            )
        except SourceReadError:
            blocked.add(request_url)
            await route.abort()
            return
        if addresses is None:
            blocked.add(request_url)
            await route.abort()
            return
        await route.continue_()

    await context.route("**/*", guard)

    async def block_websocket(websocket: Any) -> None:
        await websocket.close()

    await context.route_web_socket("**/*", block_websocket)
    return blocked


def _is_public_address(address: str) -> bool:
    try:
        return ipaddress.ip_address(address).is_global
    except ValueError:
        return False


def _split_http_url(url: str) -> tuple[str, int] | None:
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return None
    return parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)


async def _public_addresses(
    host: str,
    port: int,
    cache: dict[str, tuple[str, ...]],
    slots: asyncio.Semaphore,
    deadline: float,
    validator: Callable[[str], bool],
) -> tuple[str, ...] | None:
    key = f"{host}:{port}"
    cached = cache.get(key)
    if cached is not None:
        return cached
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise SourceReadError(
            "network_error", "source request timed out", retryable=True
        )
    async with slots:
        try:
            infos = await asyncio.wait_for(
                asyncio.get_running_loop().run_in_executor(
                    None, socket.getaddrinfo, host, port, 0, socket.SOCK_STREAM
                ),
                timeout=remaining,
            )
        except (TimeoutError, OSError, socket.gaierror):
            return None
    addresses: list[str] = []
    for info in infos:
        address = str(info[4][0])
        if not validator(address):
            return None
        addresses.append(address)
    if not addresses:
        return None
    result = tuple(dict.fromkeys(addresses))
    cache[key] = result
    return result


async def _read_pdf_body(
    response: Any,
    context: BrowserContext,
    downloads: list[Download],
    limit: int,
    deadline: float,
) -> bytes:
    try:
        body = await response.body()
    except PlaywrightError:
        body = b""
    if body.startswith(b"%PDF-"):
        _check_size(len(body), limit)
        return body
    if downloads:
        return await _download_body(downloads, limit)
    try:
        api_response = await context.request.get(
            response.url,
            max_redirects=0,
            timeout=_remaining_ms(deadline),
        )
    except PlaywrightError as error:
        raise SourceReadError(
            "network_error", "source response could not be read", retryable=True
        ) from error
    if not api_response.ok:
        raise SourceReadError(
            "http_error",
            f"source returned HTTP {api_response.status}",
            retryable=api_response.status >= 500,
        )
    declared = api_response.headers.get("content-length", "")
    if declared.isdigit():
        _check_size(int(declared), limit)
    body = await api_response.body()
    _check_size(len(body), limit)
    return body


async def _download_body(downloads: list[Download], limit: int) -> bytes:
    download = downloads[0]
    try:
        path = await download.path()
    except PlaywrightError as error:
        raise SourceReadError(
            "network_error", "source download failed", retryable=True
        ) from error
    if path is None:
        raise SourceReadError("empty_content", "source returned an empty document")
    file_path = Path(path)
    _check_size(file_path.stat().st_size, limit)
    return file_path.read_bytes()


def _check_size(size: int, limit: int) -> None:
    if size > limit:
        raise SourceReadError(
            "response_too_large", "source response exceeds the configured size limit"
        )


async def _page_title(page: Page) -> str:
    try:
        return _normalize_text(await page.title())
    except PlaywrightError:
        return ""


async def _wait_for_network_idle(page: Page, deadline: float) -> None:
    try:
        await page.wait_for_load_state(
            "networkidle", timeout=min(5_000, _remaining_ms(deadline))
        )
    except PlaywrightTimeoutError:
        pass


def _embedded_pdf_url(page: Page) -> str | None:
    for frame in page.frames:
        frame_url = frame.url
        if not frame_url.startswith(("http://", "https://")):
            continue
        parts = urlsplit(frame_url)
        path = parts.path.lower()
        if path.endswith(".pdf"):
            return frame_url
        if "pdfjs" not in path and "viewer.html" not in path:
            continue
        files = parse_qs(parts.query).get("file") or []
        if not files:
            continue
        candidate = urljoin(frame_url, files[0])
        if urlsplit(candidate).path.lower().endswith(".pdf"):
            return candidate
    return None


def _fetch_embedded_pdf(url: str, deadline: float, limit: int) -> bytes:
    connection = None
    response = None
    try:
        connection, response, _ = _open_public_response(url, deadline)
        if response.status >= 400:
            raise SourceReadError(
                "http_error",
                f"source returned HTTP {response.status}",
                retryable=response.status >= 500,
            )
        return _read_body(response, limit, deadline)
    finally:
        if response is not None:
            response.close()
        if connection is not None:
            connection.close()


async def _rendered_html(
    page: Page, request: PublicSourceRequest, deadline: float
) -> str:
    await _wait_for_network_idle(page, deadline)
    for _ in range(10):
        if deadline - time.monotonic() <= 0:
            break
        try:
            await page.evaluate("window.scrollBy(0, window.innerHeight)")
        except PlaywrightError:
            break
        await asyncio.sleep(0.2)
    last_length = -1
    stable_since: float | None = None
    while deadline - time.monotonic() > 0:
        try:
            length = await page.evaluate(
                "document.body ? document.body.innerText.length : 0"
            )
        except PlaywrightError:
            break
        now = time.monotonic()
        if length == last_length:
            if stable_since is not None and now - stable_since >= 0.5:
                break
        else:
            last_length = length
            stable_since = now
        await asyncio.sleep(0.2)
    best_frame = page.main_frame
    best_text = ""
    for frame in page.frames:
        try:
            text = await frame.locator("body").inner_text(timeout=1_000)
        except PlaywrightError:
            continue
        if len(text) > len(best_text):
            best_frame = frame
            best_text = text
    lowered = best_text.lower()
    if len(best_text) < 800 and any(marker in lowered for marker in _CHALLENGE_MARKERS):
        raise SourceReadError("blocked_by_site", "source requires browser verification")
    try:
        html = await best_frame.content()
    except PlaywrightError as error:
        raise SourceReadError(
            "render_failed", "source page could not be rendered", retryable=True
        ) from error
    _check_size(len(html.encode("utf-8")), request.max_bytes)
    return html


def _safe_final_url(page_url: str, fallback: str) -> str:
    if page_url.startswith(("http://", "https://")):
        return page_url
    return fallback


def _remaining_ms(deadline: float) -> int:
    return max(int((deadline - time.monotonic()) * 1000), 1)


def _extract_blocks(html: str, *, url: str, max_blocks: int) -> list[tuple[str, str]]:
    cleaned = _clean_html(html)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        import trafilatura

        try:
            xml = trafilatura.extract(
                cleaned,
                url=url,
                output_format="xml",
                include_tables=True,
                include_links=False,
                include_comments=False,
                favor_recall=True,
                deduplicate=True,
                target_language="zh",
            )
        except Exception:  # noqa: BLE001 - fall back to the built-in parser
            xml = None
    blocks = _blocks_from_xml(xml, max_blocks) if xml else []
    if _text_length(blocks) < _MIN_EXTRACTED_TEXT:
        fallback = _fallback_blocks(cleaned, max_blocks)
        if _text_length(fallback) > _text_length(blocks):
            blocks = fallback
    heading = _first_body_heading(cleaned)
    if heading is not None and not any(
        tag.startswith("h") and text == heading[1] for tag, text in blocks
    ):
        blocks.insert(0, heading)
    return blocks


def _fallback_blocks(cleaned: str, max_blocks: int) -> list[tuple[str, str]]:
    parser = _HtmlBlocks(max_blocks=max_blocks)
    try:
        parser.feed(cleaned)
        parser.close()
        parser.finish()
    except _TooManyFragments as error:
        raise SourceReadError(
            "too_many_fragments", "HTML document contains too many text blocks"
        ) from error
    except (ValueError, AssertionError) as error:
        raise SourceReadError(
            "parse_error", "HTML document could not be parsed"
        ) from error
    return parser.blocks


def _blocks_from_xml(xml: str, max_blocks: int) -> list[tuple[str, str]]:
    try:
        root = lxml_html.fromstring(xml)
    except (lxml_html.etree.ParserError, ValueError):
        return []
    main = root if root.tag == "main" else root.find(".//main")
    if main is None:
        return []
    blocks: list[tuple[str, str]] = []
    table_row = 0

    def add(tag: str, text: str) -> None:
        normalized = _normalize_text(text)
        if not normalized:
            return
        if len(blocks) >= max_blocks:
            raise SourceReadError(
                "too_many_fragments", "HTML document contains too many text blocks"
            )
        blocks.append((tag, normalized))

    for element in main:
        tag = element.tag
        if tag == "head":
            add(str(element.get("rend") or "h2"), "".join(element.itertext()))
        elif tag == "p":
            add("p", "".join(element.itertext()))
        elif tag == "list":
            for item in element.iter("item"):
                add("li", "".join(item.itertext()))
        elif tag == "table":
            for row in element.iter("row"):
                table_row += 1
                cells = [
                    _normalize_text("".join(cell.itertext()))
                    for cell in row.findall("cell")
                ]
                cells = [cell for cell in cells if cell]
                if cells:
                    add(f"td:{table_row}", " ".join(cells))
        elif tag == "quote":
            add("blockquote", "".join(element.itertext()))
        elif tag == "code":
            add("pre", "".join(element.itertext()))
    return blocks


def _text_length(blocks: list[tuple[str, str]]) -> int:
    return sum(len(text) for _, text in blocks)


def _document_title(html: str) -> str:
    try:
        tree = lxml_html.fromstring(html)
    except (lxml_html.etree.ParserError, ValueError):
        return ""
    return _normalize_text(tree.findtext(".//title") or "")


def _first_body_heading(html: str) -> tuple[str, str] | None:
    try:
        tree = lxml_html.fromstring(html)
    except (lxml_html.etree.ParserError, ValueError):
        return None
    body = tree.find("body")
    if body is None:
        body = tree
    for element in body.iter():
        if not isinstance(element.tag, str) or not re.fullmatch(
            r"h[1-6]", element.tag, re.IGNORECASE
        ):
            continue
        text = _normalize_text("".join(element.itertext()))
        if text:
            return element.tag.lower(), text
    return None


def _clean_html(html: str) -> str:
    try:
        tree = lxml_html.fromstring(html)
    except (lxml_html.etree.ParserError, ValueError):
        return html
    for element in list(tree.iter()):
        if not isinstance(element.tag, str):
            continue
        tag = element.tag.lower()
        if tag == "form":
            if any(
                element.find(f".//{child}") is not None
                for child in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "table")
            ):
                _unwrap(element)
            else:
                _drop(element)
            continue
        if tag in _BLOCKED_TAGS:
            _drop(element)
            continue
        body_element = tree.find("body")
        if tag == "header" and (
            element.getparent() is body_element or element.getparent() is tree
        ):
            _drop(element)
            continue
        if element.get("role", "").lower() in _BLOCKED_ROLES:
            _drop(element)
            continue
        if _is_hidden(element):
            _drop(element)
            continue
        attributes = " ".join(
            element.get(name, "") for name in ("class", "id", "aria-label")
        )
        if _NOISE_ATTR_RE.search(attributes):
            _drop(element)
    try:
        return lxml_html.tostring(tree, encoding="unicode")
    except (lxml_html.etree.ParserError, ValueError):
        return html


def _drop(element: Any) -> None:
    parent = element.getparent()
    if parent is not None:
        parent.remove(element)


def _unwrap(element: Any) -> None:
    parent = element.getparent()
    if parent is None:
        return
    index = parent.index(element)
    for child in list(element):
        parent.insert(index, child)
        index += 1
    parent.remove(element)


def _is_hidden(element: Any) -> bool:
    if element.get("hidden") is not None:
        return True
    if element.get("aria-hidden", "").lower() == "true":
        return True
    style = element.get("style", "").replace(" ", "").lower()
    return "display:none" in style or "visibility:hidden" in style
