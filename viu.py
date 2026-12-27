"""
The series of Viu, an official service with Korean, Turkish and other Asian series and Arabic subtitles.
JustWatch doesn't know it in Arab countries. Its public pages are read, and kept for a week.
"""

import json
import os
import re
import time

import arabic_subs
from arabic_subs import fetch_page, parallel

SITE = "https://www.viu.com/ott"
KEEP = 7 * 86400
MOST_PAGES = 15
CATEGORIES = {"ko": "korean", "tr": "turkish", "zh": "chinese|asian", "ja": "japanese|asian"}  # by the language of a series
ARABIC = "6"  # its number for the language
_SEASON = re.compile(r"\s*(?:-\s*)?\b(?:season\s*|s)(\d+)$", re.I)


def _data(path: str) -> dict:
    """What a page is made of. Empty if it can't be read, for example because Viu isn't in that country."""
    found = re.search(r'id="__NEXT_DATA__"[^>]*>(.*?)</script>', fetch_page(f"{SITE}/{path}"), re.S)
    try:
        return json.loads(found.group(1))["props"]["pageProps"] if found else {}
    except (ValueError, KeyError, TypeError):
        return {}


def _listed(page: dict) -> list[dict]:
    """The series on a page of a category. `free` is about the last episode, so it is true for all of them."""
    chunks = [chunk for key, value in (page.get("fallback") or {}).items() if "CATEGORY_DETAIL" in key for chunk in value or []]
    return [{"name": s["name"], "id": str(s["product_id"]), "free": s.get("user_level") == 0}
            for chunk in chunks for s in (chunk.get("data") or {}).get("series") or [] if s.get("name") and s.get("product_id")]


def series(country: str, language: str) -> list[dict]:
    """All series in this language that Viu has in a country: [{"name", "id", "free"}]."""
    country = country.lower()
    file = os.path.join(arabic_subs.CACHE_DIR, f"viu-{country}-{language}.json")
    try:
        if time.time() - os.path.getmtime(file) < KEEP:
            with open(file, encoding="utf-8") as f:
                return json.load(f)
    except (OSError, ValueError):
        pass
    links = set(re.findall(rf"/ott/({country}/en/category/\d+/([\w-]+))", fetch_page(f"{SITE}/{country}/en")))
    found = {}
    for path in sorted(path for path, name in links if re.match(CATEGORIES[language], name, re.I)):
        first = _data(path)
        shown = _listed(first)
        pages = -(-int(first.get("totalItems") or 0) // len(shown)) if shown else 0
        more = parallel(lambda number: _listed(_data(f"{path}?page={number}")), range(2, min(pages, MOST_PAGES) + 1))
        found.update({s["id"]: s for page in [shown, *more] for s in page})
    if found:
        os.makedirs(os.path.dirname(file), exist_ok=True)
        with open(file, "w", encoding="utf-8") as f:
            json.dump(list(found.values()), f, ensure_ascii=False)
    return list(found.values())


def name_and_season(name: str) -> tuple[str, int]:
    """'Taxi Driver - Season 3' and 'Taxi Driver S3' → ('Taxi Driver', 3)."""
    season = _SEASON.search(name)
    return (name[:season.start()], int(season.group(1))) if season else (name, 1)


def first_episode(country: str, number: str) -> str:
    """
    The link to episode 1, on the Arabic site if it is there too. The lists only link to the last episode,
    and its page tells too much.
    """
    country, language = country.lower(), "en"
    page = _data(f"{country}/en/vod/{number}/")
    arabic = next((p["productId"] for p in page.get("altProducts") or [] if p.get("languageFlagId") == ARABIC
                   and country in (p.get("copyrightValidCountryCodes") or []) and p.get("productId")), "")
    if arabic and (in_arabic := _data(f"{country}/ar/vod/{arabic}/")).get("episodeOne"):
        page, language = in_arabic, "ar"
    first = (page.get("episodeOne") or {}).get("product_id")
    return f"{SITE}/{country}/{language}/vod/{first}/" if first else ""
