"""정관도서관 가족 서재 내장 Streamable HTTP MCP 서버 (:8097).

- 지원 프로토콜 버전: 2025-11-25, 2025-06-18, 2025-03-26
- 인증: Authorization: Bearer <mcp_api_key> 또는 X-API-Key: <mcp_api_key>
- 읽기 전용 도구 6종:
  1) lib_current_loans  : 현재 대출중 도서·반납예정일(D-Day)·반납임박/연체·다 읽음 여부
  2) lib_search_history : 가족 서재(중복제거 완료) 도서 검색·필터(가족/연도/시리즈/테마/재대출/별점)
  3) lib_series_status  : 시리즈별 읽은 권수·빠진 권·추천 다음 권·연관 테마(최신·연관순)
  4) lib_reading_stats  : 가족별·연도별·월별 독서 통계, 재대출 TOP, 최근 관심 테마 집계
  5) lib_reborrow_list  : '빌릴 책' 보관 목록(소장 도서관·자료실·청구기호·대출가능 상태)
  6) lib_search_library : 정관도서관·정관어린이도서관 실시간 소장 및 대출가능 여부 검색
"""

from __future__ import annotations

import hmac
import json
import logging
import uuid
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from aiohttp import web

from .const import ADDON_VERSION, now_kst, today_kst

if TYPE_CHECKING:
    from .main import JglibAddonService

_LOGGER = logging.getLogger(__name__)

SUPPORTED_PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26")
DEFAULT_PROTOCOL = "2025-06-18"
MCP_PORT = 8097

