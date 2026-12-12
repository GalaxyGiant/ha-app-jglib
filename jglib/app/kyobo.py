"""교보문고 검색 기반 도서 표지 썸네일 및 상세 메타데이터 수집·영구 캐시 모듈.

- https://search.kyobobook.co.kr/search?keyword=...&gbCode=TOT&target=total
- 한 번 조회한 도서는 /data/kyobo_cache.json에 영구 저장해 중복 조회를 방지한다.
- 표지 이미지 URL, 부제, 시리즈명, 저자/그림/번역, 출판사, 출간일, 가격, 교보 평점/리뷰/감성, 해시태그, 상세 URL을 추출한다.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

import aiohttp
from bs4 import BeautifulSoup

from .const import now_kst_str

_LOGGER = logging.getLogger(__name__)

KYOBO_SEARCH_URL = "https://search.kyobobook.co.kr/search"
KYOBO_COVER_FMT = "https://contents.kyobobook.co.kr/sih/fit-in/300x0/pdt/{bid}.jpg"


def normalize_title_key(title: str) -> str:
    """캐시 키용 정규화 도서명."""
    s = re.sub(r"\s+", " ", (title or "").strip()).lower()
    return s


def _build_search_queries(title: str, author: str = "") -> list[str]:
    """교보문고 검색 정확도를 높이기 위한 단계별 검색어 후보를 생성한다."""
    raw = re.sub(r"\s+", " ", (title or "").strip())
    if not raw:
        return []

    queries: list[str] = [raw]
    # 앞쪽 [태그] 제거
    no_prefix = re.sub(r"^(?:\[[^\]]+\]|\([^)]+\))\s*", "", raw).strip()
    if no_prefix and no_prefix not in queries:
        queries.append(no_prefix)

    # 콜론/부제 제거 (예: "두더지 미용실 : 뭔가 이상한 하루" -> "두더지 미용실")
    no_sub = re.split(r"\s*[:：\-–—]\s*", no_prefix, maxsplit=1)[0].strip()
    if no_sub and len(no_sub) >= 2 and no_sub not in queries:
        queries.append(no_sub)

    if author:
        first_author = re.split(r"[,;/·(]", author.strip())[0].strip()
        if first_author and no_sub:
            q_auth = f"{no_sub} {first_author}"
            if q_auth not in queries:
                queries.insert(1, q_auth)

    return queries[:3]


def _parse_prod_item(item: Any) -> dict[str, Any] | None:
    """교보문고 검색 결과의 단일 li.prod_item 요소에서 도서 메타데이터를 추출한다."""
    bid = ""
    pid = ""
    bid_el = item.select_one("[data-kbbfn-bid]")
    if bid_el:
        bid = str(bid_el.get("data-kbbfn-bid") or "").strip()
    pid_el = item.select_one("[data-kbbfn-pid]")
    if pid_el:
        pid = str(pid_el.get("data-kbbfn-pid") or "").strip()

    detail_url = ""
    link_el = item.select_one("a[href*='product.kyobobook.co.kr/detail/']")
    if link_el:
        detail_url = str(link_el.get("href") or "").strip()
        if not pid:
            m_pid = re.search(r"/detail/([A-Za-z0-9]+)", detail_url)
            if m_pid:
                pid = m_pid.group(1)

    cover_url = KYOBO_COVER_FMT.format(bid=bid) if bid else ""

    title_el = item.select_one("a.prod_info span[id^='cmdtName_'], .prod_name_group a.prod_info")
    kyobo_title = ""
    if title_el:
        kyobo_title = re.sub(r"\s+", " ", title_el.get_text(" ", strip=True)).strip()
        kyobo_title = re.sub(r"^\[[^\]]+\]\s*", "", kyobo_title).strip()

    desc_texts = [
        re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()
        for el in item.select(".prod_desc_info .prod_desc, .prod_desc")
    ]
    desc_texts = [t for t in desc_texts if t]
    subtitle = ""
    series_info = ""
    for t in desc_texts:
        if t.startswith("(") and t.endswith(")") and not series_info:
            series_info = t
        elif not subtitle and not any(k in t for k in ("양장본", "반양장", "HardCover", "Paperback")):
            subtitle = t

    author_el = item.select_one(".prod_author_info .prod_author_group, .prod_author_info")
    authors = ""
    if author_el:
        raw_auth = re.sub(r"\s+", " ", author_el.get_text(" ", strip=True)).strip()
        raw_auth = re.sub(r"(더보기|닫기|저자 모두보기|외)\s*", "", raw_auth).strip()
        authors = re.sub(r"\s*\|\s*", " · ", raw_auth).strip(" ·|")

    pub_el = item.select_one(".prod_publish")
    publisher = ""
    publish_date = ""
    if pub_el:
        pub_txt = re.sub(r"\s+", " ", pub_el.get_text(" ", strip=True)).strip()
        parts = [p.strip() for p in pub_txt.split("·") if p.strip()]
        if parts:
            publisher = parts[0]
        if len(parts) >= 2:
            publish_date = parts[1]

    sale_price = ""
    orig_price = ""
    price_el = item.select_one(".prod_price .price .val")
    if price_el:
        sale_price = re.sub(r"[^\d,]", "", price_el.get_text(strip=True))
    orig_el = item.select_one(".prod_price .price_normal s, .prod_price .price_normal .val")
    if orig_el:
        orig_price = re.sub(r"[^\d,]", "", orig_el.get_text(strip=True))

    rating_el = item.select_one(".review_klover_text")
    review_cnt_el = item.select_one(".review_desc")
    emotion_el = item.select_one(".review_quotes_text")
    kyobo_rating = rating_el.get_text(strip=True) if rating_el else ""
    review_count = review_cnt_el.get_text(strip=True) if review_cnt_el else ""
    emotion = emotion_el.get_text(strip=True) if emotion_el else ""

    tags: list[str] = []
    for tag_el in item.select(".tag_wrap .tag, .prod_tag_group .tag, a.tag"):
        t = re.sub(r"\s+", "", tag_el.get_text(strip=True))
        if t and t.startswith("#") and t not in tags:
            tags.append(t)

    if not cover_url and not kyobo_title and not detail_url:
        return None

    return {
        "found": True,
        "isbn": bid,
        "pid": pid,
        "cover_url": cover_url,
        "detail_url": detail_url,
        "kyobo_title": kyobo_title,
        "subtitle": subtitle,
        "series_info": series_info,
        "authors": authors,
        "publisher": publisher,
        "publish_date": publish_date,
        "sale_price": f"{sale_price}원" if sale_price else "",
        "orig_price": f"{orig_price}원" if orig_price else "",
        "kyobo_rating": kyobo_rating,
        "review_count": review_count,
        "emotion": emotion,
        "kyobo_tags": tags[:10],
        "fetched_at_kst": now_kst_str(),
    }


def parse_kyobo_search_list(html: str, limit: int = 10) -> list[dict[str, Any]]:
    """교보문고 검색 결과 HTML에서 상위 N개 도서 후보 리스트를 추출한다."""
    soup = BeautifulSoup(html, "html.parser")
    results: list[dict[str, Any]] = []
    for item in soup.select("li.prod_item"):
        parsed = _parse_prod_item(item)
        if parsed:
            results.append(parsed)
            if len(results) >= limit:
                break
    return results


def parse_kyobo_search_html(html: str) -> dict[str, Any] | None:
    """교보문고 검색 결과 HTML의 첫 번째 도서(prod_item)에서 상세 정보를 추출한다."""
    items = parse_kyobo_search_list(html, limit=1)
    return items[0] if items else None


def extract_series_from_kyobo_info(series_info: str) -> tuple[str | None, int | None]:
    """교보문고 시리즈 문자열 예: '(노는날 그림책 44)' -> ('노는날 그림책', 44)."""
    if not series_info:
        return None, None
    s = series_info.strip().strip("()[] ")
    m = re.match(r"^(.+?)\s+(\d{1,3})\s*(?:권)?$", s)
    if m:
        name = m.group(1).strip()
        vol = int(m.group(2))
        if len(name) >= 2 and 0 < vol <= 300:
            return name, vol
    return None, None


class KyoboCache:
    """교보문고 도서 메타데이터 영구 캐시 (/data/kyobo_cache.json)."""

    def __init__(self, path: str | Path = "/data/kyobo_cache.json") -> None:
        self._path = Path(path)
        self._cache: dict[str, dict[str, Any]] = {}

    def load(self) -> None:
        if not self._path.exists():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._cache = raw
                _LOGGER.info("교보문고 도서 캐시 로드 완료: %d권", len(self._cache))
        except Exception as err:
            _LOGGER.error("교보문고 캐시 로드 실패: %s", err)

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._cache, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self._path)

    def get(self, title: str) -> dict[str, Any] | None:
        return self._cache.get(normalize_title_key(title))

    def has(self, title: str) -> bool:
        return normalize_title_key(title) in self._cache

    def put(self, title: str, data: dict[str, Any]) -> None:
        self._cache[normalize_title_key(title)] = data
        self.save()

    def count_found(self) -> int:
        return sum(1 for v in self._cache.values() if v.get("found"))


async def fetch_kyobo_book_info(
    session: aiohttp.ClientSession,
    title: str,
    author: str = "",
) -> dict[str, Any]:
    """교보문고에서 도서 1건의 표지 및 상세 정보를 조회한다."""
    queries = _build_search_queries(title, author)
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "ko-KR,ko;q=0.9",
        "Referer": "https://search.kyobobook.co.kr/",
    }

    for idx, q in enumerate(queries):
        if idx > 0:
            await asyncio.sleep(0.8 + random.uniform(0.0, 0.5))
        url = f"{KYOBO_SEARCH_URL}?keyword={quote(q)}&gbCode=TOT&target=total"
        try:
            async with session.get(url, headers=headers) as resp:
                if resp.status != 200:
                    continue
                html = await resp.text()
            parsed = parse_kyobo_search_html(html)
            if parsed:
                return parsed
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            _LOGGER.debug("교보문고 검색 오류 (%s): %s", q, err)

    return {"found": False, "fetched_at_kst": now_kst_str()}


async def search_kyobo_candidates(
    session: aiohttp.ClientSession,
    keyword: str,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """사용자가 직접 선택할 수 있도록 교보문고 검색 후보 리스트를 반환한다."""
    q = re.sub(r"\s+", " ", (keyword or "").strip())
    if not q:
        return []
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "ko-KR,ko;q=0.9",
        "Referer": "https://search.kyobobook.co.kr/",
    }
    url = f"{KYOBO_SEARCH_URL}?keyword={quote(q)}&gbCode=TOT&target=total"
    try:
        async with session.get(url, headers=headers) as resp:
            if resp.status != 200:
                return []
            html = await resp.text()
        return parse_kyobo_search_list(html, limit=limit)
    except (aiohttp.ClientError, asyncio.TimeoutError) as err:
        _LOGGER.debug("교보문고 후보 검색 오류 (%s): %s", q, err)
        return []
