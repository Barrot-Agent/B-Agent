"""Source adapters: URL in, :class:`Document` out.

Adapters are intentionally small and read-only.  Optional dependencies (the
YouTube transcript client) are imported lazily so the rest of the pipeline runs
on plain stdlib.  Every adapter records the canonical URL; callers never invent
a source.
"""

from __future__ import annotations

import html as html_module
import json
import os
import xml.etree.ElementTree as ET
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .models import (
    AdapterUnavailable,
    Document,
    FetchError,
    IngestItem,
    RateLimitStop,
    normalise,
    read_text,
)

USER_AGENT = "BarrotInfiniteIngest/1.0 (+https://github.com/Barrot-Agent)"
DEFAULT_TIMEOUT = 25
DEFAULT_MIN_INTERVAL = 1.5
DEFAULT_SEARXNG_URL = "http://127.0.0.1:8888"
MAX_HTML_CHARS = 2_000_000
MAX_OAI_PMH_PAGES = 5


class RateLimiter:
    """Per-host minimum interval between requests."""

    def __init__(self, min_interval: float = DEFAULT_MIN_INTERVAL, clock=None, sleep=None):
        self.min_interval = min_interval
        self._clock = clock or time.monotonic
        self._sleep = sleep or time.sleep
        self._last: dict[str, float] = {}

    def wait(self, url: str) -> None:
        """Sleep just enough to respect the host interval."""
        host = urllib.parse.urlsplit(url).netloc
        last = self._last.get(host)
        if last is not None:
            elapsed = self._clock() - last
            if elapsed < self.min_interval:
                self._sleep(self.min_interval - elapsed)
        self._last[host] = self._clock()


