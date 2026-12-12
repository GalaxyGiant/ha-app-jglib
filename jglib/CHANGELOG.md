# Changelog

## 1.0.1

- 로그인 전 `GET login.do`로 `JSESSIONID` 세션을 먼저 확보하고 `Origin` 헤더를 포함하도록 개선
- 로그인 성공 시 `login.do`가 `alert()` + `location.href`를 반환하는 경우 실패로 오판하던 버그 수정 및 서버 응답 알림 메시지 로그 출력 추가

## 1.0.0

- 최초 릴리즈
- 부산 정관도서관(`library.gijang.go.kr`) 가족 다중 계정 통합 대출현황 및 대출이력 증분 수집
- 도서명 기반 한국어 시리즈·권수 자동 분석(읽은 권 범위, 빠진 권, 추천 다음 권)
- `/data/library_data.json` 및 `/data/state.json` 영구 저장 (다 읽음, 다시 빌릴 책, 완독 표시, JSON 가져오기/내보내기)
- 매일 자정(00:05 KST) 외부 접속 없이 캐시 기반 D-Day 및 반납 임박 MQTT 센서 자동 갱신
- Home Assistant MQTT Discovery (전체/가족별 대출 권수, 반납 임박 이진 센서, 가장 빠른 반납예정일, 수동 동기화 버튼)
- 따뜻한 서재/도서카드 톤의 반응형 Ingress 웹 UI (라이트/다크 모드, 4개 탭)
