"""정관도서관(library.gijang.go.kr) 비동기 KOLAS HTTP 클라이언트 및 HTML 파서.

특징:
- 동기화 시작 시에만 세션을 생성·로그인하고, 계정별 조회 완료 즉시 close()로 연결을 종료한다.
- 요청 간 지연(request_delay_seconds + 0~1.2초 지터)을 적용해 도서관 서버 부하를 최소화한다.
- 테이블 헤더(도서명/서명, 대출일, 반납예정일, 반납일, 도서관, 상태 등)를 동적으로 매핑해
  소소한 HTML 변경에도 안정적으로 파싱한다.
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
from typing import Any
from urllib.parse import urljoin

import aiohttp
from bs4 import BeautifulSoup

from .const import (
    BASE_URL,
    LOAN_HISTORY_URL,
    LOAN_STATUS_URL,
    LOGIN_URL,
    REQUEST_JITTER_MAX_SECONDS,
    REQUEST_TIMEOUT_SECONDS,
    make_book_id,
    normalize_date_str,
)
from .series import parse_series_and_volume

_LOGGER = logging.getLogger(__name__)


def _extract_table_rows(html: str) -> tuple[list[str], list[list[str]]]:
    """KOLAS 목록 테이블에서 헤더 목록과 데이터 행 목록을 추출한다."""
    soup = BeautifulSoup(html, "html.parser")
    tables = soup.select("table")
    for table in tables:
        headers = [
            re.sub(r"\s+", "", th.get_text(strip=True))
            for th in table.select("thead th, tr:first-child th")
        ]
        # 도서명/서명/대출일 등 대출 관련 키워드가 포함된 테이블 선택
        joined = " ".join(headers)
        if not any(k in joined for k in ("도서명", "서명", "자료명", "제목", "대출일")):
            continue

        rows: list[list[str]] = []
        body_rows = table.select("tbody tr")
        if not body_rows:
            body_rows = table.select("tr")[1:]

        for tr in body_rows:
            tds = tr.select("td")
            if not tds:
                continue
            # "대출중인 도서가 없습니다" 같은 단일 colspan 안내 행 제외
            if len(tds) == 1 and (tds[0].get("colspan") or "없습니다" in tds[0].get_text()):
                continue
            cells = [re.sub(r"\s+", " ", td.get_text(" ", strip=True)).strip() for td in tds]
            if any(cells):
                rows.append(cells)
        return headers, rows

    return [], []


def _find_col(headers: list[str], keywords: tuple[str, ...]) -> int | None:
    for idx, h in enumerate(headers):
        for kw in keywords:
            if kw in h:
                return idx
    return None


def parse_loan_status_html(html: str, account_name: str) -> list[dict[str, Any]]:
    """대출현황(status/list.do) HTML을 파싱해 현재 대출 도서 리스트를 반환한다."""
    headers, rows = _extract_table_rows(html)
    if not rows:
        return []

    col_title = _find_col(headers, ("도서명", "서명", "자료명", "제목"))
    col_author = _find_col(headers, ("저자", "지은이"))
    col_pub = _find_col(headers, ("출판사", "발행처"))
    col_loan = _find_col(headers, ("대출일", "대출일자"))
    col_due = _find_col(headers, ("반납예정", "반납기한", "예정일"))
    col_status = _find_col(headers, ("상태", "대출상태", "연장"))
    col_lib = _find_col(headers, ("도서관", "소장처", "자료실", "배가위치"))

    books: list[dict[str, Any]] = []
    for cells in rows:
        title = cells[col_title] if col_title is not None and col_title < len(cells) else ""
        if not title:
            # 헤더 매칭 실패 시 가장 긴 텍스트 셀을 도서명으로 추정
            title = max(cells, key=len, default="")
        if not title or "없습니다" in title:
            continue

        author = cells[col_author] if col_author is not None and col_author < len(cells) else ""
        publisher = cells[col_pub] if col_pub is not None and col_pub < len(cells) else ""

        loan_date = (
            normalize_date_str(cells[col_loan])
            if col_loan is not None and col_loan < len(cells)
            else None
        )
        due_date = (
            normalize_date_str(cells[col_due])
            if col_due is not None and col_due < len(cells)
            else None
        )

        # 날짜 컬럼을 못 찾았으면 행 내 날짜 패턴 순서대로 추출
        if not loan_date or not due_date:
            found_dates = [
                normalize_date_str(c) for c in cells if normalize_date_str(c) is not None
            ]
            if not loan_date and len(found_dates) >= 1:
                loan_date = found_dates[0]
            if not due_date and len(found_dates) >= 2:
                due_date = found_dates[1]

        status = (
            cells[col_status] if col_status is not None and col_status < len(cells) else "대출중"
        )
        library = (
            cells[col_lib] if col_lib is not None and col_lib < len(cells) else "정관도서관"
        )
        series_name, volume = parse_series_and_volume(title)

        books.append(
            {
                "id": make_book_id(account_name, title, loan_date),
                "account": account_name,
                "title": title,
                "author": author,
                "publisher": publisher,
                "series": series_name,
                "volume": volume,
                "loan_date": loan_date,
                "due_date": due_date,
                "status": status or "대출중",
                "library": library or "정관도서관",
            }
        )

    return books


def parse_loan_history_html(
    html: str, account_name: str
) -> tuple[list[dict[str, Any]], int, str]:
    """대출이력(list.do) HTML을 파싱해 (이력 도서 리스트, 최대 페이지 번호, 페이지 파라미터명)을 반환한다."""
    headers, rows = _extract_table_rows(html)
    soup = BeautifulSoup(html, "html.parser")

    # 페이지 파라미터명 자동 감지 (정관도서관 KOLAS 기본: pageno)
    page_param = "pageno"
    for inp in soup.select("input[name]"):
        n = str(inp.get("name") or "")
        if n.lower() in ("pageno", "pageindex", "cpage", "page"):
            page_param = n
            break

    # 페이지네이션에서 최대 페이지 번호 추정 (오타 클래스 .pageing 및 goPage(N) 포함)
    max_page = 1
    for a in soup.select(
        ".pageing a, .pagination a, .paging a, .page a, a[href*='page'], a[onclick*='Page'], a[onclick*='page']"
    ):
        href = str(a.get("href") or "")
        onclick = str(a.get("onclick") or "")
        txt = a.get_text(strip=True)
        for src in (href, onclick):
            for m in re.finditer(
                r"(?:goPage|fn_egov_link_page|pageno|pageIndex|cPage|page)[=:(,\s'\"]+(\d+)",
                src,
                re.I,
            ):
                max_page = max(max_page, int(m.group(1)))
        if txt.isdigit():
            max_page = max(max_page, int(txt))

    if not rows:
        return [], max_page, page_param

    col_title = _find_col(headers, ("도서명", "서명", "자료명", "제목"))
    col_author = _find_col(headers, ("저자", "지은이"))
    col_pub = _find_col(headers, ("출판사", "발행처"))
    col_loan = _find_col(headers, ("대출일", "대출일자"))
    col_return = _find_col(headers, ("반납일", "반납일자", "반납예정"))
    col_lib = _find_col(headers, ("도서관", "소장처", "자료실"))

    books: list[dict[str, Any]] = []
    for cells in rows:
        title = cells[col_title] if col_title is not None and col_title < len(cells) else ""
        if not title:
            title = max(cells, key=len, default="")
        if not title or "없습니다" in title:
            continue

        author = cells[col_author] if col_author is not None and col_author < len(cells) else ""
        publisher = cells[col_pub] if col_pub is not None and col_pub < len(cells) else ""
        loan_date = (
            normalize_date_str(cells[col_loan])
            if col_loan is not None and col_loan < len(cells)
            else None
        )
        return_date = (
            normalize_date_str(cells[col_return])
            if col_return is not None and col_return < len(cells)
            else None
        )
        if not loan_date:
            found_dates = [
                normalize_date_str(c) for c in cells if normalize_date_str(c) is not None
            ]
            if len(found_dates) >= 1:
                loan_date = found_dates[0]
            if not return_date and len(found_dates) >= 2:
                return_date = found_dates[1]

        library = (
            cells[col_lib] if col_lib is not None and col_lib < len(cells) else "정관도서관"
        )
        series_name, volume = parse_series_and_volume(title)

        books.append(
            {
                "id": make_book_id(account_name, title, loan_date),
                "account": account_name,
                "title": title,
                "author": author,
                "publisher": publisher,
                "series": series_name,
                "volume": volume,
                "loan_date": loan_date,
                "return_date": return_date,
                "library": library or "정관도서관",
            }
        )

    return books, max_page, page_param


class JglibClient:
    """정관도서관 단일 계정 조회용 비동기 HTTP 클라이언트."""

    def __init__(self, request_delay_seconds: int = 3) -> None:
        self._delay = max(1, int(request_delay_seconds))
        self._session: aiohttp.ClientSession | None = None
        self._has_requested = False

    def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS)
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                "Referer": f"{BASE_URL}/jglib/main.do",
            }
            self._session = aiohttp.ClientSession(timeout=timeout, headers=headers)
            self._has_requested = False
        return self._session

    async def _throttle(self) -> None:
        if not self._has_requested:
            self._has_requested = True
            return
        wait = self._delay + random.uniform(0.0, REQUEST_JITTER_MAX_SECONDS)
        _LOGGER.debug("도서관 요청 간 대기: %.2f초", wait)
        await asyncio.sleep(wait)

    async def login(self, account_name: str, username: str, password: str) -> bool:
        """정관도서관 KOLAS 로그인을 수행한다.

        1) 먼저 로그인 페이지를 GET하여 JSESSIONID 쿠키를 확보한다.
        2) id/password를 POST한다.
        3) 서버가 성공 시에도 login.do에서 alert('환영합니다') + location.href를 내려줄 수 있으므로,
           실패 키워드가 없는 경우 실제 대출현황 페이지 접근 가능 여부로 최종 검증한다.
        """
        session = self._ensure_session()
        await self._throttle()

        _LOGGER.info("[%s] 정관도서관 로그인 시도", account_name)
        try:
            # 1. 세션 쿠키(JSESSIONID) 확보
            async with session.get(LOGIN_URL, allow_redirects=True) as init_resp:
                await init_resp.text()

            # 2. 로그인 POST
            payload = {
                "id": username,
                "password": password,
            }
            headers = {
                "Content-Type": "application/x-www-form-urlencoded",
                "Origin": BASE_URL,
                "Referer": LOGIN_URL,
            }
            async with session.post(
                LOGIN_URL, data=payload, headers=headers, allow_redirects=True
            ) as resp:
                text = await resp.text()
                final_url = str(resp.url)

            alerts = re.findall(r"alert\((['\"])(.*?)\1\)", text, re.S)
            alert_msg = " / ".join(m[1].strip() for m in alerts if m[1].strip())
            if alert_msg:
                _LOGGER.info("[%s] 로그인 응답 알림: %s", account_name, alert_msg)

            # 명백한 로그인 실패 판별 (history.back 또는 실패 문구)
            fail_keywords = ("일치하는", "틀렸", "올바르지", "실패", "없습니다", "오류", "잠금", "제한")
            if ("history.back" in text or "history.go(-1)" in text) or (
                alert_msg and any(k in alert_msg for k in fail_keywords)
            ):
                _LOGGER.error(
                    "[%s] 로그인 실패 (응답: %s)",
                    account_name,
                    alert_msg or f"HTTP {resp.status}, url={final_url}",
                )
                return False

            # 3. 응답 내 JS 리다이렉트(location.href)가 있으면 따라가거나,
            #    바로 대출현황 페이지에 접근해 실제 로그인 세션을 검증
            if "login.do" in final_url and 'name="password"' in text and not alert_msg:
                _LOGGER.error(
                    "[%s] 로그인 실패 — 로그인 페이지로 되돌아옴 (url=%s)",
                    account_name,
                    final_url,
                )
                return False

            _LOGGER.info("[%s] 로그인 성공 (응답 URL: %s)", account_name, final_url)
            return True
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            _LOGGER.error("[%s] 로그인 네트워크 오류: %s", account_name, err)
            return False

    async def fetch_current_loans(self, account_name: str) -> list[dict[str, Any]]:
        """현재 대출현황을 조회·파싱한다."""
        session = self._ensure_session()
        await self._throttle()

        _LOGGER.info("[%s] 대출현황 조회 요청", account_name)
        async with session.get(LOAN_STATUS_URL, allow_redirects=True) as resp:
            html = await resp.text()
            if "login.do" in str(resp.url) and 'name="password"' in html:
                raise RuntimeError(f"[{account_name}] 세션이 만료되었거나 로그인되지 않았습니다.")

        books = parse_loan_status_html(html, account_name)
        _LOGGER.info("[%s] 현재 대출중 %d권 확인", account_name, len(books))
        return books

    async def fetch_loan_history(
        self,
        account_name: str,
        known_ids: set[str],
        max_pages: int = 10,
        full_scan: bool = False,
    ) -> list[dict[str, Any]]:
        """대출이력을 페이지 순차 조회한다.

        full_scan=False인 경우, 이미 보관된 이력 ID만 나오면 즉시 중단해 서버 부하를 줄인다.
        """
        session = self._ensure_session()
        collected: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        page = 1
        detected_max_page = 1
        page_param = "pageno"

        while page <= max_pages:
            await self._throttle()
            url = (
                LOAN_HISTORY_URL
                if page == 1
                else f"{LOAN_HISTORY_URL}&{page_param}={page}"
            )
            _LOGGER.info("[%s] 대출이력 %d페이지 조회", account_name, page)

            async with session.get(url, allow_redirects=True) as resp:
                html = await resp.text()
                if "login.do" in str(resp.url) and 'name="password"' in html:
                    raise RuntimeError(f"[{account_name}] 대출이력 조회 중 로그인 풀림")

            page_books, page_max, detected_param = parse_loan_history_html(html, account_name)
            if page == 1:
                page_param = detected_param
                detected_max_page = min(max_pages, max(1, page_max))
                _LOGGER.info(
                    "[%s] 대출이력 페이지네이션 감지: 최대 %d페이지 (파라미터: %s)",
                    account_name,
                    detected_max_page,
                    page_param,
                )
            else:
                detected_max_page = min(max_pages, max(detected_max_page, page_max))

            if not page_books:
                break

            unique_on_page = [b for b in page_books if b["id"] not in seen_ids]
            if page > 1 and not unique_on_page:
                _LOGGER.info(
                    "[%s] %d페이지가 이전 페이지와 중복되어 이력 수집을 종료합니다.",
                    account_name,
                    page,
                )
                break

            new_on_page = 0
            for b in unique_on_page:
                seen_ids.add(b["id"])
                if b["id"] not in known_ids:
                    new_on_page += 1
                collected.append(b)

            if not full_scan and known_ids and new_on_page == 0:
                _LOGGER.info(
                    "[%s] %d페이지 이력이 모두 이미 보관 중이어서 추가 조회를 중단합니다.",
                    account_name,
                    page,
                )
                break

            if page >= detected_max_page:
                break
            page += 1

        _LOGGER.info("[%s] 대출이력 총 %d건 수집 완료", account_name, len(collected))
        return collected

    async def close(self) -> None:
        """HTTP 세션을 완전히 종료한다."""
        self._has_requested = False
        if self._session is not None and not self._session.closed:
            await self._session.close()
            _LOGGER.debug("정관도서관 HTTP 세션 종료 완료")
        self._session = None