def _http_get(url: str, headers: dict | None = None, timeout: int = DEFAULT_TIMEOUT) -> str:
    """Fetch a URL as text; map HTTP errors to pipeline errors."""
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
            **(headers or {}),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read(MAX_HTML_CHARS)
            charset = response.headers.get_content_charset() or "utf-8"
    except urllib.error.HTTPError as exc:
        if exc.code in (429, 503):
            raise RateLimitStop(f"rate limited by {url} (HTTP {exc.code})") from exc
        raise FetchError(f"HTTP {exc.code} for {url}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise FetchError(f"network error for {url}: {exc}") from exc
    return payload.decode(charset, "replace")


def strip_html(markup: str) -> tuple[str, str]:
    """Return ``(text, title)`` from an HTML document."""
    title_match = re.search(r"(?is)<title[^>]*>(.*?)</title>", markup)
    title = normalise(html_module.unescape(title_match.group(1))) if title_match else ""
    body = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", markup)
    body = re.sub(r"(?s)<[^>]+>", " ", body)
    return normalise(html_module.unescape(body)), title


def infer_kind(url: str) -> str:
    """Infer a source kind from a URL."""
    host = urllib.parse.urlsplit(url).netloc.lower()
    path = urllib.parse.urlsplit(url).path.lower()
    if "youtube.com" in host or "youtu.be" in host:
        return "video"
    if "arxiv.org" in host or "pubmed" in host or "openalex.org" in host:
        return "paper"
    if _looks_oai_pmh(url):
        return "oai"
    if host == "protocols.io" or host.endswith(".protocols.io"):
        return "protocol"
    if "wikipedia.org" in host:
        return "article"
    if "news.ycombinator.com" in host:
        return "discussion"
    if "github.com" in host or "raw.githubusercontent.com" in host:
        return "code"
    if path.endswith(".pdf"):
        return "paper"
    return "web"


class SourceFetcher:
    """Dispatch a queued item to the right adapter.

    Args:
        min_interval: Seconds between requests to one host.
        timeout: HTTP timeout.
        http_get: Injectable transport with signature ``(url, headers) -> str``.
        limiter: Injectable rate limiter.
    """

    def __init__(
        self,
        min_interval: float = DEFAULT_MIN_INTERVAL,
        timeout: int = DEFAULT_TIMEOUT,
        http_get=None,
        limiter: RateLimiter | None = None,
    ):
        self.timeout = timeout
        self.http_get = http_get or _http_get
        self.limiter = limiter or RateLimiter(min_interval)

    # -- transport --------------------------------------------------------

    def _get(self, url: str, headers: dict | None = None) -> str:
        self.limiter.wait(url)
        try:
            return self.http_get(url, headers)
        except TypeError:
            # Injected transports may accept only the URL.
            return self.http_get(url)

    def fetch(self, item: IngestItem) -> Document:
        """Fetch one item and return its text with provenance."""
        kind = item.kind if item.kind and item.kind != "auto" else infer_kind(item.url)
        if item.path:
            path = Path(item.path)
            if not path.exists():
                raise FetchError(f"local cache missing: {item.path}")
            text = read_text(path)
            return Document(
                url=item.url,
                kind=kind,
                title=item.title or path.stem,
                text=text,
                fetch_mode="local_cache",
                extra={"cache_path": str(path)},
            )
        if kind == "video":
            return self._youtube(item, kind)
        if kind == "protocol":
            return self._protocols(item, kind)
        if kind == "oai" or (kind == "paper" and _looks_oai_pmh(item.url)):
            query = urllib.parse.parse_qsl(urllib.parse.urlsplit(item.url).query)
            verb = next((v for k, v in query if k.lower() == "verb"), "")
            if not verb:
                raise FetchError(
                    f"OAI-PMH URL must include verb= parameter: {item.url}"
                )
            if kind == "oai" and verb.lower() == "getrecord":
                return self._oai(item, kind)
            return self._oai_pmh(item, kind)
        if kind == "paper":
            return self._paper(item, kind)
        if kind == "article":
            return self._wikipedia(item, kind)
        if kind == "discussion":
            return self._hackernews(item, kind)
        if kind == "code":
            return self._github(item, kind)
        return self._web(item, kind)

    # -- adapters ---------------------------------------------------------

    def _youtube(self, item: IngestItem, kind: str) -> Document:
        match = re.search(r"(?:v=|youtu\.be/|shorts/)([\w-]{11})", item.url)
        if not match:
            raise FetchError(f"cannot extract video id from {item.url}")
        video_id = match.group(1)
        try:
            from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise AdapterUnavailable(
                "youtube-transcript-api is not installed for this interpreter; "
                "use the dedicated venv or a local transcript file"
            ) from exc
        try:
            transcript = YouTubeTranscriptApi().fetch(
                video_id, languages=["en", "en-US", "en-GB"]
            )
            text = " ".join(segment.text.strip() for segment in transcript)
        except Exception as exc:  # pragma: no cover - network dependent
            raise FetchError(f"transcript fetch failed for {video_id}: {exc}") from exc
        return Document(
            url=item.url,
            kind=kind,
            title=item.title or video_id,
            text=text,
            extra={"video_id": video_id},
        )

    def _paper(self, item: IngestItem, kind: str) -> Document:
        url = item.url
        if "arxiv.org" in url:
            return self._arxiv(item, kind)
        if "pubmed" in url:
            return self._pubmed(item, kind)
        if "openalex.org" in url:
            return self._openalex(item, kind)
        return self._web(item, kind)

    def _arxiv(self, item: IngestItem, kind: str) -> Document:
        match = re.search(r"(\d{4}\.\d{4,5})", item.url)
        if not match:
            raise FetchError(f"cannot extract arXiv id from {item.url}")
        arxiv_id = match.group(1)
        xml = self._get(f"https://export.arxiv.org/api/query?id_list={arxiv_id}")
        # The Atom feed's top-level <title> is the query description
        # (e.g. "arXiv Query: search_query=&id_list=..."). The paper's own
        # title/summary/published live inside <entry>. Extract the entry
        # block first so _tag doesn't grab the feed description.
        entry_match = re.search(r"<entry[^>]*>(.*?)</entry>", xml, re.DOTALL)
        entry = entry_match.group(1) if entry_match else xml
        title = _tag(entry, "title") or item.title or arxiv_id
        summary = _tag(entry, "summary")
        published = _tag(entry, "published")
        if not summary:
            raise FetchError(f"empty arXiv abstract for {arxiv_id}")
        authors = _all_tags(entry, "name")
        return Document(
            url=item.url,
            kind=kind,
            title=title,
            text=f"{title}\n\n{summary}",
            published=published,
            extra={"arxiv_id": arxiv_id, "authors": authors},
        )

    def _wikipedia(self, item: IngestItem, kind: str) -> Document:
        title = urllib.parse.unquote(item.url.rsplit("/wiki/", 1)[-1]).replace("_", " ")
        title = urllib.parse.unquote(title.split("#", 1)[0])
        query = urllib.parse.urlencode(
            {
                "action": "query",
                "prop": "extracts",
                "explaintext": "1",
                "format": "json",
                "redirects": "1",
                "titles": title,
            }
        )
        payload = json.loads(self._get(f"https://en.wikipedia.org/w/api.php?{query}"))
        pages = payload.get("query", {}).get("pages", {})
        extract = next((page.get("extract", "") for page in pages.values()), "")
        if not extract:
            raise FetchError(f"no Wikipedia extract for {title!r}")
        return Document(url=item.url, kind=kind, title=item.title or title, text=extract)

    def _hackernews(self, item: IngestItem, kind: str) -> Document:
        match = re.search(r"(?:id=|item/)(\d+)", item.url)
        if not match:
            raise FetchError(f"cannot extract Hacker News item id from {item.url}")
        story = json.loads(self._get(f"https://hn.algolia.com/api/v1/items/{match.group(1)}"))
        lines = [story.get("title") or item.title or "Hacker News item"]
        if story.get("text"):
            lines.append(strip_html(story["text"])[0])
        for child in _hn_children(story.get("children", []), limit=40):
            lines.append(child)
        return Document(
            url=item.url,
            kind=kind,
            title=item.title or story.get("title", ""),
            text="\n".join(lines),
        )

    def _pubmed(self, item: IngestItem, kind: str) -> Document:
        match = re.search(r"/(\d{6,9})", item.url)
        if not match:
            raise FetchError(f"cannot extract PubMed id from {item.url}")
        pmid = match.group(1)
        params = {"db": "pubmed", "id": pmid, "retmode": "xml"}
        api_key = os.environ.get("NCBI_API_KEY")
        if api_key:
            params["api_key"] = api_key
        xml = self._get(
            "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?"
            + urllib.parse.urlencode(params)
        )
        title = _tag(xml, "ArticleTitle") or item.title or pmid
        abstract = " ".join(_all_tags(xml, "AbstractText"))
        if not abstract:
            raise FetchError(f"no PubMed abstract for {pmid}")
        return Document(url=item.url, kind=kind, title=title, text=f"{title}\n\n{abstract}")

    def _openalex(self, item: IngestItem, kind: str) -> Document:
        work_id = item.url.rsplit("/", 1)[-1]
        openalex_url = f"https://api.openalex.org/works/{urllib.parse.quote(work_id, safe='')}"
        mailto = os.environ.get("OPENALEX_MAILTO", "").strip()
        if mailto:
            openalex_url += "?" + urllib.parse.urlencode({"mailto": mailto})
        work = json.loads(self._get(openalex_url))
        title = work.get("title") or item.title
        index = work.get("abstract_inverted_index") or {}
        positions: list[tuple[int, str]] = []
        for word, slots in index.items():
            positions.extend((position, word) for position in slots)
        abstract = normalise(" ".join(word for _, word in sorted(positions)))
        if not abstract:
            raise FetchError(f"no OpenAlex abstract for {item.url}")
        return Document(
            url=item.url,
            kind=kind,
            title=title,
            text=f"{title}\n\n{abstract}",
            published=str(work.get("publication_date") or ""),
        )

    def _github(self, item: IngestItem, kind: str) -> Document:
        match = re.match(
            r"https?://github\.com/([^/]+)/([^/]+)/(?:blob|raw)/([^/]+)/(.+)", item.url
        )
        if match:
            owner, repo, ref, path = match.groups()
            raw_url = f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{path}"
            text = self._get(raw_url)
            return Document(url=item.url, kind=kind, title=item.title or path, text=text)
        match = re.match(r"https?://github\.com/([^/]+)/([^/]+)/?$", item.url)
        if not match:
            raise FetchError(f"unsupported GitHub URL: {item.url}")
        owner, repo = match.groups()
        headers = {"Accept": "application/vnd.github.raw+json"}
        token = os.environ.get("GITHUB_MCP_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        text = self._get(f"https://api.github.com/repos/{owner}/{repo}/readme", headers)
        return Document(
            url=item.url,
            kind=kind,
            title=item.title or f"{owner}/{repo} README",
            text=text,
        )

    def _oai(self, item: IngestItem, kind: str) -> Document:
        """OAI-PMH endpoint; URL must already include verb= parameters."""
        if "verb=" not in item.url:
            raise FetchError(f"OAI-PMH URL must include verb= parameter: {item.url}")
        xml = self._get(item.url)
        record_match = re.search(r"<record[^>]*>(.*?)</record>", xml, re.DOTALL)
        if not record_match:
            raise FetchError(f"no <record> in OAI-PMH response from {item.url}")
        record = record_match.group(1)
        title = (_tag(record, "dc:title") or _tag(record, "title")
                 or item.title or "OAI-PMH record")
        creators = _all_tags(record, "dc:creator") + _all_tags(record, "creator")
        description = _tag(record, "dc:description") or _tag(record, "description")
        date = _tag(record, "dc:date") or _tag(record, "date")
        identifiers = _all_tags(record, "dc:identifier") + _all_tags(record, "identifier")
        text = title + (f"\n\n{description}" if description else "")
        if not text.strip() or text == "OAI-PMH record":
            raise FetchError(f"empty OAI-PMH record from {item.url}")
        return Document(
            url=item.url,
            kind=kind,
            title=title,
            text=text,
            published=date,
            extra={"creators": creators, "identifiers": identifiers},
        )

    def _protocols(self, item: IngestItem, kind: str) -> Document:
        """Fetch a public protocols.io page and extract its JSON-LD metadata."""
        markup = self._get(item.url)
        article = None
        script_pattern = r"<script\b([^>]*)>(.*?)</script\s*>"
        for match in re.finditer(
            script_pattern, markup, re.DOTALL | re.IGNORECASE
        ):
            if not re.search(r"application/ld\+json", match.group(1), re.IGNORECASE):
                continue
            try:
                payload = json.loads(match.group(2).strip())
            except (json.JSONDecodeError, TypeError):
                continue
            article = _find_jsonld_article(payload)
            if article:
                break

        body_text, html_title = strip_html(markup)
        if not article:
            if not body_text:
                raise FetchError(f"empty protocols.io page for {item.url}")
            return Document(url=item.url, kind=kind, title=item.title or html_title, text=body_text)

        title_value = article.get("headline") or article.get("name") or item.title or html_title
        title = normalise(_jsonld_text(title_value))
        description = normalise(_jsonld_text(article.get("description") or ""))
        authors = _jsonld_authors(article.get("author"))
        parts = [part for part in (title, description, body_text) if part]
        text = "\n\n".join(parts)
        if not text:
            raise FetchError(f"empty protocols.io article for {item.url}")
        identifier = _jsonld_text(article.get("identifier") or "")
        doi_match = re.search(r"10\.\d{4,9}/[^\s<>\"']+", identifier)
        doi = doi_match.group(0).rstrip(".,;)") if doi_match else identifier
        keywords = article.get("keywords") or ""
        if isinstance(keywords, list):
            keywords = [normalise(_jsonld_text(value)) for value in keywords if _jsonld_text(value)]
        else:
            keywords = normalise(_jsonld_text(keywords))
        return Document(
            url=item.url,
            kind=kind,
            title=title or item.title or html_title,
            text=text,
            published=str(article.get("datePublished") or article.get("dateCreated") or ""),
            extra={"doi": doi, "authors": authors, "keywords": keywords},
        )

    def _oai_pmh(self, item: IngestItem, kind: str) -> Document:
        """Harvest one bounded OAI-PMH response sequence as Dublin Core text."""
        current_url = item.url
        records: list[str] = []
        identifiers: list[str] = []
        pages = 0
        next_token = ""
        while current_url and pages < MAX_OAI_PMH_PAGES:
            payload = self._get(current_url, {"Accept": "application/xml"})
            if re.search(r"<!\s*(?:DOCTYPE|ENTITY)", payload, re.IGNORECASE):
                raise FetchError("OAI-PMH response contains a prohibited document type declaration")
            try:
                root = ET.fromstring(payload)
            except ET.ParseError as exc:
                raise FetchError(f"invalid OAI-PMH XML from {current_url}: {exc}") from exc
            if _xml_local_name(root.tag) != "oai-pmh":
                body, title = strip_html(payload)
                if not body:
                    raise FetchError(f"response is not OAI-PMH XML: {current_url}")
                return Document(url=item.url, kind=kind, title=item.title or title, text=body)
            pages += 1
            errors = [node for node in root.iter() if _xml_local_name(node.tag) == "error"]
            if errors:
                code = errors[0].attrib.get("code", "unknown")
                message = normalise(" ".join(errors[0].itertext()))
                raise FetchError(f"OAI-PMH error {code}: {message}")
            for record in (node for node in root.iter() if _xml_local_name(node.tag) == "record"):
                header = next(
                    (node for node in record if _xml_local_name(node.tag) == "header"),
                    None,
                )
                if header is not None and header.attrib.get("status") == "deleted":
                    continue
                metadata = next(
                    (node for node in record if _xml_local_name(node.tag) == "metadata"),
                    None,
                )
                if metadata is None:
                    continue
                dc = next(
                    (
                        node for node in metadata.iter()
                        if _xml_local_name(node.tag) in {"dc", "oai_dc"}
                    ),
                    metadata,
                )
                fields: list[str] = []
                for element in dc.iter():
                    name = _xml_local_name(element.tag)
                    value = normalise(" ".join(element.itertext()))
                    if value and name not in {"dc", "oai_dc"}:
                        fields.append(f"{name}: {value}")
                if fields:
                    records.append("\n".join(fields))
                if header is not None:
                    identifier = next(
                        (
                            normalise(" ".join(node.itertext()))
                            for node in header
                            if _xml_local_name(node.tag) == "identifier"
                        ),
                        "",
                    )
                    if identifier:
                        identifiers.append(identifier)
            token_node = next(
                (
                    node for node in root.iter()
                    if _xml_local_name(node.tag) == "resumptiontoken"
                ),
                None,
            )
            next_token = (
                normalise(" ".join(token_node.itertext()))
                if token_node is not None else ""
            )
            if not next_token:
                current_url = ""
            else:
                parts = urllib.parse.urlsplit(item.url)
                # OAI-PMH requires a resumptionToken request to contain no
                # other protocol arguments.
                query = urllib.parse.urlencode(
                    [("verb", "ListRecords"), ("resumptionToken", next_token)]
                )
                current_url = urllib.parse.urlunsplit(
                    (parts.scheme, parts.netloc, parts.path, query, "")
                )

        if not records:
            raise FetchError(
                "OAI-PMH response contained no usable Dublin Core records: "
                f"{item.url}"
            )
        text = "\n\n---\n\n".join(records)
        return Document(
            url=item.url,
            kind=kind,
            title=item.title or (records[0].splitlines()[0].split(": ", 1)[-1][:160]),
            text=text,
            extra={
                "oai_identifiers": identifiers,
                "records_count": len(records),
                "pages_fetched": pages,
                "resumption_token": next_token,
                "pagination_truncated": bool(next_token),
            },
        )

    def _web(self, item: IngestItem, kind: str) -> Document:
        text, title = strip_html(self._get(item.url))
        if not text:
            raise FetchError(f"empty page at {item.url}")
        return Document(url=item.url, kind=kind, title=item.title or title, text=text)


# -- parsing helpers ------------------------------------------------------


def _looks_oai_pmh(url: str) -> bool:
    """Recognize common OAI-PMH endpoint paths or explicit OAI verbs."""
    parsed = urllib.parse.urlsplit(url)
    path = parsed.path.lower()
    query = {key.lower() for key, _ in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)}
    return "verb" in query or bool(re.search(r"(?:^|/)(?:oai|oai2|oai/request)(?:/|$)", path))


def _xml_local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].split(":")[-1].lower()


