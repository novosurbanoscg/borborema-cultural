from __future__ import annotations

import html
import json
import re
import unicodedata
from datetime import datetime, timedelta
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin
from urllib.request import Request, urlopen


MONTHS = {
    "janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4,
    "maio": 5, "junho": 6, "julho": 7, "agosto": 8, "setembro": 9,
    "outubro": 10, "novembro": 11, "dezembro": 12,
}
TICKET_HOSTS = ("sympla", "ingressolive", "ingresso", "eventbrite", "shotgun", "outgo")


class PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.meta: dict[str, str] = {}
        self.links: list[tuple[str, str]] = []
        self.text: list[str] = []
        self.json_ld: list[str] = []
        self._script_json = False
        self._in_ignored = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        data = {key.lower(): value or "" for key, value in attrs}
        if tag == "meta":
            key = (data.get("property") or data.get("name") or "").lower()
            value = data.get("content", "")
            if key and value:
                self.meta[key] = html.unescape(value).strip()
        elif tag == "a" and data.get("href"):
            self.links.append((data["href"], ""))
        elif tag == "script" and data.get("type", "").lower() == "application/ld+json":
            self._script_json = True
        elif tag in {"style", "script", "noscript"}:
            self._in_ignored = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._script_json = False
        if tag in {"style", "script", "noscript"}:
            self._in_ignored = False

    def handle_data(self, data: str) -> None:
        if self._script_json:
            self.json_ld.append(data)
        elif not self._in_ignored:
            clean = " ".join(data.split())
            if clean:
                self.text.append(clean)


def fetch_page(url: str) -> tuple[PageParser, str]:
    request = Request(url, headers={"User-Agent": "AgendaCulturalIndexer/0.1 (+local indexing)"})
    with urlopen(request, timeout=20) as response:
        body = response.read().decode(response.headers.get_content_charset() or "utf-8", errors="replace")
        final_url = response.geturl()
    parser = PageParser()
    parser.feed(body)
    return parser, final_url


def _event_from_jsonld(value: Any) -> dict[str, Any]:
    if isinstance(value, list):
        for item in value:
            found = _event_from_jsonld(item)
            if found:
                return found
    if isinstance(value, dict):
        if "@graph" in value:
            return _event_from_jsonld(value["@graph"])
        kind = value.get("@type", "")
        if kind == "Event" or (isinstance(kind, list) and "Event" in kind):
            return value
    return {}


def jsonld_event(raw_items: list[str]) -> dict[str, Any]:
    for item in raw_items:
        try:
            found = _event_from_jsonld(json.loads(item))
            if found:
                return found
        except json.JSONDecodeError:
            continue
    return {}


def find_ticket_url(links: list[tuple[str, str]], base_url: str) -> str | None:
    for href, _ in links:
        absolute = urljoin(base_url, href)
        lower = absolute.lower()
        if any(host in lower for host in TICKET_HOSTS):
            return absolute
    return None


def _plain(value: str) -> str:
    """Texto sem acentos para reconhecer variações de escrita em português."""
    return "".join(char for char in unicodedata.normalize("NFD", value) if not unicodedata.combining(char)).lower()


def _event_year(year: str | None, month: int, day: int) -> int:
    if year:
        return int(year)
    today = datetime.now().date()
    candidate = datetime(today.year, month, day).date()
    # Divulgação de eventos normalmente aponta para a próxima ocorrência, não para o ano anterior.
    return today.year + 1 if candidate < today - timedelta(days=30) else today.year


def parse_datetime(text: str) -> str | None:
    plain = _plain(text)
    today = datetime.now()
    relative = re.search(r"\b(hoje|amanha)\b", plain)
    if relative:
        date = today + timedelta(days=1 if relative.group(1) == "amanha" else 0)
        date_position = relative.end()
    else:
        date = None
        date_position = 0
    month_names = "|".join(MONTHS)
    pattern = re.compile(
        rf"\b(?P<day>[0-3]?\d)\s*(?:de\s+|/)\s*(?P<month>{month_names}|1[0-2]|0?\d)"
        rf"(?:\s*(?:de\s+|/)\s*(?P<year>20\d{{2}}))?",
        re.IGNORECASE,
    )
    match = pattern.search(plain)
    if not date and not match:
        return None
    if match:
        raw_month = match.group("month").lower()
        month = MONTHS.get(raw_month, int(raw_month) if raw_month.isdigit() else 0)
        try:
            date = datetime(_event_year(match.group("year"), month, int(match.group("day"))), month, int(match.group("day")))
        except ValueError:
            return None
        date_position = match.start()
    # Horários aparecem tanto antes quanto depois da data em cartazes.
    nearby = plain[max(0, date_position - 50):date_position + 80]
    time_match = re.search(
        r"\b(?:as|a\s*s|a\s+partir\s+das?)\s*(\d{1,2})(?:[:h](\d{2}))?",
        nearby,
        re.IGNORECASE,
    )
    if time_match:
        date = date.replace(hour=int(time_match.group(1)), minute=int(time_match.group(2) or 0))
    return date.isoformat(timespec="minutes")


