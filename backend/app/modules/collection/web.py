from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from ipaddress import ip_address, ip_network
import re
import socket
from threading import BoundedSemaphore
from time import monotonic
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from app.modules.jobs.service import JobError


MAX_BODY_CHARS = 50_000
MAX_RESPONSE_BYTES = 2_000_000
MAX_REDIRECTS = 4
REDIRECTS = {301, 302, 303, 307, 308}
_DNS_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="collection-dns")
_DNS_SLOTS = BoundedSemaphore(8)
_NAT64 = (ip_network("64:ff9b::/96"), ip_network("64:ff9b:1::/48"))
_DOMAIN = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_ENCODING = re.compile(rb"""charset\s*=\s*["']?([a-zA-Z0-9._-]+)""", re.I)


def _unsafe_url() -> JobError:
    return JobError("UNSAFE_WEB_URL", "仅可访问公开的 HTTP(S) 网页地址", retryable=False)


def _public_address(value):
    address = ip_address(value)
    if address.version == 6:
        if address.ipv4_mapped:
            address = address.ipv4_mapped
        elif address.sixtofour or address.teredo or any(address in network for network in _NAT64):
            raise _unsafe_url()
    if not address.is_global or address.is_multicast or address.is_reserved:
        raise _unsafe_url()
    return address


def normalize_url(value: str) -> str:
    if not 1 <= len(value) <= 2048 or re.search(r"[\s\x00-\x20\x7f\\]", value):
        raise _unsafe_url()
    try:
        original = urlsplit(value)
        target = httpx.URL(value)
        host = target.raw_host.decode("ascii").rstrip(".")
        port = original.port
    except (ValueError, UnicodeError, httpx.InvalidURL):
        raise _unsafe_url() from None
    if (
        target.scheme not in {"http", "https"}
        or not host
        or "@" in original.netloc
        or "%" in host
        or port not in {None, 443 if target.scheme == "https" else 80}
    ):
        raise _unsafe_url()
    try:
        literal = ip_address(host)
    except ValueError:
        if not _DOMAIN.fullmatch(host) or host.endswith((".local", ".localhost", ".internal", ".onion")):
            raise _unsafe_url() from None
    else:
        _public_address(literal)
        if literal.version == 6:
            host = f"[{literal.compressed}]"
    path, _, query = target.raw_path.decode("ascii").partition("?")
    return urlunsplit((target.scheme, host, path or "/", query, ""))


def resolve_public_ip(host: str, port: int, timeout: float) -> str:
    try:
        literal = ip_address(host)
    except ValueError:
        deadline = monotonic() + timeout
        if not _DNS_SLOTS.acquire(timeout=timeout):
            raise JobError("WEB_FETCH_TIMEOUT", "网页地址解析超时")
        try:
            future = _DNS_POOL.submit(socket.getaddrinfo, f"{host}.", port, type=socket.SOCK_STREAM)
        except BaseException:
            _DNS_SLOTS.release()
            raise
        future.add_done_callback(lambda _: _DNS_SLOTS.release())
        try:
            records = future.result(timeout=max(0, deadline - monotonic()))
        except FutureTimeout:
            raise JobError("WEB_FETCH_TIMEOUT", "网页地址解析超时") from None
        except OSError:
            raise JobError("WEB_DNS_FAILED", "无法解析网页地址") from None
        addresses = list(dict.fromkeys(_public_address(record[4][0]) for record in records))
        if not addresses:
            raise JobError("WEB_DNS_FAILED", "无法解析网页地址")
        return str(addresses[0])
    return str(_public_address(literal))


def parse_published_at(value: str | None) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        stamp = datetime.fromisoformat(value.strip())
    except ValueError:
        try:
            stamp = parsedate_to_datetime(value)
        except (ValueError, TypeError, OverflowError):
            return None
    try:
        return stamp.replace(tzinfo=stamp.tzinfo or timezone.utc).astimezone(timezone.utc)
    except OverflowError:
        return None


def clean_text(value: str) -> str:
    return " ".join(value.replace("\x00", "").split())


class _PageParser(HTMLParser):
    _ignored = {"script", "style", "noscript", "template", "nav", "footer", "aside", "svg", "form", "iframe"}
    _blocks = {"article", "main", "section", "div", "p", "li", "blockquote", "pre", "br", "tr"}
    _blocks.update(f"h{level}" for level in range(1, 7))
    _metadata = (
        "og:title", "og:site_name", "article:published_time", "og:published_time",
        "datepublished", "publishdate", "pubdate", "citation_publication_date",
    )

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden: list[str] = []
        self.main: list[str] = []
        self.title: list[str] = []
        self.body: list[str] = []
        self.preferred: list[str] = []
        self.meta: dict[str, str] = {}
        self.in_title = False
        self.in_head = False

    def handle_starttag(self, tag, attrs):
        if tag in self._ignored:
            self.hidden.append(tag)
        if self.hidden:
            return
        if tag == "head":
            self.in_head = True
        elif tag == "title":
            self.in_title = True
        elif tag in {"main", "article"}:
            self.main.append(tag)
        if tag in self._blocks:
            self.handle_data("\n")
        if tag == "meta":
            values = dict(attrs)
            key = (values.get("property") or values.get("name") or values.get("itemprop") or "").lower()
            if key in self._metadata and values.get("content"):
                self.meta.setdefault(key, clean_text(values["content"]))

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
            return
        if tag == "head":
            self.in_head = False
        elif tag == "title":
            self.in_title = False
        elif tag in self._blocks:
            self.handle_data("\n")
            if self.main and tag == self.main[-1]:
                self.main.pop()

    def handle_data(self, data):
        if self.hidden:
            return
        if self.in_title:
            self.title.append(data)
        elif not self.in_head:
            self.body.append(data)
            if self.main:
                self.preferred.append(data)


