"""정관도서관 Home Assistant MQTT Discovery 브리지."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Coroutine
from typing import Any

import paho.mqtt.client as mqtt

from .const import ADDON_NAME, ADDON_VERSION, account_slug
from .storage import JglibStorage

_LOGGER = logging.getLogger(__name__)


class MqttBridge:
    """정관도서관 대출 현황·반납 임박·가족별 센서를 MQTT Discovery로 발행한다."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        topic_prefix: str,
        loop: asyncio.AbstractEventLoop,
        on_command: Callable[[str], Coroutine[Any, Any, None]],
    ) -> None:
        self._host = host
        self._port = int(port)
        self._username = username
        self._password = password
        self._prefix = topic_prefix.strip("/") or "jglib"
        self._loop = loop
        self._on_command = on_command
        self._connected = False
        self._last_publish_args: tuple[JglibStorage, list[dict[str, Any]], int] | None = None

        self._client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"ha-addon-{self._prefix}",
            protocol=mqtt.MQTTv311,
        )
        if self._username:
            self._client.username_pw_set(self._username, self._password or None)

        self._avail_topic = f"{self._prefix}/status"
        self._cmd_topic = f"{self._prefix}/command"

        self._client.will_set(self._avail_topic, payload="offline", qos=1, retain=True)
        self._client.on_connect = self._handle_connect
        self._client.on_disconnect = self._handle_disconnect
        self._client.on_message = self._handle_message

    @property
    def is_connected(self) -> bool:
        return self._connected

    def start(
        self, storage: JglibStorage, accounts: list[dict[str, Any]], due_soon_days: int
    ) -> None:
        self._last_publish_args = (storage, accounts, due_soon_days)
        _LOGGER.info("MQTT 브로커 연결 시도: %s:%s", self._host, self._port)
        self._client.connect_async(self._host, self._port, keepalive=60)
        self._client.loop_start()

    def stop(self) -> None:
        try:
            if self._connected:
                self._client.publish(self._avail_topic, "offline", qos=1, retain=True)
            self._client.loop_stop()
            self._client.disconnect()
        except Exception as err:
            _LOGGER.debug("MQTT 종료 중 예외 무시: %s", err)

    def _handle_connect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        if reason_code == 0:
            self._connected = True
            _LOGGER.info("MQTT 브로커 연결 성공 (%s:%s)", self._host, self._port)
            client.publish(self._avail_topic, "online", qos=1, retain=True)
            client.subscribe(self._cmd_topic, qos=1)
            if self._last_publish_args is not None:
                self.publish_all(*self._last_publish_args)
        else:
            _LOGGER.error("MQTT 연결 실패 (reason_code=%s)", reason_code)

    def _handle_disconnect(
        self,
        client: mqtt.Client,
        userdata: Any,
        disconnect_flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        self._connected = False
        if reason_code != 0:
            _LOGGER.warning("MQTT 연결 끊김 (reason_code=%s) — 자동 재연결 대기", reason_code)

    def _handle_message(self, client: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
        payload = msg.payload.decode("utf-8", errors="ignore").strip()
        if not payload:
            return
        _LOGGER.info("MQTT 명령 수신: %s", payload)
        asyncio.run_coroutine_threadsafe(self._on_command(payload), self._loop)

    def _device_info(self) -> dict[str, Any]:
        return {
            "identifiers": [f"{self._prefix}_addon"],
            "name": ADDON_NAME,
            "manufacturer": "Gijang Jeonggwan Library",
            "model": "Jeonggwan Library Add-on",
            "sw_version": ADDON_VERSION,
        }

    def _publish(self, topic: str, payload: Any, retain: bool = True) -> None:
        if isinstance(payload, (dict, list)):
            data = json.dumps(payload, ensure_ascii=False)
        elif payload is None:
            data = "None"
        else:
            data = str(payload)
        self._client.publish(topic, data, qos=1, retain=retain)

    def _publish_sensor(
        self,
        key: str,
        object_id: str,
        name: str,
        state: Any,
        *,
        icon: str = "mdi:book-open-variant",
        unit: str | None = None,
        state_class: str | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> None:
        state_topic = f"{self._prefix}/sensor/{key}"
        cfg: dict[str, Any] = {
            "name": name,
            "unique_id": f"{self._prefix}_addon_{key}",
            "object_id": object_id,
            "default_entity_id": f"sensor.{object_id}",
            "icon": icon,
            "state_topic": state_topic,
            "availability_topic": self._avail_topic,
            "device": self._device_info(),
        }
        if unit:
            cfg["unit_of_measurement"] = unit
        if state_class:
            cfg["state_class"] = state_class
        if attributes is not None:
            attr_topic = f"{self._prefix}/sensor/{key}/attributes"
            cfg["json_attributes_topic"] = attr_topic
            self._publish(attr_topic, attributes)

        self._publish(f"homeassistant/sensor/{self._prefix}/{key}/config", cfg)
        self._publish(state_topic, state)

    def publish_all(
        self,
        storage: JglibStorage,
        accounts: list[dict[str, Any]],
        due_soon_days: int = 3,
    ) -> None:
        self._last_publish_args = (storage, accounts, due_soon_days)
        if not self._connected:
            _LOGGER.debug("MQTT 미연결 상태 — 연결 후 자동 발행됩니다.")
            return

        loans = storage.get_enriched_loans()
        summary = storage.get_summary(due_soon_days=due_soon_days)

        # 대시보드/자동화용 경량 도서 리스트
        compact_loans = [
            {
                "id": b["id"],
                "account": b["account"],
                "title": b["title"],
                "series": b.get("series"),
                "volume": b.get("volume"),
                "loan_date": b.get("loan_date"),
                "due_date": b.get("due_date"),
                "d_day": b.get("d_day"),
                "status": b.get("status"),
                "library": b.get("library"),
                "read": b.get("read", False),
            }
            for b in loans
        ]

        # 1. 통합 대출중 권수
        self._publish_sensor(
            "total_loans",
            f"{self._prefix}_total_loans",
            "전체 대출중 권수",
            summary["total_loans"],
            icon="mdi:bookshelf",
            unit="권",
            state_class="measurement",
            attributes={
                "today_kst": summary["today_kst"],
                "last_updated_kst": summary["last_updated_kst"],
                "due_soon_count": summary["due_soon_count"],
                "overdue_count": summary["overdue_count"],
                "nearest_due_date": summary["nearest_due_date"],
                "nearest_d_day": summary["nearest_d_day"],
                "due_groups": summary["due_groups"],
                "books": compact_loans,
            },
        )

        # 2. 반납 임박 권수 (D-Day <= due_soon_days, 연체 포함)
        due_soon_compact = [
            {
                "account": b["account"],
                "title": b["title"],
                "loan_date": b.get("loan_date"),
                "due_date": b.get("due_date"),
                "d_day": b.get("d_day"),
                "read": b.get("read", False),
            }
            for b in summary["due_soon_books"]
        ]
        self._publish_sensor(
            "due_soon_count",
            f"{self._prefix}_due_soon_count",
            "반납 임박 권수",
            summary["due_soon_count"],
            icon="mdi:calendar-alert",
            unit="권",
            state_class="measurement",
            attributes={
                "due_soon_days": due_soon_days,
                "overdue_count": summary["overdue_count"],
                "nearest_due_date": summary["nearest_due_date"],
                "nearest_d_day": summary["nearest_d_day"],
                "summary_text": summary["summary_text"],
                "books": due_soon_compact,
            },
        )

        # 3. 연체 권수
        self._publish_sensor(
            "overdue_count",
            f"{self._prefix}_overdue_count",
            "연체 도서 권수",
            summary["overdue_count"],
            icon="mdi:alert-circle-outline",
            unit="권",
            state_class="measurement",
            attributes={
                "books": [
                    {
                        "account": b["account"],
                        "title": b["title"],
                        "due_date": b.get("due_date"),
                        "d_day": b.get("d_day"),
                    }
                    for b in summary["overdue_books"]
                ]
            },
        )

        # 4. 가장 빠른 반납예정일
        self._publish_sensor(
            "nearest_due_date",
            f"{self._prefix}_nearest_due_date",
            "가장 빠른 반납예정일",
            summary["nearest_due_date"] or "없음",
            icon="mdi:calendar-clock",
            attributes={
                "d_day": summary["nearest_d_day"],
                "books": (
                    summary["due_groups"].get(summary["nearest_due_date"], [])
                    if summary["nearest_due_date"]
                    else []
                ),
            },
        )

        # 5. 미독 재대출 대기 권수
        pending_reborrow = [
            it
            for it in storage.state_data.get("reborrow_list", [])
            if not it.get("reborrowed")
        ]
        self._publish_sensor(
            "reborrow_count",
            f"{self._prefix}_reborrow_count",
            "다시 빌릴 책 권수",
            len(pending_reborrow),
            icon="mdi:book-refresh-outline",
            unit="권",
            state_class="measurement",
            attributes={"books": pending_reborrow},
        )

        # 6. 시리즈 수
        self._publish_sensor(
            "series_count",
            f"{self._prefix}_series_count",
            "관리 중인 시리즈 수",
            summary["series_count"],
            icon="mdi:book-multiple",
            unit="종",
            state_class="measurement",
            attributes={
                "completed_count": summary["series_completed_count"],
                "in_progress_count": summary["series_count"] - summary["series_completed_count"],
                "history_total_count": summary["history_total_count"],
            },
        )

        # 7. 최근 동기화 일시
        self._publish_sensor(
            "last_updated",
            f"{self._prefix}_last_updated",
            "최근 동기화 일시",
            summary["last_updated_kst"] or "없음",
            icon="mdi:clock-check-outline",
        )

        # 8. 반납 임박 이진 센서 (푸시 알림 자동화 트리거용)
        bs_state_topic = f"{self._prefix}/binary_sensor/due_soon"
        bs_attr_topic = f"{self._prefix}/binary_sensor/due_soon/attributes"
        self._publish(
            f"homeassistant/binary_sensor/{self._prefix}/due_soon/config",
            {
                "name": "반납 임박 알림",
                "unique_id": f"{self._prefix}_addon_bs_due_soon",
                "object_id": f"{self._prefix}_due_soon",
                "default_entity_id": f"binary_sensor.{self._prefix}_due_soon",
                "device_class": "problem",
                "icon": "mdi:book-clock",
                "state_topic": bs_state_topic,
                "json_attributes_topic": bs_attr_topic,
                "payload_on": "ON",
                "payload_off": "OFF",
                "availability_topic": self._avail_topic,
                "device": self._device_info(),
            },
        )
        self._publish(bs_state_topic, "ON" if summary["due_soon_count"] > 0 else "OFF")
        self._publish(
            bs_attr_topic,
            {
                "count": summary["due_soon_count"],
                "overdue_count": summary["overdue_count"],
                "nearest_due_date": summary["nearest_due_date"],
                "nearest_d_day": summary["nearest_d_day"],
                "summary_text": summary["summary_text"],
                "books": due_soon_compact,
            },
        )

        # 9. 가족 계정별 대출 센서
        member_names = [a.get("name", "").strip() for a in accounts if a.get("name")]
        for b in loans:
            if b.get("account") and b["account"] not in member_names:
                member_names.append(b["account"])

        for m_name in member_names:
            m_slug = account_slug(m_name)
            m_loans = [b for b in compact_loans if b["account"] == m_name]
            m_due_soon = [
                b for b in m_loans if b["d_day"] is not None and b["d_day"] <= due_soon_days
            ]
            m_overdue = [b for b in m_loans if b["d_day"] is not None and b["d_day"] < 0]
            m_nearest = next((b for b in m_loans if b["due_date"]), None)
            m_hist_count = sum(
                1
                for r in storage.library_data.get("history", {}).values()
                if r.get("account") == m_name
            )
            self._publish_sensor(
                f"member_{m_slug}_loans",
                f"{self._prefix}_member_{m_slug}_loans",
                f"{m_name} 대출중 권수",
                len(m_loans),
                icon="mdi:account-book" if False else "mdi:book-account",
                unit="권",
                state_class="measurement",
                attributes={
                    "account_name": m_name,
                    "due_soon_count": len(m_due_soon),
                    "overdue_count": len(m_overdue),
                    "nearest_due_date": m_nearest["due_date"] if m_nearest else None,
                    "nearest_d_day": m_nearest["d_day"] if m_nearest else None,
                    "history_count": m_hist_count,
                    "books": m_loans,
                },
            )

        # 10. 수동 제어 버튼 2종
        for btn_key, btn_name, btn_icon, cmd_payload in (
            ("sync_now", "도서관 지금 동기화", "mdi:sync", "sync_now"),
            (
                "sync_full_history",
                "전체 대출이력 다시 수집",
                "mdi:history",
                "sync_full_history",
            ),
        ):
            self._publish(
                f"homeassistant/button/{self._prefix}/{btn_key}/config",
                {
                    "name": btn_name,
                    "unique_id": f"{self._prefix}_addon_btn_{btn_key}",
                    "object_id": f"{self._prefix}_{btn_key}",
                    "default_entity_id": f"button.{self._prefix}_{btn_key}",
                    "icon": btn_icon,
                    "command_topic": self._cmd_topic,
                    "payload_press": cmd_payload,
                    "availability_topic": self._avail_topic,
                    "device": self._device_info(),
                },
            )

        _LOGGER.info(
            "MQTT 발행 완료 (전체 대출 %d권, 반납임박 %d권, 가족 %d명)",
            summary["total_loans"],
            summary["due_soon_count"],
            len(member_names),
        )
