"""정관도서관 대출관리 Ingress 웹 UI (포트 8099).

따뜻한 서재/도서카드 톤(크림/브라운/딥그린 + 앰버/테라코타 D-Day 강조),
라이트/다크 자동 대응(prefers-color-scheme), 반응형 그리드.
5개 탭:
  1. 📖 대출중 (계정별/반납일별 필터, D-Day 자동 계산, '다 읽음' 체크, 미독 반납 추가)
  2. 🏛️ 우리 가족 서재 (Plex 스타일 포스터/리스트 아카이브, 통합 검색·연월필터·별점·즐겨찾기·메모·월간 통계)
  3. 🔎 다음 권 찾기 (시리즈 통합 검색, 빠진 권/추천 다음 권 강조, 완독 토글)
  4. 🔁 다시 빌릴 책 (미독 반납 리스트, 재대출 완료 체크, 추가/삭제)
  5. ⚙️ 동기화 · 로그 (계정별 상태, 수동/전체 이력 수집, JSON 가져오기/내보내기, 실시간 로그)
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from aiohttp import web

from .const import ADDON_VERSION

if TYPE_CHECKING:
    from .main import JglibAddonService

HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>정관도서관 우리 가족 서재</title>
<style>
  :root {
    --bg: #f8f5ef;
    --card: #fffdf9;
    --card-2: #f3ede2;
    --border: rgba(92, 68, 48, 0.14);
    --text: #2c241e;
    --muted: #6e6053;
    --primary: #245c47;
    --primary-soft: rgba(36, 92, 71, 0.12);
    --amber: #c26d1f;
    --amber-soft: rgba(194, 109, 31, 0.14);
    --terra: #c2412d;
    --terra-soft: rgba(194, 65, 45, 0.14);
    --ok: #1f7a4c;
    --ok-soft: rgba(31, 122, 76, 0.14);
    --shadow: 0 4px 16px rgba(44, 36, 30, 0.06);
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #151210;
      --card: #211d19;
      --card-2: #2b251f;
      --border: rgba(235, 220, 200, 0.12);
      --text: #f3ece2;
      --muted: #a99b8d;
      --primary: #4fb38b;
      --primary-soft: rgba(79, 179, 139, 0.16);
      --amber: #f0a24b;
      --amber-soft: rgba(240, 162, 75, 0.16);
      --terra: #f07160;
      --terra-soft: rgba(240, 113, 96, 0.18);
      --ok: #4ade80;
      --ok-soft: rgba(74, 222, 128, 0.14);
      --shadow: 0 6px 20px rgba(0, 0, 0, 0.35);
    }
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Noto Sans KR", sans-serif;
    line-height: 1.5;
  }
  .wrap { max-width: 1120px; margin: 0 auto; padding: 16px 14px 64px; }

  .top-header {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: 10px; margin-bottom: 14px;
  }
  .brand h1 { margin: 0; font-size: 1.32rem; display: flex; align-items: center; gap: 8px; }
  .brand-sub { font-size: 0.8rem; color: var(--muted); margin-top: 2px; }
  .header-actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }

  .pill {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 4px 10px; border-radius: 999px; font-size: 0.76rem; font-weight: 700;
    background: var(--card-2); color: var(--muted); border: 1px solid var(--border);
  }
  .pill.ok { background: var(--ok-soft); color: var(--ok); border-color: transparent; }
  .pill.warn { background: var(--amber-soft); color: var(--amber); border-color: transparent; }
  .pill.err { background: var(--terra-soft); color: var(--terra); border-color: transparent; }

  .summary-grid {
    display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; margin-bottom: 16px;
  }
  @media (min-width: 720px) {
    .summary-grid { grid-template-columns: repeat(4, 1fr); }
  }
  .kpi {
    background: var(--card); border: 1px solid var(--border); border-radius: 14px;
    padding: 13px 14px; box-shadow: var(--shadow);
  }
  .kpi-lbl { font-size: 0.76rem; color: var(--muted); font-weight: 600; }
  .kpi-val { font-size: 1.45rem; font-weight: 800; margin-top: 2px; color: var(--primary); }
  .kpi-val.warn { color: var(--amber); }
  .kpi-val.err { color: var(--terra); }
  .kpi-sub { font-size: 0.76rem; color: var(--muted); margin-top: 2px; }

  .tabs {
    display: flex; gap: 4px; overflow-x: auto; border-bottom: 1px solid var(--border);
    margin-bottom: 16px; padding-bottom: 2px;
  }
  .tab-btn {
    background: transparent; border: none; color: var(--muted);
    padding: 10px 13px; font-size: 0.91rem; font-weight: 700; cursor: pointer;
    border-bottom: 2.5px solid transparent; white-space: nowrap; transition: all 0.15s;
  }
  .tab-btn.active { color: var(--primary); border-bottom-color: var(--primary); }
  .tab-panel { display: none; }
  .tab-panel.active { display: block; }

  .filter-group { margin-bottom: 10px; }
  .filter-label { font-size: 0.76rem; color: var(--muted); font-weight: 700; margin-bottom: 6px; }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; }
  .chip {
    background: var(--card); border: 1px solid var(--border); color: var(--text);
    padding: 6px 12px; border-radius: 999px; font-size: 0.83rem; font-weight: 600;
    cursor: pointer; transition: all 0.15s;
  }
  .chip:hover { border-color: var(--primary); }
  .chip.active { background: var(--primary); color: #fff; border-color: var(--primary); }

  .cards-grid {
    display: grid; grid-template-columns: 1fr; gap: 12px;
  }
  @media (min-width: 720px) {
    .cards-grid { grid-template-columns: repeat(2, 1fr); }
  }
  .card {
    background: var(--card); border: 1px solid var(--border); border-radius: 14px;
    padding: 14px 16px; box-shadow: var(--shadow); transition: opacity 0.2s;
  }
  .book-card.is-read { opacity: 0.52; }
  .book-card.is-read .book-title { text-decoration: line-through; }

  .card-top {
    display: flex; align-items: center; justify-content: space-between;
    gap: 8px; margin-bottom: 8px; flex-wrap: wrap;
  }
  .acc-badge {
    display: inline-flex; align-items: center; padding: 3px 9px; border-radius: 999px;
    font-size: 0.74rem; font-weight: 800; color: #fff;
  }
  .dday-badge {
    padding: 3px 9px; border-radius: 999px; font-size: 0.78rem; font-weight: 800;
    background: var(--primary-soft); color: var(--primary);
  }
  .dday-badge.soon { background: var(--amber-soft); color: var(--amber); }
  .dday-badge.urgent { background: var(--terra-soft); color: var(--terra); }

  .book-title { font-size: 1.02rem; font-weight: 800; margin: 0 0 6px; word-break: keep-all; }
  .book-meta { font-size: 0.82rem; color: var(--muted); display: flex; flex-wrap: wrap; gap: 10px; }
  .card-foot {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    margin-top: 12px; padding-top: 10px; border-top: 1px dashed var(--border);
  }
  .chk-label {
    display: inline-flex; align-items: center; gap: 7px; font-size: 0.86rem;
    font-weight: 700; cursor: pointer; user-select: none;
  }
  .chk-label input { width: 17px; height: 17px; accent-color: var(--primary); cursor: pointer; }

  /* Plex 스타일 서재 포스터 그리드 */
  .plex-toolbar {
    display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 12px;
  }
  .plex-toolbar input[type="text"] { flex: 1; min-width: 200px; }
  .poster-grid {
    display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px;
  }
  @media (min-width: 640px) { .poster-grid { grid-template-columns: repeat(3, 1fr); } }
  @media (min-width: 920px) { .poster-grid { grid-template-columns: repeat(4, 1fr); } }

  .poster-card {
    background: var(--card); border: 1px solid var(--border); border-radius: 14px;
    overflow: hidden; box-shadow: var(--shadow); cursor: pointer;
    transition: transform 0.15s, box-shadow 0.15s;
    display: flex; flex-direction: column;
  }
  .poster-card:hover { transform: translateY(-3px); box-shadow: 0 10px 24px rgba(0,0,0,0.14); }
  .poster-cover {
    position: relative; aspect-ratio: 3 / 4; padding: 14px 12px 12px 18px;
    color: #fff; display: flex; flex-direction: column; justify-content: space-between;
    overflow: hidden;
  }
  .poster-cover::before {
    content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 10px;
    background: rgba(0,0,0,0.24);
  }
  .poster-top-row {
    display: flex; justify-content: space-between; align-items: flex-start; gap: 4px;
  }
  .poster-vol {
    background: rgba(0,0,0,0.34); color: #fff; padding: 2px 7px; border-radius: 999px;
    font-size: 0.7rem; font-weight: 800; backdrop-filter: blur(4px);
  }
  .poster-title {
    font-size: 0.96rem; font-weight: 800; line-height: 1.35;
    display: -webkit-box; -webkit-line-clamp: 4; -webkit-box-orient: vertical; overflow: hidden;
    text-shadow: 0 1px 4px rgba(0,0,0,0.35); word-break: keep-all;
  }
  .poster-author {
    font-size: 0.72rem; opacity: 0.88; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .poster-info {
    padding: 9px 10px 10px; font-size: 0.78rem; color: var(--muted);
    display: flex; flex-direction: column; gap: 4px;
  }
  .poster-meta-row {
    display: flex; justify-content: space-between; align-items: center; gap: 4px;
  }
  .stars { color: #eab308; letter-spacing: 1px; font-size: 0.82rem; }

  /* 서재 리스트 보기 */
  .lib-list-row {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    background: var(--card); border: 1px solid var(--border); border-radius: 12px;
    padding: 11px 14px; margin-bottom: 8px; cursor: pointer; box-shadow: var(--shadow);
  }
  .lib-list-row:hover { border-color: var(--primary); }

  /* 월별 독서량 미니 차트 */
  .mini-chart {
    display: grid; grid-template-columns: repeat(12, 1fr); gap: 4px;
    align-items: end; height: 96px; padding: 8px 4px 2px;
    background: var(--card-2); border-radius: 10px; margin-top: 8px;
  }
  .mc-col {
    display: flex; flex-direction: column; align-items: center; justify-content: flex-end; height: 100%;
  }
  .mc-bar {
    width: 100%; max-width: 20px; border-radius: 4px 4px 0 0;
    background: var(--primary); min-height: 2px; transition: height 0.25s;
  }
  .mc-val { font-size: 0.66rem; color: var(--muted); margin-bottom: 2px; }
  .mc-lbl { font-size: 0.68rem; color: var(--muted); margin-top: 3px; }

  /* 모달 */
  .modal-backdrop {
    position: fixed; inset: 0; background: rgba(0, 0, 0, 0.58);
    display: none; align-items: center; justify-content: center; padding: 16px; z-index: 1000;
    backdrop-filter: blur(3px);
  }
  .modal-backdrop.open { display: flex; }
  .modal {
    background: var(--card); border: 1px solid var(--border); border-radius: 16px;
    max-width: 520px; width: 100%; max-height: 90vh; overflow-y: auto;
    padding: 18px; box-shadow: 0 20px 50px rgba(0,0,0,0.45);
  }
  .star-picker { display: inline-flex; gap: 4px; font-size: 1.55rem; cursor: pointer; }
  .star-picker span { color: var(--border); transition: color 0.1s; }
  .star-picker span.on { color: #eab308; }

  button.btn {
    background: var(--primary); color: #fff; border: none; border-radius: 9px;
    padding: 8px 14px; font-size: 0.86rem; font-weight: 700; cursor: pointer;
    transition: opacity 0.15s;
  }
  button.btn:hover { opacity: 0.9; }
  button.btn:disabled { opacity: 0.45; cursor: not-allowed; }
  button.btn.secondary {
    background: var(--card-2); color: var(--text); border: 1px solid var(--border);
  }
  button.btn.sm { padding: 5px 10px; font-size: 0.78rem; }
  button.btn.danger { background: var(--terra-soft); color: var(--terra); }

  input[type="text"], select, textarea {
    background: var(--card); color: var(--text); border: 1px solid var(--border);
    border-radius: 9px; padding: 8px 11px; font-size: 0.88rem; font-family: inherit;
  }
  .search-bar { display: flex; gap: 8px; margin-bottom: 12px; }
  .search-bar input { flex: 1; }

  .rec-box {
    margin: 10px 0 8px; padding: 10px 12px; border-radius: 10px;
    background: var(--amber-soft); border-left: 4px solid var(--amber); font-size: 0.88rem;
  }
  .rec-box.done { background: var(--ok-soft); border-left-color: var(--ok); }
  .rec-box strong { display: block; font-size: 0.92rem; margin-bottom: 2px; }

  .reborrow-row {
    display: flex; align-items: flex-start; justify-content: space-between; gap: 10px;
    padding: 12px 14px; background: var(--card); border: 1px solid var(--border);
    border-radius: 12px; margin-bottom: 8px; box-shadow: var(--shadow);
  }
  .reborrow-row.done { opacity: 0.55; }
  .reborrow-row.done .rb-title { text-decoration: line-through; }

  .form-row {
    display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 14px;
    background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 12px;
  }
  .log-box {
    background: #14110f; color: #e5ddd3; border-radius: 10px; padding: 12px;
    height: 300px; overflow-y: auto;
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 0.79rem; line-height: 1.5;
  }
  .log-time { color: #8c7e70; margin-right: 6px; }
  .log-INFO { color: #7dd3fc; }
  .log-WARNING { color: #fbbf24; }
  .log-ERROR { color: #f87171; }
  .empty { text-align: center; color: var(--muted); padding: 34px 12px; }
  .tag-chip {
    display: inline-block; padding: 2px 7px; border-radius: 999px;
    background: var(--primary-soft); color: var(--primary); font-size: 0.7rem; font-weight: 700;
  }

  .toast {
    position: fixed; right: 16px; bottom: 16px; background: var(--text); color: var(--bg);
    border-radius: 10px; padding: 10px 14px; font-size: 0.86rem; font-weight: 700;
    display: none; z-index: 1200; box-shadow: 0 8px 24px rgba(0,0,0,0.3);
  }
</style>
</head>
<body>
<div class="wrap">
  <header class="top-header">
    <div class="brand">
      <h1>📚 정관도서관 우리 가족 서재 <span class="pill" id="verPill">v1.1.0</span></h1>
      <div class="brand-sub" id="updatedSub">데이터 기준일: 확인 중...</div>
    </div>
    <div class="header-actions">
      <span class="pill" id="mqttPill">MQTT 확인 중</span>
      <span class="pill" id="syncPill">대기 중</span>
      <button class="btn" id="btnSyncTop">🔄 데이터 업데이트</button>
    </div>
  </header>

  <section class="summary-grid" id="summaryGrid"></section>

  <nav class="tabs">
    <button class="tab-btn active" data-tab="loans">📖 대출중</button>
    <button class="tab-btn" data-tab="library">🏛️ 우리 가족 서재</button>
    <button class="tab-btn" data-tab="series">🔎 다음 권 찾기</button>
    <button class="tab-btn" data-tab="reborrow">🔁 다시 빌릴 책</button>
    <button class="tab-btn" data-tab="sync">⚙️ 동기화 · 로그</button>
  </nav>

  <!-- 탭 1: 대출중 -->
  <section class="tab-panel active" id="tab-loans">
    <div class="filter-group">
      <div class="filter-label">가족 계정</div>
      <div class="chips" id="accountChips"></div>
    </div>
    <div class="filter-group">
      <div class="filter-label">반납예정일</div>
      <div class="chips" id="dueChips"></div>
    </div>
    <div class="cards-grid" id="loansGrid"></div>
  </section>

  <!-- 탭 2: 우리 가족 서재 (Plex 스타일 전체 읽은 책 아카이브) -->
  <section class="tab-panel" id="tab-library">
    <div class="card" style="margin-bottom:14px;">
      <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
        <strong style="font-size:0.95rem;">📊 월별 독서 통계 & 가족별 누적 기록</strong>
        <div style="display:flex; gap:6px; align-items:center; flex-wrap:wrap;">
          <div id="memberStatBadges" style="display:flex; gap:6px; flex-wrap:wrap;"></div>
          <select id="statYearSelect" style="padding:4px 8px; font-size:0.8rem;"></select>
        </div>
      </div>
      <div class="mini-chart" id="monthlyChart"></div>
    </div>

    <div class="plex-toolbar">
      <input type="text" id="libSearch" placeholder="도서명, 시리즈, 저자, 메모, 태그, 날짜(2026-11) 검색..." />
      <select id="libAccountFilter"><option value="ALL">전체 가족</option></select>
      <select id="libYearFilter"><option value="ALL">전체 연도</option></select>
      <select id="libStatusFilter">
        <option value="ALL">전체 상태</option>
        <option value="favorite">❤️ 즐겨찾기</option>
        <option value="rated">★ 별점 있음</option>
        <option value="current">📖 대출중</option>
        <option value="returned">✅ 반납완료</option>
      </select>
      <select id="libSort">
        <option value="date_desc">최신 대출순</option>
        <option value="date_asc">오래된 순</option>
        <option value="rating_desc">별점 높은 순</option>
        <option value="title_asc">가나다순</option>
        <option value="series_asc">시리즈별</option>
      </select>
      <button class="btn secondary sm" id="btnToggleView">📋 리스트 보기</button>
    </div>

    <div style="font-size:0.82rem; color:var(--muted); margin-bottom:10px;" id="libResultCount"></div>
    <div id="libraryContainer"></div>
  </section>

  <!-- 탭 3: 다음 권 찾기 (시리즈 현황) -->
  <section class="tab-panel" id="tab-series">
    <div class="search-bar">
      <input type="text" id="seriesSearch" placeholder="시리즈명, 읽은 권수, 빠진 권수 통합 검색 (예: 흔한남매, 12)" />
      <button class="btn secondary" id="btnClearSearch">지우기</button>
    </div>
    <div class="chips" id="seriesFilterChips" style="margin-bottom:14px;">
      <button class="chip active" data-sf="remaining">남은 권 있는 시리즈</button>
      <button class="chip" data-sf="all">전체</button>
      <button class="chip" data-sf="completed">완독 시리즈</button>
    </div>
    <div class="cards-grid" id="seriesGrid"></div>
  </section>

  <!-- 탭 4: 다시 빌릴 책 -->
  <section class="tab-panel" id="tab-reborrow">
    <div class="form-row">
      <select id="rbAccount" style="min-width:95px;"></select>
      <input type="text" id="rbTitle" placeholder="다시 빌릴 도서명 입력" style="flex:2; min-width:180px;" />
      <input type="text" id="rbMemo" placeholder="메모 (예: 반납일 만료로 3장 남음)" style="flex:1.5; min-width:150px;" />
      <button class="btn" id="btnAddReborrow">+ 추가</button>
    </div>
    <div id="reborrowList"></div>
  </section>

  <!-- 탭 5: 동기화 · 로그 -->
  <section class="tab-panel" id="tab-sync">
    <div class="card" style="margin-bottom:14px;">
      <h2 style="margin:0 0 10px; font-size:1rem;">동기화 제어 & 계정 현황</h2>
      <div style="display:flex; flex-wrap:wrap; gap:8px; margin-bottom:12px;">
        <button class="btn" id="btnSyncNow">지금 동기화 (대출중 + 신규 이력)</button>
        <button class="btn secondary" id="btnSyncFull">📚 전체 대출이력 다시 수집</button>
        <button class="btn secondary" id="btnExportJson">JSON 백업 다운로드</button>
      </div>
      <div class="cards-grid" id="accountStatusGrid"></div>
    </div>

    <div class="card" style="margin-bottom:14px;">
      <h2 style="margin:0 0 8px; font-size:1rem;">JSON 데이터 가져오기 (Import)</h2>
      <textarea id="importArea" rows="3" style="width:100%; margin-bottom:8px;" placeholder='{"reborrow_list": [{"account":"아이","title":"흔한남매 14","memo":"미독 반납"}]}'></textarea>
      <button class="btn secondary" id="btnImportJson">JSON 가져오기 실행</button>
    </div>

    <div class="card">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
        <h2 style="margin:0; font-size:1rem;">실시간 로그</h2>
        <button class="btn secondary sm" id="btnRefreshLogs">새로고침</button>
      </div>
      <div class="log-box" id="logBox"></div>
    </div>
  </section>
</div>

<!-- 도서 상세 모달 (Plex 스타일 별점/메모/태그 관리) -->
<div class="modal-backdrop" id="bookModal">
  <div class="modal">
    <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:10px; margin-bottom:12px;">
      <div>
        <span class="acc-badge" id="mAccBadge">가족</span>
        <h2 id="mTitle" style="margin:6px 0 4px; font-size:1.15rem;">도서명</h2>
        <div id="mSub" style="font-size:0.82rem; color:var(--muted);"></div>
      </div>
      <button class="btn secondary sm" id="btnCloseModal">✕</button>
    </div>

    <div style="display:flex; align-items:center; justify-content:space-between; gap:10px; padding:10px 12px; background:var(--card-2); border-radius:10px; margin-bottom:12px;">
      <div>
        <div style="font-size:0.76rem; color:var(--muted); margin-bottom:2px;">가족 별점</div>
        <div class="star-picker" id="mStarPicker">
          <span data-v="1">★</span><span data-v="2">★</span><span data-v="3">★</span><span data-v="4">★</span><span data-v="5">★</span>
        </div>
      </div>
      <button class="btn secondary" id="mFavBtn">🤍 즐겨찾기</button>
    </div>

    <div style="margin-bottom:10px;">
      <label style="display:block; font-size:0.8rem; color:var(--muted); font-weight:700; margin-bottom:4px;">📝 한줄평 / 독후감 메모</label>
      <textarea id="mNote" rows="3" style="width:100%;" placeholder="아이 반응, 인상 깊었던 내용, 다시 읽고 싶은 이유 등을 남겨보세요."></textarea>
    </div>

    <div style="margin-bottom:14px;">
      <label style="display:block; font-size:0.8rem; color:var(--muted); font-weight:700; margin-bottom:4px;">🏷️ 태그 (쉼표로 구분)</label>
      <input type="text" id="mTags" style="width:100%;" placeholder="예: 잠자리독서, 과학, 추천, 인생책" />
    </div>

    <div style="display:flex; justify-content:space-between; gap:8px; flex-wrap:wrap;">
      <button class="btn secondary" id="mAddReborrow">🔁 다시 빌릴 책에 추가</button>
      <button class="btn" id="mSaveBtn">💾 저장</button>
    </div>
  </div>
</div>

<div class="toast" id="toast"></div>

<script>
const COVER_PALETTES = [
  ["#245c47", "#14382b"],
  ["#7c3a2d", "#4a1f17"],
  ["#2c4a6e", "#1a2d45"],
  ["#8c5a1b", "#59360c"],
  ["#5a3b69", "#362040"],
  ["#2b6068", "#183b40"],
  ["#6e473b", "#422820"],
  ["#3b593f", "#223825"],
];

const appState = {
  data: null,
  accFilter: "ALL",
  dueFilter: "ALL",
  seriesFilter: "remaining",
  libView: "poster", // poster | list
  statYear: null,
  modalBook: null,
  modalRating: 0,
  modalFav: false,
  pollTimer: null,
};

function esc(s) {
  return String(s ?? "").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}
function hashStr(s) {
  let h = 0;
  for (let i = 0; i < s.length; i++) h = ((h << 5) - h) + s.charCodeAt(i);
  return Math.abs(h);
}
function coverGradient(book) {
  const key = book.series || book.title || "book";
  const [c1, c2] = COVER_PALETTES[hashStr(key) % COVER_PALETTES.length];
  return `linear-gradient(145deg, ${c1}, ${c2})`;
}
function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.display = "block";
  clearTimeout(el._t);
  el._t = setTimeout(() => { el.style.display = "none"; }, 3200);
}
async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  const json = await res.json();
  if (!res.ok) throw new Error(json.error || `HTTP ${res.status}`);
  return json;
}
function getAccountColor(name) {
  const acc = (appState.data?.accounts || []).find(a => a.name === name);
  return acc?.color || "#5c4a3a";
}
function renderDdayBadge(d) {
  if (d === null || d === undefined) return '<span class="dday-badge">날짜 미정</span>';
  if (d < 0) return `<span class="dday-badge urgent">연체 D+${Math.abs(d)}</span>`;
  if (d === 0) return '<span class="dday-badge urgent">오늘 반납 (D-Day)</span>';
  if (d <= (appState.data?.summary?.due_soon_days ?? 3)) return `<span class="dday-badge soon">D-${d}</span>`;
  return `<span class="dday-badge">D-${d}</span>`;
}
function renderStars(n) {
  if (!n) return "";
  return "★".repeat(n) + "☆".repeat(5 - n);
}

async function loadData() {
  try {
    const d = await api("./api/data");
    const wasSyncing = appState.data?.sync_in_progress;
    appState.data = d;

    document.getElementById("verPill").textContent = "v" + d.version;
    document.getElementById("updatedSub").textContent =
      `데이터 기준: ${d.summary.last_updated_kst || "미수집"} · 다음 자동 동기화: ${d.next_sync_kst || "-"}`;

    const mqttEl = document.getElementById("mqttPill");
    mqttEl.textContent = d.mqtt_connected ? "MQTT 연결됨" : "MQTT 미연결";
    mqttEl.className = "pill " + (d.mqtt_connected ? "ok" : "err");

    const syncEl = document.getElementById("syncPill");
    syncEl.textContent = d.sync_in_progress ? d.sync_status_text : "대기 중";
    syncEl.className = "pill " + (d.sync_in_progress ? "warn" : "ok");

    ["btnSyncTop", "btnSyncNow", "btnSyncFull"].forEach(id => {
      const b = document.getElementById(id);
      if (b) b.disabled = d.sync_in_progress;
    });

    renderSummary(d);
    renderLoanFilters(d);
    renderLoans(d);
    renderLibraryControls(d);
    renderLibrary(d);
    renderReborrow(d);
    renderSeries(d);
    renderSyncTab(d);

    schedulePoll(d.sync_in_progress ? 2500 : 30000);
    if (wasSyncing && !d.sync_in_progress) await loadLogs();
  } catch (e) {
    console.error(e);
    schedulePoll(15000);
  }
}

function schedulePoll(ms) {
  clearTimeout(appState.pollTimer);
  appState.pollTimer = setTimeout(async () => {
    await loadData();
    if (document.getElementById("tab-sync").classList.contains("active")) await loadLogs();
  }, ms);
}

function renderSummary(d) {
  const s = d.summary;
  const dueCls = s.overdue_count > 0 ? "err" : (s.due_soon_count > 0 ? "warn" : "");
  document.getElementById("summaryGrid").innerHTML = `
    <div class="kpi">
      <div class="kpi-lbl">지금 대출중</div>
      <div class="kpi-val">${s.total_loans}권</div>
      <div class="kpi-sub">가장 빠른 반납: ${s.nearest_due_date || "없음"}</div>
    </div>
    <div class="kpi">
      <div class="kpi-lbl">우리 가족 서재 (누적)</div>
      <div class="kpi-val">${d.catalog?.total_books ?? s.history_total_count}권</div>
      <div class="kpi-sub">시리즈 ${s.series_count}종 (완독 ${s.series_completed_count}종)</div>
    </div>
    <div class="kpi">
      <div class="kpi-lbl">반납 임박 (D-${s.due_soon_days} 이내)</div>
      <div class="kpi-val ${dueCls}">${s.due_soon_count}권</div>
      <div class="kpi-sub">연체 ${s.overdue_count}권 포함</div>
    </div>
    <div class="kpi">
      <div class="kpi-lbl">미독 재대출 필요</div>
      <div class="kpi-val ${s.reborrow_pending_count > 0 ? "warn" : ""}">${s.reborrow_pending_count}권</div>
      <div class="kpi-sub">전체 등록 ${s.reborrow_total_count}권</div>
    </div>
  `;
}

function renderLoanFilters(d) {
  const names = ["ALL", ...new Set([...(d.accounts || []).map(a => a.name), ...d.loans.map(b => b.account)])];
  const accEl = document.getElementById("accountChips");
  accEl.innerHTML = names.map(n => {
    const cnt = n === "ALL" ? d.loans.length : d.loans.filter(b => b.account === n).length;
    return `<button class="chip ${appState.accFilter === n ? "active" : ""}" data-acc="${esc(n)}">${esc(n === "ALL" ? `전체 (${cnt})` : `${n} (${cnt})`)}</button>`;
  }).join("");
  accEl.querySelectorAll(".chip").forEach(btn => {
    btn.addEventListener("click", () => {
      appState.accFilter = btn.dataset.acc;
      renderLoanFilters(appState.data);
      renderLoans(appState.data);
    });
  });

  const dueDates = ["ALL", ...new Set(d.loans.map(b => b.due_date || "미정"))];
  const dueEl = document.getElementById("dueChips");
  dueEl.innerHTML = dueDates.map(dt => {
    const cnt = dt === "ALL" ? d.loans.length : d.loans.filter(b => (b.due_date || "미정") === dt).length;
    return `<button class="chip ${appState.dueFilter === dt ? "active" : ""}" data-due="${esc(dt)}">${esc(dt === "ALL" ? `전체 (${cnt})` : `${dt} (${cnt})`)}</button>`;
  }).join("");
  dueEl.querySelectorAll(".chip").forEach(btn => {
    btn.addEventListener("click", () => {
      appState.dueFilter = btn.dataset.due;
      renderLoanFilters(appState.data);
      renderLoans(appState.data);
    });
  });

  const rbSel = document.getElementById("rbAccount");
  const curVal = rbSel.value;
  const memberNames = (d.accounts || []).map(a => a.name);
  if (!memberNames.includes("공통")) memberNames.push("공통");
  rbSel.innerHTML = memberNames.map(n => `<option value="${esc(n)}">${esc(n)}</option>`).join("");
  if (curVal && memberNames.includes(curVal)) rbSel.value = curVal;
}

function renderLoans(d) {
  const grid = document.getElementById("loansGrid");
  const filtered = d.loans.filter(b => {
    if (appState.accFilter !== "ALL" && b.account !== appState.accFilter) return false;
    if (appState.dueFilter !== "ALL" && (b.due_date || "미정") !== appState.dueFilter) return false;
    return true;
  });
  if (filtered.length === 0) {
    grid.innerHTML = '<div class="empty" style="grid-column:1/-1;">표시할 대출중인 도서가 없습니다.</div>';
    return;
  }
  grid.innerHTML = filtered.map(b => `
    <div class="card book-card ${b.read ? "is-read" : ""}">
      <div class="card-top">
        <span class="acc-badge" style="background:${getAccountColor(b.account)};">${esc(b.account)}</span>
        ${renderDdayBadge(b.d_day)}
      </div>
      <div class="book-title">${esc(b.title)}</div>
      <div class="book-meta">
        <span>📅 대출 ${esc(b.loan_date || "-")}</span>
        <span>⏰ 반납예정 ${esc(b.due_date || "-")}</span>
        ${b.series ? `<span>📚 ${esc(b.series)} ${b.volume ? b.volume + "권" : ""}</span>` : ""}
      </div>
      <div class="card-foot">
        <label class="chk-label">
          <input type="checkbox" class="read-chk" data-id="${esc(b.id)}" ${b.read ? "checked" : ""} />
          다 읽음
        </label>
        <button class="btn secondary sm add-rb-btn" data-acc="${esc(b.account)}" data-title="${esc(b.title)}">
          🔁 다시 빌릴 책에 추가
        </button>
      </div>
    </div>
  `).join("");

  grid.querySelectorAll(".read-chk").forEach(chk => {
    chk.addEventListener("change", async () => {
      await api("./api/state", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ type: "read", id: chk.dataset.id, value: chk.checked }),
      });
      showToast(chk.checked ? "다 읽음으로 표시했습니다." : "읽음 표시를 해제했습니다.");
      await loadData();
    });
  });
  grid.querySelectorAll(".add-rb-btn").forEach(btn => {
    btn.addEventListener("click", async () => {
      await api("./api/reborrow", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ account: btn.dataset.acc, title: btn.dataset.title, memo: "미독 반납 예정" }),
      });
      showToast("다시 빌릴 책 목록에 추가했습니다.");
      await loadData();
    });
  });
}

/* === Plex 스타일 우리 가족 서재 === */
function renderLibraryControls(d) {
  const cat = d.catalog || { years: [], member_counts: {}, monthly_counts: {}, books: [] };

  // 가족별 누적 배지
  const mEl = document.getElementById("memberStatBadges");
  mEl.innerHTML = Object.entries(cat.member_counts || {}).map(([name, cnt]) =>
    `<span class="acc-badge" style="background:${getAccountColor(name)};">${esc(name)} ${cnt}권</span>`
  ).join("");

  // 통계 연도 셀렉트
  const sy = document.getElementById("statYearSelect");
  const years = cat.years.length ? cat.years : [String(new Date().getFullYear())];
  if (!appState.statYear || !years.includes(appState.statYear)) appState.statYear = years[0];
  sy.innerHTML = years.map(y => `<option value="${y}" ${y === appState.statYear ? "selected" : ""}>${y}년</option>`).join("");

  // 월별 막대차트
  const mc = cat.monthly_counts || {};
  const vals = [];
  let maxV = 1;
  for (let m = 1; m <= 12; m++) {
    const k = `${appState.statYear}-${String(m).padStart(2, "0")}`;
    const v = mc[k] || 0;
    vals.push({ m, v });
    if (v > maxV) maxV = v;
  }
  document.getElementById("monthlyChart").innerHTML = vals.map(({ m, v }) => {
    const h = v ? Math.max(6, Math.round((v / maxV) * 62)) : 2;
    return `<div class="mc-col"><div class="mc-val">${v || ""}</div><div class="mc-bar" style="height:${h}px; opacity:${v ? 1 : 0.2}"></div><div class="mc-lbl">${m}월</div></div>`;
  }).join("");

  // 필터 드롭다운 유지
  const af = document.getElementById("libAccountFilter");
  const prevA = af.value || "ALL";
  const allAccs = [...new Set([...(d.accounts || []).map(a => a.name), ...Object.keys(cat.member_counts || {})])];
  af.innerHTML = `<option value="ALL">전체 가족</option>` + allAccs.map(n => `<option value="${esc(n)}">${esc(n)}</option>`).join("");
  if ([...af.options].some(o => o.value === prevA)) af.value = prevA;

  const yf = document.getElementById("libYearFilter");
  const prevY = yf.value || "ALL";
  yf.innerHTML = `<option value="ALL">전체 연도</option>` + years.map(y => `<option value="${y}">${y}년</option>`).join("");
  if ([...yf.options].some(o => o.value === prevY)) yf.value = prevY;
}

function renderLibrary(d) {
  const cat = d.catalog || { books: [] };
  const q = (document.getElementById("libSearch").value || "").trim().toLowerCase();
  const acc = document.getElementById("libAccountFilter").value;
  const yr = document.getElementById("libYearFilter").value;
  const st = document.getElementById("libStatusFilter").value;
  const sort = document.getElementById("libSort").value;

  let books = (cat.books || []).filter(b => {
    if (acc !== "ALL" && b.account !== acc) return false;
    if (yr !== "ALL" && !(b.loan_date || "").startsWith(yr)) return false;
    if (st === "favorite" && !b.favorite) return false;
    if (st === "rated" && !b.rating) return false;
    if (st === "current" && !b.is_current) return false;
    if (st === "returned" && b.is_current) return false;
    if (q) {
      const hay = [b.title, b.series, b.author, b.publisher, b.account, b.loan_date, b.note, ...(b.tags || [])].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  if (sort === "date_desc") books.sort((a,b) => (b.loan_date || "").localeCompare(a.loan_date || ""));
  else if (sort === "date_asc") books.sort((a,b) => (a.loan_date || "").localeCompare(b.loan_date || ""));
  else if (sort === "rating_desc") books.sort((a,b) => (b.rating - a.rating) || (b.loan_date || "").localeCompare(a.loan_date || ""));
  else if (sort === "title_asc") books.sort((a,b) => a.title.localeCompare(b.title, "ko"));
  else if (sort === "series_asc") books.sort((a,b) => (a.series || "ㅎ" + a.title).localeCompare(b.series || "ㅎ" + b.title, "ko") || (a.volume || 0) - (b.volume || 0));

  document.getElementById("libResultCount").textContent =
    `검색 결과 ${books.length}권 (전체 서재 ${cat.books.length}권) · 카드를 클릭하면 별점·메모·태그를 기록할 수 있습니다.`;

  const container = document.getElementById("libraryContainer");
  if (books.length === 0) {
    container.innerHTML = '<div class="empty">조건에 맞는 책이 없습니다. [⚙️ 동기화 · 로그]에서 "전체 대출이력 다시 수집"을 눌러 과거 기록을 모아보세요!</div>';
    return;
  }

  if (appState.libView === "poster") {
    container.innerHTML = `<div class="poster-grid">${books.map(b => `
      <div class="poster-card" data-bid="${esc(b.id)}">
        <div class="poster-cover" style="background:${coverGradient(b)};">
          <div class="poster-top-row">
            <span class="acc-badge" style="background:${getAccountColor(b.account)};">${esc(b.account)}</span>
            <span style="display:flex; gap:3px; align-items:center;">
              ${b.favorite ? "<span>❤️</span>" : ""}
              ${b.volume ? `<span class="poster-vol">${b.volume}권</span>` : ""}
            </span>
          </div>
          <div>
            <div class="poster-title">${esc(b.title)}</div>
            ${b.author ? `<div class="poster-author">${esc(b.author)}</div>` : ""}
          </div>
        </div>
        <div class="poster-info">
          <div class="poster-meta-row">
            <span>📅 ${esc(b.loan_date || "-")}</span>
            <span class="stars">${renderStars(b.rating)}</span>
          </div>
          ${b.note ? `<div style="white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">📝 ${esc(b.note)}</div>` : ""}
          ${(b.tags && b.tags.length) ? `<div style="display:flex; gap:4px; flex-wrap:wrap;">${b.tags.slice(0,3).map(t => `<span class="tag-chip">#${esc(t)}</span>`).join("")}</div>` : ""}
        </div>
      </div>
    `).join("")}</div>`;
  } else {
    container.innerHTML = books.map(b => `
      <div class="lib-list-row" data-bid="${esc(b.id)}">
        <div style="flex:1; min-width:0;">
          <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap; margin-bottom:3px;">
            <span class="acc-badge" style="background:${getAccountColor(b.account)};">${esc(b.account)}</span>
            ${b.is_current ? '<span class="pill warn" style="padding:1px 7px; font-size:0.7rem;">대출중</span>' : ""}
            ${b.favorite ? "<span>❤️</span>" : ""}
            <strong style="font-size:0.95rem;">${esc(b.title)}</strong>
          </div>
          <div style="font-size:0.8rem; color:var(--muted);">
            📅 대출 ${esc(b.loan_date || "-")} ${b.return_date ? `· 반납 ${esc(b.return_date)}` : ""}
            ${b.author ? `· ${esc(b.author)}` : ""}
            ${b.note ? `· 📝 ${esc(b.note)}` : ""}
          </div>
        </div>
        <div class="stars" style="white-space:nowrap;">${renderStars(b.rating)}</div>
      </div>
    `).join("");
  }

  container.querySelectorAll("[data-bid]").forEach(el => {
    el.addEventListener("click", () => {
      const book = (appState.data?.catalog?.books || []).find(x => x.id === el.dataset.bid);
      if (book) openBookModal(book);
    });
  });
}

function openBookModal(book) {
  appState.modalBook = book;
  appState.modalRating = book.rating || 0;
  appState.modalFav = !!book.favorite;

  const badge = document.getElementById("mAccBadge");
  badge.textContent = book.account;
  badge.style.background = getAccountColor(book.account);
  document.getElementById("mTitle").textContent = book.title;
  document.getElementById("mSub").textContent = [
    book.series ? `시리즈: ${book.series}${book.volume ? " " + book.volume + "권" : ""}` : "",
    book.author ? `저자: ${book.author}` : "",
    book.loan_date ? `대출일: ${book.loan_date}` : "",
    book.return_date ? `반납일: ${book.return_date}` : (book.is_current ? "현재 대출중" : ""),
  ].filter(Boolean).join(" · ");

  document.getElementById("mNote").value = book.note || "";
  document.getElementById("mTags").value = (book.tags || []).join(", ");
  updateModalWidgets();
  document.getElementById("bookModal").classList.add("open");
}

function updateModalWidgets() {
  document.querySelectorAll("#mStarPicker span").forEach(sp => {
    sp.classList.toggle("on", Number(sp.dataset.v) <= appState.modalRating);
  });
  document.getElementById("mFavBtn").textContent = appState.modalFav ? "❤️ 즐겨찾기됨" : "🤍 즐겨찾기";
}

function renderReborrow(d) {
  const list = d.reborrow_list || [];
  const box = document.getElementById("reborrowList");
  if (list.length === 0) {
    box.innerHTML = '<div class="empty">다시 빌릴 책(미독 반납) 목록이 비어 있습니다.</div>';
    return;
  }
  box.innerHTML = list.map(it => `
    <div class="reborrow-row ${it.reborrowed ? "done" : ""}">
      <div style="flex:1;">
        <div style="display:flex; align-items:center; gap:8px; margin-bottom:4px; flex-wrap:wrap;">
          <span class="acc-badge" style="background:${getAccountColor(it.account)};">${esc(it.account)}</span>
          <strong class="rb-title" style="font-size:0.98rem;">${esc(it.title)}</strong>
        </div>
        ${it.memo ? `<div style="font-size:0.83rem; color:var(--muted); margin-bottom:6px;">📝 ${esc(it.memo)}</div>` : ""}
        <label class="chk-label">
          <input type="checkbox" class="rb-chk" data-id="${esc(it.id)}" ${it.reborrowed ? "checked" : ""} />
          재대출 완료
        </label>
      </div>
      <button class="btn danger sm rb-del" data-id="${esc(it.id)}">삭제</button>
    </div>
  `).join("");

  box.querySelectorAll(".rb-chk").forEach(chk => {
    chk.addEventListener("change", async () => {
      await api("./api/state", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ type: "reborrowed", id: chk.dataset.id, value: chk.checked }),
      });
      await loadData();
    });
  });
  box.querySelectorAll(".rb-del").forEach(btn => {
    btn.addEventListener("click", async () => {
      await api(`./api/reborrow/${encodeURIComponent(btn.dataset.id)}`, { method: "DELETE" });
      showToast("항목을 삭제했습니다.");
      await loadData();
    });
  });
}

function renderSeries(d) {
  const q = (document.getElementById("seriesSearch").value || "").trim().toLowerCase();
  const list = (d.series || []).filter(s => {
    if (appState.seriesFilter === "remaining" && s.completed) return false;
    if (appState.seriesFilter === "completed" && !s.completed) return false;
    if (q) {
      const hay = [
        s.series_name, s.read_range, s.missing_range, s.next_recommended_text,
        ...(s.read_volumes || []).map(String), ...(s.missing_volumes || []).map(String),
      ].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const grid = document.getElementById("seriesGrid");
  if (list.length === 0) {
    grid.innerHTML = '<div class="empty" style="grid-column:1/-1;">조건에 맞는 시리즈가 없습니다.</div>';
    return;
  }
  grid.innerHTML = list.map(s => `
    <div class="card">
      <div class="card-top">
        <strong style="font-size:1.05rem;">${esc(s.series_name)}</strong>
        <span class="pill ok">총 ${s.total_read}권 읽음</span>
      </div>
      <div class="rec-box ${s.completed ? "done" : ""}">
        <strong>${s.completed ? "✅ 완독 완료" : "👉 추천 다음 권: " + esc(s.next_recommended_text)}</strong>
        ${!s.completed && s.missing_range ? `<div>빠진 권: ${esc(s.missing_range)}</div>` : ""}
      </div>
      <div class="book-meta" style="margin-top:8px;">
        <span>📖 읽은 권: ${esc(s.read_range)}</span>
        <span>🗓️ 최근 대출: ${esc(s.latest_loan_month || "-")}</span>
      </div>
      <div class="card-foot">
        <span style="font-size:0.78rem; color:var(--muted);">${(s.accounts || []).join(" · ")}</span>
        <label class="chk-label">
          <input type="checkbox" class="series-done-chk" data-name="${esc(s.series_name)}" ${s.completed ? "checked" : ""} />
          완독 표시
        </label>
      </div>
    </div>
  `).join("");

  grid.querySelectorAll(".series-done-chk").forEach(chk => {
    chk.addEventListener("change", async () => {
      await api("./api/state", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ type: "series_completed", id: chk.dataset.name, value: chk.checked }),
      });
      await loadData();
    });
  });
}

function renderSyncTab(d) {
  const el = document.getElementById("accountStatusGrid");
  el.innerHTML = (d.accounts || []).map(a => {
    const st = a.status;
    const badge = !a.configured
      ? '<span class="pill">미설정</span>'
      : (st?.ok ? '<span class="pill ok">정상</span>' : (st ? '<span class="pill err">오류</span>' : '<span class="pill">대기</span>'));
    return `
      <div class="card" style="background:var(--card-2); box-shadow:none;">
        <div class="card-top">
          <span class="acc-badge" style="background:${a.color};">${esc(a.name)}</span>
          ${badge}
        </div>
        <div style="font-size:0.82rem; color:var(--muted);">
          대출중: ${st?.loan_count ?? "-"}권 · 누적 이력: ${st?.history_count ?? "-"}권<br/>
          최근 동기화: ${st?.last_synced_kst || "-"}
          ${st?.error ? `<div style="color:var(--terra); margin-top:4px;">${esc(st.error)}</div>` : ""}
        </div>
      </div>
    `;
  }).join("");
}

async function loadLogs() {
  try {
    const res = await api("./api/logs");
    const box = document.getElementById("logBox");
    box.innerHTML = (res.logs || []).map(l => `
      <div><span class="log-time">${esc(l.time)}</span><span class="log-${l.level}">[${l.level}]</span> ${esc(l.message)}</div>
    `).join("");
    box.scrollTop = box.scrollHeight;
  } catch (e) { console.error(e); }
}

async function triggerSync(fullHistory) {
  try {
    const res = await api("./api/sync", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ full_history: fullHistory }),
    });
    showToast(res.message || "동기화를 시작했습니다.");
    await loadData();
    await loadLogs();
  } catch (e) { showToast("동기화 실패: " + e.message); }
}

// 탭 & 버튼 이벤트
document.querySelectorAll(".tab-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById("tab-" + btn.dataset.tab).classList.add("active");
    if (btn.dataset.tab === "sync") loadLogs();
  });
});

document.getElementById("btnSyncTop").addEventListener("click", () => triggerSync(false));
document.getElementById("btnSyncNow").addEventListener("click", () => triggerSync(false));
document.getElementById("btnSyncFull").addEventListener("click", () => triggerSync(true));
document.getElementById("btnRefreshLogs").addEventListener("click", loadLogs);

// 서재 필터/정렬/보기 전환
["libSearch", "libAccountFilter", "libYearFilter", "libStatusFilter", "libSort"].forEach(id => {
  const ev = id === "libSearch" ? "input" : "change";
  document.getElementById(id).addEventListener(ev, () => { if (appState.data) renderLibrary(appState.data); });
});
document.getElementById("statYearSelect").addEventListener("change", e => {
  appState.statYear = e.target.value;
  if (appState.data) renderLibraryControls(appState.data);
});
document.getElementById("btnToggleView").addEventListener("click", () => {
  appState.libView = appState.libView === "poster" ? "list" : "poster";
  document.getElementById("btnToggleView").textContent = appState.libView === "poster" ? "📋 리스트 보기" : "🎴 포스터 보기";
  if (appState.data) renderLibrary(appState.data);
});

// 모달 이벤트
document.getElementById("btnCloseModal").addEventListener("click", () => document.getElementById("bookModal").classList.remove("open"));
document.getElementById("bookModal").addEventListener("click", e => {
  if (e.target.id === "bookModal") document.getElementById("bookModal").classList.remove("open");
});
document.querySelectorAll("#mStarPicker span").forEach(sp => {
  sp.addEventListener("click", () => {
    const v = Number(sp.dataset.v);
    appState.modalRating = appState.modalRating === v ? 0 : v;
    updateModalWidgets();
  });
});
document.getElementById("mFavBtn").addEventListener("click", () => {
  appState.modalFav = !appState.modalFav;
  updateModalWidgets();
});
document.getElementById("mSaveBtn").addEventListener("click", async () => {
  if (!appState.modalBook) return;
  const note = document.getElementById("mNote").value.trim();
  const tags = document.getElementById("mTags").value.split(",").map(s => s.trim()).filter(Boolean);
  await api("./api/book-meta", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      id: appState.modalBook.id,
      rating: appState.modalRating,
      favorite: appState.modalFav,
      note,
      tags,
    }),
  });
  document.getElementById("bookModal").classList.remove("open");
  showToast("도서 기록을 저장했습니다.");
  await loadData();
});
document.getElementById("mAddReborrow").addEventListener("click", async () => {
  if (!appState.modalBook) return;
  await api("./api/reborrow", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      account: appState.modalBook.account,
      title: appState.modalBook.title,
      memo: document.getElementById("mNote").value.trim() || "서재에서 추가",
    }),
  });
  showToast("다시 빌릴 책에 추가했습니다.");
  await loadData();
});

// 다시 빌릴 책 & 시리즈 & Import/Export
document.getElementById("btnAddReborrow").addEventListener("click", async () => {
  const account = document.getElementById("rbAccount").value;
  const title = document.getElementById("rbTitle").value.trim();
  const memo = document.getElementById("rbMemo").value.trim();
  if (!title) return showToast("도서명을 입력하세요.");
  await api("./api/reborrow", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ account, title, memo }),
  });
  document.getElementById("rbTitle").value = "";
  document.getElementById("rbMemo").value = "";
  showToast("다시 빌릴 책에 추가했습니다.");
  await loadData();
});

document.getElementById("seriesSearch").addEventListener("input", () => { if (appState.data) renderSeries(appState.data); });
document.getElementById("btnClearSearch").addEventListener("click", () => {
  document.getElementById("seriesSearch").value = "";
  if (appState.data) renderSeries(appState.data);
});
document.getElementById("seriesFilterChips").querySelectorAll(".chip").forEach(btn => {
  btn.addEventListener("click", () => {
    document.getElementById("seriesFilterChips").querySelectorAll(".chip").forEach(c => c.classList.remove("active"));
    btn.classList.add("active");
    appState.seriesFilter = btn.dataset.sf;
    if (appState.data) renderSeries(appState.data);
  });
});

document.getElementById("btnImportJson").addEventListener("click", async () => {
  const raw = document.getElementById("importArea").value.trim();
  if (!raw) return showToast("JSON 내용을 입력하세요.");
  try {
    const parsed = JSON.parse(raw);
    const res = await api("./api/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(parsed),
    });
    showToast(`가져오기 완료: 대출 ${res.counts.current_loans}, 이력 ${res.counts.history}, 재대출 ${res.counts.reborrow_list}`);
    document.getElementById("importArea").value = "";
    await loadData();
  } catch (e) { showToast("JSON 오류: " + e.message); }
});

document.getElementById("btnExportJson").addEventListener("click", () => {
  if (!appState.data) return;
  const blob = new Blob([JSON.stringify(appState.data, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `jglib-backup-${new Date().toISOString().slice(0, 10)}.json`;
  a.click();
  URL.revokeObjectURL(url);
});

loadData();
</script>
</body>
</html>
"""


