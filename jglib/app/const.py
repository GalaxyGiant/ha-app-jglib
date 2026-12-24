"""정관도서관 애드온 상수 및 유틸리티."""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from slugify import slugify

ADDON_NAME = "정관도서관 대출관리"
ADDON_VERSION = "1.5.5"

BASE_URL = "https://library.gijang.go.kr"
LIBRARIES: list[dict[str, str]] = [
    {"code": "jglib", "name": "정관도서관"},
    {"code": "jgchildlib", "name": "정관어린이도서관"},
]
LOGIN_URL = f"{BASE_URL}/jglib/kolas/user/login.do?mId=0607000000"
LOAN_STATUS_URL = f"{BASE_URL}/jglib/kolas/mylibrary/book/loan/status/list.do?mId=0606000000"
LOAN_HISTORY_URL = f"{BASE_URL}/jglib/kolas/mylibrary/book/loan/list.do?mId=0602000000"


def site_urls(site_code: str) -> dict[str, str]:
    code = site_code.strip("/") or "jglib"
    return {
        "login": f"{BASE_URL}/{code}/kolas/user/login.do?mId=0607000000",
        "loan_status": f"{BASE_URL}/{code}/kolas/mylibrary/book/loan/status/list.do?mId=0606000000",
        "loan_history": f"{BASE_URL}/{code}/kolas/mylibrary/book/loan/list.do?mId=0602000000",
        "search": f"{BASE_URL}/{code}/kolas/book/search.do?mId=0201000000",
    }

DEFAULT_SYNC_INTERVAL_MINUTES = 360
DEFAULT_DUE_SOON_DAYS = 3
DEFAULT_REQUEST_DELAY_SECONDS = 3
DEFAULT_HISTORY_MAX_PAGES = 100
DEFAULT_HISTORY_START_YEAR = 2020
DEFAULT_MQTT_TOPIC_PREFIX = "jglib"

REQUEST_TIMEOUT_SECONDS = 25
REQUEST_JITTER_MAX_SECONDS = 1.2

DEFAULT_ACCOUNT_COLORS = [
    "#d97706",  # amber
    "#2563eb",  # blue
    "#16a34a",  # green
    "#9333ea",  # purple
    "#dc2626",  # red
    "#0891b2",  # cyan
]

try:
    KST = ZoneInfo("Asia/Seoul")
except ZoneInfoNotFoundError:
    KST = timezone(timedelta(hours=9))


def now_kst() -> datetime:
    return datetime.now(KST)


def today_kst() -> date:
    return datetime.now(KST).date()


def now_kst_str() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")


def account_slug(name: str) -> str:
    """가족 계정명을 HA 엔티티 호환 슬러그로 변환한다."""
    s = slugify(name or "member", separator="_")
    return s or "member"


def normalize_date_str(raw: str | None) -> str | None:
    """다양한 날짜 문자열(2026.12.01, 2026-12-01, 2026/12/01 등)을 YYYY-MM-DD로 정규화한다."""
    if not raw:
        return None
    m = re.search(r"(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})", raw.strip())
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def calc_d_day(due_date_str: str | None, ref_date: date | None = None) -> int | None:
    """반납예정일까지 남은 일수(D-Day)를 반환한다. (음수=연체, 0=오늘, 양수=남은 일수)"""
    norm = normalize_date_str(due_date_str)
    if not norm:
        return None
    base = ref_date or today_kst()
    try:
        due = date.fromisoformat(norm)
        return (due - base).days
    except ValueError:
        return None


def make_book_id(account: str, title: str, loan_date: str | None = None) -> str:
    """계정 + 정규화 도서명 + 대출일 기반 안정적인 도서 고유 ID를 생성한다."""
    norm_title = re.sub(r"\s+", " ", (title or "").strip()).lower()
    raw = f"{account}|{norm_title}|{loan_date or ''}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]
