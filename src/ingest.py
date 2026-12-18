"""Fetch curated RSS/Atom feeds and persist new articles."""

import hashlib
import logging
import re
from contextlib import closing
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser
import httpx
import yaml

from src import db

LOGGER = logging.getLogger(__name__)
TRACKING_PARAMETERS = {
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "ref",
    "source",
}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def strip_html(value: str) -> str:
    parser = _TextExtractor()
    try:
        parser.feed(value)
        parser.close()
        text = " ".join(parser.parts)
    except Exception:
        text = re.sub(r"<[^>]*>", " ", value)
    return " ".join(text.split())


def canonicalize_url(value: str) -> str | None:
    try:
        parts = urlsplit(value.strip())
        if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
            return None
        query = [
            (key, val)
            for key, val in parse_qsl(parts.query, keep_blank_values=True)
            if not key.lower().startswith("utm_") and key.lower() not in TRACKING_PARAMETERS
        ]
        return urlunsplit(
            (parts.scheme.lower(), parts.netloc.lower(), parts.path, urlencode(query), "")
        )
    except ValueError:
        return None


def _published_at(entry: Any) -> str | None:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed:
        return datetime(*parsed[:6], tzinfo=timezone.utc).isoformat()
    raw = entry.get("published") or entry.get("updated")
    if raw:
        try:
            value = parsedate_to_datetime(raw)
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc).isoformat()
        except (TypeError, ValueError, OverflowError):
            return None
    return None


def _entry_text(entry: Any) -> str:
    content = entry.get("content") or []
    raw = content[0].get("value", "") if content else entry.get("summary", "")
    return strip_html(raw)[:4000]


def ingest(config_path: str = "config.yaml", sources_path: str = "sources.yaml") -> int:
    with Path(config_path).open(encoding="utf-8") as file:
        config = yaml.safe_load(file)
    with Path(sources_path).open(encoding="utf-8") as file:
        sources = yaml.safe_load(file).get("feeds", [])

    pipeline = config["pipeline"]
    delivery = config["delivery"]
    now = datetime.now(timezone.utc).isoformat()
    added = 0
    with closing(db.connect(delivery["db_path"])) as connection:
        with httpx.Client(
            timeout=pipeline["request_timeout_seconds"],
            headers={"User-Agent": pipeline["user_agent"]},
            follow_redirects=True,
        ) as client:
            for feed in sources:
                name, url = feed["name"], feed["url"]
                cached = db.get_feed_cache(connection, name)
                headers: dict[str, str] = {}
                if cached and cached["url"] == url:
                    if cached["etag"]:
                        headers["If-None-Match"] = cached["etag"]
                    if cached["last_modified"]:
                        headers["If-Modified-Since"] = cached["last_modified"]
                try:
                    response = client.get(url, headers=headers)
                    if response.status_code == 304:
                        db.set_feed_cache(
                            connection,
                            name,
                            url,
                            cached["etag"] if cached else None,
                            cached["last_modified"] if cached else None,
                            now,
                        )
                        continue
                    response.raise_for_status()
                    parsed = feedparser.parse(response.content)
                    for entry in parsed.entries[: pipeline["max_items_per_feed"]]:
                        canonical = canonicalize_url(entry.get("link", ""))
                        if not canonical:
                            LOGGER.warning("Skipping entry with invalid article URL in %s", name)
                            continue
                        title = strip_html(entry.get("title", "")).strip() or canonical
                        snippet = _entry_text(entry)
                        content_hash = hashlib.sha256(
                            f"{title}\n{snippet}".encode("utf-8")
                        ).hexdigest()
                        added += db.insert_item(
                            connection,
                            {
                                "canonical_url": canonical,
                                "content_hash": content_hash,
                                "source": name,
                                "title": title[:1000],
                                "snippet": snippet,
                                "published_at": _published_at(entry),
                                "fetched_at": now,
                            },
                        )
                    db.set_feed_cache(
                        connection,
                        name,
                        url,
                        response.headers.get("ETag"),
                        response.headers.get("Last-Modified"),
                        now,
                    )
                except (httpx.HTTPError, ValueError, KeyError) as error:
                    LOGGER.warning("Feed %s failed: %s", name, error)
                except Exception:
                    LOGGER.exception("Unexpected error processing feed %s", name)

    LOGGER.info("Ingested %d new articles", added)
    return added
