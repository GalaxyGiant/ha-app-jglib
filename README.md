# 정관도서관 대출관리 — Home Assistant Add-on Repository

<p align="center">
  <img src="jglib/logo.png" alt="정관도서관 로고" width="140" />
</p>

> ⚠️ **비공식 통합 고지**
> 이 프로젝트는 **비공식 통합**입니다. 도서관 웹(KOLAS) 구조는 서비스 제공사의 사정에 따라 예고 없이 변경될 수 있습니다.

> 💡 **서버 부하 주의 및 권장 조회 주기**
> 도서관 서버에 부하를 주지 않도록 주의해 주시기 바라며, 자동 조회 주기는 **12시간 간격(`720`분) 이상을 권장**합니다.

---

## 주요 기능

- **가족 다중 계정 통합 관리**: 엄마·아빠·아이 등 가족 계정을 등록해 대출중 도서와 누적 대출이력을 한 화면에서 통합 관리
- **시리즈 자동 분석 (다음 권 찾기)**: 도서명에서 시리즈명과 권수를 자동 파싱해 `읽은 권 범위`, `빠진 권`, `추천 다음 권`을 자동 계산
- **영구 저장 & 체크 동기화**: `/data/library_data.json`과 `/data/state.json`에 대출이력, `다 읽음`, `다시 빌릴 책(미독 반납)`, `완독 표시`를 영구 보관
- **MQTT Discovery 연동**:
  - `sensor.jglib_total_loans` (전체 대출중 권수 + 전체 도서/반납일 그룹 속성)
  - `sensor.jglib_due_soon_count` / `binary_sensor.jglib_due_soon` (반납 임박 감지 + 푸시 알림용 `summary_text`)
  - `sensor.jglib_overdue_count` (연체 권수), `sensor.jglib_nearest_due_date` (가장 빠른 반납예정일)
  - `sensor.jglib_member_<계정>_loans` (가족별 대출 권수 및 도서 상세)
  - `button.jglib_sync_now` / `button.jglib_sync_full_history`
- **Ingress 웹 UI**: 따뜻한 서재/도서카드 톤(라이트/다크 자동 대응)의 4개 탭(`📖 대출중`, `🔁 다시 빌릴 책`, `🔎 다음 권 찾기`, `⚙️ 동기화·로그`)

## 설치 방법

1. Home Assistant **설정 → 애드온 → 애드온 스토어 → 우측 상단 `⋮` → 저장소**에 아래 URL을 추가합니다.
   ```text
   https://github.com/GalaxyGiant/ha-app-jglib
   ```
2. **정관도서관 대출관리** 애드온을 설치합니다.
3. **구성(Configuration)** 탭에서 가족 계정(`accounts`)과 동기화 주기(권장: `720`분 = 12시간)를 입력하고 시작합니다.
4. 사이드바의 **정관도서관** (Ingress UI)에서 바로 이용할 수 있습니다.