TOOLS_SPEC: list[dict[str, Any]] = [
    {
        "name": "lib_current_loans",
        "description": (
            "현재 가족 계정별로 정관도서관·정관어린이도서관에서 대출중인 도서 목록, "
            "반납예정일(D-Day), 반납 임박/연체 여부, '다 읽음' 체크 상태를 조회합니다."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "account": {
                    "type": "string",
                    "description": "특정 가족 계정명 필터 (생략 시 전체 가족).",
                },
                "due_soon_only": {
                    "type": "boolean",
                    "default": False,
                    "description": "true이면 반납 임박 및 연체 도서만 반환.",
                },
                "unread_only": {
                    "type": "boolean",
                    "default": False,
                    "description": "true이면 아직 다 읽지 않은 도서만 반환.",
                },
            },
        },
    },
    {
        "name": "lib_search_history",
        "description": (
            "우리 가족 서재(전체 대출이력, 재대출 중복제거 완료)에서 도서를 검색합니다. "
            "도서명·시리즈명·연관 테마(타키 포오, 쿠키런, 흔한남매 등)·저자·가족·연도·재대출 여부·별점으로 필터링할 수 있습니다."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "도서명·시리즈명·연관 테마·저자·출판사·메모·태그 키워드.",
                },
                "account": {
                    "type": "string",
                    "description": "특정 가족 계정명 필터.",
                },
                "year": {
                    "type": "string",
                    "description": "대출 연도 필터 (예: '2026').",
                },
                "series": {
                    "type": "string",
                    "description": "시리즈명 부분 일치 필터 (예: '마법천자문').",
                },
                "franchise": {
                    "type": "string",
                    "description": "연관 테마 필터 (예: '타키 포오', '쿠키런', '흔한남매').",
                },
                "reloan_only": {
                    "type": "boolean",
                    "default": False,
                    "description": "true이면 2회 이상 재대출한 책만 반환.",
                },
                "favorite_only": {
                    "type": "boolean",
                    "default": False,
                    "description": "true이면 즐겨찾기(❤️) 책만 반환.",
                },
                "min_rating": {
                    "type": "integer",
                    "default": 0,
                    "description": "최소 가족 별점 (1~5).",
                },
                "sort_by": {
                    "type": "string",
                    "enum": ["related_recent", "date_desc", "reloan_desc", "rating_desc"],
                    "default": "related_recent",
                    "description": "정렬 기준 (기본: 최신·연관순).",
                },
                "limit": {
                    "type": "integer",
                    "default": 30,
                    "description": "최대 반환 권수 (1~100, 기본 30).",
                },
            },
        },
    },
    {
        "name": "lib_series_status",
        "description": (
            "가족이 읽고 있는 시리즈별 현황(읽은 권수, 빠진 권, 추천 다음 권, 최근 대출일, 연관 테마)을 "
            "최신·연관순으로 조회합니다. 아이가 최근 좋아하는 시리즈의 다음 권이나 빠진 권을 추천할 때 사용하세요."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "시리즈명 또는 연관 테마 키워드 (예: '타키 포오', '마법천자문', '쿠키런').",
                },
                "franchise": {
                    "type": "string",
                    "description": "특정 연관 테마 정확/부분 필터.",
                },
                "remaining_only": {
                    "type": "boolean",
                    "default": True,
                    "description": "true이면 완독 처리되지 않은 진행 중 시리즈만 반환 (기본 true).",
                },
                "recent_months": {
                    "type": "integer",
                    "default": 0,
                    "description": "최근 N개월 내 대출된 시리즈만 필터 (예: 6 또는 12, 0이면 전체 기간).",
                },
                "limit": {
                    "type": "integer",
                    "default": 30,
                    "description": "최대 반환 시리즈 수 (1~100, 기본 30).",
                },
            },
        },
    },
    {
        "name": "lib_reading_stats",
        "description": (
            "가족별 누적 독서량, 연도/월별 대출 통계, 재대출 많이 한 도서 TOP, "
            "최근 6개월 관심 테마 TOP을 서버에서 직접 정확하게 집계해 반환합니다."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "year": {
                    "type": "string",
                    "description": "특정 연도의 월별 통계를 집중 조회 (예: '2026'). 생략 시 최근 연도.",
                },
            },
        },
    },
    {
        "name": "lib_reborrow_list",
        "description": (
            "'빌릴 책' 목록에 저장해 둔 도서(소장 도서관, 자료실, 청구기호, 대출가능 상태, 메모)를 조회합니다."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "pending_only": {
                    "type": "boolean",
                    "default": True,
                    "description": "true이면 아직 대출 완료 체크되지 않은 항목만 반환 (기본 true).",
                },
            },
        },
    },
    {
        "name": "lib_search_library",
        "description": (
            "정관도서관 및 정관어린이도서관에서 실시간으로 도서 소장 위치, 자료실, 청구기호, "
            "대출가능 여부를 검색합니다. 우리 가족이 이미 읽은 책인지·현재 대출중인지도 함께 표시됩니다."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {
                    "type": "string",
                    "description": "검색할 도서명 (예: '마법천자문 22', '타키 포오 5').",
                },
                "site": {
                    "type": "string",
                    "enum": ["ALL", "jglib", "jgchildlib"],
                    "default": "ALL",
                    "description": "검색할 도서관 (ALL=전체, jglib=정관도서관, jgchildlib=정관어린이도서관).",
                },
                "available_only": {
                    "type": "boolean",
                    "default": False,
                    "description": "true이면 현재 대출가능한 도서만 반환.",
                },
                "limit": {
                    "type": "integer",
                    "default": 15,
                    "description": "최대 반환 건수 (1~30, 기본 15).",
                },
            },
            "required": ["keyword"],
        },
    },
]


def _clamp(val: Any, lo: int, hi: int, default: int) -> int:
    try:
        iv = int(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, iv))