def _find_jsonld_article(value):
    if isinstance(value, list):
        for child in value:
            found = _find_jsonld_article(child)
            if found:
                return found
    elif isinstance(value, dict):
        types = value.get("@type", [])
        types = [types] if isinstance(types, str) else types if isinstance(types, list) else []
        if any(
            str(item).rsplit("/", 1)[-1].lower()
            in {"article", "scholarlyarticle", "medicalscholarlyarticle"}
            for item in types
        ):
            return value
        graph = value.get("@graph")
        if graph is not None:
            return _find_jsonld_article(graph)
    return None


def _jsonld_text(value) -> str:
    if isinstance(value, dict):
        return normalise(str(value.get("name") or value.get("value") or value.get("@id") or ""))
    if isinstance(value, list):
        return normalise("; ".join(_jsonld_text(item) for item in value if _jsonld_text(item)))
    return normalise(str(value or ""))


def _jsonld_authors(value) -> list[str]:
    if value is None:
        return []
    values = value if isinstance(value, list) else [value]
    return [name for item in values if (name := _jsonld_text(item))]


def _tag(xml: str, name: str) -> str:
    match = re.search(rf"<{name}[^>]*>(.*?)</{name}>", xml, re.DOTALL)
    return normalise(html_module.unescape(match.group(1))) if match else ""