@dataclass(frozen=True)
class WebPage:
    title: str | None
    source_name: str | None
    published_at: datetime | None
    body_text: str


def _extract_page(content: bytes, media_type: str, encoding: str | None) -> WebPage:
    detected = _ENCODING.search(content[:4096]) if media_type != "text/plain" else None
    try:
        decoded = content.decode(encoding or (detected[1].decode() if detected else "utf-8"), "replace")
    except LookupError:
        decoded = content.decode("utf-8", "replace")
    if media_type == "text/plain":
        text = "\n".join(filter(None, map(clean_text, decoded.splitlines())))[:MAX_BODY_CHARS]
        return WebPage(None, None, None, text)
    parser = _PageParser()
    parser.feed(decoded)
    parser.close()
    blocks = "\n".join(filter(None, map(clean_text, "".join(parser.preferred).splitlines())))
    if len(blocks) < 60:
        blocks = "\n".join(filter(None, map(clean_text, "".join(parser.body).splitlines())))
    title = parser.meta.get("og:title") or clean_text("".join(parser.title))
    published_at = next(
        (stamp for key in parser._metadata[2:] if (stamp := parse_published_at(parser.meta.get(key)))),
        None,
    )
    return WebPage(
        title[:255] or None, (parser.meta.get("og:site_name") or "")[:255] or None,
        published_at, blocks[:MAX_BODY_CHARS],
    )


def _remaining(deadline: float) -> float:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise JobError("WEB_FETCH_TIMEOUT", "网页请求超时")
    return remaining


def _read_page(response, deadline: float) -> WebPage:
    status = response.status_code
    if not 200 <= status < 300:
        raise JobError(
            "WEB_FETCH_HTTP_ERROR", f"来源返回 HTTP {status}",
            retryable=status in {408, 425, 429} or status >= 500,
        )
    media_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
    if media_type not in {"text/html", "application/xhtml+xml", "text/plain"}:
        raise JobError("WEB_CONTENT_TYPE_UNSUPPORTED", "来源未返回可读网页", retryable=False)
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise JobError("WEB_ENCODING_UNSUPPORTED", "来源返回了不支持的响应编码", retryable=False)
    content = bytearray()
    for chunk in response.iter_bytes():
        _remaining(deadline)
        content.extend(chunk)
        if len(content) > MAX_RESPONSE_BYTES:
            raise JobError("WEB_RESPONSE_TOO_LARGE", "网页大小超过抓取上限", retryable=False)
    page = _extract_page(content, media_type, response.charset_encoding)
    if not page.body_text:
        raise JobError("WEB_BODY_UNAVAILABLE", "网页没有可用正文", retryable=False)
    return page


def fetch_page(source_url: str, timeout: float, record, on_success=None) -> WebPage:
    deadline = monotonic() + timeout
    target = normalize_url(source_url)
    for hop in range(MAX_REDIRECTS + 1):
        url = httpx.URL(target)
        try:
            address = resolve_public_ip(url.host, 443 if url.scheme == "https" else 80, _remaining(deadline))
        except JobError:
            with record("validate_url", source_url if hop == 0 else target):
                raise
        # Use a fresh connection for each origin, with the checked address as the socket target.
        with httpx.Client(trust_env=False, follow_redirects=False) as client:
            with record("fetch_url", source_url if hop == 0 else target) as call:
                try:
                    with client.stream(
                        "GET", url.copy_with(host=address),
                        headers={"Host": url.netloc.decode("ascii"), "Accept-Encoding": "identity",
                                 "Accept": "text/html, application/xhtml+xml, text/plain"},
                        extensions={"sni_hostname": url.host},
                        timeout=httpx.Timeout(min(_remaining(deadline), 5)),
                    ) as response:
                        if response.status_code in REDIRECTS:
                            location = response.headers.get("location")
                            if not location:
                                raise JobError("WEB_REDIRECT_INVALID", "来源未提供跳转地址", retryable=False)
                            call.summary = f"来源返回 HTTP {response.status_code} 跳转"
                        else:
                            page = _read_page(response, deadline)
                            call.summary = f"已读取正文 {len(page.body_text)} 字符"
                            if on_success:
                                call.persist = lambda db: on_success(db, page)
                            return page
                        try:
                            target = normalize_url(urljoin(target, location))
                        except (ValueError, UnicodeError):
                            raise JobError(
                                "WEB_REDIRECT_INVALID", "来源提供的跳转地址无效", retryable=False,
                            ) from None
                        if hop == MAX_REDIRECTS:
                            raise JobError("WEB_REDIRECT_LIMIT", "网页跳转次数超过上限", retryable=False)
                except httpx.TimeoutException:
                    raise JobError("WEB_FETCH_TIMEOUT", "网页请求超时") from None
                except httpx.HTTPError:
                    raise JobError("WEB_FETCH_UNAVAILABLE", "无法读取来源网页") from None