def infer_location(text: str) -> tuple[str | None, str | None, str | None]:
    """Infere local, endereço e cidade, sem preencher dados quando não há evidência."""
    plain = _plain(text)
    address_match = re.search(r"\b(?:rua|r\.|avenida|av\.|travessa|praca|rodovia)\s+[^\n.!?]{3,150}", plain, re.IGNORECASE)
    address = text[address_match.start():address_match.end()].strip(" ,;:-") if address_match else None

    city = None
    city_match = re.search(r"\b(?:cidade|municipio)\s*(?:de|:)\s*([a-z][a-z .'-]{2,80})", plain, re.IGNORECASE)
    uf_match = re.search(r"(?:,|-)\s*([a-z][a-z .'-]{2,80})\s*/\s*[a-z]{2}\b", plain, re.IGNORECASE)
    selected_city = city_match or uf_match
    if selected_city:
        city = text[selected_city.start(1):selected_city.end(1)].strip(" ,;:-").title()

    labeled = re.search(r"\b(?:local(?:izacao)?|onde|endereco|local\s+do\s+evento)\s*[:\-]\s*([^\n.!?]{3,160})", plain, re.IGNORECASE)
    venue_match = re.search(
        r"\b(?:no|na|em)\s+((?:teatro|cine(?:ma)?|centro cultural|casa de cultura|museu|galeria|biblioteca|praca|parque|auditorio|igreja|escola|universidade|campus|bar|sesc|ses i)\b[^\n.!?]{0,120})",
        plain,
        re.IGNORECASE,
    )
    if labeled:
        value = text[labeled.start(1):labeled.end(1)].strip(" ,;:-")
        # Um endereço sozinho continua sendo informação valiosa, mas não é tratado como nome do espaço.
        venue = None if re.match(r"^(rua|r\.|avenida|av\.|travessa|praca|rodovia)\b", _plain(value)) else value
        address = address or (value if venue is None else None)
    elif venue_match:
        venue = text[venue_match.start(1):venue_match.end(1)].strip(" ,;:-")
    else:
        venue = None
    return venue, address, city


def find_location(text: str) -> tuple[str | None, str | None]:
    """Compatibilidade para consumidores que só precisam de local e endereço."""
    venue, address, _ = infer_location(text)
    return venue, address


def brief_description(text: str, limit: int = 320) -> str | None:
    clean = " ".join(text.split())
    if not clean:
        return None
    return clean if len(clean) <= limit else clean[:limit - 1].rsplit(" ", 1)[0] + "…"


def infer_title(text: str) -> str | None:
    first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
    if not first_line:
        return None
    date_start = re.search(r"\b(?:dia\s*)?[0-3]?\d\s*(?:de\s+|/)", first_line, re.IGNORECASE)
    candidate = first_line[:date_start.start()] if date_start else first_line
    return candidate.strip(" -–—:|")[:160] or first_line[:160]


def extract_from_text(text: str, source_url: str | None = None, title: str | None = None) -> dict[str, Any]:
    venue, address, city = infer_location(text)
    return {
        "title": title or infer_title(text),
        "event_url": source_url,
        "ticket_url": None,
        "short_description": brief_description(text),
        "starts_at": parse_datetime(text),
        "ends_at": None,
        "venue": venue,
        "address": address,
        "city": city,
        "raw_text": text,
    }


def extract_from_url(url: str) -> dict[str, Any]:
    page, final_url = fetch_page(url)
    structured = jsonld_event(page.json_ld)
    visible_text = "\n".join(page.text)
    location = structured.get("location", {})
    if isinstance(location, list):
        location = location[0] if location else {}
    address_data = location.get("address", {}) if isinstance(location, dict) else {}
    if isinstance(address_data, str):
        address_data = {"streetAddress": address_data}
    title = structured.get("name") or page.meta.get("og:title") or page.meta.get("twitter:title")
    description = structured.get("description") or page.meta.get("og:description") or page.meta.get("description")
    result = extract_from_text(visible_text, source_url=final_url, title=title)
    result.update({
        "title": title or result["title"],
        "event_url": structured.get("url") or final_url,
        "ticket_url": structured.get("offers", {}).get("url") if isinstance(structured.get("offers"), dict) else find_ticket_url(page.links, final_url),
        "short_description": brief_description(description or visible_text),
        "starts_at": structured.get("startDate") or result["starts_at"],
        "ends_at": structured.get("endDate") or result["ends_at"],
        "venue": location.get("name") or result["venue"] if isinstance(location, dict) else result["venue"],
        "address": address_data.get("streetAddress") or result["address"],
        "city": address_data.get("addressLocality") or result["city"],
    })
    return result
