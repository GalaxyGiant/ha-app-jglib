"""도서명 기반 시리즈 및 권수 자동 분석 엔진.

한국어 도서명 패턴을 폭넓게 인식하여 시리즈별로 그룹핑하고,
읽은 권수 범위·빠진 권수·추천 다음 권수를 자동 계산한다.
"""

from __future__ import annotations

import re
from typing import Any

# 부제 제거 전/후 다양한 한국어 시리즈 권수 패턴
# 예: "흔한남매 15", "설민석의 한국사 대모험. 28: ...", "마법천자문 52권",
#     "쿠키런 어드벤처 (34)", "이상한 과자 가게 전천당 [12]", "Why? 날씨 제3권"
_SERIES_PATTERNS: list[re.Pattern[str]] = [
    # 패턴 1: "제목. 12: 부제" 또는 "제목 12 - 부제" 또는 "제목 12권"
    re.compile(
        r"^(?P<series>.+?)(?:\s*[.\-·]\s*|\s+)(?:제\s*)?(?P<vol>\d{1,3})\s*(?:권|화|집|편)?(?:\s*[:：\-–—(（\[].*)?$"
    ),
    # 패턴 2: "제목(12)" 또는 "제목 [12]"
    re.compile(
        r"^(?P<series>.+?)\s*[\(\[（【]\s*(?:제\s*)?(?P<vol>\d{1,3})\s*(?:권|화|집|편)?\s*[\)\]）】](?:\s*[:：\-–—].*)?$"
    ),
    # 패턴 3: "제목: 부제 12" (콜론 뒤 숫자)
    re.compile(
        r"^(?P<series>[^:：]+?)\s*[:：].*?\s+(?P<vol>\d{1,3})\s*(?:권)?$"
    ),
]

# 연도(1900~2099) 등 권수가 아닌 숫자를 오인식하지 않도록 상한 제한
MAX_REASONABLE_VOLUME = 200


def parse_series_and_volume(title: str) -> tuple[str | None, int | None]:
    """도서명에서 (시리즈명, 권수)를 추출한다. 시리즈가 아니면 (None, None)."""
    clean = re.sub(r"\s+", " ", (title or "").strip())
    if not clean:
        return None, None

    # 앞쪽 괄호 태그 제거 (예: "[큰글자도서] ", "(개정판) ")
    stripped = re.sub(r"^(?:\[[^\]]+\]|\([^)]+\))\s*", "", clean).strip()
    if not stripped:
        stripped = clean

    for pat in _SERIES_PATTERNS:
        m = pat.match(stripped)
        if not m:
            continue
        raw_series = m.group("series").strip()
        raw_vol = m.group("vol")
        try:
            vol = int(raw_vol)
        except (TypeError, ValueError):
            continue
        if vol <= 0 or vol > MAX_REASONABLE_VOLUME:
            continue

        # 시리즈명 끝의 불필요한 구두점 정리
        series_name = re.sub(r"[\s.\-·:：,/]+$", "", raw_series).strip()
        if len(series_name) < 2:
            continue
        return series_name, vol

    return None, None


def format_volume_ranges(volumes: list[int]) -> str:
    """정렬된 권수 리스트를 읽기 쉬운 범위 문자열로 변환한다. 예: [1,2,3,5,6] -> '1~3, 5~6권'."""
    if not volumes:
        return "-"
    uniq = sorted(set(v for v in volumes if isinstance(v, int) and v > 0))
    if not uniq:
        return "-"

    ranges: list[str] = []
    start = prev = uniq[0]
    for v in uniq[1:]:
        if v == prev + 1:
            prev = v
        else:
            ranges.append(f"{start}" if start == prev else f"{start}~{prev}")
            start = prev = v
    ranges.append(f"{start}" if start == prev else f"{start}~{prev}")
    return ", ".join(ranges) + "권"


