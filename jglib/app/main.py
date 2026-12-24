"""정관도서관 HA 애드온 메인 진입점 및 스케줄러."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp import web

from .client import JglibClient, search_dual_libraries
from .const import (
    ADDON_VERSION,
    DEFAULT_ACCOUNT_COLORS,
    DEFAULT_DUE_SOON_DAYS,
    DEFAULT_HISTORY_MAX_PAGES,
    DEFAULT_HISTORY_START_YEAR,
    DEFAULT_MQTT_TOPIC_PREFIX,
    DEFAULT_REQUEST_DELAY_SECONDS,
    DEFAULT_SYNC_INTERVAL_MINUTES,
    KST,
    LIBRARIES,
    now_kst,
)
from .kyobo import (
    KyoboCache,
    fetch_kyobo_book_info,
    is_kyobo_match_suspicious,
    search_kyobo_candidates,
    smart_refetch_kyobo_book,
)
from .mcp_server import MCP_PORT, create_mcp_web_app
from .mqtt_bridge import MqttBridge
from .storage import JglibStorage
from .web import create_web_app

_LOGGER = logging.getLogger("jglib")
OPTIONS_PATH = Path("/data/options.json")
DATA_PATH = Path("/data/library_data.json")
STATE_PATH = Path("/data/state.json")
KYOBO_CACHE_PATH = Path("/data/kyobo_cache.json")


class MemoryLogHandler(logging.Handler):
    """웹 UI 실시간 로그 뷰어용 링 버퍼."""

    def __init__(self, max_entries: int = 300) -> None:
        super().__init__()
        self._buffer: deque[dict[str, str]] = deque(maxlen=max_entries)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._buffer.append(
                {
                    "time": datetime.fromtimestamp(record.created, tz=KST).strftime(
                        "%Y-%m-%d %H:%M:%S"
                    ),
                    "level": record.levelname,
                    "message": self.format(record),
                }
            )
        except Exception:
            pass

    def get_logs(self) -> list[dict[str, str]]:
        return list(self._buffer)


def _load_options() -> dict[str, Any]:
    if OPTIONS_PATH.exists():
        return json.loads(OPTIONS_PATH.read_text(encoding="utf-8"))
    return {}


async def _discover_supervisor_mqtt() -> dict[str, Any]:
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return {}
    url = "http://supervisor/services/mqtt"
    headers = {"Authorization": f"Bearer {token}"}
    try:
        timeout = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, headers=headers) as resp:
                if resp.status == 200:
                    data = (await resp.json()).get("data") or {}
                    _LOGGER.info(
                        "Supervisor MQTT 자동 감지: %s:%s", data.get("host"), data.get("port")
                    )
                    return data
    except Exception as err:
        _LOGGER.warning("Supervisor MQTT 자동 감지 실패: %s", err)
    return {}


class JglibAddonService:
    """정관도서관 애드온 핵심 서비스."""

    def __init__(self, options: dict[str, Any], log_handler: MemoryLogHandler) -> None:
        self.options = options
        self.log_handler = log_handler
        self.storage = JglibStorage(DATA_PATH, STATE_PATH)
        self.kyobo_cache = KyoboCache(KYOBO_CACHE_PATH)

        raw_accounts = options.get("accounts") or []
        self.accounts: list[dict[str, Any]] = []
        for idx, acc in enumerate(raw_accounts):
            if not isinstance(acc, dict) or not acc.get("name"):
                continue
            self.accounts.append(
                {
                    "name": str(acc["name"]).strip(),
                    "username": str(acc.get("username") or "").strip(),
                    "password": str(acc.get("password") or ""),
                    "color": str(
                        acc.get("color")
                        or DEFAULT_ACCOUNT_COLORS[idx % len(DEFAULT_ACCOUNT_COLORS)]
                    ),
                }
            )

        self.sync_interval_minutes = int(
            options.get("sync_interval_minutes", DEFAULT_SYNC_INTERVAL_MINUTES)
        )
        self.mcp_enabled = bool(options.get("mcp_enabled", False))
        self.mcp_api_key = str(options.get("mcp_api_key") or "").strip()
        self.due_soon_days = int(options.get("due_soon_days", DEFAULT_DUE_SOON_DAYS))
        self.request_delay_seconds = int(
            options.get("request_delay_seconds", DEFAULT_REQUEST_DELAY_SECONDS)
        )
        self.history_max_pages = int(
            options.get("history_max_pages", DEFAULT_HISTORY_MAX_PAGES)
        )
        self.history_start_year = int(
            options.get("history_start_year", DEFAULT_HISTORY_START_YEAR)
        )
        self.auto_fetch_kyobo = bool(options.get("auto_fetch_kyobo", True))

        self.mqtt: MqttBridge | None = None
        self._sync_lock = asyncio.Lock()
        self._kyobo_lock = asyncio.Lock()
        self.sync_in_progress = False
        self.kyobo_in_progress = False
        self.kyobo_status_text = ""
        self.sync_status_text = "대기 중"
        self.last_error: str | None = None
        self.next_sync_kst: str | None = None
        self._stop_event = asyncio.Event()

    def configured_accounts_public(self) -> list[dict[str, Any]]:
        """비밀번호를 제외한 계정 메타 정보 목록."""
        status_map = self.storage.library_data.get("accounts_status", {})
        result: list[dict[str, Any]] = []
        for acc in self.accounts:
            name = acc["name"]
            result.append(
                {
                    "name": name,
                    "color": acc["color"],
                    "configured": bool(acc["username"] and acc["password"]),
                    "status": status_map.get(name),
                }
            )
        return result

    def publish_mqtt(self) -> None:
        if self.mqtt:
            self.mqtt.publish_all(self.storage, self.accounts, self.due_soon_days)

    async def handle_mqtt_command(self, command: str) -> None:
        if command == "sync_now":
            asyncio.create_task(self.run_sync(full_history=False))
        elif command == "sync_full_history":
            asyncio.create_task(self.run_sync(full_history=True))
        else:
            _LOGGER.warning("알 수 없는 MQTT 명령: %s", command)

    async def run_sync(
        self,
        full_history: bool = False,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict[str, Any]:
        """등록된 모든 가족 계정을 순차 조회하고 완료 즉시 세션을 닫는다."""
        active_accounts = [a for a in self.accounts if a["username"] and a["password"]]
        if not active_accounts:
            msg = "설정된 도서관 계정이 없습니다. 애드온 구성에서 아이디/비밀번호를 입력하세요."
            self.last_error = msg
            _LOGGER.warning(msg)
            return {"ok": False, "error": msg}

        if self._sync_lock.locked():
            return {"ok": False, "error": "이미 동기화가 진행 중입니다."}

        async with self._sync_lock:
            self.sync_in_progress = True
            self.last_error = None
            synced: list[str] = []
            failed: list[str] = []

            try:
                for idx, acc in enumerate(active_accounts, start=1):
                    name = acc["name"]
                    merged_loans: dict[str, dict[str, Any]] = {}
                    merged_history: dict[str, dict[str, Any]] = {}
                    acc_errors: list[str] = []
                    any_site_ok = False
                    known_ids = self.storage.known_history_ids(name)

                    for lib in LIBRARIES:
                        site_code = lib["code"]
                        site_name = lib["name"]
                        self.sync_status_text = (
                            f"[{idx}/{len(active_accounts)}] {name} · {site_name} 조회 중..."
                        )
                        client = JglibClient(
                            request_delay_seconds=self.request_delay_seconds,
                            site_code=site_code,
                        )
                        try:
                            ok = await client.login(name, acc["username"], acc["password"])
                            if not ok:
                                acc_errors.append(f"{site_name} 로그인 실패")
                                continue

                            any_site_ok = True
                            loans = await client.fetch_current_loans(name)
                            for b in loans:
                                merged_loans[b["id"]] = b

                            effective_max_pages = (
                                max(100, self.history_max_pages)
                                if (full_history or (start_date and end_date))
                                else self.history_max_pages
                            )
                            hist = await client.fetch_loan_history(
                                name,
                                known_ids=known_ids | set(merged_history.keys()),
                                max_pages=effective_max_pages,
                                full_scan=full_history or (len(known_ids) == 0),
                                start_year=self.history_start_year,
                                start_date=start_date,
                                end_date=end_date,
                            )
                            for b in hist:
                                merged_history[b["id"]] = b
                        except Exception as err:
                            _LOGGER.error("[%s] %s 동기화 오류: %s", name, site_name, err)
                            acc_errors.append(f"{site_name}: {err}")
                        finally:
                            await client.close()

                    if any_site_ok:
                        self.storage.update_account_data(
                            name,
                            list(merged_loans.values()),
                            list(merged_history.values()),
                        )
                        synced.append(name)
                    else:
                        err_msg = " / ".join(acc_errors) or "로그인 실패"
                        self.storage.update_account_data(name, [], [], error=err_msg)
                        failed.append(f"{name}: {err_msg}")

                self.publish_mqtt()
                if failed:
                    self.last_error = "; ".join(failed)
                if self.auto_fetch_kyobo and synced:
                    asyncio.create_task(self.run_kyobo_enrich(force=False))
                return {"ok": len(synced) > 0, "synced": synced, "failed": failed}
            finally:
                self.sync_in_progress = False
                self.sync_status_text = "대기 중"

    async def run_kyobo_enrich(self, force: bool = False) -> dict[str, Any]:
        """서재의 모든 도서에 대해 교보문고 표지·상세 정보를 순차 조회해 영구 캐시한다."""
        if self._kyobo_lock.locked():
            return {"ok": False, "error": "이미 교보문고 표지 수집이 진행 중입니다."}

        async with self._kyobo_lock:
            self.kyobo_in_progress = True
            self.kyobo_status_text = "교보문고 표지 수집 준비 중..."
            try:
                catalog = self.storage.get_library_catalog(self.kyobo_cache)
                targets: list[tuple[str, str]] = []
                seen_keys: set[str] = set()
                for b in catalog["books"]:
                    title = str(b.get("title") or "").strip()
                    if not title:
                        continue
                    key = title.lower()
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    if force or not self.kyobo_cache.has(title):
                        targets.append((title, str(b.get("author") or "")))

                if not targets:
                    _LOGGER.info("교보문고 표지 수집: 새로 조회할 도서가 없습니다.")
                    return {"ok": True, "fetched": 0}

                _LOGGER.info("교보문고 표지·도서정보 수집 시작: %d권", len(targets))
                fetched = 0
                timeout = aiohttp.ClientTimeout(total=15)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    for idx, (title, author) in enumerate(targets, start=1):
                        if self._stop_event.is_set():
                            break
                        self.kyobo_status_text = f"교보문고 표지 수집 ({idx}/{len(targets)})"
                        data = await fetch_kyobo_book_info(session, title, author)
                        self.kyobo_cache.put(title, data)
                        if data.get("found"):
                            fetched += 1
                        if idx < len(targets):
                            await asyncio.sleep(1.1)

                _LOGGER.info(
                    "교보문고 표지 수집 완료: %d/%d권 매칭 (전체 캐시 %d권)",
                    fetched,
                    len(targets),
                    self.kyobo_cache.count_found(),
                )
                return {"ok": True, "fetched": fetched, "total": len(targets)}
            except Exception as err:
                _LOGGER.error("교보문고 표지 수집 오류: %s", err)
                return {"ok": False, "error": str(err)}
            finally:
                self.kyobo_in_progress = False
                self.kyobo_status_text = ""

    async def enrich_single_book(self, title: str, author: str = "") -> dict[str, Any]:
        """단일 도서의 교보문고 정보를 즉시 재검색해 캐시에 반영한다."""
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            data = await fetch_kyobo_book_info(session, title, author)
        self.kyobo_cache.put(title, data)
        return data

    async def search_kyobo_list(self, keyword: str, limit: int = 10) -> list[dict[str, Any]]:
        """교보문고에서 선택 가능한 도서 후보 리스트를 검색한다."""
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            return await search_kyobo_candidates(session, keyword, limit=limit)

    def select_kyobo_candidate(self, title: str, item: dict[str, Any]) -> dict[str, Any]:
        """사용자가 선택한 교보문고 도서 정보를 캐시에 영구 반영한다."""
        selected = dict(item)
        selected["found"] = True
        selected["manual_selected"] = True
        selected["no_cover"] = False
        self.kyobo_cache.put(title, selected)
        return selected

    def set_kyobo_no_cover(self, title: str) -> dict[str, Any]:
        """사용자가 '이미지 없음(컬러 배경+제목 커버)'을 선택했을 때 캐시에 영구 기록한다."""
        data = {
            "found": False,
            "no_cover": True,
            "manual_selected": True,
            "fetched_at_kst": now_kst().strftime("%Y-%m-%d %H:%M:%S"),
        }
        self.kyobo_cache.put(title, data)
        return data

    async def run_kyobo_fix_mismatches(self) -> dict[str, Any]:
        """표지/도서명이 불일치하는 책만 골라 시리즈+권수 기반으로 자동 재검색해 교정한다."""
        if self._kyobo_lock.locked():
            return {"ok": False, "error": "이미 교보문고 표지 작업이 진행 중입니다."}

        async with self._kyobo_lock:
            self.kyobo_in_progress = True
            self.kyobo_status_text = "불일치 표지 분석 중..."
            try:
                catalog = self.storage.get_library_catalog(self.kyobo_cache)
                targets: list[dict[str, Any]] = []
                seen_titles: set[str] = set()
                for b in catalog["books"]:
                    title = str(b.get("title") or "").strip()
                    if not title or title.lower() in seen_titles:
                        continue
                    seen_titles.add(title.lower())
                    raw_cached = self.kyobo_cache.get(title)
                    suspicious, reason = is_kyobo_match_suspicious(
                        title,
                        b.get("series"),
                        b.get("volume"),
                        raw_cached,
                    )
                    if suspicious:
                        targets.append(
                            {
                                "title": title,
                                "series": b.get("series"),
                                "volume": b.get("volume"),
                                "author": str(b.get("author") or ""),
                                "reason": reason,
                            }
                        )

                if not targets:
                    _LOGGER.info("불일치 표지 재검색: 교정할 불일치 도서가 없습니다.")
                    return {"ok": True, "checked": 0, "fixed": 0, "unmatched": 0}

                _LOGGER.info("불일치 표지 자동 재검색 시작: %d권 대상", len(targets))
                fixed = 0
                unmatched = 0
                timeout = aiohttp.ClientTimeout(total=15)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    for idx, t in enumerate(targets, start=1):
                        if self._stop_event.is_set():
                            break
                        self.kyobo_status_text = (
                            f"불일치 표지 재검색 ({idx}/{len(targets)}) · 교정 {fixed}권"
                        )
                        matched = await smart_refetch_kyobo_book(
                            session,
                            t["title"],
                            series=t["series"],
                            volume=t["volume"],
                            author=t["author"],
                        )
                        if matched:
                            self.kyobo_cache.put(t["title"], matched)
                            fixed += 1
                            _LOGGER.info(
                                "표지 교정 [%s]: %s -> %s",
                                t["reason"],
                                t["title"],
                                matched.get("kyobo_title", ""),
                            )
                        else:
                            unmatched += 1
                        if idx < len(targets):
                            await asyncio.sleep(0.8)

                _LOGGER.info(
                    "불일치 표지 자동 재검색 완료: 대상 %d권 중 %d권 교정 (미매칭 %d권)",
                    len(targets),
                    fixed,
                    unmatched,
                )
                return {
                    "ok": True,
                    "checked": len(targets),
                    "fixed": fixed,
                    "unmatched": unmatched,
                }
            except Exception as err:
                _LOGGER.error("불일치 표지 자동 재검색 오류: %s", err)
                return {"ok": False, "error": str(err)}
            finally:
                self.kyobo_in_progress = False
                self.kyobo_status_text = ""

    async def search_libraries(
        self, keyword: str, site_filter: str = "ALL"
    ) -> list[dict[str, Any]]:
        """정관도서관 및 정관어린이도서관 소장·대출가능 여부를 검색하고 이미 읽은 책 여부를 표시한다."""
        raw = await search_dual_libraries(keyword, site_filter=site_filter)
        return self.storage.annotate_search_results(raw)

    async def refresh_reborrow_item(self, item_id: str) -> dict[str, Any] | None:
        """빌릴 책 항목 1건의 실시간 대출가능 여부를 도서관에서 다시 조회해 인라인 갱신한다."""
        item = self.storage.get_reborrow_item(item_id)
        if not item:
            return None
        site_filter = item.get("site_code") or "ALL"
        results = await search_dual_libraries(item.get("title", ""), site_filter=site_filter)
        if not results and site_filter != "ALL":
            results = await search_dual_libraries(item.get("title", ""), site_filter="ALL")

        matched = None
        target_call = (item.get("call_number") or "").strip()
        target_loc = (item.get("location") or "").strip()
        if target_call:
            matched = next(
                (
                    r
                    for r in results
                    if (r.get("call_number") or "").strip() == target_call
                    and (not target_loc or (r.get("location") or "").strip() == target_loc)
                ),
                None,
            )
        if not matched and target_loc:
            matched = next(
                (r for r in results if (r.get("location") or "").strip() == target_loc),
                None,
            )
        if not matched and results:
            matched = results[0]

        if matched:
            updated = self.storage.update_reborrow_availability(
                item_id,
                status=matched.get("status") or "확인 필요",
                available=bool(matched.get("available")),
                site_code=matched.get("site_code"),
                site_name=matched.get("site_name"),
                location=matched.get("location"),
                room=matched.get("room"),
                call_number=matched.get("call_number"),
                cover_url=matched.get("cover_url"),
            )
            self.publish_mqtt()
            return updated

        return self.storage.update_reborrow_availability(
            item_id,
            status="소장 정보 없음",
            available=False,
        )

    async def scheduler_loop(self) -> None:
        if self.sync_interval_minutes <= 0:
            self.next_sync_kst = "수동 모드 (자동 동기화 꺼짐)"
            _LOGGER.info("자동 동기화 비활성(sync_interval_minutes=0) — 수동 모드")
            await self._stop_event.wait()
            return

        interval_sec = self.sync_interval_minutes * 60
        while not self._stop_event.is_set():
            next_dt = now_kst() + timedelta(seconds=interval_sec)
            self.next_sync_kst = next_dt.strftime("%Y-%m-%d %H:%M:%S")
            _LOGGER.info(
                "다음 자동 동기화 예정: %s (%d분 후)",
                self.next_sync_kst,
                self.sync_interval_minutes,
            )
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval_sec)
                break
            except asyncio.TimeoutError:
                await self.run_sync(full_history=False)

    async def daily_dday_refresh_loop(self) -> None:
        """매일 00:05 KST에 외부 접속 없이 D-Day 및 반납임박 MQTT 센서만 갱신한다."""
        while not self._stop_event.is_set():
            cur = now_kst()
            tomorrow = (cur + timedelta(days=1)).replace(
                hour=0, minute=5, second=0, microsecond=0
            )
            wait_sec = max(60.0, (tomorrow - cur).total_seconds())
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=wait_sec)
                break
            except asyncio.TimeoutError:
                _LOGGER.info("자정 D-Day 자동 갱신 — 캐시 기반 MQTT 재발행")
                self.publish_mqtt()

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self.storage.load()
        self.kyobo_cache.load()

        mqtt_host = str(self.options.get("mqtt_host") or "").strip()
        mqtt_port = int(self.options.get("mqtt_port") or 1883)
        mqtt_user = str(self.options.get("mqtt_username") or "").strip()
        mqtt_pass = str(self.options.get("mqtt_password") or "")
        mqtt_prefix = str(self.options.get("mqtt_topic_prefix") or DEFAULT_MQTT_TOPIC_PREFIX)

        if not mqtt_host:
            sup = await _discover_supervisor_mqtt()
            mqtt_host = str(sup.get("host") or "core-mosquitto")
            mqtt_port = int(sup.get("port") or 1883)
            mqtt_user = mqtt_user or str(sup.get("username") or "")
            mqtt_pass = mqtt_pass or str(sup.get("password") or "")

        self.mqtt = MqttBridge(
            host=mqtt_host,
            port=mqtt_port,
            username=mqtt_user,
            password=mqtt_pass,
            topic_prefix=mqtt_prefix,
            loop=loop,
            on_command=self.handle_mqtt_command,
        )
        self.mqtt.start(self.storage, self.accounts, self.due_soon_days)

        # Ingress 웹 서버 시작 (access_log=None)
        web_app = create_web_app(self)
        runner = web.AppRunner(web_app, access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, host="0.0.0.0", port=8099)
        await site.start()
        _LOGGER.info("정관도서관 Ingress 웹 UI 시작됨 (포트 8099)")

        # 내장 Streamable HTTP MCP 서버 시작 (mcp_enabled=true & mcp_api_key 설정 시)
        mcp_runner: web.AppRunner | None = None
        if self.mcp_enabled and self.mcp_api_key:
            mcp_app = create_mcp_web_app(self)
            mcp_runner = web.AppRunner(mcp_app, access_log=None)
            await mcp_runner.setup()
            mcp_site = web.TCPSite(mcp_runner, host="0.0.0.0", port=MCP_PORT)
            await mcp_site.start()
            _LOGGER.info("정관도서관 내장 MCP 서버 시작됨 (포트 %d, /mcp · /jglib-mcp)", MCP_PORT)
        else:
            _LOGGER.info(
                "정관도서관 내장 MCP 서버 비활성화 (mcp_enabled=%s, api_key_set=%s)",
                self.mcp_enabled,
                bool(self.mcp_api_key),
            )

        # 캐시가 비어 있고 계정이 설정되어 있으면 최초 1회 동기화
        has_creds = any(a["username"] and a["password"] for a in self.accounts)
        if not self.storage.has_any_data() and has_creds:
            _LOGGER.info("저장된 도서 데이터가 없어 최초 1회 동기화를 실행합니다.")
            asyncio.create_task(self.run_sync(full_history=True))
        else:
            _LOGGER.info("기존 캐시 데이터를 즉시 사용합니다. 재시작 시 자동 외부 조회 생략.")

        sched_task = asyncio.create_task(self.scheduler_loop())
        dday_task = asyncio.create_task(self.daily_dday_refresh_loop())

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, self._stop_event.set)
            except NotImplementedError:
                pass

        await self._stop_event.wait()
        sched_task.cancel()
        dday_task.cancel()
        if self.mqtt:
            self.mqtt.stop()
        if mcp_runner:
            await mcp_runner.cleanup()
        await runner.cleanup()
        _LOGGER.info("정관도서관 애드온 정상 종료")


def main() -> None:
    options = _load_options()
    level_name = str(options.get("log_level", "info")).upper()
    level = getattr(logging, level_name, logging.INFO)

    log_handler = MemoryLogHandler(max_entries=300)
    log_handler.setFormatter(logging.Formatter("%(message)s"))

    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logging.getLogger().addHandler(log_handler)
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)

    _LOGGER.info("정관도서관 대출관리 애드온 v%s 시작", ADDON_VERSION)
    service = JglibAddonService(options, log_handler)
    asyncio.run(service.start())


if __name__ == "__main__":
    main()
