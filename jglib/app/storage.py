"""정관도서관 영구 저장소 (/data/library_data.json, /data/state.json).

- library_data.json: 현재 대출중 도서, 누적 대출이력, 수동 임포트 시리즈, 계정별 동기화 기록
- state.json: 도서별 '다 읽음' 체크, '다시 빌릴 책(미독 반납)' 목록 및 재대출 완료 체크, 시리즈 완독 여부
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any

from .const import calc_d_day, make_book_id, now_kst_str, today_kst
from .kyobo import KyoboCache, extract_series_from_kyobo_info
from .series import (
    annotate_related_sort_meta,
    build_series_canonical_map,
    build_series_summary,
    normalize_book_dedup_key,
    normalize_series_name,
    parse_series_and_volume,
)

_LOGGER = logging.getLogger(__name__)


def _atomic_write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


class JglibStorage:
    """도서 데이터 및 사용자 체크 상태 영구 관리자."""

    def __init__(
        self,
        data_path: str | Path = "/data/library_data.json",
        state_path: str | Path = "/data/state.json",
    ) -> None:
        self._data_path = Path(data_path)
        self._state_path = Path(state_path)

        self.library_data: dict[str, Any] = {
            "version": 1,
            "last_updated_kst": None,
            "accounts_status": {},
            "current_loans": [],
            "history": {},  # book_id -> record
            "imported_series": [],
        }
        self.state_data: dict[str, Any] = {
            "version": 1,
            "read": {},  # book_id -> bool
            "reborrow_list": [],  # [{id, account, title, memo, reborrowed, added_at, ...card_fields}]
            "completed_series": {},  # series_name -> bool
            "skipped_volumes": {},  # series_name -> [vol1, vol2, ...] (도서관 읽음/패스 처리)
            "book_meta": {},  # book_id -> {rating: int, favorite: bool, note: str, tags: list[str]}
        }

    def load(self) -> None:
        if self._data_path.exists():
            try:
                raw = json.loads(self._data_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self.library_data.update(raw)
                    _LOGGER.info(
                        "도서 데이터 로드 완료 (대출중 %d권, 누적 이력 %d건)",
                        len(self.library_data.get("current_loans", [])),
                        len(self.library_data.get("history", {})),
                    )
            except Exception as err:
                _LOGGER.error("library_data.json 로드 실패: %s", err)

        if self._state_path.exists():
            try:
                raw = json.loads(self._state_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self.state_data.update(raw)
                    _LOGGER.info(
                        "체크 상태 로드 완료 (다 읽음 %d건, 다시 빌릴 책 %d건)",
                        sum(1 for v in self.state_data.get("read", {}).values() if v),
                        len(self.state_data.get("reborrow_list", [])),
                    )
            except Exception as err:
                _LOGGER.error("state.json 로드 실패: %s", err)

    def save_data(self) -> None:
        _atomic_write(self._data_path, self.library_data)

    def save_state(self) -> None:
        _atomic_write(self._state_path, self.state_data)

    def has_any_data(self) -> bool:
        return bool(
            self.library_data.get("current_loans")
            or self.library_data.get("history")
            or self.library_data.get("last_updated_kst")
        )

    def known_history_ids(self, account_name: str) -> set[str]:
        return {
            bid
            for bid, rec in self.library_data.get("history", {}).items()
            if rec.get("account") == account_name
        }

    def update_account_data(
        self,
        account_name: str,
        current_loans: list[dict[str, Any]],
        history_books: list[dict[str, Any]],
        error: str | None = None,
    ) -> None:
        """특정 계정의 최신 대출현황과 대출이력을 병합 저장한다."""
        now_str = now_kst_str()
        if error:
            self.library_data.setdefault("accounts_status", {})[account_name] = {
                "ok": False,
                "error": error,
                "last_synced_kst": now_str,
            }
            self.save_data()
            return

        # 해당 계정의 기존 대출중 목록만 교체
        others = [
            b
            for b in self.library_data.get("current_loans", [])
            if b.get("account") != account_name
        ]
        self.library_data["current_loans"] = others + current_loans

        # 대출이력은 누적 병합 (기존 이력 보존)
        hist_map: dict[str, dict[str, Any]] = self.library_data.setdefault("history", {})
        for b in history_books:
            hist_map[b["id"]] = b
        for b in current_loans:
            if b["id"] not in hist_map:
                hist_map[b["id"]] = {
                    "id": b["id"],
                    "account": b["account"],
                    "title": b["title"],
                    "series": b.get("series"),
                    "volume": b.get("volume"),
                    "loan_date": b.get("loan_date"),
                    "return_date": None,
                    "library": b.get("library", "정관도서관"),
                }

        self.library_data["last_updated_kst"] = now_str
        self.library_data.setdefault("accounts_status", {})[account_name] = {
            "ok": True,
            "error": None,
            "loan_count": len(current_loans),
            "history_count": sum(
                1 for r in hist_map.values() if r.get("account") == account_name
            ),
            "last_synced_kst": now_str,
        }
        self.save_data()

    # --- 사용자 체크 상태 및 미독 반납 목록 관리 ---

    def set_read_state(self, book_id: str, read: bool) -> None:
        self.state_data.setdefault("read", {})[book_id] = bool(read)
        self.save_state()

    def set_reborrow_checked(self, item_id: str, reborrowed: bool) -> bool:
        for item in self.state_data.setdefault("reborrow_list", []):
            if item.get("id") == item_id:
                item["reborrowed"] = bool(reborrowed)
                self.save_state()
                return True
        return False

    def add_reborrow_item(
        self,
        account: str,
        title: str,
        memo: str = "",
        book_info: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        clean_title = title.strip()
        info = book_info or {}
        location = str(info.get("location") or "").strip()
        call_number = str(info.get("call_number") or "").strip()

        # 동일 도서 + 동일 소장처 + 동일 청구기호가 이미 있으면 업데이트 후 반환
        items = self.state_data.setdefault("reborrow_list", [])
        for existing in items:
            if (
                existing.get("title") == clean_title
                and (existing.get("location") or "") == location
                and (existing.get("call_number") or "") == call_number
            ):
                if memo.strip():
                    existing["memo"] = memo.strip()
                if info:
                    for k in (
                        "site_code",
                        "site_name",
                        "location",
                        "room",
                        "call_number",
                        "cover_url",
                        "author",
                        "publisher",
                        "pub_year",
                        "status",
                        "available",
                    ):
                        if k in info:
                            existing[k] = info[k]
                    existing["checked_at_kst"] = now_kst_str()
                existing["reborrowed"] = False
                self.save_state()
                return existing

        item_id = make_book_id(account, f"{clean_title}|{location}|{call_number}", now_kst_str())
        item: dict[str, Any] = {
            "id": item_id,
            "account": account.strip() or "공통",
            "title": clean_title,
            "memo": memo.strip(),
            "reborrowed": False,
            "added_at": now_kst_str()[:10],
            "site_code": str(info.get("site_code") or ""),
            "site_name": str(info.get("site_name") or ""),
            "location": location,
            "room": str(info.get("room") or ""),
            "call_number": call_number,
            "cover_url": str(info.get("cover_url") or ""),
            "author": str(info.get("author") or ""),
            "publisher": str(info.get("publisher") or ""),
            "pub_year": str(info.get("pub_year") or ""),
            "status": str(info.get("status") or ""),
            "available": info.get("available") if "available" in info else None,
            "checked_at_kst": now_kst_str() if info else "",
        }
        items.insert(0, item)
        self.save_state()
        return item

    def update_reborrow_availability(
        self,
        item_id: str,
        *,
        status: str,
        available: bool | None,
        site_code: str | None = None,
        site_name: str | None = None,
        location: str | None = None,
        room: str | None = None,
        call_number: str | None = None,
        cover_url: str | None = None,
    ) -> dict[str, Any] | None:
        for item in self.state_data.setdefault("reborrow_list", []):
            if item.get("id") == item_id:
                item["status"] = status
                item["available"] = available
                item["checked_at_kst"] = now_kst_str()
                if site_code:
                    item["site_code"] = site_code
                if site_name:
                    item["site_name"] = site_name
                if location and not item.get("location"):
                    item["location"] = location
                if room and not item.get("room"):
                    item["room"] = room
                if call_number and not item.get("call_number"):
                    item["call_number"] = call_number
                if cover_url and not item.get("cover_url"):
                    item["cover_url"] = cover_url
                self.save_state()
                return item
        return None

    def get_reborrow_item(self, item_id: str) -> dict[str, Any] | None:
        for item in self.state_data.get("reborrow_list", []):
            if item.get("id") == item_id:
                return item
        return None

    def delete_reborrow_item(self, item_id: str) -> bool:
        items = self.state_data.setdefault("reborrow_list", [])
        before = len(items)
        self.state_data["reborrow_list"] = [it for it in items if it.get("id") != item_id]
        if len(self.state_data["reborrow_list"]) != before:
            self.save_state()
            return True
        return False

    def set_series_completed(self, series_name: str, completed: bool) -> None:
        self.state_data.setdefault("completed_series", {})[series_name] = bool(completed)
        self.save_state()

    def set_skipped_volume(self, series_name: str, volume: int, skipped: bool) -> list[int]:
        """시리즈의 특정 권을 '도서관에서 읽음/패스' 처리하거나 해제한다."""
        skip_map = self.state_data.setdefault("skipped_volumes", {})
        cur = {int(v) for v in (skip_map.get(series_name) or []) if str(v).isdigit()}
        if skipped:
            cur.add(int(volume))
        else:
            cur.discard(int(volume))
        result = sorted(cur)
        if result:
            skip_map[series_name] = result
        else:
            skip_map.pop(series_name, None)
        self.save_state()
        return result

    def annotate_search_results(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """도서 검색 결과에 우리 가족의 대출중/이미 읽은 책 여부를 명확히 태깅한다."""
        def _norm(s: str) -> str:
            return re.sub(r"[\s.\-·:：,\(\)\[\]\"'!?]+", "", (s or "").lower())

        current_by_title: dict[str, list[dict[str, Any]]] = {}
        current_by_sv: dict[tuple[str, int], list[dict[str, Any]]] = {}
        for b in self.library_data.get("current_loans", []):
            nt = _norm(b.get("title", ""))
            if nt:
                current_by_title.setdefault(nt, []).append(b)
            s, v = b.get("series"), b.get("volume")
            if not s or v is None:
                s, v = parse_series_and_volume(b.get("title", ""))
            if s and v is not None:
                current_by_sv.setdefault((_norm(s), int(v)), []).append(b)

        hist_by_title: dict[str, list[dict[str, Any]]] = {}
        hist_by_sv: dict[tuple[str, int], list[dict[str, Any]]] = {}
        for b in self.library_data.get("history", {}).values():
            nt = _norm(b.get("title", ""))
            if nt:
                hist_by_title.setdefault(nt, []).append(b)
            s, v = b.get("series"), b.get("volume")
            if not s or v is None:
                s, v = parse_series_and_volume(b.get("title", ""))
            if s and v is not None:
                hist_by_sv.setdefault((_norm(s), int(v)), []).append(b)

        enriched: list[dict[str, Any]] = []
        for it in items:
            row = dict(it)
            nt = _norm(row.get("title", ""))
            ps, pv = parse_series_and_volume(row.get("title", ""))
            sv_key = (_norm(ps), int(pv)) if ps and pv is not None else None

            cur_matches = list(current_by_title.get(nt, []))
            if not cur_matches and sv_key:
                cur_matches = list(current_by_sv.get(sv_key, []))

            hist_matches = list(hist_by_title.get(nt, []))
            if not hist_matches and sv_key:
                hist_matches = list(hist_by_sv.get(sv_key, []))

            all_matches = cur_matches + hist_matches
            accounts = sorted({str(m.get("account") or "") for m in all_matches if m.get("account")})
            last_date = max((str(m.get("loan_date") or "") for m in all_matches), default="")

            row["is_currently_borrowed"] = len(cur_matches) > 0
            row["already_read"] = len(all_matches) > 0
            row["read_accounts"] = accounts
            row["read_last_date"] = last_date
            enriched.append(row)

        return enriched

    def set_book_meta(
        self,
        book_id: str,
        *,
        rating: int | None = None,
        favorite: bool | None = None,
        note: str | None = None,
        tags: list[str] | None = None,
        series_override: str | None = None,
        volume_override: int | None = None,
    ) -> dict[str, Any]:
        """도서별 별점, 즐겨찾기, 한줄평 메모, 태그, 수동 시리즈 지정을 영구 저장한다."""
        meta_map = self.state_data.setdefault("book_meta", {})
        cur = dict(meta_map.get(book_id) or {})
        if rating is not None:
            cur["rating"] = max(0, min(5, int(rating)))
        if favorite is not None:
            cur["favorite"] = bool(favorite)
        if note is not None:
            cur["note"] = str(note).strip()
        if tags is not None:
            cur["tags"] = [str(t).strip() for t in tags if str(t).strip()]
        if series_override is not None:
            s_clean = str(series_override).strip()
            if s_clean:
                cur["series_override"] = s_clean
            else:
                cur.pop("series_override", None)
        if volume_override is not None:
            try:
                v_int = int(volume_override)
                if v_int > 0:
                    cur["volume_override"] = v_int
                else:
                    cur.pop("volume_override", None)
            except (TypeError, ValueError):
                cur.pop("volume_override", None)
        meta_map[book_id] = cur
        self.save_state()
        return cur

    def bulk_set_series(self, book_ids: list[str], series_name: str) -> int:
        """여러 도서에 시리즈 컬렉션명을 일괄 지정(또는 빈 문자열로 해제)한다."""
        meta_map = self.state_data.setdefault("book_meta", {})
        s_clean = str(series_name or "").strip()
        updated = 0
        for raw_id in book_ids:
            bid = str(raw_id or "").strip()
            if not bid:
                continue
            cur = dict(meta_map.get(bid) or {})
            if s_clean:
                cur["series_override"] = s_clean
            else:
                cur.pop("series_override", None)
            meta_map[bid] = cur
            updated += 1
        if updated:
            self.save_state()
        return updated

    def _resolve_series(
        self, rec: dict[str, Any], meta: dict[str, Any], kyobo: dict[str, Any] | None
    ) -> tuple[str | None, int | None]:
        """수동 지정 -> 도서명 자동 파싱 -> 저장된 시리즈명 -> 교보문고 시리즈 정보 순으로 (시리즈명, 권수)를 결정한다."""
        if meta.get("series_override"):
            return str(meta["series_override"]).strip(), meta.get("volume_override") or rec.get("volume")

        # 1) 최신 패턴으로 도서명 재파싱 (기존 저장 이력의 쉼표·부제 누락 자동 보정)
        parsed_s, parsed_v = parse_series_and_volume(rec.get("title", ""))
        if parsed_s:
            return parsed_s, parsed_v

        # 2) 기존 저장된 시리즈명 정규화
        stored_s = normalize_series_name(rec.get("series"))
        if stored_s:
            return stored_s, rec.get("volume")

        # 3) 교보문고 시리즈 정보 폴백
        if kyobo and kyobo.get("series_info"):
            ks, kv = extract_series_from_kyobo_info(str(kyobo["series_info"]))
            norm_ks = normalize_series_name(ks)
            if norm_ks:
                return norm_ks, kv
        return None, None

    def get_library_catalog(self, kyobo_cache: KyoboCache | None = None) -> dict[str, Any]:
        """Plex 스타일 '우리 가족 서재'용 전체 도서 카탈로그(재대출 중복 제거 + 대출이력 병합) + 통계를 반환한다."""
        current_ids = {b["id"] for b in self.library_data.get("current_loans", [])}
        current_map = {b["id"]: b for b in self.library_data.get("current_loans", [])}
        read_map = self.state_data.get("read", {})
        meta_map = self.state_data.get("book_meta", {})

        merged: dict[str, dict[str, Any]] = {}
        for bid, rec in self.library_data.get("history", {}).items():
            merged[bid] = dict(rec)
        for bid, rec in current_map.items():
            if bid in merged:
                merged[bid].update(rec)
            else:
                merged[bid] = dict(rec)

        years_set: set[str] = set()
        monthly_counts: dict[str, int] = {}
        member_counts: dict[str, int] = {}

        # 1패스: 각 도서의 초기 시리즈·권수 해석 및 시리즈명 빈도·권수 집계
        raw_items: list[dict[str, Any]] = []
        series_counts: dict[str, int] = {}
        series_volumes: dict[str, set[int]] = {}
        for bid, rec in merged.items():
            is_current = bid in current_ids
            meta = meta_map.get(bid) or {}
            title = rec.get("title", "")
            kyobo = kyobo_cache.get(title) if kyobo_cache else None
            if kyobo and not kyobo.get("found"):
                kyobo = None

            s_name, vol = self._resolve_series(rec, meta, kyobo)
            if s_name:
                series_counts[s_name] = series_counts.get(s_name, 0) + 1
                if vol is not None:
                    series_volumes.setdefault(s_name, set()).add(int(vol))
            raw_items.append(
                {
                    "bid": bid,
                    "rec": rec,
                    "meta": meta,
                    "kyobo": kyobo,
                    "series": s_name,
                    "has_override": bool(meta.get("series_override")),
                    "volume": vol,
                    "is_current": is_current,
                }
            )

        # 유사 시리즈명 자동 통합 맵 생성 (띄어쓰기/대소문자/'의'/앞괄호 접두어/꼬리말 누수 통합)
        canonical_map = build_series_canonical_map(series_counts, series_volumes)

        groups: dict[str, list[dict[str, Any]]] = {}
        for item in raw_items:
            bid = item["bid"]
            rec = item["rec"]
            meta = item["meta"]
            kyobo = item["kyobo"]
            title = rec.get("title", "")
            s_name = item["series"]
            if s_name and not item["has_override"]:
                s_name = canonical_map.get(s_name, s_name)
            vol = item["volume"]
            is_current = item["is_current"]

            loan_date = str(rec.get("loan_date") or "")
            year = loan_date[:4] if len(loan_date) >= 4 and loan_date[:4].isdigit() else ""
            ym = loan_date[:7] if len(loan_date) >= 7 else ""
            if year:
                years_set.add(year)
            if ym:
                monthly_counts[ym] = monthly_counts.get(ym, 0) + 1
            acc = str(rec.get("account") or "공통")
            member_counts[acc] = member_counts.get(acc, 0) + 1

            dkey = normalize_book_dedup_key(title, s_name, vol)
            groups.setdefault(dkey, []).append(
                {
                    "bid": bid,
                    "rec": rec,
                    "meta": meta,
                    "kyobo": kyobo,
                    "series": s_name,
                    "volume": vol,
                    "loan_date": loan_date,
                    "account": acc,
                    "is_current": is_current,
                }
            )

        books: list[dict[str, Any]] = []
        total_loans_count = 0
        reloan_books_count = 0

        for entries in groups.values():
            # 최신순 정렬 (대출중 우선 -> 대출일 내림차순)
            entries.sort(
                key=lambda e: (1 if e["is_current"] else 0, e["loan_date"] or ""),
                reverse=True,
            )

            # 동일 (계정, 대출일, 도서관) 중복 이벤트 정리
            loan_history: list[dict[str, Any]] = []
            seen_events: set[tuple[str, str, str]] = set()
            for e in entries:
                lib_name = str(e["rec"].get("library") or "정관도서관")
                ev_key = (e["account"], e["loan_date"], lib_name)
                if ev_key in seen_events:
                    continue
                seen_events.add(ev_key)
                loan_history.append(
                    {
                        "id": e["bid"],
                        "account": e["account"],
                        "loan_date": e["loan_date"],
                        "return_date": e["rec"].get("return_date"),
                        "due_date": e["rec"].get("due_date"),
                        "library": lib_name,
                        "is_current": e["is_current"],
                    }
                )

            rep = entries[0]
            # 사용자가 '이미지 없음'으로 지정한 도서는 그룹 전체에서 표지를 비움
            has_no_cover = any(
                bool((kyobo_cache.get(e["rec"].get("title", "")) or {}).get("no_cover"))
                for e in entries
            ) if kyobo_cache else False

            # 표지·교보정보는 그룹 내 존재하는 항목 우선 사용
            best_kyobo = None if has_no_cover else rep["kyobo"]
            if not has_no_cover and not best_kyobo:
                for e in entries[1:]:
                    if e["kyobo"]:
                        best_kyobo = e["kyobo"]
                        break

            # 사용자 메타(별점·즐겨찾기·메모·태그·수동시리즈) 병합
            merged_rating = int(rep["meta"].get("rating", 0))
            merged_fav = bool(rep["meta"].get("favorite", False))
            merged_note = str(rep["meta"].get("note", ""))
            merged_tags: list[str] = []
            merged_series_ov = rep["meta"].get("series_override", "")
            merged_vol_ov = rep["meta"].get("volume_override")
            for e in entries:
                m = e["meta"]
                if not merged_rating and m.get("rating"):
                    merged_rating = int(m["rating"])
                if m.get("favorite"):
                    merged_fav = True
                if not merged_note and m.get("note"):
                    merged_note = str(m["note"])
                if not merged_series_ov and m.get("series_override"):
                    merged_series_ov = str(m["series_override"])
                if merged_vol_ov is None and m.get("volume_override") is not None:
                    merged_vol_ov = m.get("volume_override")
                for t in m.get("tags") or []:
                    if t not in merged_tags:
                        merged_tags.append(t)

            # 가족 계정 목록 (최신 대출 순 중복 제거)
            accounts_ordered: list[str] = []
            for h in loan_history:
                if h["account"] and h["account"] not in accounts_ordered:
                    accounts_ordered.append(h["account"])

            valid_dates = [h["loan_date"] for h in loan_history if h["loan_date"]]
            first_loan_date = min(valid_dates) if valid_dates else ""
            loan_count = len(loan_history)
            is_reloan = loan_count > 1
            total_loans_count += loan_count
            if is_reloan:
                reloan_books_count += 1

            rec = rep["rec"]
            bid = rep["bid"]
            is_current = any(h["is_current"] for h in loan_history)
            title = rec.get("title", "")

            books.append(
                {
                    "id": bid,
                    "all_ids": [e["bid"] for e in entries],
                    "account": rep["account"],
                    "accounts": accounts_ordered,
                    "title": title,
                    "author": (best_kyobo.get("authors") if best_kyobo and best_kyobo.get("authors") else rec.get("author", "")),
                    "publisher": (best_kyobo.get("publisher") if best_kyobo and best_kyobo.get("publisher") else rec.get("publisher", "")),
                    "series": rep["series"],
                    "volume": rep["volume"],
                    "series_override": merged_series_ov,
                    "volume_override": merged_vol_ov,
                    "loan_date": rep["loan_date"],
                    "first_loan_date": first_loan_date,
                    "return_date": rec.get("return_date"),
                    "due_date": rec.get("due_date"),
                    "library": rec.get("library", "정관도서관"),
                    "is_current": is_current,
                    "loan_count": loan_count,
                    "is_reloan": is_reloan,
                    "loan_history": loan_history,
                    "read": bool(read_map.get(bid, False)) or (not is_current),
                    "rating": merged_rating,
                    "favorite": merged_fav,
                    "note": merged_note,
                    "tags": merged_tags,
                    "cover_url": best_kyobo.get("cover_url", "") if best_kyobo else "",
                    "kyobo": best_kyobo,
                }
            )

        annotate_related_sort_meta(
            books,
            date_key="loan_date",
            title_key="title",
            series_key="series",
            recency_months=18,
        )
        books.sort(
            key=lambda x: (
                x.get("related_sort_date") or x["loan_date"] or "",
                x.get("franchise") or "",
                x["loan_date"] or "",
                x["title"],
            ),
            reverse=True,
        )
        return {
            "total_books": len(books),
            "total_loans_count": total_loans_count,
            "reloan_books_count": reloan_books_count,
            "years": sorted(years_set, reverse=True),
            "monthly_counts": monthly_counts,
            "member_counts": member_counts,
            "books": books,
        }

    def import_json_payload(self, payload: dict[str, Any]) -> dict[str, int]:
        """외부 JSON(대출중/이력/미독 반납/시리즈)을 가져와 병합·갱신한다."""
        imported_loans = 0
        imported_history = 0
        imported_reborrow = 0
        imported_series = 0

        if isinstance(payload.get("current_loans"), list):
            cleaned: list[dict[str, Any]] = []
            for b in payload["current_loans"]:
                if not isinstance(b, dict) or not b.get("title"):
                    continue
                acc = str(b.get("account") or "공통")
                title = str(b["title"]).strip()
                loan_date = b.get("loan_date")
                s_name, vol = parse_series_and_volume(title)
                cleaned.append(
                    {
                        "id": b.get("id") or make_book_id(acc, title, loan_date),
                        "account": acc,
                        "title": title,
                        "series": b.get("series") or s_name,
                        "volume": b.get("volume") if b.get("volume") is not None else vol,
                        "loan_date": loan_date,
                        "due_date": b.get("due_date"),
                        "status": b.get("status", "대출중"),
                        "library": b.get("library", "정관도서관"),
                    }
                )
            self.library_data["current_loans"] = cleaned
            imported_loans = len(cleaned)

        if isinstance(payload.get("history"), list):
            hist_map = self.library_data.setdefault("history", {})
            for b in payload["history"]:
                if not isinstance(b, dict) or not b.get("title"):
                    continue
                acc = str(b.get("account") or "공통")
                title = str(b["title"]).strip()
                loan_date = b.get("loan_date")
                bid = b.get("id") or make_book_id(acc, title, loan_date)
                s_name, vol = parse_series_and_volume(title)
                hist_map[bid] = {
                    "id": bid,
                    "account": acc,
                    "title": title,
                    "series": b.get("series") or s_name,
                    "volume": b.get("volume") if b.get("volume") is not None else vol,
                    "loan_date": loan_date,
                    "return_date": b.get("return_date"),
                    "library": b.get("library", "정관도서관"),
                }
                imported_history += 1

        if isinstance(payload.get("series"), list):
            self.library_data["imported_series"] = payload["series"]
            imported_series = len(payload["series"])

        if isinstance(payload.get("reborrow_list"), list):
            existing_keys = {
                (it.get("account"), it.get("title"))
                for it in self.state_data.get("reborrow_list", [])
            }
            for it in payload["reborrow_list"]:
                if not isinstance(it, dict) or not it.get("title"):
                    continue
                acc = str(it.get("account") or "공통")
                title = str(it["title"]).strip()
                if (acc, title) not in existing_keys:
                    self.add_reborrow_item(acc, title, str(it.get("memo") or ""))
                    imported_reborrow += 1

        self.library_data["last_updated_kst"] = now_kst_str()
        self.save_data()
        return {
            "current_loans": imported_loans,
            "history": imported_history,
            "series": imported_series,
            "reborrow_list": imported_reborrow,
        }

    # --- 조회/요약 생성 ---

    def get_enriched_loans(self, kyobo_cache: KyoboCache | None = None) -> list[dict[str, Any]]:
        """오늘 날짜(KST) 기준 D-Day, '다 읽음', 교보 표지를 결합한 대출중 도서 목록."""
        ref = today_kst()
        read_map = self.state_data.get("read", {})
        meta_map = self.state_data.get("book_meta", {})
        result: list[dict[str, Any]] = []
        for b in self.library_data.get("current_loans", []):
            item = dict(b)
            meta = meta_map.get(item["id"]) or {}
            kyobo = kyobo_cache.get(item.get("title", "")) if kyobo_cache else None
            if kyobo and not kyobo.get("found"):
                kyobo = None
            s_name, vol = self._resolve_series(item, meta, kyobo)
            item["series"] = s_name
            item["volume"] = vol
            item["d_day"] = calc_d_day(item.get("due_date"), ref)
            item["read"] = bool(read_map.get(item["id"], False))
            item["cover_url"] = kyobo.get("cover_url", "") if kyobo else ""
            result.append(item)

        # 반납예정일 오름차순 (연체/임박이 최상단)
        result.sort(
            key=lambda x: (
                x["d_day"] if x["d_day"] is not None else 9999,
                x.get("account", ""),
                x.get("title", ""),
            )
        )
        return result

    def get_series_list(self, kyobo_cache: KyoboCache | None = None) -> list[dict[str, Any]]:
        meta_map = self.state_data.get("book_meta", {})

        def _apply_override(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
            out = []
            for r in rows:
                d = dict(r)
                meta = meta_map.get(d.get("id", "")) or {}
                kyobo = kyobo_cache.get(d.get("title", "")) if kyobo_cache else None
                if kyobo and not kyobo.get("found"):
                    kyobo = None
                s_name, vol = self._resolve_series(d, meta, kyobo)
                d["series"] = s_name
                d["volume"] = vol
                d["_has_override"] = bool(meta.get("series_override"))
                out.append(d)
            return out

        cur_rows = _apply_override(self.library_data.get("current_loans", []))
        hist_rows = _apply_override(list(self.library_data.get("history", {}).values()))

        # 유사 시리즈명 자동 통합 맵 적용
        series_counts: dict[str, int] = {}
        series_volumes: dict[str, set[int]] = {}
        for row in cur_rows + hist_rows:
            if row.get("series"):
                s_key = row["series"]
                series_counts[s_key] = series_counts.get(s_key, 0) + 1
                if row.get("volume") is not None:
                    series_volumes.setdefault(s_key, set()).add(int(row["volume"]))
        canonical_map = build_series_canonical_map(series_counts, series_volumes)
        for row in cur_rows + hist_rows:
            if row.get("series") and not row.get("_has_override"):
                row["series"] = canonical_map.get(row["series"], row["series"])

        series_list = build_series_summary(
            current_loans=cur_rows,
            history_books=hist_rows,
            completed_series=self.state_data.get("completed_series", {}),
            imported_series=self.library_data.get("imported_series", []),
            skipped_volumes=self.state_data.get("skipped_volumes", {}),
        )
        if kyobo_cache:
            for s in series_list:
                covers: list[str] = []
                for b in s.get("books", []):
                    k = kyobo_cache.get(b.get("title", ""))
                    if k and k.get("found") and k.get("cover_url") and k["cover_url"] not in covers:
                        covers.append(k["cover_url"])
                        if len(covers) >= 3:
                            break
                s["cover_url"] = covers[0] if covers else ""
                s["cover_urls"] = covers
        return series_list

    def get_summary(self, due_soon_days: int = 3) -> dict[str, Any]:
        """MQTT 센서 및 /api/summary용 통합 요약 데이터를 반환한다."""
        loans = self.get_enriched_loans()
        due_soon = [
            b for b in loans if b["d_day"] is not None and b["d_day"] <= due_soon_days
        ]
        overdue = [b for b in loans if b["d_day"] is not None and b["d_day"] < 0]

        nearest_book = next((b for b in loans if b["due_date"]), None)
        nearest_due_date = nearest_book["due_date"] if nearest_book else None
        nearest_d_day = nearest_book["d_day"] if nearest_book else None

        # 날짜별 그룹
        due_groups: dict[str, list[dict[str, Any]]] = {}
        for b in loans:
            key = b.get("due_date") or "미정"
            due_groups.setdefault(key, []).append(
                {
                    "account": b["account"],
                    "title": b["title"],
                    "d_day": b["d_day"],
                    "read": b["read"],
                }
            )

        reborrow_items = self.state_data.get("reborrow_list", [])
        pending_reborrow = [it for it in reborrow_items if not it.get("reborrowed")]

        series_list = self.get_series_list()
        completed_series_count = sum(1 for s in series_list if s["completed"])

        # 푸시 알림에 바로 쓰기 좋은 요약 문구
        summary_lines: list[str] = []
        for b in due_soon:
            dd = b["d_day"]
            tag = f"연체 {abs(dd)}일" if dd < 0 else ("오늘 반납" if dd == 0 else f"D-{dd}")
            summary_lines.append(f"[{b['account']}] {b['title']} ({b['due_date']}, {tag})")

        return {
            "today_kst": today_kst().isoformat(),
            "last_updated_kst": self.library_data.get("last_updated_kst"),
            "total_loans": len(loans),
            "due_soon_days": due_soon_days,
            "due_soon_count": len(due_soon),
            "overdue_count": len(overdue),
            "nearest_due_date": nearest_due_date,
            "nearest_d_day": nearest_d_day,
            "reborrow_pending_count": len(pending_reborrow),
            "reborrow_total_count": len(reborrow_items),
            "series_count": len(series_list),
            "series_completed_count": completed_series_count,
            "history_total_count": len(self.library_data.get("history", {})),
            "due_soon_books": due_soon,
            "overdue_books": overdue,
            "due_groups": due_groups,
            "summary_text": "\n".join(summary_lines) if summary_lines else "반납 임박 도서 없음",
        }