def build_series_summary(
    current_loans: list[dict[str, Any]],
    history_books: list[dict[str, Any]],
    completed_series: dict[str, bool] | None = None,
    imported_series: list[dict[str, Any]] | None = None,
    skipped_volumes: dict[str, list[int]] | None = None,
) -> list[dict[str, Any]]:
    """현재 대출중 + 대출이력(+ 선택적 수동 임포트 시리즈)을 통합해 시리즈별 현황을 생성한다."""
    completed_map = completed_series or {}
    skipped_map = skipped_volumes or {}
    groups: dict[str, dict[str, Any]] = {}

    def _ensure_group(name: str) -> dict[str, Any]:
        if name not in groups:
            groups[name] = {
                "series_name": name,
                "volumes": set(),
                "current_volumes": set(),
                "accounts": set(),
                "latest_loan_date": "",
                "books": [],
                "seen_book_keys": set(),
            }
        return groups[name]

    def _add_record(rec: dict[str, Any], is_current: bool) -> None:
        title = rec.get("title", "")
        s_name = rec.get("series")
        vol = rec.get("volume")
        if not s_name or vol is None:
            parsed_s, parsed_v = parse_series_and_volume(title)
            s_name = s_name or parsed_s
            vol = vol if vol is not None else parsed_v
        if not s_name or vol is None:
            return

        g = _ensure_group(s_name)
        g["volumes"].add(int(vol))
        if is_current:
            g["current_volumes"].add(int(vol))
        if rec.get("account"):
            g["accounts"].add(str(rec["account"]))

        loan_date = str(rec.get("loan_date") or "")
        if loan_date > g["latest_loan_date"]:
            g["latest_loan_date"] = loan_date

        bkey = (int(vol), title)
        if bkey not in g["seen_book_keys"]:
            g["seen_book_keys"].add(bkey)
            g["books"].append(
                {
                    "volume": int(vol),
                    "title": title,
                    "account": rec.get("account", ""),
                    "loan_date": loan_date,
                    "is_current": is_current,
                }
            )

    for b in history_books:
        _add_record(b, is_current=False)
    for b in current_loans:
        _add_record(b, is_current=True)

    # 수동 JSON 임포트된 시리즈 병합
    for imp in imported_series or []:
        s_name = str(imp.get("series_name") or imp.get("name") or "").strip()
        if not s_name:
            continue
        g = _ensure_group(s_name)
        for v in imp.get("read_volumes") or imp.get("volumes") or []:
            try:
                iv = int(v)
                if 0 < iv <= MAX_REASONABLE_VOLUME:
                    g["volumes"].add(iv)
            except (TypeError, ValueError):
                pass
        if imp.get("latest_loan_month") and str(imp["latest_loan_month"]) > g["latest_loan_date"]:
            g["latest_loan_date"] = str(imp["latest_loan_month"])

    results: list[dict[str, Any]] = []
    for s_name, g in groups.items():
        vols = sorted(g["volumes"])
        if not vols:
            continue
        max_vol = vols[-1]
        raw_skipped = skipped_map.get(s_name) or []
        skipped_set = {
            int(v) for v in raw_skipped if isinstance(v, int) or str(v).isdigit()
        }
        covered = g["volumes"] | skipped_set
        missing = [v for v in range(1, max_vol) if v not in covered]
        is_completed = bool(completed_map.get(s_name, False))

        if is_completed:
            next_rec_num = None
            next_rec_text = "완독 완료"
        elif missing:
            next_rec_num = missing[0]
            next_rec_text = f"{missing[0]}권 (빠진 권)"
        else:
            next_rec_num = max_vol + 1
            next_rec_text = f"{max_vol + 1}권 (다음 권)"

        latest_date = g["latest_loan_date"]
        latest_month = latest_date[:7] if len(latest_date) >= 7 else latest_date
        skipped_sorted = sorted(skipped_set)

        results.append(
            {
                "series_name": s_name,
                "total_read": len(vols),
                "max_volume": max_vol,
                "read_volumes": vols,
                "current_volumes": sorted(g["current_volumes"]),
                "missing_volumes": missing,
                "skipped_volumes": skipped_sorted,
                "read_range": format_volume_ranges(vols),
                "missing_range": format_volume_ranges(missing) if missing else "",
                "skipped_range": format_volume_ranges(skipped_sorted) if skipped_sorted else "",
                "next_recommended": next_rec_num,
                "next_recommended_text": next_rec_text,
                "latest_loan_date": latest_date,
                "latest_loan_month": latest_month,
                "accounts": sorted(g["accounts"]),
                "completed": is_completed,
                "books": sorted(g["books"], key=lambda x: x["volume"]),
            }
        )

    # 최근 대출일 내림차순 -> 읽은 권수 내림차순
    results.sort(key=lambda x: (x["latest_loan_date"], x["total_read"]), reverse=True)
    return results
