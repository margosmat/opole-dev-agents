from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from demo_support import load_json

DATA_DIR = Path(__file__).with_name("data")
REMOTIVE_URL = "https://remotive.com/api/remote-jobs"


class ListingText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = False

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden = True
        if tag in {"br", "li", "p", "div", "h1", "h2", "h3"} and not self.hidden:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = False

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)

    def text(self) -> str:
        return "\n".join(" ".join(line.split()) for line in "".join(self.parts).splitlines() if line.strip())


def parse_remotive(raw: dict) -> dict:
    date = datetime.fromisoformat(raw["publication_date"])
    if date.tzinfo is None:
        date = date.replace(tzinfo=timezone.utc)
    link = urlsplit(raw["url"])
    if link.scheme != "https" or link.hostname not in {"remotive.com", "www.remotive.com"}:
        raise ValueError("Invalid Remotive listing URL")
    parser = ListingText()
    parser.feed(raw["description"])
    parser.close()
    return {
        "id": str(raw["id"]),
        "source": "Remotive",
        "url": raw["url"],
        "title": raw["title"],
        "company": raw["company_name"],
        "published_at": date.astimezone(timezone.utc).isoformat(),
        "location": raw.get("candidate_required_location") or "",
        "description": parser.text(),
    }


async def fetch_offers(source: str, seen: set[str], limit: int) -> tuple[list[dict], list[str]]:
    errors = []
    if source == "fixture":
        offers = [{**offer, "source": "fixture", "url": None} for offer in load_json(DATA_DIR / "jobs_demo.json")]
    else:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(REMOTIVE_URL, params={"category": "software-dev"})
            response.raise_for_status()
        offers = []
        for raw in response.json()["jobs"]:
            try:
                category = raw["category"].strip().casefold()
                if category not in {"software development", "software-dev"}:
                    continue
                offers.append(parse_remotive(raw))
            except (AttributeError, KeyError, ValueError, TypeError):
                errors.append("Pominięto rekord Remotive o nieprawidłowym formacie.")

    candidates = {}
    for offer in sorted(offers, key=lambda offer: offer["published_at"], reverse=True):
        if offer["id"] not in seen:
            candidates.setdefault(offer["id"], offer)
    return list(candidates.values())[:limit], errors