async def _dispatch_tool(
    service: JglibAddonService, name: str, args: dict[str, Any]
) -> dict[str, Any]:
    args = args or {}

    if name == "lib_current_loans":
        acc = str(args.get("account") or "").strip()
        due_soon_only = bool(args.get("due_soon_only", False))
        unread_only = bool(args.get("unread_only", False))

        loans = service.storage.get_enriched_loans(service.kyobo_cache)
        summary = service.storage.get_summary(service.due_soon_days)
        filtered = []
        for b in loans:
            if acc and b.get("account") != acc:
                continue
            dd = b.get("d_day")
            if due_soon_only and (dd is None or dd > service.due_soon_days):
                continue
            if unread_only and b.get("read"):
                continue
            filtered.append(
                {
                    "account": b.get("account"),
                    "title": b.get("title"),
                    "series": b.get("series"),
                    "volume": b.get("volume"),
                    "loan_date": b.get("loan_date"),
                    "due_date": b.get("due_date"),
                    "d_day": dd,
                    "read": bool(b.get("read")),
                    "library": b.get("library"),
                }
            )
        return {
            "today_kst": summary.get("today_kst"),
            "last_updated_kst": summary.get("last_updated_kst"),
            "total_loans": len(loans),
            "due_soon_days": service.due_soon_days,
            "due_soon_count": summary.get("due_soon_count"),
            "overdue_count": summary.get("overdue_count"),
            "matched_count": len(filtered),
            "loans": filtered,
        }

    if name == "lib_search_history":
        q = str(args.get("query") or "").strip().lower()
        acc = str(args.get("account") or "").strip()
        year = str(args.get("year") or "").strip()
        series_f = str(args.get("series") or "").strip().lower()
        fr_f = str(args.get("franchise") or "").strip().lower()
        reloan_only = bool(args.get("reloan_only", False))
        fav_only = bool(args.get("favorite_only", False))
        min_rating = _clamp(args.get("min_rating"), 0, 5, 0)
        sort_by = str(args.get("sort_by") or "related_recent")
        limit = _clamp(args.get("limit"), 1, 100, 30)

        cat = service.storage.get_library_catalog(service.kyobo_cache)
        matched = []
        for b in cat.get("books", []):
            if acc and b.get("account") != acc and acc not in (b.get("accounts") or []):
                continue
            if year and not str(b.get("loan_date") or "").startswith(year):
                if not any(
                    str(h.get("loan_date") or "").startswith(year)
                    for h in (b.get("loan_history") or [])
                ):
                    continue
            if series_f and series_f not in str(b.get("series") or "").lower():
                continue
            if fr_f and fr_f not in str(b.get("franchise") or "").lower():
                continue
            if reloan_only and (b.get("loan_count") or 1) <= 1:
                continue
            if fav_only and not b.get("favorite"):
                continue
            if min_rating > 0 and int(b.get("rating") or 0) < min_rating:
                continue
            if q:
                hay = " ".join(
                    [
                        str(b.get("title") or ""),
                        str(b.get("series") or ""),
                        str(b.get("franchise") or ""),
                        str(b.get("author") or ""),
                        str(b.get("publisher") or ""),
                        str(b.get("note") or ""),
                        " ".join(b.get("tags") or []),
                    ]
                ).lower()
                if q not in hay:
                    continue
            matched.append(b)

        if sort_by == "date_desc":
            matched.sort(key=lambda x: x.get("loan_date") or "", reverse=True)
        elif sort_by == "reloan_desc":
            matched.sort(
                key=lambda x: (int(x.get("loan_count") or 1), x.get("loan_date") or ""),
                reverse=True,
            )
        elif sort_by == "rating_desc":
            matched.sort(
                key=lambda x: (int(x.get("rating") or 0), x.get("loan_date") or ""),
                reverse=True,
            )
        else:
            matched.sort(
                key=lambda x: (
                    x.get("related_sort_date") or x.get("loan_date") or "",
                    x.get("franchise") or "",
                    x.get("loan_date") or "",
                ),
                reverse=True,
            )

        items = []
        for b in matched[:limit]:
            row: dict[str, Any] = {
                "title": b.get("title"),
                "series": b.get("series"),
                "volume": b.get("volume"),
                "franchise": b.get("franchise") or "",
                "accounts": b.get("accounts") or [b.get("account")],
                "loan_date": b.get("loan_date"),
                "loan_count": b.get("loan_count", 1),
                "is_current": bool(b.get("is_current")),
            }
            if b.get("author"):
                row["author"] = b["author"]
            if b.get("rating"):
                row["rating"] = b["rating"]
            if b.get("favorite"):
                row["favorite"] = True
            if b.get("note"):
                row["note"] = b["note"]
            if (b.get("loan_count") or 1) > 1:
                row["loan_dates"] = [
                    h.get("loan_date")
                    for h in (b.get("loan_history") or [])
                    if h.get("loan_date")
                ]
            items.append(row)

        return {
            "total_catalog_books": cat.get("total_books"),
            "total_loans_count": cat.get("total_loans_count"),
            "matched_count": len(matched),
            "returned_count": len(items),
            "books": items,
        }

    if name == "lib_series_status":
        q = str(args.get("query") or "").strip().lower()
        fr_f = str(args.get("franchise") or "").strip().lower()
        remaining_only = bool(args.get("remaining_only", True))
        recent_months = _clamp(args.get("recent_months"), 0, 120, 0)
        limit = _clamp(args.get("limit"), 1, 100, 30)

        cutoff = ""
        if recent_months > 0:
            cutoff = (today_kst() - timedelta(days=recent_months * 30)).isoformat()

        series_list = service.storage.get_series_list(service.kyobo_cache)
        matched = []
        for s in series_list:
            if remaining_only and s.get("completed"):
                continue
            if cutoff and (s.get("latest_loan_date") or "") < cutoff:
                continue
            if fr_f and fr_f not in str(s.get("franchise") or "").lower():
                continue
            if q:
                hay = f"{s.get('series_name', '')} {s.get('franchise', '')}".lower()
                if q not in hay:
                    continue
            matched.append(
                {
                    "series_name": s.get("series_name"),
                    "franchise": s.get("franchise") or "",
                    "total_read": s.get("total_read"),
                    "max_volume": s.get("max_volume"),
                    "read_range": s.get("read_range"),
                    "missing_volumes": s.get("missing_volumes", [])[:20],
                    "skipped_volumes": s.get("skipped_volumes", []),
                    "next_recommended": s.get("next_recommended"),
                    "next_recommended_text": s.get("next_recommended_text"),
                    "latest_loan_date": s.get("latest_loan_date"),
                    "completed": bool(s.get("completed")),
                    "accounts": s.get("accounts", []),
                }
            )

        return {
            "total_series": len(series_list),
            "matched_count": len(matched),
            "returned_count": len(matched[:limit]),
            "series": matched[:limit],
        }

    if name == "lib_reading_stats":
        cat = service.storage.get_library_catalog(service.kyobo_cache)
        books = cat.get("books", [])
        years = cat.get("years", [])
        target_year = str(args.get("year") or "").strip() or (years[0] if years else str(today_kst().year))

        mc = cat.get("monthly_counts", {})
        monthly_for_year = {
            f"{target_year}-{m:02d}": mc.get(f"{target_year}-{m:02d}", 0)
            for m in range(1, 13)
        }
        yearly_totals: dict[str, int] = {}
        for ym, cnt in mc.items():
            y = ym[:4]
            yearly_totals[y] = yearly_totals.get(y, 0) + cnt

        # 재대출 TOP 10
        reloans = [b for b in books if (b.get("loan_count") or 1) > 1]
        reloans.sort(key=lambda x: (x.get("loan_count", 1), x.get("loan_date", "")), reverse=True)
        top_reloans = [
            {
                "title": b.get("title"),
                "loan_count": b.get("loan_count"),
                "latest_loan_date": b.get("loan_date"),
                "accounts": b.get("accounts", []),
            }
            for b in reloans[:10]
        ]

        # 최근 6개월 인기 연관 테마 TOP 10
        cutoff_6m = (today_kst() - timedelta(days=180)).isoformat()
        fr_counts: dict[str, int] = {}
        for b in books:
            fr = b.get("franchise") or ""
            if fr and (b.get("loan_date") or "") >= cutoff_6m:
                fr_counts[fr] = fr_counts.get(fr, 0) + 1
        top_recent_franchises = [
            {"franchise": k, "books_count": v}
            for k, v in sorted(fr_counts.items(), key=lambda x: -x[1])[:10]
        ]

        return {
            "unique_books": cat.get("total_books"),
            "total_loans_history": cat.get("total_loans_count"),
            "reloan_books_count": cat.get("reloan_books_count"),
            "member_counts": cat.get("member_counts", {}),
            "yearly_totals": dict(sorted(yearly_totals.items(), reverse=True)),
            "selected_year": target_year,
            "monthly_counts": monthly_for_year,
            "top_reloans": top_reloans,
            "recent_6m_top_franchises": top_recent_franchises,
        }

    if name == "lib_reborrow_list":
        pending_only = bool(args.get("pending_only", True))
        raw = service.storage.state_data.get("reborrow_list", [])
        items = []
        for it in raw:
            if pending_only and it.get("reborrowed"):
                continue
            items.append(
                {
                    "account": it.get("account"),
                    "title": it.get("title"),
                    "memo": it.get("memo", ""),
                    "site_name": it.get("site_name", ""),
                    "location": it.get("location", ""),
                    "room": it.get("room", ""),
                    "call_number": it.get("call_number", ""),
                    "status": it.get("status", ""),
                    "available": it.get("available"),
                    "reborrowed": bool(it.get("reborrowed")),
                    "checked_at_kst": it.get("checked_at_kst", ""),
                }
            )
        return {"total_count": len(items), "items": items}

    if name == "lib_search_library":
        kw = str(args.get("keyword") or "").strip()
        if not kw:
            raise KeyError("keyword 파라미터가 필요합니다.")
        site = str(args.get("site") or "ALL")
        avail_only = bool(args.get("available_only", False))
        limit = _clamp(args.get("limit"), 1, 30, 15)

        results = await service.search_libraries(kw, site_filter=site)
        if avail_only:
            results = [r for r in results if r.get("available")]
        compact = [
            {
                "site_name": r.get("site_name"),
                "location": r.get("location"),
                "room": r.get("room"),
                "call_number": r.get("call_number"),
                "title": r.get("title"),
                "author": r.get("author"),
                "publisher": r.get("publisher"),
                "status": r.get("status"),
                "available": bool(r.get("available")),
                "is_currently_borrowed": bool(r.get("is_currently_borrowed")),
                "already_read": bool(r.get("already_read")),
                "read_accounts": r.get("read_accounts", []),
                "read_last_date": r.get("read_last_date", ""),
            }
            for r in results[:limit]
        ]
        return {
            "keyword": kw,
            "site": site,
            "matched_count": len(results),
            "returned_count": len(compact),
            "items": compact,
        }

    raise KeyError(f"알 수 없는 도구: {name}")


