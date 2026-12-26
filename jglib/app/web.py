"""정관도서관 대출관리 Ingress 웹 UI (포트 8099).

Plex 스타일 우리 가족 서재 + 교보문고 실제 표지 썸네일 & 상세 도서정보 + 시리즈 컬렉션 묶어보기.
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
<title>정관도서관 가족 서재</title>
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
  .wrap { max-width: 1140px; margin: 0 auto; padding: 16px 14px 64px; }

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
  @media (min-width: 720px) { .summary-grid { grid-template-columns: repeat(4, 1fr); } }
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

  .cards-grid { display: grid; grid-template-columns: 1fr; gap: 12px; }
  @media (min-width: 720px) { .cards-grid { grid-template-columns: repeat(2, 1fr); } }
  .card {
    background: var(--card); border: 1px solid var(--border); border-radius: 14px;
    padding: 14px 16px; box-shadow: var(--shadow); transition: opacity 0.2s;
  }
  .book-card.is-read {
    background: var(--ok-soft);
    border-color: var(--ok);
    border-left: 5px solid var(--ok);
  }
  .book-card.is-read .loan-thumb { filter: grayscale(65%); opacity: 0.7; }
  .book-card.is-read .book-title { text-decoration: line-through; color: var(--muted); }
  .read-done-badge {
    display: inline-flex; align-items: center; gap: 4px;
    padding: 3px 9px; border-radius: 999px; font-size: 0.74rem; font-weight: 800;
    background: var(--ok); color: #fff;
  }
  .lib-badge {
    display: inline-flex; align-items: center; gap: 3px;
    padding: 2px 8px; border-radius: 999px; font-size: 0.72rem; font-weight: 800;
    background: var(--card-2); color: var(--text); border: 1px solid var(--border);
  }
  .lib-badge.jglib { background: rgba(36, 92, 71, 0.14); color: var(--primary); border-color: transparent; }
  .lib-badge.jgchildlib { background: rgba(194, 109, 31, 0.16); color: var(--amber); border-color: transparent; }
  .avail-badge {
    display: inline-flex; align-items: center; padding: 3px 9px; border-radius: 999px;
    font-size: 0.76rem; font-weight: 800;
  }
  .avail-badge.yes { background: var(--ok); color: #fff; }
  .avail-badge.no { background: var(--terra-soft); color: var(--terra); }
  .search-card.already-read {
    border: 2px solid var(--ok);
    background: linear-gradient(180deg, var(--ok-soft) 0%, var(--card) 55%);
  }
  .search-card.currently-borrowed {
    border: 2px solid var(--amber);
    background: linear-gradient(180deg, var(--amber-soft) 0%, var(--card) 55%);
  }
  .read-history-banner {
    display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
    padding: 6px 10px; border-radius: 8px; margin-bottom: 9px;
    font-size: 0.79rem; font-weight: 800;
  }
  .read-history-banner.read { background: var(--ok); color: #fff; }
  .read-history-banner.borrowing { background: var(--amber); color: #fff; }
  .vol-chips { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 6px; }
  .vol-chip {
    display: inline-flex; align-items: center; gap: 4px;
    padding: 3px 8px; border-radius: 999px; font-size: 0.74rem; font-weight: 700;
    cursor: pointer; border: 1px solid var(--amber); background: var(--card); color: var(--amber);
  }
  .vol-chip:hover { background: var(--amber); color: #fff; }
  .vol-chip.skipped {
    border-color: var(--border); background: var(--card-2); color: var(--muted);
    text-decoration: line-through;
  }
  .vol-chip.skipped:hover { border-color: var(--primary); color: var(--primary); text-decoration: none; }

  .loan-body { display: flex; gap: 12px; align-items: flex-start; }
  .loan-thumb {
    width: 62px; height: 86px; border-radius: 8px; object-fit: cover; flex-shrink: 0;
    background: var(--card-2); border: 1px solid var(--border);
  }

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

  .book-title { font-size: 1rem; font-weight: 800; margin: 0 0 5px; word-break: keep-all; }
  .book-meta { font-size: 0.81rem; color: var(--muted); display: flex; flex-wrap: wrap; gap: 8px; }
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
    display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 10px;
  }
  .plex-toolbar input[type="text"] { flex: 1; min-width: 190px; }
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
  .poster-card:hover { transform: translateY(-3px); box-shadow: 0 10px 24px rgba(0,0,0,0.16); }
  .poster-card.collection-card {
    border: 2px solid var(--amber);
    box-shadow: 0 4px 0 var(--card-2), 0 7px 0 var(--border), var(--shadow);
  }
  .poster-cover {
    position: relative; aspect-ratio: 3 / 4; padding: 12px 10px 10px 14px;
    color: #fff; display: flex; flex-direction: column; justify-content: space-between;
    overflow: hidden; background-size: cover; background-position: center;
  }
  .poster-cover.has-img { padding: 8px; }
  .poster-cover img.cover-img {
    position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; z-index: 0;
  }
  .poster-cover .cover-overlay {
    position: relative; z-index: 1; display: flex; flex-direction: column;
    justify-content: space-between; height: 100%;
  }
  .poster-cover.has-img::after {
    content: ""; position: absolute; inset: 0;
    background: linear-gradient(180deg, rgba(0,0,0,0.42) 0%, rgba(0,0,0,0.04) 36%, rgba(0,0,0,0.68) 100%);
    z-index: 0;
  }
  .poster-top-row {
    display: flex; justify-content: space-between; align-items: flex-start; gap: 4px;
  }
  .poster-vol {
    background: rgba(0,0,0,0.62); color: #fff; padding: 2px 7px; border-radius: 999px;
    font-size: 0.7rem; font-weight: 800; backdrop-filter: blur(4px);
  }
  .poster-vol.col-badge { background: var(--amber); color: #fff; }
  .poster-vol.reloan-badge { background: #7c3aed; color: #fff; }
  .reloan-chip {
    display: inline-flex; align-items: center; gap: 3px;
    background: rgba(124, 58, 237, 0.13); color: #7c3aed;
    border: 1px solid rgba(124, 58, 237, 0.32);
    padding: 1px 7px; border-radius: 999px; font-size: 0.72rem; font-weight: 800;
  }
  .loan-history-box {
    background: rgba(124, 58, 237, 0.07); border: 1px solid rgba(124, 58, 237, 0.28);
    border-radius: 11px; padding: 10px 13px; margin-bottom: 12px; font-size: 0.82rem;
  }
  .lh-list { display: flex; flex-direction: column; gap: 5px; margin-top: 7px; }
  .lh-row {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    flex-wrap: wrap; background: var(--card); border: 1px solid var(--border);
    border-radius: 8px; padding: 6px 9px; font-size: 0.79rem;
  }
  .poster-title {
    font-size: 0.92rem; font-weight: 800; line-height: 1.3;
    display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden;
    text-shadow: 0 1px 6px rgba(0,0,0,0.65); word-break: keep-all;
  }
  .poster-author {
    font-size: 0.71rem; opacity: 0.92; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    text-shadow: 0 1px 4px rgba(0,0,0,0.65);
  }
  .poster-info {
    padding: 9px 10px 10px; font-size: 0.77rem; color: var(--muted);
    display: flex; flex-direction: column; gap: 4px;
  }
  .poster-meta-row {
    display: flex; justify-content: space-between; align-items: center; gap: 4px;
  }
  .stars { color: #eab308; letter-spacing: 1px; font-size: 0.82rem; }

  .lib-list-row {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    background: var(--card); border: 1px solid var(--border); border-radius: 12px;
    padding: 10px 12px; margin-bottom: 8px; cursor: pointer; box-shadow: var(--shadow);
  }
  .lib-list-row:hover { border-color: var(--primary); }
  .list-thumb {
    width: 44px; height: 62px; border-radius: 6px; object-fit: cover; flex-shrink: 0;
    background: var(--card-2); border: 1px solid var(--border);
  }

  .series-banner {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    background: var(--amber-soft); border: 1px solid var(--amber); border-radius: 12px;
    padding: 10px 14px; margin-bottom: 12px; flex-wrap: wrap;
  }

  .mini-chart {
    display: grid; grid-template-columns: repeat(12, 1fr); gap: 4px;
    align-items: end; height: 96px; padding: 8px 4px 2px;
    background: var(--card-2); border-radius: 10px; margin-top: 8px;
  }
  .mc-col { display: flex; flex-direction: column; align-items: center; justify-content: flex-end; height: 100%; }
  .mc-bar { width: 100%; max-width: 20px; border-radius: 4px 4px 0 0; background: var(--primary); min-height: 2px; }
  .mc-val { font-size: 0.66rem; color: var(--muted); margin-bottom: 2px; }
  .mc-lbl { font-size: 0.68rem; color: var(--muted); margin-top: 3px; }

  /* 모달 (Plex 상세 정보) */
  .modal-backdrop {
    position: fixed; inset: 0; background: rgba(0, 0, 0, 0.62);
    display: none; align-items: center; justify-content: center; padding: 14px; z-index: 1000;
    backdrop-filter: blur(4px);
  }
  .modal-backdrop.open { display: flex; }
  .modal {
    background: var(--card); border: 1px solid var(--border); border-radius: 16px;
    max-width: 620px; width: 100%; max-height: 92vh; overflow-y: auto;
    padding: 18px; box-shadow: 0 20px 50px rgba(0,0,0,0.48);
  }
  .modal-hero {
    display: flex; gap: 14px; align-items: flex-start; margin-bottom: 14px;
  }
  .modal-cover {
    width: 112px; min-height: 155px; border-radius: 10px; object-fit: cover; flex-shrink: 0;
    background: var(--card-2); border: 1px solid var(--border);
  }
  .kyobo-box {
    background: var(--card-2); border-radius: 11px; padding: 11px 13px; margin-bottom: 12px;
    font-size: 0.83rem;
  }
  .kyobo-tags { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 7px; }
  .k-tag {
    background: var(--card); border: 1px solid var(--border); color: var(--muted);
    padding: 2px 8px; border-radius: 999px; font-size: 0.73rem;
  }
  .kyobo-picker {
    background: var(--card-2); border: 1px solid var(--primary); border-radius: 12px;
    padding: 12px; margin-bottom: 12px; display: none;
  }
  .kyobo-picker.open { display: block; }
  .kp-list { max-height: 290px; overflow-y: auto; display: flex; flex-direction: column; gap: 8px; margin-top: 8px; }
  .kp-item {
    display: flex; gap: 10px; align-items: center; background: var(--card);
    border: 1px solid var(--border); border-radius: 10px; padding: 8px 10px;
  }
  .kp-thumb {
    width: 44px; height: 62px; border-radius: 6px; object-fit: cover; flex-shrink: 0;
    background: var(--card-2); border: 1px solid var(--border);
  }
  .star-picker { display: inline-flex; gap: 4px; font-size: 1.5rem; cursor: pointer; }
  .star-picker span { color: var(--border); }
  .star-picker span.on { color: #eab308; }

  button.btn {
    background: var(--primary); color: #fff; border: none; border-radius: 9px;
    padding: 8px 14px; font-size: 0.85rem; font-weight: 700; cursor: pointer;
    transition: opacity 0.15s;
  }
  button.btn:hover { opacity: 0.9; }
  button.btn:disabled { opacity: 0.45; cursor: not-allowed; }
  button.btn.secondary { background: var(--card-2); color: var(--text); border: 1px solid var(--border); }
  button.btn.sm { padding: 5px 10px; font-size: 0.78rem; }
  button.btn.danger { background: var(--terra-soft); color: var(--terra); }

  input[type="text"], input[type="number"], input[type="date"], select, textarea {
    background: var(--card); color: var(--text); border: 1px solid var(--border);
    border-radius: 9px; padding: 8px 10px; font-size: 0.87rem; font-family: inherit;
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
      <h1>📚 정관도서관 가족 서재 <span class="pill" id="verPill">v1.4.0</span></h1>
      <div class="brand-sub" id="updatedSub">데이터 기준일: 확인 중...</div>
    </div>
    <div class="header-actions">
      <span class="pill" id="mqttPill">MQTT 확인 중</span>
      <span class="pill" id="syncPill">대기 중</span>
      <span class="pill warn" id="kyoboPill" style="display:none;"></span>
      <button class="btn" id="btnSyncTop">🔄 데이터 업데이트</button>
      <button class="btn secondary" id="btnBackHome" title="Home Assistant 대시보드로 돌아가기">🏠 홈으로</button>
    </div>
  </header>

  <section class="summary-grid" id="summaryGrid"></section>

  <nav class="tabs">
    <button class="tab-btn active" data-tab="loans">📖 대출중</button>
    <button class="tab-btn" data-tab="search">🔍 도서 검색</button>
    <button class="tab-btn" data-tab="library">🏛️ 가족 서재</button>
    <button class="tab-btn" data-tab="series">🔎 다음 권 찾기</button>
    <button class="tab-btn" data-tab="reborrow">📌 빌릴 책</button>
    <button class="tab-btn" data-tab="sync">⚙️ 동기화 · 로그</button>
  </nav>

  <!-- 탭 1: 대출중 -->
  <section class="tab-panel active" id="tab-loans">
    <div class="filter-group">
      <div class="filter-label">읽기 · 반납 준비 상태</div>
      <div class="chips" id="readFilterChips"></div>
    </div>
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

  <!-- 탭 2: 정관 · 정관어린이도서관 대출가능 도서 검색 -->
  <section class="tab-panel" id="tab-search">
    <div class="card" style="margin-bottom:14px;">
      <div class="plex-toolbar" style="margin-bottom:6px;">
        <input type="text" id="bookSearchInput" placeholder="찾으실 도서명 입력 (예: 흔한남매 16, 두더지 미용실)" />
        <select id="bookSearchSite">
          <option value="ALL">정관 + 정관어린이 전체</option>
          <option value="jglib">🏛️ 정관도서관만</option>
          <option value="jgchildlib">🧸 정관어린이도서관만</option>
        </select>
        <label class="chk-label" style="font-size:0.82rem; background:var(--card-2); padding:6px 10px; border-radius:9px;">
          <input type="checkbox" id="bookSearchAvailOnly" /> 대출가능만
        </label>
        <button class="btn" id="btnBookSearch">🔍 검색</button>
      </div>
      <div style="font-size:0.79rem; color:var(--muted);" id="bookSearchSummary">
        정관도서관과 정관어린이도서관의 실시간 소장 위치, 자료실, 청구기호, 대출가능 여부를 한 번에 확인합니다.
      </div>
    </div>
    <div class="cards-grid" id="bookSearchGrid">
      <div class="empty" style="grid-column:1/-1;">검색할 책 제목을 입력하고 [🔍 검색]을 누르세요.</div>
    </div>
  </section>

  <!-- 탭 2: 우리 가족 서재 (Plex 스타일) -->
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

    <div id="activeSeriesBanner" style="display:none;" class="series-banner">
      <div>
        <strong id="activeSeriesTitle" style="font-size:1rem;">시리즈</strong>
        <div id="activeSeriesSub" style="font-size:0.82rem; color:var(--muted);"></div>
      </div>
      <button class="btn secondary sm" id="btnExitSeries">← 전체 서재로 돌아가기</button>
    </div>

    <div class="plex-toolbar">
      <input type="text" id="libSearch" placeholder="도서명, 시리즈, 저자, 출판사, 해시태그, 메모, 날짜 검색..." />
      <select id="libAccountFilter"><option value="ALL">전체 가족</option></select>
      <select id="libYearFilter"><option value="ALL">전체 연도</option></select>
      <select id="libStatusFilter">
        <option value="ALL">전체 상태</option>
        <option value="reloan">🔁 재대출한 책만</option>
        <option value="series_only">📚 시리즈물만</option>
        <option value="favorite">❤️ 즐겨찾기</option>
        <option value="rated">★ 별점 있음</option>
        <option value="current">📖 대출중</option>
        <option value="returned">✅ 반납완료</option>
      </select>
      <select id="libSort">
        <option value="related_recent">✨ 최신·연관순</option>
        <option value="date_desc">최신 대출순</option>
        <option value="date_asc">오래된 순</option>
        <option value="reloan_desc">재대출 많은 순</option>
        <option value="rating_desc">별점 높은 순</option>
        <option value="title_asc">가나다순</option>
        <option value="series_asc">시리즈별</option>
      </select>
      <label class="chk-label" style="font-size:0.82rem; background:var(--card); padding:6px 10px; border-radius:9px; border:1px solid var(--border);">
        <input type="checkbox" id="chkGroupSeries" checked /> 시리즈 묶어보기
      </label>
      <button class="btn secondary sm" id="btnToggleView">📋 리스트</button>
    </div>

    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
      <div style="font-size:0.81rem; color:var(--muted);" id="libResultCount"></div>
      <button class="btn secondary sm" id="btnOpenBulkSeries" style="display:none;">📚 검색 결과 시리즈로 묶기</button>
    </div>
    <div id="bulkSeriesBar" class="series-banner" style="display:none; background:var(--primary-soft); border-color:var(--primary);">
      <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap; flex:1;">
        <strong style="font-size:0.86rem;" id="bulkSeriesLabel">📚 검색 결과 일괄 시리즈 묶기</strong>
        <input type="text" id="bulkSeriesInput" style="min-width:160px; flex:1; max-width:260px;" placeholder="시리즈명 입력 (예: Maisy)" />
      </div>
      <div style="display:flex; gap:6px; flex-wrap:wrap;">
        <button class="btn sm" id="btnApplyBulkSeries">✅ 묶기</button>
        <button class="btn secondary sm" id="btnClearBulkSeries">🔓 해제</button>
        <button class="btn secondary sm" id="btnCancelBulkSeries">취소</button>
      </div>
    </div>
    <div id="libraryContainer"></div>
  </section>

  <!-- 탭 3: 다음 권 찾기 (시리즈 현황) -->
  <section class="tab-panel" id="tab-series">
    <div class="search-bar">
      <input type="text" id="seriesSearch" placeholder="시리즈명, 연관 테마(예: 타키 포오, 쿠키런), 권수 검색" />
      <select id="seriesSort" style="min-width:128px;">
        <option value="related_recent">✨ 최신·연관순</option>
        <option value="date_desc">최신 대출순</option>
        <option value="count_desc">읽은 권수순</option>
        <option value="title_asc">가나다순</option>
      </select>
      <select id="seriesPeriod" style="min-width:104px;">
        <option value="ALL">전체 기간</option>
        <option value="1y">최근 1년</option>
        <option value="6m">최근 6개월</option>
      </select>
      <button class="btn secondary" id="btnClearSearch">지우기</button>
    </div>
    <div class="chips" id="seriesFilterChips" style="margin-bottom:14px;">
      <button class="chip active" data-sf="remaining">남은 권 있는 시리즈</button>
      <button class="chip" data-sf="all">전체</button>
      <button class="chip" data-sf="completed">완독 시리즈</button>
    </div>
    <div class="cards-grid" id="seriesGrid"></div>
  </section>

  <!-- 탭 4: 빌릴 책 -->
  <section class="tab-panel" id="tab-reborrow">
    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
      <div style="font-size:0.84rem; color:var(--muted);">
        도서 검색에서 추가한 책의 소장 도서관·자료실·청구기호를 그대로 보관합니다. 도서관 방문 전 대출가능 여부만 바로 갱신하세요.
      </div>
      <button class="btn secondary sm" id="btnRefreshAllReborrow">🔄 전체 대출가능 갱신</button>
    </div>
    <div class="form-row">
      <select id="rbAccount" style="min-width:95px;"></select>
      <input type="text" id="rbTitle" placeholder="직접 추가할 빌릴 도서명 입력" style="flex:2; min-width:180px;" />
      <input type="text" id="rbMemo" placeholder="메모 (예: 반납일 만료로 3장 남음)" style="flex:1.5; min-width:150px;" />
      <button class="btn" id="btnAddReborrow">+ 추가</button>
    </div>
    <div class="cards-grid" id="reborrowList"></div>
  </section>

  <!-- 탭 5: 동기화 · 로그 -->
  <section class="tab-panel" id="tab-sync">
    <div class="card" style="margin-bottom:14px;">
      <h2 style="margin:0 0 10px; font-size:1rem;">동기화 · 교보문고 표지 수집</h2>
      <div style="display:flex; flex-wrap:wrap; gap:8px; margin-bottom:10px;">
        <button class="btn" id="btnSyncNow">지금 동기화 (대출중 + 신규 이력)</button>
        <button class="btn secondary" id="btnSyncFull">📚 전체 연도 대출이력 수집</button>
        <button class="btn secondary" id="btnKyoboEnrich">🖼️ 교보문고 표지·도서정보 채우기</button>
        <button class="btn secondary" id="btnKyoboFixMismatches">🔧 불일치 표지 자동 재검색</button>
        <button class="btn secondary" id="btnExportJson">JSON 백업</button>
      </div>
      <div style="display:flex; flex-wrap:wrap; gap:8px; align-items:center; padding:10px 12px; background:var(--card-2); border-radius:10px; margin-bottom:12px;">
        <strong style="font-size:0.84rem;">📅 기간 지정 대출이력 수집:</strong>
        <input type="date" id="syncStartDate" />
        <span style="color:var(--muted);">~</span>
        <input type="date" id="syncEndDate" />
        <button class="btn sm" id="btnSyncRange">지정 기간 수집</button>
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

<!-- Plex 스타일 도서 상세 모달 -->
<div class="modal-backdrop" id="bookModal">
  <div class="modal">
    <div class="modal-hero">
      <img id="mCoverImg" class="modal-cover" style="display:none;" alt="표지" />
      <div style="flex:1; min-width:0;">
        <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:6px;">
          <span class="acc-badge" id="mAccBadge">가족</span>
          <button class="btn secondary sm" id="btnCloseModal">✕</button>
        </div>
        <h2 id="mTitle" style="margin:6px 0 3px; font-size:1.12rem; word-break:keep-all;">도서명</h2>
        <div id="mSubtitle" style="font-size:0.84rem; color:var(--primary); font-weight:700; margin-bottom:4px;"></div>
        <div id="mSub" style="font-size:0.8rem; color:var(--muted);"></div>
      </div>
    </div>

    <!-- 재대출 이력 박스 -->
    <div class="loan-history-box" id="mLoanHistoryBox" style="display:none;"></div>

    <!-- 교보문고 상세 정보 박스 -->
    <div class="kyobo-box" id="mKyoboBox"></div>

    <!-- 교보문고 검색 후보 선택기 -->
    <div class="kyobo-picker" id="mKyoboPicker">
      <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; margin-bottom:6px; flex-wrap:wrap;">
        <strong style="font-size:0.86rem;">🔎 교보문고 검색 결과에서 정확한 책 선택</strong>
        <div style="display:flex; gap:6px;">
          <button class="btn secondary sm" id="btnKpNoCover">🎨 이미지 없음(제목 커버)</button>
          <button class="btn secondary sm" id="btnClosePicker">닫기</button>
        </div>
      </div>
      <div style="display:flex; gap:6px;">
        <input type="text" id="kpQuery" style="flex:1;" placeholder="검색어 수정 (예: 도서명 또는 저자 추가)" />
        <button class="btn sm" id="btnKpSearch">검색</button>
      </div>
      <div class="kp-list" id="kpList"></div>
    </div>

    <!-- 시리즈 컬렉션 관리 -->
    <div style="display:flex; gap:8px; flex-wrap:wrap; margin-bottom:12px; align-items:center;">
      <div style="flex:2; min-width:160px;">
        <label style="display:block; font-size:0.76rem; color:var(--muted); font-weight:700; margin-bottom:3px;">📚 시리즈 컬렉션 지정/수정</label>
        <input type="text" id="mSeriesInput" style="width:100%;" placeholder="시리즈명 (예: 흔한남매, 노는날 그림책)" />
      </div>
      <div style="width:86px;">
        <label style="display:block; font-size:0.76rem; color:var(--muted); font-weight:700; margin-bottom:3px;">권수</label>
        <input type="number" id="mVolumeInput" min="1" max="300" style="width:100%;" placeholder="권" />
      </div>
    </div>

    <!-- 가족 별점 & 즐겨찾기 -->
    <div style="display:flex; align-items:center; justify-content:space-between; gap:10px; padding:10px 12px; background:var(--card-2); border-radius:10px; margin-bottom:12px;">
      <div>
        <div style="font-size:0.76rem; color:var(--muted); margin-bottom:2px;">우리 가족 별점</div>
        <div class="star-picker" id="mStarPicker">
          <span data-v="1">★</span><span data-v="2">★</span><span data-v="3">★</span><span data-v="4">★</span><span data-v="5">★</span>
        </div>
      </div>
      <button class="btn secondary" id="mFavBtn">🤍 즐겨찾기</button>
    </div>

    <div style="margin-bottom:10px;">
      <label style="display:block; font-size:0.78rem; color:var(--muted); font-weight:700; margin-bottom:4px;">📝 가족 한줄평 / 독후감 메모</label>
      <textarea id="mNote" rows="2" style="width:100%;" placeholder="아이 반응, 인상 깊었던 내용, 다시 읽고 싶은 이유 등"></textarea>
    </div>

    <div style="margin-bottom:14px;">
      <label style="display:block; font-size:0.78rem; color:var(--muted); font-weight:700; margin-bottom:4px;">🏷️ 우리 가족 태그 (쉼표로 구분)</label>
      <input type="text" id="mTags" style="width:100%;" placeholder="예: 잠자리독서, 과학, 인생책" />
    </div>

    <div style="display:flex; justify-content:space-between; gap:8px; flex-wrap:wrap;">
      <div style="display:flex; gap:6px; flex-wrap:wrap;">
        <button class="btn secondary sm" id="mKyoboRefresh">🔄 교보 정보 재검색</button>
        <button class="btn secondary sm" id="mNoCoverBtn">🎨 이미지 없음</button>
        <button class="btn secondary sm" id="mSearchBook">🔍 도서 검색</button>
      </div>
      <button class="btn" id="mSaveBtn">💾 저장</button>
    </div>
  </div>
</div>

<div class="toast" id="toast"></div>

<script>
const COVER_PALETTES = [
  ["#245c47", "#14382b"], ["#7c3a2d", "#4a1f17"], ["#2c4a6e", "#1a2d45"], ["#8c5a1b", "#59360c"],
  ["#5a3b69", "#362040"], ["#2b6068", "#183b40"], ["#6e473b", "#422820"], ["#3b593f", "#223825"],
];

const appState = {
  data: null,
  readFilter: "ALL", // ALL | unread | read
  accFilter: "ALL",
  dueFilter: "ALL",
  seriesFilter: "remaining",
  libView: "poster",
  activeSeries: null,
  statYear: null,
  modalBook: null,
  modalRating: 0,
  modalFav: false,
  searchResults: [],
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
function renderStars(n) { return n ? ("★".repeat(n) + "☆".repeat(5 - n)) : ""; }

async function loadData() {
  try {
    const d = await api("./api/data");
    const wasBusy = appState.data?.sync_in_progress || appState.data?.kyobo_in_progress;
    appState.data = d;

    document.getElementById("verPill").textContent = "v" + d.version;
    document.getElementById("updatedSub").textContent =
      `데이터 기준: ${d.summary.last_updated_kst || "미수집"} · 표지 캐시 ${d.kyobo_cached_count || 0}권 · 다음 동기화: ${d.next_sync_kst || "-"}`;

    const mqttEl = document.getElementById("mqttPill");
    mqttEl.textContent = d.mqtt_connected ? "MQTT 연결됨" : "MQTT 미연결";
    mqttEl.className = "pill " + (d.mqtt_connected ? "ok" : "err");

    const syncEl = document.getElementById("syncPill");
    syncEl.textContent = d.sync_in_progress ? d.sync_status_text : "대기 중";
    syncEl.className = "pill " + (d.sync_in_progress ? "warn" : "ok");

    const kEl = document.getElementById("kyoboPill");
    if (d.kyobo_in_progress) {
      kEl.style.display = "inline-flex";
      kEl.textContent = "🖼️ " + (d.kyobo_status_text || "표지 수집 중...");
    } else {
      kEl.style.display = "none";
    }

    ["btnSyncTop", "btnSyncNow", "btnSyncFull", "btnSyncRange"].forEach(id => {
      const b = document.getElementById(id);
      if (b) b.disabled = d.sync_in_progress;
    });
    const kb = document.getElementById("btnKyoboEnrich");
    if (kb) kb.disabled = d.kyobo_in_progress;

    renderSummary(d);
    renderLoanFilters(d);
    renderLoans(d);
    renderLibraryControls(d);
    renderLibrary(d);
    renderReborrow(d);
    renderSeries(d);
    renderSyncTab(d);

    const isBusy = d.sync_in_progress || d.kyobo_in_progress;
    schedulePoll(isBusy ? 2500 : 30000);
    if (wasBusy && !isBusy) await loadLogs();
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
      <div class="kpi-lbl">가족 서재 (누적)</div>
      <div class="kpi-val">${d.catalog?.total_books ?? s.history_total_count}권</div>
      <div class="kpi-sub">시리즈 ${s.series_count}종 · 표지 ${d.kyobo_cached_count || 0}권</div>
    </div>
    <div class="kpi">
      <div class="kpi-lbl">반납 임박 (D-${s.due_soon_days} 이내)</div>
      <div class="kpi-val ${dueCls}">${s.due_soon_count}권</div>
      <div class="kpi-sub">연체 ${s.overdue_count}권 포함</div>
    </div>
    <div class="kpi">
      <div class="kpi-lbl">빌릴 책</div>
      <div class="kpi-val ${s.reborrow_pending_count > 0 ? "warn" : ""}">${s.reborrow_pending_count}권</div>
      <div class="kpi-sub">전체 등록 ${s.reborrow_total_count}권</div>
    </div>
  `;
}

function renderLoanFilters(d) {
  const unreadCnt = d.loans.filter(b => !b.read).length;
  const readCnt = d.loans.filter(b => b.read).length;
  const rfEl = document.getElementById("readFilterChips");
  rfEl.innerHTML = [
    ["ALL", `전체 (${d.loans.length})`],
    ["unread", `📖 읽어야 할 책 (${unreadCnt})`],
    ["read", `✅ 다 읽음 · 반납 준비 (${readCnt})`],
  ].map(([k, lbl]) =>
    `<button class="chip ${appState.readFilter === k ? "active" : ""}" data-rf="${k}">${lbl}</button>`
  ).join("");
  rfEl.querySelectorAll(".chip").forEach(btn => {
    btn.addEventListener("click", () => {
      appState.readFilter = btn.dataset.rf;
      renderLoanFilters(appState.data);
      renderLoans(appState.data);
    });
  });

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
    if (appState.readFilter === "unread" && b.read) return false;
    if (appState.readFilter === "read" && !b.read) return false;
    if (appState.accFilter !== "ALL" && b.account !== appState.accFilter) return false;
    if (appState.dueFilter !== "ALL" && (b.due_date || "미정") !== appState.dueFilter) return false;
    return true;
  });
  filtered.sort((a, b) => Number(a.read) - Number(b.read) || (a.d_day ?? 9999) - (b.d_day ?? 9999));

  if (filtered.length === 0) {
    grid.innerHTML = '<div class="empty" style="grid-column:1/-1;">표시할 대출중인 도서가 없습니다.</div>';
    return;
  }
  grid.innerHTML = filtered.map(b => {
    const isChildLib = (b.library || "").includes("어린이");
    return `
    <div class="card book-card ${b.read ? "is-read" : ""}">
      <div class="card-top">
        <div style="display:flex; gap:5px; align-items:center; flex-wrap:wrap;">
          <span class="acc-badge" style="background:${getAccountColor(b.account)};">${esc(b.account)}</span>
          <span class="lib-badge ${isChildLib ? "jgchildlib" : "jglib"}">${isChildLib ? "🧸" : "🏛️"} ${esc(b.library || "정관도서관")}</span>
        </div>
        <div style="display:flex; gap:5px; align-items:center;">
          ${b.read ? '<span class="read-done-badge">✅ 반납 준비</span>' : renderDdayBadge(b.d_day)}
        </div>
      </div>
      <div class="loan-body">
        ${b.cover_url ? `<img class="loan-thumb" src="${esc(b.cover_url)}" loading="lazy" alt="표지" />` : ""}
        <div style="flex:1; min-width:0;">
          <div class="book-title">${esc(b.title)}</div>
          <div class="book-meta">
            <span>📅 대출 ${esc(b.loan_date || "-")}</span>
            <span>⏰ 반납 ${esc(b.due_date || "-")}</span>
            ${b.series ? `<span>📚 ${esc(b.series)} ${b.volume ? b.volume + "권" : ""}</span>` : ""}
          </div>
        </div>
      </div>
      <div class="card-foot">
        <label class="chk-label" style="${b.read ? "color:var(--ok);" : ""}">
          <input type="checkbox" class="read-chk" data-id="${esc(b.id)}" ${b.read ? "checked" : ""} />
          ${b.read ? "다 읽음 (반납 수거 가능)" : "다 읽음 표시"}
        </label>
        <button class="btn secondary sm add-rb-btn" data-acc="${esc(b.account)}" data-title="${esc(b.title)}" data-lib="${esc(b.library || '')}" data-cover="${esc(b.cover_url || '')}">
          📌 빌릴 책에 추가
        </button>
      </div>
    </div>
  `;
  }).join("");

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
        body: JSON.stringify({
          account: btn.dataset.acc,
          title: btn.dataset.title,
          memo: "미독 반납 예정",
          book_info: {
            location: btn.dataset.lib || "",
            cover_url: btn.dataset.cover || "",
          },
        }),
      });
      showToast("빌릴 책 목록에 추가했습니다.");
      await loadData();
    });
  });
}

/* === Plex 스타일 우리 가족 서재 (표지 + 시리즈 컬렉션) === */
function renderLibraryControls(d) {
  const cat = d.catalog || { years: [], member_counts: {}, monthly_counts: {}, books: [] };
  document.getElementById("memberStatBadges").innerHTML = Object.entries(cat.member_counts || {}).map(([name, cnt]) =>
    `<span class="acc-badge" style="background:${getAccountColor(name)};">${esc(name)} ${cnt}권</span>`
  ).join("");

  const sy = document.getElementById("statYearSelect");
  const years = cat.years.length ? cat.years : [String(new Date().getFullYear())];
  if (!appState.statYear || !years.includes(appState.statYear)) appState.statYear = years[0];
  sy.innerHTML = years.map(y => `<option value="${y}" ${y === appState.statYear ? "selected" : ""}>${y}년</option>`).join("");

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

function renderBookPosterCard(b) {
  const hasImg = !!b.cover_url;
  const k = b.kyobo || {};
  const reloanCount = b.loan_count || 1;
  return `
    <div class="poster-card" data-bid="${esc(b.id)}">
      <div class="poster-cover ${hasImg ? "has-img" : ""}" style="${hasImg ? "" : "background:" + coverGradient(b) + ";"}">
        ${hasImg ? `<img class="cover-img" src="${esc(b.cover_url)}" loading="lazy" alt="${esc(b.title)}" />` : ""}
        <div class="cover-overlay">
          <div class="poster-top-row">
            <span class="acc-badge" style="background:${getAccountColor(b.account)};">${esc(b.account)}</span>
            <span style="display:flex; gap:3px; align-items:center; flex-wrap:wrap; justify-content:flex-end;">
              ${b.favorite ? "<span>❤️</span>" : ""}
              ${reloanCount > 1 ? `<span class="poster-vol reloan-badge" title="재대출 도서">🔁 ${reloanCount}회</span>` : ""}
              ${b.volume ? `<span class="poster-vol">${b.volume}권</span>` : ""}
            </span>
          </div>
          <div>
            <div class="poster-title">${esc(b.title)}</div>
            ${b.author ? `<div class="poster-author">${esc(b.author)}</div>` : ""}
          </div>
        </div>
      </div>
      <div class="poster-info">
        <div class="poster-meta-row">
          <span>📅 ${esc(b.loan_date || "-")}</span>
          <span class="stars">${renderStars(b.rating)}</span>
        </div>
        ${reloanCount > 1 ? `<div><span class="reloan-chip">🔁 재대출 ${reloanCount}회</span>${b.first_loan_date && b.first_loan_date !== b.loan_date ? ` <span style="font-size:0.71rem;">최초 ${esc(b.first_loan_date)}</span>` : ""}</div>` : ""}
        ${k.kyobo_rating ? `<div style="font-size:0.73rem;">🍀 ${esc(k.kyobo_rating)} ${esc(k.review_count || "")} ${esc(k.emotion || "")}</div>` : ""}
        ${b.note ? `<div style="white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">📝 ${esc(b.note)}</div>` : ""}
      </div>
    </div>
  `;
}

function renderSeriesCollectionCard(col) {
  const hasImg = !!col.cover_url;
  const sInfo = (appState.data?.series || []).find(s => s.series_name === col.series_name);
  return `
    <div class="poster-card collection-card" data-col="${esc(col.series_name)}">
      <div class="poster-cover ${hasImg ? "has-img" : ""}" style="${hasImg ? "" : "background:" + coverGradient({ series: col.series_name }) + ";"}">
        ${hasImg ? `<img class="cover-img" src="${esc(col.cover_url)}" loading="lazy" alt="${esc(col.series_name)}" />` : ""}
        <div class="cover-overlay">
          <div class="poster-top-row">
            <span class="poster-vol col-badge">📚 시리즈 · ${col.books.length}권</span>
            ${col.franchise ? `<span class="poster-vol" style="background:rgba(37,99,235,0.85);">🔗 ${esc(col.franchise)}</span>` : ""}
          </div>
          <div>
            <div class="poster-title">${esc(col.series_name)}</div>
            <div class="poster-author">${esc(col.accounts.join(" · "))}</div>
          </div>
        </div>
      </div>
      <div class="poster-info">
        <div class="poster-meta-row">
          <span>📅 ${esc(col.latest_date || "-")}</span>
          <span style="color:var(--amber); font-weight:700;">${sInfo ? esc(sInfo.next_recommended_text) : "컬렉션 보기 →"}</span>
        </div>
        ${sInfo ? `<div style="white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">📖 ${esc(sInfo.read_range)}</div>` : ""}
      </div>
    </div>
  `;
}

function renderLibrary(d) {
  const cat = d.catalog || { books: [] };
  const q = (document.getElementById("libSearch").value || "").trim().toLowerCase();
  const acc = document.getElementById("libAccountFilter").value;
  const yr = document.getElementById("libYearFilter").value;
  const st = document.getElementById("libStatusFilter").value;
  const sort = document.getElementById("libSort").value;
  const groupSeries = document.getElementById("chkGroupSeries").checked && !appState.activeSeries;

  // 시리즈 컬렉션 드릴다운 배너
  const banner = document.getElementById("activeSeriesBanner");
  if (appState.activeSeries) {
    banner.style.display = "flex";
    const sInfo = (d.series || []).find(s => s.series_name === appState.activeSeries);
    document.getElementById("activeSeriesTitle").textContent = `📚 시리즈 컬렉션: ${appState.activeSeries}`;
    const colCountNow = (cat.books || []).filter(b => b.series === appState.activeSeries).length;
    document.getElementById("activeSeriesSub").textContent = sInfo
      ? `총 ${sInfo.total_read}권 (${sInfo.read_range}) · 추천 다음 권: ${sInfo.next_recommended_text}`
      : `총 ${colCountNow}권 (무번호 시리즈 컬렉션)`;
  } else {
    banner.style.display = "none";
  }

  let books = (cat.books || []).filter(b => {
    if (appState.activeSeries && b.series !== appState.activeSeries) return false;
    if (acc !== "ALL" && b.account !== acc && !(b.accounts || []).includes(acc)) return false;
    if (yr !== "ALL" && !(b.loan_date || "").startsWith(yr) && !(b.loan_history || []).some(h => (h.loan_date || "").startsWith(yr))) return false;
    if (st === "reloan" && !((b.loan_count || 1) > 1)) return false;
    if (st === "series_only" && !b.series) return false;
    if (st === "favorite" && !b.favorite) return false;
    if (st === "rated" && !b.rating) return false;
    if (st === "current" && !b.is_current) return false;
    if (st === "returned" && b.is_current) return false;
    if (q) {
      const k = b.kyobo || {};
      const hay = [
        b.title, b.series, b.franchise, b.author, b.publisher, b.account, ...(b.accounts || []),
        b.loan_date, ...(b.loan_history || []).map(h => h.loan_date || ""), b.note,
        k.subtitle, k.series_info, ...(b.tags || []), ...(k.kyobo_tags || []),
      ].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  if (appState.activeSeries) {
    books.sort((a,b) => (a.volume || 999) - (b.volume || 999) || (b.loan_date || "").localeCompare(a.loan_date || ""));
  } else if (sort === "related_recent") {
    books.sort((a,b) =>
      (b.related_sort_date || b.loan_date || "").localeCompare(a.related_sort_date || a.loan_date || "")
      || (b.franchise || "").localeCompare(a.franchise || "", "ko")
      || (b.loan_date || "").localeCompare(a.loan_date || "")
    );
  } else if (sort === "date_desc") books.sort((a,b) => (b.loan_date || "").localeCompare(a.loan_date || ""));
  else if (sort === "date_asc") books.sort((a,b) => (a.loan_date || "").localeCompare(b.loan_date || ""));
  else if (sort === "reloan_desc") books.sort((a,b) => ((b.loan_count || 1) - (a.loan_count || 1)) || (b.loan_date || "").localeCompare(a.loan_date || ""));
  else if (sort === "rating_desc") books.sort((a,b) => (b.rating - a.rating) || (b.loan_date || "").localeCompare(a.loan_date || ""));
  else if (sort === "title_asc") books.sort((a,b) => a.title.localeCompare(b.title, "ko"));
  else if (sort === "series_asc") books.sort((a,b) => (a.series || "ㅎ" + a.title).localeCompare(b.series || "ㅎ" + b.title, "ko") || (a.volume || 0) - (b.volume || 0));

  appState.lastFilteredBooks = books;
  const bulkBtn = document.getElementById("btnOpenBulkSeries");
  if (q && books.length >= 2 && !appState.activeSeries) {
    bulkBtn.style.display = "inline-flex";
    bulkBtn.textContent = `📚 검색 결과 ${books.length}권 시리즈로 묶기`;
  } else {
    bulkBtn.style.display = "none";
    document.getElementById("bulkSeriesBar").style.display = "none";
  }

  const container = document.getElementById("libraryContainer");
  if (books.length === 0) {
    document.getElementById("libResultCount").textContent = "검색 결과 0권";
    container.innerHTML = '<div class="empty">조건에 맞는 책이 없습니다.</div>';
    return;
  }

  // Plex 스타일 시리즈 묶어보기 (2권 이상인 시리즈를 컬렉션 카드로 그룹핑)
  if (groupSeries && appState.libView === "poster") {
    const seriesMap = new Map();
    books.forEach(b => {
      if (b.series) {
        if (!seriesMap.has(b.series)) seriesMap.set(b.series, []);
        seriesMap.get(b.series).push(b);
      }
    });

    const cardsHtml = [];
    const emittedSeries = new Set();
    let colCount = 0;

    for (const b of books) {
      if (b.series && seriesMap.get(b.series).length >= 2) {
        if (emittedSeries.has(b.series)) continue;
        emittedSeries.add(b.series);
        const sBooks = seriesMap.get(b.series);
        const cov = sBooks.find(x => x.cover_url)?.cover_url || "";
        const accs = [...new Set(sBooks.map(x => x.account))];
        const latest = sBooks.map(x => x.loan_date || "").sort().reverse()[0];
        const franchise = sBooks.find(x => x.franchise)?.franchise || "";
        colCount++;
        cardsHtml.push(renderSeriesCollectionCard({
          series_name: b.series,
          books: sBooks,
          cover_url: cov,
          accounts: accs,
          latest_date: latest,
          franchise,
        }));
      } else {
        cardsHtml.push(renderBookPosterCard(b));
      }
    }

    const dedupNote = cat.total_loans_count && cat.total_loans_count > cat.books.length
      ? ` · 중복제거(누적 대출 ${cat.total_loans_count}회 · 재대출 ${cat.reloan_books_count || 0}권)`
      : "";
    document.getElementById("libResultCount").textContent =
      `총 ${books.length}권 (시리즈 컬렉션 ${colCount}종 묶음${dedupNote}) · 컬렉션 또는 책을 클릭해 상세 정보를 확인하세요.`;
    container.innerHTML = `<div class="poster-grid">${cardsHtml.join("")}</div>`;
  } else if (appState.libView === "poster") {
    const dedupNote = cat.total_loans_count && cat.total_loans_count > cat.books.length
      ? ` · 누적 대출 ${cat.total_loans_count}회 · 재대출 ${cat.reloan_books_count || 0}권`
      : "";
    document.getElementById("libResultCount").textContent =
      `검색 결과 ${books.length}권 (서재 ${cat.books.length}권${dedupNote}) · 카드를 클릭하면 재대출 이력·교보문고 정보·별점·메모·시리즈를 관리할 수 있습니다.`;
    container.innerHTML = `<div class="poster-grid">${books.map(renderBookPosterCard).join("")}</div>`;
  } else {
    const dedupNote = cat.total_loans_count && cat.total_loans_count > cat.books.length
      ? ` · 누적 대출 ${cat.total_loans_count}회 · 재대출 ${cat.reloan_books_count || 0}권`
      : "";
    document.getElementById("libResultCount").textContent = `검색 결과 ${books.length}권 (서재 ${cat.books.length}권${dedupNote})`;
    container.innerHTML = books.map(b => {
      const reloanCount = b.loan_count || 1;
      const reloanDates = reloanCount > 1
        ? (b.loan_history || []).map(h => h.loan_date).filter(Boolean).join(", ")
        : "";
      return `
      <div class="lib-list-row" data-bid="${esc(b.id)}">
        ${b.cover_url ? `<img class="list-thumb" src="${esc(b.cover_url)}" loading="lazy" alt="표지" />` : ""}
        <div style="flex:1; min-width:0;">
          <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap; margin-bottom:3px;">
            <span class="acc-badge" style="background:${getAccountColor(b.account)};">${esc(b.account)}</span>
            ${reloanCount > 1 ? `<span class="reloan-chip">🔁 재대출 ${reloanCount}회</span>` : ""}
            ${b.series ? `<span class="tag-chip">📚 ${esc(b.series)}${b.volume ? " " + b.volume + "권" : ""}</span>` : ""}
            ${b.is_current ? '<span class="pill warn" style="padding:1px 7px; font-size:0.7rem;">대출중</span>' : ""}
            ${b.favorite ? "<span>❤️</span>" : ""}
            <strong style="font-size:0.94rem;">${esc(b.title)}</strong>
          </div>
          <div style="font-size:0.8rem; color:var(--muted);">
            📅 대출 ${esc(b.loan_date || "-")} ${b.return_date ? `· 반납 ${esc(b.return_date)}` : ""}
            ${reloanDates ? `· 🔁 이력(${esc(reloanDates)})` : ""}
            ${b.author ? `· ${esc(b.author)}` : ""}
            ${b.note ? `· 📝 ${esc(b.note)}` : ""}
          </div>
        </div>
        <div class="stars" style="white-space:nowrap;">${renderStars(b.rating)}</div>
      </div>
    `;
    }).join("");
  }

  container.querySelectorAll("[data-bid]").forEach(el => {
    el.addEventListener("click", () => {
      const book = (appState.data?.catalog?.books || []).find(x => x.id === el.dataset.bid);
      if (book) openBookModal(book);
    });
  });
  container.querySelectorAll("[data-col]").forEach(el => {
    el.addEventListener("click", () => {
      appState.activeSeries = el.dataset.col;
      renderLibrary(appState.data);
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
  });
}

function openBookModal(book) {
  appState.modalBook = book;
  appState.modalRating = book.rating || 0;
  appState.modalFav = !!book.favorite;

  const k = book.kyobo || {};
  const img = document.getElementById("mCoverImg");
  if (book.cover_url) {
    img.src = book.cover_url;
    img.style.display = "block";
  } else {
    img.style.display = "none";
  }

  const badge = document.getElementById("mAccBadge");
  badge.textContent = book.account;
  badge.style.background = getAccountColor(book.account);
  document.getElementById("mTitle").textContent = book.title;
  document.getElementById("mSubtitle").textContent = [k.subtitle, k.series_info].filter(Boolean).join(" · ");
  document.getElementById("mSub").textContent = [
    book.loan_date ? `대출일: ${book.loan_date}` : "",
    book.return_date ? `반납일: ${book.return_date}` : (book.is_current ? "현재 대출중" : ""),
    book.library ? `소장: ${book.library}` : "",
  ].filter(Boolean).join(" · ");

  const lhBox = document.getElementById("mLoanHistoryBox");
  const lh = book.loan_history || [];
  if (lh.length > 1) {
    lhBox.style.display = "block";
    const totalN = lh.length;
    lhBox.innerHTML = `
      <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap;">
        <strong style="color:#7c3aed;">🔁 재대출 도서 (총 ${totalN}회 대출)</strong>
        <span style="font-size:0.76rem; color:var(--muted);">최초 ${esc(book.first_loan_date || "-")} ~ 최근 ${esc(book.loan_date || "-")}</span>
      </div>
      <div class="lh-list">
        ${lh.map((h, idx) => {
          const round = totalN - idx;
          const period = h.is_current
            ? `${esc(h.loan_date || "-")} ~ <strong style="color:var(--amber);">현재 대출중${h.due_date ? " (반납 " + esc(h.due_date) + ")" : ""}</strong>`
            : `${esc(h.loan_date || "-")}${h.return_date ? " ~ " + esc(h.return_date) : ""}`;
          return `
            <div class="lh-row">
              <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap;">
                <span class="reloan-chip">${round}회차${idx === 0 ? " · 최근" : ""}</span>
                <span class="acc-badge" style="background:${getAccountColor(h.account)};">${esc(h.account)}</span>
                <span>📅 ${period}</span>
              </div>
              <span style="font-size:0.74rem; color:var(--muted);">${esc(h.library || "정관도서관")}</span>
            </div>
          `;
        }).join("")}
      </div>
    `;
  } else {
    lhBox.style.display = "none";
    lhBox.innerHTML = "";
  }

  const kBox = document.getElementById("mKyoboBox");
  if (k && k.found) {
    kBox.innerHTML = `
      <div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:6px; flex-wrap:wrap;">
        <strong>📖 교보문고 도서 정보</strong>
        ${k.detail_url ? `<a href="${esc(k.detail_url)}" target="_blank" rel="noopener" style="color:var(--primary); font-weight:700; text-decoration:none; font-size:0.8rem;">교보문고에서 보기 ↗</a>` : ""}
      </div>
      ${k.authors ? `<div><strong>저자/참여:</strong> ${esc(k.authors)}</div>` : ""}
      ${(k.publisher || k.publish_date) ? `<div><strong>출판:</strong> ${esc([k.publisher, k.publish_date].filter(Boolean).join(" · "))}</div>` : ""}
      ${k.sale_price ? `<div><strong>가격:</strong> ${esc(k.sale_price)} ${k.orig_price ? `<span style="text-decoration:line-through; color:var(--muted);">${esc(k.orig_price)}</span>` : ""}</div>` : ""}
      ${k.kyobo_rating ? `<div><strong>교보 평점:</strong> 🍀 ${esc(k.kyobo_rating)} ${esc(k.review_count || "")} ${k.emotion ? `/ ${esc(k.emotion)}` : ""}</div>` : ""}
      ${(k.kyobo_tags && k.kyobo_tags.length) ? `<div class="kyobo-tags">${k.kyobo_tags.map(t => `<span class="k-tag">${esc(t)}</span>`).join("")}</div>` : ""}
    `;
  } else {
    kBox.innerHTML = `<div style="color:var(--muted);">아직 교보문고 상세 정보가 없습니다. 아래 <strong>🔄 교보 정보 재검색</strong> 버튼을 눌러 표지와 상세 정보를 가져올 수 있습니다.</div>`;
  }

  document.getElementById("mSeriesInput").value = book.series || "";
  document.getElementById("mVolumeInput").value = book.volume || "";
  document.getElementById("mNote").value = book.note || "";
  document.getElementById("mTags").value = (book.tags || []).join(", ");
  document.getElementById("mKyoboPicker").classList.remove("open");
  document.getElementById("kpList").innerHTML = "";
  updateModalWidgets();
  document.getElementById("bookModal").classList.add("open");
}

async function runKyoboCandidateSearch(keyword) {
  const picker = document.getElementById("mKyoboPicker");
  const listEl = document.getElementById("kpList");
  picker.classList.add("open");
  document.getElementById("kpQuery").value = keyword;
  listEl.innerHTML = '<div style="font-size:0.82rem; color:var(--muted); padding:10px; text-align:center;">교보문고에서 검색 중...</div>';

  try {
    const res = await api("./api/kyobo/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ keyword, limit: 10 }),
    });
    const items = res.items || [];
    appState.kpItems = items;
    if (items.length === 0) {
      listEl.innerHTML = '<div style="font-size:0.82rem; color:var(--muted); padding:10px; text-align:center;">검색 결과가 없습니다. 검색어를 짧게 줄이거나 부제를 빼고 다시 검색해 보세요.</div>';
      return;
    }
    listEl.innerHTML = items.map((it, idx) => `
      <div class="kp-item">
        ${it.cover_url ? `<img class="kp-thumb" src="${esc(it.cover_url)}" alt="표지" />` : '<div class="kp-thumb"></div>'}
        <div style="flex:1; min-width:0; font-size:0.8rem;">
          <div style="font-weight:800; word-break:keep-all;">${esc(it.kyobo_title || "(제목 없음)")}</div>
          ${(it.subtitle || it.series_info) ? `<div style="color:var(--primary); font-size:0.75rem;">${esc([it.subtitle, it.series_info].filter(Boolean).join(" · "))}</div>` : ""}
          <div style="color:var(--muted); font-size:0.75rem;">${esc([it.authors, it.publisher, it.publish_date].filter(Boolean).join(" · "))}</div>
          ${it.kyobo_rating ? `<div style="font-size:0.73rem;">🍀 ${esc(it.kyobo_rating)} ${esc(it.review_count || "")} ${esc(it.sale_price || "")}</div>` : ""}
        </div>
        <button class="btn sm kp-pick-btn" data-idx="${idx}">선택</button>
      </div>
    `).join("");

    listEl.querySelectorAll(".kp-pick-btn").forEach(btn => {
      btn.addEventListener("click", async () => {
        const chosen = appState.kpItems[Number(btn.dataset.idx)];
        if (!chosen || !appState.modalBook) return;
        await api("./api/kyobo/select", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ title: appState.modalBook.title, item: chosen }),
        });
        showToast("선택한 교보문고 도서 정보와 표지로 업데이트했습니다!");
        await loadData();
        const updated = (appState.data?.catalog?.books || []).find(x => x.id === appState.modalBook.id);
        if (updated) openBookModal(updated);
      });
    });
  } catch (e) {
    listEl.innerHTML = `<div style="color:var(--terra); font-size:0.82rem; padding:10px;">검색 오류: ${esc(e.message)}</div>`;
  }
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
    box.innerHTML = '<div class="empty" style="grid-column:1/-1;">빌릴 책 목록이 비어 있습니다. [🔍 도서 검색]에서 원하는 책을 추가해 보세요.</div>';
    return;
  }
  box.innerHTML = list.map(it => {
    const isChildLib = (it.site_code === "jgchildlib") || (it.location || "").includes("어린이");
    const libName = it.location || it.site_name || "";
    const hasAvail = it.available !== null && it.available !== undefined;
    return `
    <div class="card book-card ${it.reborrowed ? "is-read" : ""}">
      <div class="card-top">
        <div style="display:flex; gap:5px; align-items:center; flex-wrap:wrap;">
          <span class="acc-badge" style="background:${getAccountColor(it.account)};">${esc(it.account)}</span>
          ${libName ? `<span class="lib-badge ${isChildLib ? "jgchildlib" : "jglib"}">${isChildLib ? "🧸" : "🏛️"} ${esc(libName)}</span>` : ""}
        </div>
        <div>
          ${hasAvail
            ? `<span class="avail-badge ${it.available ? "yes" : "no"}">${it.available ? "✅ " : "⏳ "}${esc(it.status || (it.available ? "대출가능" : "대출중"))}</span>`
            : `<span class="pill">상태 미확인</span>`}
        </div>
      </div>
      <div class="loan-body">
        ${it.cover_url ? `<img class="loan-thumb" src="${esc(it.cover_url)}" loading="lazy" alt="표지" />` : ""}
        <div style="flex:1; min-width:0;">
          <div class="book-title">${esc(it.title)}</div>
          <div class="book-meta" style="flex-direction:column; gap:3px;">
            ${it.room ? `<span>📍 자료실: <strong>${esc(it.room)}</strong></span>` : ""}
            ${it.call_number ? `<span>🔖 청구기호: <strong>${esc(it.call_number)}</strong></span>` : ""}
            ${(it.author || it.publisher) ? `<span>✍️ ${esc([it.author, it.publisher, it.pub_year].filter(Boolean).join(" · "))}</span>` : ""}
            ${it.memo ? `<span>📝 ${esc(it.memo)}</span>` : ""}
            ${it.checked_at_kst ? `<span style="font-size:0.72rem; opacity:0.8;">확인: ${esc(it.checked_at_kst)}</span>` : ""}
          </div>
        </div>
      </div>
      <div class="card-foot">
        <label class="chk-label">
          <input type="checkbox" class="rb-chk" data-id="${esc(it.id)}" ${it.reborrowed ? "checked" : ""} />
          대출 완료
        </label>
        <div style="display:flex; gap:6px; flex-wrap:wrap;">
          <button class="btn secondary sm rb-refresh-btn" data-id="${esc(it.id)}">🔄 대출가능 갱신</button>
          <button class="btn danger sm rb-del" data-id="${esc(it.id)}">삭제</button>
        </div>
      </div>
    </div>
  `;
  }).join("");

  box.querySelectorAll(".rb-refresh-btn").forEach(btn => {
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      btn.textContent = "확인 중...";
      try {
        const res = await api(`./api/reborrow/${encodeURIComponent(btn.dataset.id)}/refresh`, { method: "POST" });
        const st = res.item?.status || "갱신 완료";
        showToast(`대출 상태 갱신: ${st}`);
        await loadData();
      } catch (e) {
        showToast("갱신 실패: " + e.message);
        btn.disabled = false;
        btn.textContent = "🔄 대출가능 갱신";
      }
    });
  });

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
  const sSort = document.getElementById("seriesSort")?.value || "related_recent";
  const sPeriod = document.getElementById("seriesPeriod")?.value || "ALL";
  let cutoffDate = "";
  if (sPeriod === "1y" || sPeriod === "6m") {
    const dt = new Date();
    dt.setMonth(dt.getMonth() - (sPeriod === "1y" ? 12 : 6));
    cutoffDate = dt.toISOString().slice(0, 10);
  }

  let list = (d.series || []).filter(s => {
    if (appState.seriesFilter === "remaining" && s.completed) return false;
    if (appState.seriesFilter === "completed" && !s.completed) return false;
    if (cutoffDate && (s.latest_loan_date || "") < cutoffDate) return false;
    if (q) {
      const hay = [
        s.series_name, s.franchise, s.read_range, s.missing_range, s.next_recommended_text,
        ...(s.read_volumes || []).map(String), ...(s.missing_volumes || []).map(String),
      ].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  if (sSort === "related_recent") {
    list.sort((a,b) =>
      (b.related_sort_date || b.latest_loan_date || "").localeCompare(a.related_sort_date || a.latest_loan_date || "")
      || (b.franchise || "").localeCompare(a.franchise || "", "ko")
      || (b.latest_loan_date || "").localeCompare(a.latest_loan_date || "")
      || (b.total_read - a.total_read)
    );
  } else if (sSort === "date_desc") {
    list.sort((a,b) => (b.latest_loan_date || "").localeCompare(a.latest_loan_date || "") || (b.total_read - a.total_read));
  } else if (sSort === "count_desc") {
    list.sort((a,b) => (b.total_read - a.total_read) || (b.latest_loan_date || "").localeCompare(a.latest_loan_date || ""));
  } else if (sSort === "title_asc") {
    list.sort((a,b) => a.series_name.localeCompare(b.series_name, "ko"));
  }

  const grid = document.getElementById("seriesGrid");
  if (list.length === 0) {
    grid.innerHTML = '<div class="empty" style="grid-column:1/-1;">조건에 맞는 시리즈가 없습니다.</div>';
    return;
  }
  grid.innerHTML = list.map(s => `
    <div class="card">
      <div style="display:flex; gap:12px; align-items:flex-start;">
        ${s.cover_url ? `<img class="loan-thumb" src="${esc(s.cover_url)}" loading="lazy" alt="표지" />` : ""}
        <div style="flex:1; min-width:0;">
          <div class="card-top">
            <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap; min-width:0;">
              <strong style="font-size:1.03rem;">${esc(s.series_name)}</strong>
              ${s.franchise ? `<button class="tag-chip franchise-filter-btn" data-fr="${esc(s.franchise)}" style="cursor:pointer; border:1px solid rgba(37,99,235,0.35); background:rgba(37,99,235,0.1); color:#2563eb;" title="같은 연관 테마 시리즈만 모아보기">🔗 ${esc(s.franchise)}</button>` : ""}
            </div>
            <span class="pill ok">총 ${s.total_read}권</span>
          </div>
          <div class="rec-box ${s.completed ? "done" : ""}">
            <strong>${s.completed ? "✅ 완독 완료" : "👉 추천 다음 권: " + esc(s.next_recommended_text)}</strong>
            ${!s.completed && s.missing_volumes && s.missing_volumes.length ? `
              <div style="font-size:0.78rem; margin-top:4px;">빠진 권 (도서관에서 읽었으면 눌러서 패스):</div>
              <div class="vol-chips">
                ${s.missing_volumes.slice(0, 15).map(v => `<button class="vol-chip skip-vol-btn" data-sname="${esc(s.series_name)}" data-vol="${v}" title="클릭하여 읽음/패스 처리">${v}권 패스 ✕</button>`).join("")}
              </div>
            ` : ""}
            ${s.skipped_volumes && s.skipped_volumes.length ? `
              <div style="font-size:0.75rem; color:var(--muted); margin-top:6px;">읽음·패스 처리됨 (클릭 시 취소):</div>
              <div class="vol-chips">
                ${s.skipped_volumes.map(v => `<button class="vol-chip skipped unskip-vol-btn" data-sname="${esc(s.series_name)}" data-vol="${v}" title="클릭하여 패스 취소">${v}권 ↺</button>`).join("")}
              </div>
            ` : ""}
          </div>
          <div class="book-meta">
            <span>📖 ${esc(s.read_range)} (최고 ${s.max_volume || "-"}권 기준)</span>
            <span>🗓️ ${esc(s.latest_loan_month || "-")}</span>
          </div>
        </div>
      </div>
      <div class="card-foot">
        <div style="display:flex; gap:6px; flex-wrap:wrap;">
          <button class="btn secondary sm open-series-btn" data-sname="${esc(s.series_name)}">🏛️ 서재 보기</button>
          ${!s.completed && s.next_recommended ? `<button class="btn sm search-next-btn" data-q="${esc(s.series_name + ' ' + s.next_recommended)}">🔍 ${s.next_recommended}권 대출확인</button>` : ""}
        </div>
        <label class="chk-label">
          <input type="checkbox" class="series-done-chk" data-name="${esc(s.series_name)}" ${s.completed ? "checked" : ""} />
          완독
        </label>
      </div>
    </div>
  `).join("");

  grid.querySelectorAll(".search-next-btn").forEach(btn => {
    btn.addEventListener("click", () => jumpToLibrarySearch(btn.dataset.q));
  });
  grid.querySelectorAll(".franchise-filter-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      document.getElementById("seriesSearch").value = btn.dataset.fr;
      renderSeries(appState.data);
    });
  });
  grid.querySelectorAll(".skip-vol-btn").forEach(btn => {
    btn.addEventListener("click", async () => {
      await api("./api/series/skip", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ series_name: btn.dataset.sname, volume: Number(btn.dataset.vol), skipped: true }),
      });
      showToast(`${btn.dataset.sname} ${btn.dataset.vol}권을 읽음/패스 처리했습니다.`);
      await loadData();
    });
  });
  grid.querySelectorAll(".unskip-vol-btn").forEach(btn => {
    btn.addEventListener("click", async () => {
      await api("./api/series/skip", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ series_name: btn.dataset.sname, volume: Number(btn.dataset.vol), skipped: false }),
      });
      showToast(`${btn.dataset.sname} ${btn.dataset.vol}권 패스를 취소했습니다.`);
      await loadData();
    });
  });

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
  grid.querySelectorAll(".open-series-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      appState.activeSeries = btn.dataset.sname;
      document.querySelector('.tab-btn[data-tab="library"]').click();
      renderLibrary(appState.data);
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

async function triggerSync(fullHistory, startDate = null, endDate = null) {
  try {
    const payload = { full_history: fullHistory };
    if (startDate && endDate) {
      payload.start_date = startDate;
      payload.end_date = endDate;
    }
    const res = await api("./api/sync", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    showToast(res.message || "동기화를 시작했습니다.");
    await loadData();
    await loadLogs();
  } catch (e) { showToast("동기화 실패: " + e.message); }
}

document.querySelectorAll(".tab-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById("tab-" + btn.dataset.tab).classList.add("active");
    if (btn.dataset.tab === "sync") loadLogs();
  });
});

function hideParentHaIngressHeader() {
  try {
    if (!window.top || window.top === window) return;
    const ua = (navigator.userAgent || "") + " " + (window.top.navigator?.userAgent || "");
    const haEl = window.top.document.querySelector("home-assistant");
    const isAdmin = haEl?.hass?.user?.is_admin;
    const isHaApp =
      /home\s*assistant/i.test(ua) ||
      Boolean(window.top.externalApp) ||
      Boolean(window.top.webkit?.messageHandlers?.externalBus);
    // 모바일 HA 앱이거나 비관리자일 때 상단 HA 타이틀바 숨김
    if (!isHaApp && isAdmin !== false) return;

    const isAndroidApp = isHaApp && /android/i.test(ua);
    let safeTopExpr = "max(var(--safe-area-inset-top, 0px), env(safe-area-inset-top, 0px))";
    try {
      const probe = window.top.document.createElement("div");
      probe.style.cssText = `position:fixed;top:0;left:0;visibility:hidden;pointer-events:none;padding-top:${safeTopExpr};`;
      window.top.document.body.appendChild(probe);
      const px = parseFloat(window.top.getComputedStyle(probe).paddingTop) || 0;
      probe.remove();
      if (px <= 0 && isAndroidApp) safeTopExpr = "36px";
    } catch (e) {}

    const css = `
      .toolbar, header, .header, .mdc-top-app-bar, ha-menu-button, .title {
        display: none !important;
        height: 0 !important;
        min-height: 0 !important;
        padding: 0 !important;
        margin: 0 !important;
      }
      .content, main, .mdc-top-app-bar--fixed-adjust {
        padding-top: 0 !important;
        margin-top: 0 !important;
        top: 0 !important;
        height: 100dvh !important;
        max-height: 100dvh !important;
      }
      iframe {
        padding-top: ${safeTopExpr} !important;
        box-sizing: border-box !important;
        margin-top: 0 !important;
        top: 0 !important;
        height: 100dvh !important;
        max-height: 100dvh !important;
        background: var(--primary-background-color, #ffffff) !important;
      }
    `;

    const injectIntoRoot = (root) => {
      if (!root || root.querySelector("#jglib-hide-ha-header")) return;
      const st = window.top.document.createElement("style");
      st.id = "jglib-hide-ha-header";
      st.textContent = css;
      root.appendChild(st);
    };

    const applyFromFrame = () => {
      let node = window.frameElement;
      if (!node) return false;
      let hit = false;
      for (let depth = 0; depth < 8 && node; depth++) {
        const root = node.getRootNode ? node.getRootNode() : null;
        const host = root && root.host ? root.host : null;
        const hostTag = (host?.tagName || "").toLowerCase();
        if (hostTag === "home-assistant-main" || hostTag === "home-assistant") break;

        if (root && root !== window.top.document) {
          injectIntoRoot(root);
          // 자식 hass-subpage / ha-top-app-bar-fixed 내부 shadowRoot에도 주입
          root.querySelectorAll("hass-subpage, ha-top-app-bar-fixed, hass-tabs-subpage").forEach(el => {
            if (el.shadowRoot) injectIntoRoot(el.shadowRoot);
          });
          hit = true;
        }
        // 현재 엘리먼트가 hass-subpage / ha-top-app-bar-fixed 자체인 경우
        const nodeTag = (node.tagName || "").toLowerCase();
        if (node.shadowRoot && (nodeTag.includes("subpage") || nodeTag.includes("app-bar") || nodeTag.includes("ingress"))) {
          injectIntoRoot(node.shadowRoot);
          hit = true;
        }
        node = node.parentElement || host;
      }
      return hit;
    };

    let tries = 0;
    const tick = () => {
      applyFromFrame();
      if (tries < 6) {
        tries++;
        setTimeout(tick, 300);
      }
    };
    tick();
  } catch (e) {}
}

hideParentHaIngressHeader();

document.getElementById("btnBackHome").addEventListener("click", () => {
  const target = "/home-bubble/home";
  try {
    if (window.top && window.top !== window) {
      window.top.history.pushState(null, "", target);
      window.top.dispatchEvent(new Event("location-changed"));
      return;
    }
  } catch (e) {}
  try {
    window.top.location.href = target;
  } catch (e) {
    window.location.href = target;
  }
});

document.getElementById("btnSyncTop").addEventListener("click", () => triggerSync(false));
document.getElementById("btnSyncNow").addEventListener("click", () => triggerSync(false));
document.getElementById("btnSyncFull").addEventListener("click", () => triggerSync(true));
document.getElementById("btnSyncRange").addEventListener("click", () => {
  const s = document.getElementById("syncStartDate").value;
  const e = document.getElementById("syncEndDate").value;
  if (!s || !e) return showToast("시작일자와 종료일자를 모두 선택하세요.");
  if (s > e) return showToast("시작일자가 종료일자보다 늦을 수 없습니다.");
  triggerSync(true, s, e);
});
(() => {
  const now = new Date();
  const y = now.getFullYear();
  const today = now.toISOString().slice(0, 10);
  document.getElementById("syncStartDate").value = `${y}-01-01`;
  document.getElementById("syncEndDate").value = today;
})();
document.getElementById("btnRefreshLogs").addEventListener("click", loadLogs);

document.getElementById("btnKyoboEnrich").addEventListener("click", async () => {
  try {
    const res = await api("./api/kyobo/enrich", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ force: false }),
    });
    showToast(res.message || "교보문고 표지 수집을 시작했습니다.");
    await loadData();
  } catch (e) { showToast("요청 실패: " + e.message); }
});

document.getElementById("btnKyoboFixMismatches").addEventListener("click", async () => {
  try {
    const res = await api("./api/kyobo/fix-mismatches", { method: "POST" });
    showToast(res.message || "불일치 표지 자동 재검색을 시작했습니다.");
    await loadData();
  } catch (e) { showToast("요청 실패: " + e.message); }
});

["libSearch", "libAccountFilter", "libYearFilter", "libStatusFilter", "libSort", "chkGroupSeries"].forEach(id => {
  const ev = id === "libSearch" ? "input" : "change";
  document.getElementById(id).addEventListener(ev, () => { if (appState.data) renderLibrary(appState.data); });
});
document.getElementById("statYearSelect").addEventListener("change", e => {
  appState.statYear = e.target.value;
  if (appState.data) renderLibraryControls(appState.data);
});
document.getElementById("btnToggleView").addEventListener("click", () => {
  appState.libView = appState.libView === "poster" ? "list" : "poster";
  document.getElementById("btnToggleView").textContent = appState.libView === "poster" ? "📋 리스트" : "🎴 포스터";
  if (appState.data) renderLibrary(appState.data);
});
document.getElementById("btnExitSeries").addEventListener("click", () => {
  appState.activeSeries = null;
  if (appState.data) renderLibrary(appState.data);
});

document.getElementById("btnOpenBulkSeries").addEventListener("click", () => {
  const list = appState.lastFilteredBooks || [];
  if (list.length < 2) return;
  const qRaw = (document.getElementById("libSearch").value || "").trim();
  const bar = document.getElementById("bulkSeriesBar");
  document.getElementById("bulkSeriesLabel").textContent = `📚 검색 결과 ${list.length}권 시리즈 묶기`;
  document.getElementById("bulkSeriesInput").value = qRaw;
  bar.style.display = "flex";
  document.getElementById("bulkSeriesInput").focus();
});
document.getElementById("btnCancelBulkSeries").addEventListener("click", () => {
  document.getElementById("bulkSeriesBar").style.display = "none";
});
async function submitBulkSeries(seriesName) {
  const list = appState.lastFilteredBooks || [];
  if (!list.length) return;
  const ids = [...new Set(list.flatMap(b => (b.all_ids && b.all_ids.length) ? b.all_ids : [b.id]))];
  const res = await api("./api/books/bulk-series", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids, series_name: seriesName }),
  });
  document.getElementById("bulkSeriesBar").style.display = "none";
  showToast(seriesName
    ? `${list.length}권을 [${seriesName}] 시리즈로 묶었습니다.`
    : `${list.length}권의 수동 시리즈 지정을 해제했습니다.`);
  await loadData();
}
document.getElementById("btnApplyBulkSeries").addEventListener("click", async () => {
  const name = document.getElementById("bulkSeriesInput").value.trim();
  if (!name) return showToast("시리즈명을 입력하세요.");
  await submitBulkSeries(name);
});
document.getElementById("btnClearBulkSeries").addEventListener("click", async () => {
  await submitBulkSeries("");
});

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
  const series_override = document.getElementById("mSeriesInput").value.trim();
  const volRaw = document.getElementById("mVolumeInput").value.trim();
  await api("./api/book-meta", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      id: appState.modalBook.id,
      rating: appState.modalRating,
      favorite: appState.modalFav,
      note,
      tags,
      series_override,
      volume_override: volRaw ? Number(volRaw) : 0,
    }),
  });
  document.getElementById("bookModal").classList.remove("open");
  showToast("도서 기록과 시리즈 정보를 저장했습니다.");
  await loadData();
});
async function applyNoCoverForModalBook() {
  if (!appState.modalBook) return;
  await api("./api/kyobo/no-cover", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title: appState.modalBook.title }),
  });
  document.getElementById("mKyoboPicker").classList.remove("open");
  showToast("이미지 없음(컬러 배경 + 책 제목 커버)으로 변경했습니다.");
  await loadData();
  const updated = (appState.data?.catalog?.books || []).find(x => x.id === appState.modalBook.id);
  if (updated) openBookModal(updated);
}

document.getElementById("mKyoboRefresh").addEventListener("click", async () => {
  if (!appState.modalBook) return;
  const s = document.getElementById("mSeriesInput").value.trim() || appState.modalBook.series || "";
  const v = document.getElementById("mVolumeInput").value.trim() || (appState.modalBook.volume ? String(appState.modalBook.volume) : "");
  const smartKw = (s && v) ? `${s} ${v}` : appState.modalBook.title;
  await runKyoboCandidateSearch(smartKw);
});
document.getElementById("mNoCoverBtn").addEventListener("click", applyNoCoverForModalBook);
document.getElementById("btnKpNoCover").addEventListener("click", applyNoCoverForModalBook);
document.getElementById("btnClosePicker").addEventListener("click", () => {
  document.getElementById("mKyoboPicker").classList.remove("open");
});
document.getElementById("btnKpSearch").addEventListener("click", async () => {
  const kw = document.getElementById("kpQuery").value.trim();
  if (!kw) return showToast("검색어를 입력하세요.");
  await runKyoboCandidateSearch(kw);
});
document.getElementById("kpQuery").addEventListener("keydown", async e => {
  if (e.key === "Enter") {
    e.preventDefault();
    const kw = document.getElementById("kpQuery").value.trim();
    if (kw) await runKyoboCandidateSearch(kw);
  }
});
document.getElementById("mSearchBook").addEventListener("click", () => {
  if (!appState.modalBook) return;
  const title = appState.modalBook.title;
  document.getElementById("bookModal").classList.remove("open");
  jumpToLibrarySearch(title);
});

document.getElementById("btnRefreshAllReborrow").addEventListener("click", async () => {
  const pending = (appState.data?.reborrow_list || []).filter(it => !it.reborrowed);
  if (pending.length === 0) return showToast("갱신할 빌릴 책이 없습니다.");
  const btn = document.getElementById("btnRefreshAllReborrow");
  btn.disabled = true;
  btn.textContent = `갱신 중 (0/${pending.length})...`;
  try {
    for (let i = 0; i < pending.length; i++) {
      btn.textContent = `갱신 중 (${i + 1}/${pending.length})...`;
      await api(`./api/reborrow/${encodeURIComponent(pending[i].id)}/refresh`, { method: "POST" });
    }
    showToast(`${pending.length}권의 대출가능 여부를 모두 갱신했습니다.`);
    await loadData();
  } catch (e) {
    showToast("일부 갱신 오류: " + e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "🔄 전체 대출가능 갱신";
  }
});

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
document.getElementById("seriesSort").addEventListener("change", () => { if (appState.data) renderSeries(appState.data); });
document.getElementById("seriesPeriod").addEventListener("change", () => { if (appState.data) renderSeries(appState.data); });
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

async function runDualLibrarySearch() {
  const kw = document.getElementById("bookSearchInput").value.trim();
  const site = document.getElementById("bookSearchSite").value;
  if (!kw) return showToast("검색할 도서명을 입력하세요.");
  const grid = document.getElementById("bookSearchGrid");
  const summary = document.getElementById("bookSearchSummary");
  grid.innerHTML = '<div class="empty" style="grid-column:1/-1;">정관도서관 · 정관어린이도서관 실시간 검색 중...</div>';
  summary.textContent = `"${kw}" 검색 중...`;
  try {
    const res = await api("./api/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ keyword: kw, site }),
    });
    appState.searchResults = res.items || [];
    renderSearchResults();
  } catch (e) {
    grid.innerHTML = `<div class="empty" style="grid-column:1/-1; color:var(--terra);">검색 오류: ${esc(e.message)}</div>`;
  }
}

function renderSearchResults() {
  const availOnly = document.getElementById("bookSearchAvailOnly").checked;
  const all = appState.searchResults || [];
  const list = availOnly ? all.filter(x => x.available) : all;
  const availCnt = all.filter(x => x.available).length;
  document.getElementById("bookSearchSummary").textContent =
    `총 ${all.length}건 검색됨 (✅ 대출가능 ${availCnt}건 · 표시 중 ${list.length}건)`;

  const grid = document.getElementById("bookSearchGrid");
  if (list.length === 0) {
    grid.innerHTML = '<div class="empty" style="grid-column:1/-1;">조건에 맞는 도서가 없습니다.</div>';
    return;
  }
  grid.innerHTML = list.map((b, idx) => {
    const readCls = b.is_currently_borrowed ? "currently-borrowed" : (b.already_read ? "already-read" : "");
    const readBanner = b.is_currently_borrowed
      ? `<div class="read-history-banner borrowing">📖 현재 대출중인 책 (${esc((b.read_accounts || []).join(", "))})</div>`
      : (b.already_read
        ? `<div class="read-history-banner read">✅ 이미 읽은 책 (${esc((b.read_accounts || []).join(", "))}${b.read_last_date ? " · " + esc(b.read_last_date) : ""})</div>`
        : "");
    return `
    <div class="card search-card ${readCls}">
      ${readBanner}
      <div class="card-top">
        <span class="lib-badge ${b.site_code}">${b.site_code === "jgchildlib" ? "🧸" : "🏛️"} ${esc(b.location || b.site_name)}</span>
        <span class="avail-badge ${b.available ? "yes" : "no"}">${b.available ? "✅ " : "⏳ "}${esc(b.status)}</span>
      </div>
      <div class="loan-body">
        ${b.cover_url ? `<img class="loan-thumb" src="${esc(b.cover_url)}" loading="lazy" alt="표지" />` : ""}
        <div style="flex:1; min-width:0;">
          <div class="book-title">${esc(b.title)}</div>
          <div class="book-meta" style="flex-direction:column; gap:3px;">
            ${b.room ? `<span>📍 자료실: <strong>${esc(b.room)}</strong></span>` : ""}
            ${b.call_number ? `<span>🔖 청구기호: <strong>${esc(b.call_number)}</strong></span>` : ""}
            <span>✍️ ${esc([b.author, b.publisher, b.pub_year].filter(Boolean).join(" · "))}</span>
          </div>
        </div>
      </div>
      <div class="card-foot">
        <span style="font-size:0.77rem; color:var(--muted);">${esc(b.site_name)}</span>
        <button class="btn secondary sm sr-add-rb" data-idx="${idx}">📌 빌릴 책에 추가</button>
      </div>
    </div>
  `;
  }).join("");

  grid.querySelectorAll(".sr-add-rb").forEach(btn => {
    btn.addEventListener("click", async () => {
      const b = list[Number(btn.dataset.idx)];
      if (!b) return;
      await api("./api/reborrow", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          account: document.getElementById("rbAccount").value || "공통",
          title: b.title,
          memo: "",
          book_info: b,
        }),
      });
      showToast("선택한 도서 카드를 [📌 빌릴 책]에 저장했습니다!");
      await loadData();
    });
  });
}

function jumpToLibrarySearch(keyword) {
  document.querySelector('.tab-btn[data-tab="search"]').click();
  document.getElementById("bookSearchInput").value = keyword;
  runDualLibrarySearch();
}

document.getElementById("btnBookSearch").addEventListener("click", runDualLibrarySearch);
document.getElementById("bookSearchInput").addEventListener("keydown", e => {
  if (e.key === "Enter") { e.preventDefault(); runDualLibrarySearch(); }
});
document.getElementById("bookSearchAvailOnly").addEventListener("change", renderSearchResults);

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
                "kyobo_in_progress": service.kyobo_in_progress,
                "kyobo_status_text": service.kyobo_status_text,
                "kyobo_cached_count": service.kyobo_cache.count_found(),
                "next_sync_kst": service.next_sync_kst,
                "last_error": service.last_error,
                "accounts": service.configured_accounts_public(),
                "summary": service.storage.get_summary(service.due_soon_days),
                "loans": service.storage.get_enriched_loans(service.kyobo_cache),
                "catalog": service.storage.get_library_catalog(service.kyobo_cache),
                "reborrow_list": service.storage.state_data.get("reborrow_list", []),
                "series": service.storage.get_series_list(service.kyobo_cache),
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
            series_override=body.get("series_override"),
            volume_override=body.get("volume_override"),
        )
        return web.json_response({"ok": True, "meta": meta})

    async def handle_books_bulk_series(request: web.Request) -> web.Response:
        body: dict[str, Any] = await request.json()
        ids = body.get("ids")
        if not isinstance(ids, list) or not ids:
            return web.json_response({"error": "도서 ID 목록이 필요합니다."}, status=400)
        series_name = str(body.get("series_name") or "").strip()
        updated = service.storage.bulk_set_series(ids, series_name)
        return web.json_response({"ok": True, "updated": updated, "series_name": series_name})

    async def handle_kyobo_enrich(request: web.Request) -> web.Response:
        if service.kyobo_in_progress:
            return web.json_response({"error": "이미 교보문고 표지 수집이 진행 중입니다."}, status=409)
        try:
            body: dict[str, Any] = await request.json()
        except Exception:
            body = {}
        force = bool(body.get("force", False))
        asyncio.create_task(service.run_kyobo_enrich(force=force))
        return web.json_response({"ok": True, "message": "교보문고 표지·도서정보 수집을 시작했습니다."})

    async def handle_kyobo_book(request: web.Request) -> web.Response:
        body: dict[str, Any] = await request.json()
        title = str(body.get("title") or "").strip()
        if not title:
            return web.json_response({"error": "도서명이 필요합니다."}, status=400)
        data = await service.enrich_single_book(title, str(body.get("author") or ""))
        return web.json_response({"ok": True, "data": data})

    async def handle_kyobo_search(request: web.Request) -> web.Response:
        body: dict[str, Any] = await request.json()
        keyword = str(body.get("keyword") or "").strip()
        if not keyword:
            return web.json_response({"error": "검색어를 입력하세요."}, status=400)
        limit = max(1, min(15, int(body.get("limit") or 10)))
        items = await service.search_kyobo_list(keyword, limit=limit)
        return web.json_response({"ok": True, "items": items})

    async def handle_kyobo_select(request: web.Request) -> web.Response:
        body: dict[str, Any] = await request.json()
        title = str(body.get("title") or "").strip()
        item = body.get("item")
        if not title or not isinstance(item, dict):
            return web.json_response({"error": "도서명과 선택 항목이 필요합니다."}, status=400)
        saved = service.select_kyobo_candidate(title, item)
        return web.json_response({"ok": True, "data": saved})

    async def handle_kyobo_no_cover(request: web.Request) -> web.Response:
        body: dict[str, Any] = await request.json()
        title = str(body.get("title") or "").strip()
        if not title:
            return web.json_response({"error": "도서명이 필요합니다."}, status=400)
        saved = service.set_kyobo_no_cover(title)
        return web.json_response({"ok": True, "data": saved})

    async def handle_kyobo_fix_mismatches(request: web.Request) -> web.Response:
        if service.kyobo_in_progress:
            return web.json_response({"error": "이미 교보문고 표지 작업이 진행 중입니다."}, status=409)
        asyncio.create_task(service.run_kyobo_fix_mismatches())
        return web.json_response(
            {"ok": True, "message": "불일치 표지만 골라 자동 재검색을 시작했습니다."}
        )

    async def handle_add_reborrow(request: web.Request) -> web.Response:
        body: dict[str, Any] = await request.json()
        title = str(body.get("title") or "").strip()
        if not title:
            return web.json_response({"error": "도서명을 입력하세요."}, status=400)
        account = str(body.get("account") or "공통")
        memo = str(body.get("memo") or "")
        book_info = body.get("book_info") if isinstance(body.get("book_info"), dict) else None
        item = service.storage.add_reborrow_item(account, title, memo, book_info=book_info)
        service.publish_mqtt()
        return web.json_response({"ok": True, "item": item})

    async def handle_refresh_reborrow(request: web.Request) -> web.Response:
        item_id = request.match_info.get("item_id", "")
        item = await service.refresh_reborrow_item(item_id)
        if not item:
            return web.json_response({"error": "항목을 찾을 수 없습니다."}, status=404)
        return web.json_response({"ok": True, "item": item})

    async def handle_series_skip(request: web.Request) -> web.Response:
        body: dict[str, Any] = await request.json()
        series_name = str(body.get("series_name") or "").strip()
        volume = body.get("volume")
        skipped = bool(body.get("skipped", True))
        if not series_name or volume is None:
            return web.json_response({"error": "시리즈명과 권수가 필요합니다."}, status=400)
        result = service.storage.set_skipped_volume(series_name, int(volume), skipped)
        return web.json_response({"ok": True, "skipped_volumes": result})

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
        start_date = str(body.get("start_date") or "").strip() or None
        end_date = str(body.get("end_date") or "").strip() or None
        if (start_date and not end_date) or (end_date and not start_date):
            return web.json_response({"error": "시작일자와 종료일자를 모두 입력하세요."}, status=400)
        if start_date and end_date and start_date > end_date:
            return web.json_response({"error": "시작일자가 종료일자보다 늦을 수 없습니다."}, status=400)

        asyncio.create_task(
            service.run_sync(
                full_history=full_history,
                start_date=start_date,
                end_date=end_date,
            )
        )
        msg = (
            f"{start_date} ~ {end_date} 기간 대출이력 수집을 시작했습니다."
            if start_date and end_date
            else (
                "전체 연도 대출이력 수집을 시작했습니다."
                if full_history
                else "정관도서관 동기화를 시작했습니다."
            )
        )
        return web.json_response({"ok": True, "message": msg})

    async def handle_search(request: web.Request) -> web.Response:
        body: dict[str, Any] = await request.json()
        keyword = str(body.get("keyword") or "").strip()
        site = str(body.get("site") or "ALL")
        if not keyword:
            return web.json_response({"error": "검색어를 입력하세요."}, status=400)
        items = await service.search_libraries(keyword, site_filter=site)
        return web.json_response({"ok": True, "items": items})

    async def handle_logs(request: web.Request) -> web.Response:
        return web.json_response({"logs": service.log_handler.get_logs()})

    app.router.add_get("/", handle_index)
    app.router.add_get("/api/summary", handle_summary)
    app.router.add_get("/api/data", handle_data)
    app.router.add_post("/api/state", handle_state)
    app.router.add_post("/api/book-meta", handle_book_meta)
    app.router.add_post("/api/books/bulk-series", handle_books_bulk_series)
    app.router.add_post("/api/kyobo/enrich", handle_kyobo_enrich)
    app.router.add_post("/api/kyobo/fix-mismatches", handle_kyobo_fix_mismatches)
    app.router.add_post("/api/kyobo/book", handle_kyobo_book)
    app.router.add_post("/api/kyobo/search", handle_kyobo_search)
    app.router.add_post("/api/kyobo/select", handle_kyobo_select)
    app.router.add_post("/api/kyobo/no-cover", handle_kyobo_no_cover)
    app.router.add_post("/api/reborrow", handle_add_reborrow)
    app.router.add_post("/api/reborrow/{item_id}/refresh", handle_refresh_reborrow)
    app.router.add_delete("/api/reborrow/{item_id}", handle_delete_reborrow)
    app.router.add_post("/api/series/skip", handle_series_skip)
    app.router.add_post("/api/import", handle_import)
    app.router.add_post("/api/sync", handle_sync)
    app.router.add_post("/api/search", handle_search)
    app.router.add_get("/api/logs", handle_logs)

    return app
