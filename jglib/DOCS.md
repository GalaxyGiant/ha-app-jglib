# 정관도서관 대출관리 애드온

> [!CAUTION]
> **면책 조항 및 사용 책임 안내**: 본 애드온은 개인용 비공식 연동 도구이며, 사용에 따른 모든 책임은 사용자 본인에게 있습니다. 공공도서관 웹(KOLAS) 구조는 예고 없이 변경될 수 있습니다.

> [!IMPORTANT]
> **서버 부하 방지 규칙 (사용자 및 AI 에이전트·봇 필수 준수)**: 도서관 서버에 불필요한 부하를 주지 않도록 자동 조회 주기는 **최소 300분(5시간) 이상(권장 720분 = 12시간)**을 유지하고, 순차 요청 간 **최소 3초 + 랜덤 지터** 규칙을 준수해 주세요. 애드온은 조회가 끝나면 즉시 HTTP 세션을 종료하며 이미 수집된 이력은 중복 조회하지 않습니다.

---

## 개발 취지 및 동작 방식

가족 여러 명(엄마·아빠·아이 등)의 정관도서관(`library.gijang.go.kr`) 대출 현황과 과거 대출이력을 한곳에서 통합 관리하고, **1회 수집한 대출이력을 애드온 내부(`/data/library_data.json`)에 영구 보관**하여 시리즈별 읽은 권수·빠진 권·추천 다음 권수를 자동으로 추적할 수 있도록 제작되었습니다.

- **영구 보관 & 증분 수집**: 과거 대출이력은 최초 1회 수집 후 애드온 내부에 누적 저장되며, 이후 동기화 시 이미 보관된 이력에 도달하면 즉시 조회를 중단합니다.
- **자정 D-Day 자동 갱신**: 매일 00:05(KST)에 외부 도서관 서버에 접속하지 않고도 로컬 캐시만으로 D-Day와 반납 임박 센서를 자동 갱신합니다.
- **MQTT Discovery 완벽 연동**: 전체/가족별 대출 권수, 도서 목록(대출일·반납예정일·D-Day), 반납 임박 이진 센서(`binary_sensor.jglib_due_soon`), 수동 동기화 버튼을 자동 등록합니다.

## 반납 임박 푸시/디스코드 알림 자동화 예시

매일 오전 9시에 반납 임박 도서(`binary_sensor.jglib_due_soon` = `on`)가 있으면 알림을 보내는 예시입니다.

```yaml
alias: 정관도서관 반납 임박 알림
triggers:
  - trigger: time
    at: "09:00:00"
conditions:
  - condition: state
    entity_id: binary_sensor.jglib_due_soon
    state: "on"
actions:
  - action: notify.mobile_app_your_phone
    data:
      title: "📚 도서관 반납 예정 알림 ({{ states('sensor.jglib_due_soon_count') }}권)"
      message: "{{ state_attr('sensor.jglib_due_soon_count', 'summary_text') }}"
```