def create_web_app(service: JglibAddonService) -> web.Application:
    app = web.Application()

    async def handle_index(request: web.Request) -> web.Response:
        return web.Response(text=HTML_PAGE, content_type="text/html", charset="utf-8")

    async def handle_summary(request: web.Request) -> web.Response:
        return web.json_response(service.storage.get_summary(service.due_soon_days))

    async def handle_data(request: web.Request) -> web.Response:
        return web.json_response(
            {
                "version": ADDON_VERSION,
                "mqtt_connected": service.mqtt.is_connected if service.mqtt else False,
                "sync_in_progress": service.sync_in_progress,
                "sync_status_text": service.sync_status_text,
                "next_sync_kst": service.next_sync_kst,
                "last_error": service.last_error,
                "accounts": service.configured_accounts_public(),
                "summary": service.storage.get_summary(service.due_soon_days),
                "loans": service.storage.get_enriched_loans(),
                "catalog": service.storage.get_library_catalog(),
                "reborrow_list": service.storage.state_data.get("reborrow_list", []),
                "series": service.storage.get_series_list(),
            }
        )

    async def handle_state(request: web.Request) -> web.Response:
        body: dict[str, Any] = await request.json()
        kind = str(body.get("type") or "")
        item_id = str(body.get("id") or "")
        value = bool(body.get("value", False))
        if not item_id:
            return web.json_response({"error": "id가 필요합니다."}, status=400)

        if kind == "read":
            service.storage.set_read_state(item_id, value)
        elif kind == "reborrowed":
            service.storage.set_reborrow_checked(item_id, value)
        elif kind == "series_completed":
            service.storage.set_series_completed(item_id, value)
        else:
            return web.json_response({"error": f"알 수 없는 type: {kind}"}, status=400)

        service.publish_mqtt()
        return web.json_response({"ok": True})

    async def handle_book_meta(request: web.Request) -> web.Response:
        body: dict[str, Any] = await request.json()
        book_id = str(body.get("id") or "")
        if not book_id:
            return web.json_response({"error": "id가 필요합니다."}, status=400)
        meta = service.storage.set_book_meta(
            book_id,
            rating=body.get("rating"),
            favorite=body.get("favorite"),
            note=body.get("note"),
            tags=body.get("tags"),
        )
        return web.json_response({"ok": True, "meta": meta})

    async def handle_add_reborrow(request: web.Request) -> web.Response:
        body: dict[str, Any] = await request.json()
        title = str(body.get("title") or "").strip()
        if not title:
            return web.json_response({"error": "도서명을 입력하세요."}, status=400)
        account = str(body.get("account") or "공통")
        memo = str(body.get("memo") or "")
        item = service.storage.add_reborrow_item(account, title, memo)
        service.publish_mqtt()
        return web.json_response({"ok": True, "item": item})

    async def handle_delete_reborrow(request: web.Request) -> web.Response:
        item_id = request.match_info.get("item_id", "")
        ok = service.storage.delete_reborrow_item(item_id)
        if not ok:
            return web.json_response({"error": "항목을 찾을 수 없습니다."}, status=404)
        service.publish_mqtt()
        return web.json_response({"ok": True})

    async def handle_import(request: web.Request) -> web.Response:
        try:
            body: dict[str, Any] = await request.json()
        except Exception:
            return web.json_response({"error": "올바른 JSON 형식이 아닙니다."}, status=400)
        counts = service.storage.import_json_payload(body)
        service.publish_mqtt()
        return web.json_response({"ok": True, "counts": counts})

    async def handle_sync(request: web.Request) -> web.Response:
        if service.sync_in_progress:
            return web.json_response({"error": "이미 동기화가 진행 중입니다."}, status=409)
        try:
            body: dict[str, Any] = await request.json()
        except Exception:
            body = {}
        full_history = bool(body.get("full_history", False))
        asyncio.create_task(service.run_sync(full_history=full_history))
        return web.json_response(
            {
                "ok": True,
                "message": "전체 이력 수집을 시작했습니다."
                if full_history
                else "정관도서관 동기화를 시작했습니다.",
            }
        )

    async def handle_logs(request: web.Request) -> web.Response:
        return web.json_response({"logs": service.log_handler.get_logs()})

    app.router.add_get("/", handle_index)
    app.router.add_get("/api/summary", handle_summary)
    app.router.add_get("/api/data", handle_data)
    app.router.add_post("/api/state", handle_state)
    app.router.add_post("/api/book-meta", handle_book_meta)
    app.router.add_post("/api/reborrow", handle_add_reborrow)
    app.router.add_delete("/api/reborrow/{item_id}", handle_delete_reborrow)
    app.router.add_post("/api/import", handle_import)
    app.router.add_post("/api/sync", handle_sync)
    app.router.add_get("/api/logs", handle_logs)

    return app