def _all_tags(xml: str, name: str) -> list[str]:
    return [
        normalise(html_module.unescape(match.group(1)))
        for match in re.finditer(rf"<{name}[^>]*>(.*?)</{name}>", xml, re.DOTALL)
    ]


def _hn_children(children: list[dict], limit: int = 40) -> list[str]:
    out: list[str] = []
    for child in children:
        if len(out) >= limit:
            break
        text = strip_html(child.get("text") or "")[0]
        if text:
            out.append(text)
        out.extend(_hn_children(child.get("children", []), limit - len(out)))
    return out


def searxng_search(
    query: str,
    *,
    base_url: str = DEFAULT_SEARXNG_URL,
    limit: int = 10,
    kind: str = "",
    http_get=None,
) -> list[IngestItem]:
    """Discover URLs through the local SearXNG instance.

    Discovery only; nothing is ingested here.  Results are queued, then fetched
    through the normal adapters and deduped by the ledger.
    """
    get = http_get or _http_get
    params = urllib.parse.urlencode({"q": query, "format": "json", "language": "en"})
    payload = json.loads(get(f"{base_url.rstrip('/')}/search?{params}"))
    items: list[IngestItem] = []
    for result in payload.get("results", []):
        url = result.get("url", "")
        if not url:
            continue
        inferred = infer_kind(url)
        if kind and inferred != kind:
            continue
        items.append(IngestItem(url=url, kind=inferred, title=result.get("title", "")))
        if len(items) >= limit:
            break
    return items


def seed_local(item: IngestItem, path: str) -> IngestItem:
    """Return a copy of ``item`` bound to a local transcript file."""
    return IngestItem(
        url=item.url,
        kind=item.kind,
        title=item.title,
        capability=item.capability,
        path=path,
        added_at=item.added_at,
    )