def create_mcp_web_app(service: JglibAddonService) -> web.Application:
    """aiohttp 기반 Streamable HTTP MCP 서버 앱을 생성한다."""
    app = web.Application()

    def _check_auth(request: web.Request) -> web.Response | None:
        if not service.mcp_enabled or not service.mcp_api_key:
            return web.json_response(
                {"error": "MCP server is disabled or API key is not configured."},
                status=503,
            )
        token = ""
        auth_hdr = request.headers.get("Authorization") or ""
        if auth_hdr.lower().startswith("bearer "):
            token = auth_hdr[7:].strip()
        if not token:
            token = (request.headers.get("X-API-Key") or "").strip()
        if not token or not hmac.compare_digest(token, service.mcp_api_key):
            return web.json_response(
                {"error": "Unauthorized"},
                status=401,
                headers={"WWW-Authenticate": 'Bearer realm="jglib-mcp"'},
            )
        return None

    async def _handle_rpc_item(item: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
        method = str(item.get("method") or "")
        req_id = item.get("id")
        params = item.get("params") if isinstance(item.get("params"), dict) else {}

        # Notifications (no id)
        if req_id is None and method.startswith("notifications/"):
            return None, None

        if method == "initialize":
            client_proto = str(params.get("protocolVersion") or "")
            proto = client_proto if client_proto in SUPPORTED_PROTOCOLS else DEFAULT_PROTOCOL
            sid = uuid.uuid4().hex
            return (
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": proto,
                        "capabilities": {"tools": {"listChanged": False}},
                        "serverInfo": {
                            "name": "jglib-family-library-mcp",
                            "version": ADDON_VERSION,
                        },
                        "instructions": (
                            "정관도서관 가족 서재 MCP 서버입니다. "
                            "현재 대출중 도서·반납 임박 조회, 가족 서재 이력 검색, "
                            "시리즈별 빠진 권/다음 권 추천(최신·연관순), 독서 통계, "
                            "정관·정관어린이도서관 실시간 대출가능 검색을 제공합니다."
                        ),
                    },
                },
                sid,
            )

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}, None

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_SPEC}}, None

        if method == "tools/call":
            tname = str(params.get("name") or "")
            targs = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
            try:
                res = await _dispatch_tool(service, tname, targs)
                return (
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [
                                {
                                    "type": "text",
                                    "text": json.dumps(res, ensure_ascii=False, indent=2),
                                }
                            ],
                            "isError": False,
                        },
                    },
                    None,
                )
            except KeyError as err:
                return (
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32602, "message": str(err)},
                    },
                    None,
                )
            except Exception as err:
                _LOGGER.exception("MCP tool error (%s): %s", tname, err)
                return (
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": f"오류: {err}"}],
                            "isError": True,
                        },
                    },
                    None,
                )

        return (
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            },
            None,
        )

    async def handle_health(request: web.Request) -> web.Response:
        return web.json_response(
            {
                "ok": True,
                "mcp_enabled": bool(service.mcp_enabled and service.mcp_api_key),
                "version": ADDON_VERSION,
                "time_kst": now_kst().strftime("%Y-%m-%d %H:%M:%S"),
            }
        )

    async def handle_mcp(request: web.Request) -> web.Response:
        if request.method == "OPTIONS":
            return web.Response(status=204, headers={"Allow": "POST, DELETE, OPTIONS"})

        auth_err = _check_auth(request)
        if auth_err is not None:
            return auth_err

        if request.method == "GET":
            return web.Response(
                text="SSE stream not offered; use POST",
                status=405,
                headers={"Allow": "POST, DELETE, OPTIONS"},
            )

        if request.method == "DELETE":
            return web.Response(status=204)

        try:
            body = await request.json()
        except Exception:
            return web.json_response(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
                status=400,
            )

        session_id = request.headers.get("MCP-Session-Id") or None
        if isinstance(body, list):
            out_list = []
            for item in body:
                if isinstance(item, dict):
                    res_obj, new_sid = await _handle_rpc_item(item)
                    if new_sid:
                        session_id = new_sid
                    if res_obj is not None:
                        out_list.append(res_obj)
            if not out_list:
                return web.Response(status=202)
            headers = {"MCP-Session-Id": session_id} if session_id else {}
            return web.json_response(out_list, headers=headers)

        if isinstance(body, dict):
            res_obj, new_sid = await _handle_rpc_item(body)
            if new_sid:
                session_id = new_sid
            if res_obj is None:
                return web.Response(status=202)
            headers = {"MCP-Session-Id": session_id} if session_id else {}
            return web.json_response(res_obj, headers=headers)

        return web.json_response(
            {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}},
            status=400,
        )

    for p in ("/health", "/jglib-mcp/health"):
        app.router.add_get(p, handle_health)

    for p in ("/", "/mcp", "/jglib-mcp", "/jglib-mcp/", "/jglib-mcp/mcp"):
        for m in ("GET", "POST", "DELETE", "OPTIONS"):
            app.router.add_route(m, p, handle_mcp)

    return app
