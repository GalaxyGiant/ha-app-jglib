"""도서명 기반 시리즈 및 권수 자동 분석 엔진.

한국어 도서명 패턴을 폭넓게 인식하여 시리즈별로 그룹핑하고,
읽은 권수 범위·빠진 권수·추천 다음 권수를 자동 계산한다.
"""

from __future__ import annotations

import re
from typing import Any

# 부제 제거 전/후 다양한 한국어 시리즈 권수 패턴
# 예: "흔한남매 15", "설민석의 한국사 대모험. 28: ...", "마법천자문 52권",
#     "(손오공의 한자 대탐험) 마법천자문. 50, 착해져라! 착할 선",
#     "쿠키런 어드벤처 (34)", "이상한 과자 가게 전천당 [12]", "Why? 날씨 제3권"
_SERIES_PATTERNS: list[re.Pattern[str]] = [
    # 패턴 1: "제목. 12, 부제" / "제목. 12: 부제" / "제목 12 - 부제" / "제목 12권"
    re.compile(
        r"^(?P<series>.+?)(?:\s*[.\-·]\s*|\s+)(?:제\s*)?(?P<vol>\d{1,3})\s*(?:권|화|집|편)?(?:\s*[:：,\-–—(（\[].*)?$"
    ),
    # 패턴 2: "제목(12)" 또는 "제목 [12]"
    re.compile(
        r"^(?P<series>.+?)\s*[\(\[（【]\s*(?:제\s*)?(?P<vol>\d{1,3})\s*(?:권|화|집|편)?\s*[\)\]）】](?:\s*[:：,\-–—].*)?$"
    ),
    # 패턴 3: "제목: 부제 12" (콜론 뒤 숫자)
    re.compile(
        r"^(?P<series>[^:：]+?)\s*[:：].*?\s+(?P<vol>\d{1,3})\s*(?:권)?(?:\s*[,:：\-–—(（\[].*)?$"
    ),
]

# 잡지/정기간행물 오인식 방지 (예: "어린이 수학동아 26년 1월 1호", "개똥이네 놀이터 25년 11월 241호")
_MAGAZINE_RE = re.compile(r"(?:\d{2,4}년\s*\d{1,2}월|\d+\s*호\s*$)")

# 연도(1900~2099) 등 권수가 아닌 숫자를 오인식하지 않도록 상한 제한
MAX_REASONABLE_VOLUME = 200


def normalize_series_name(raw_series: str | None) -> str | None:
    """시리즈명에서 부제(: ...), 병기 영문명(=...), 불필요한 구두점/전각문자를 정리해 통일한다."""
    if not raw_series:
        return None
    s = re.sub(r"\s+", " ", str(raw_series).strip())
    if not s:
        return None

    # 전각 구두점 정규화
    s = s.replace("：", ":").replace("＆", "&").replace("＝", "=")

    # 앞쪽 괄호 태그 제거 (예: "[큰글자도서] ", "(개정판) ")
    stripped = re.sub(r"^(?:\[[^\]]+\]|\([^)]+\))\s*", "", s).strip()
    if stripped:
        s = stripped

    # 콜론 뒤 부제 제거 (예: "멍냥연구소 : 온 세상 반려가족..." -> "멍냥연구소")
    if ":" in s:
        left = re.split(r"\s*:\s*", s, maxsplit=1)[0].strip()
        if len(left) >= 2:
            s = left

    # 등호 뒤 병기 영문명 제거 (예: "에그박사=Egg & bugs" -> "에그박사")
    if "=" in s:
        left = re.split(r"\s*=\s*", s, maxsplit=1)[0].strip()
        if len(left) >= 2:
            s = left

    # 끝의 불필요한 구두점 정리 (?와 !는 'Why?' 같은 시리즈명 보존을 위해 유지)
    s = re.sub(r"[\s.\-·:,/]+$", "", s).strip()
    if len(s) < 2:
        return None
    return s


# 동일 세계관/캐릭터 프랜차이즈 연관 그룹 감지 규칙
# (출판사 그림책 라인은 유아기~초등 도서가 섞여 올라오지 않도록 의도적으로 제외)
_FRANCHISE_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("타키 포오", ("타키포오", "타키 포오", "타키·포오", "캐릭온tv", "캐릭온티비")),
    ("흔한남매", ("흔한남매", "흔한 남매", "흔한 국어", "흔한 호기심")),
    ("쿠키런", ("쿠키런",)),
    ("마법천자문", ("마법천자문", "마천 초등학교", "손오공의 한자")),
    ("신비아파트", ("신비아파트",)),
    ("에그박사", ("에그박사",)),
    ("소맥거핀", ("소맥거핀",)),
    ("엉덩이 탐정·댄디", ("엉덩이 탐정", "엉덩이탐정", "엉덩이 댄디", "엉덩이댄디")),
    ("카카오프렌즈", ("카카오프렌즈", "카카오 프렌즈")),
    ("도티&잠뜰", ("도티&잠뜰", "도티와 잠뜰", "잠뜰")),
    ("설민석", ("설민석",)),
    ("백앤아", ("백앤아",)),
    ("비밀요원 레너드", ("비밀요원 레너드", "레너드")),
    ("고구마머리 TV", ("고구마머리", "고구마 머리")),
    ("미래소년 밍모", ("미래소년 밍모", "무한의 계단")),
    ("멍냥연구소", ("멍냥연구소", "비마이펫")),
    ("로블록스", ("로블록스",)),
    ("포켓몬", ("포켓몬",)),
    ("마인크래프트", ("마인크래프트",)),
    ("브레드이발소", ("브레드이발소", "브레드 이발소")),
    ("캐치! 티니핑", ("티니핑",)),
    ("실룩", ("실룩",)),
    ("TV생물도감", ("tv생물도감",)),
    ("Why?", ("why?",)),
    ("Maisy", ("maisy",)),
    ("Fly Guy", ("fly guy",)),
    ("Peppa Pig", ("peppa",)),
]

# 동적 접두어 프랜차이즈에서 제외할 일반어/출판사명
_GENERIC_PREFIX_STOPWORDS: set[str] = {
    "우리", "어린이", "초등", "세상", "신기한", "재미있는", "이상한", "비밀", "모험",
    "나의", "과학", "방귀", "즐거운",
    "웅진", "비룡소", "비룡소의", "북극곰", "스콜라", "보랏빛소", "달리", "봄봄",
    "아이노리", "노란상상", "네버랜드", "보람", "사각사각",
    "그림책", "동화", "세계", "이야기", "the", "my", "our", "little", "big",
}


def detect_franchise(title: str = "", series_name: str | None = None) -> str:
    """도서 원제(앞 괄호 포함)와 시리즈명에서 연관 프랜차이즈/테마명을 추출한다."""
    raw = f"{title or ''} {series_name or ''}".lower()
    raw_compact = raw.replace(" ", "").replace("·", "")
    for label, keywords in _FRANCHISE_RULES:
        for kw in keywords:
            kw_l = kw.lower()
            if kw_l in raw or kw_l.replace(" ", "").replace("·", "") in raw_compact:
                return label
    return ""


def _date_within_months(d_old: str, d_ref: str, months: int = 18) -> bool:
    """YYYY-MM-DD 문자열 d_old가 d_ref로부터 months개월 이내인지 판별한다."""
    if not d_old or not d_ref or len(d_old) < 7 or len(d_ref) < 7:
        return False
    try:
        y1, m1 = int(d_old[:4]), int(d_old[5:7])
        y2, m2 = int(d_ref[:4]), int(d_ref[5:7])
        return abs((y2 * 12 + m2) - (y1 * 12 + m1)) <= months
    except (TypeError, ValueError):
        return False


def annotate_related_sort_meta(
    items: list[dict[str, Any]],
    *,
    date_key: str,
    title_key: str = "title",
    series_key: str = "series",
    recency_months: int = 18,
) -> None:
    """각 항목에 연관 테마(franchise)와 '최신·연관순' 정렬 키(related_sort_date)를 부여한다.

    - 같은 프랜차이즈에 속한 시리즈/도서가 2종 이상이고 최근 recency_months개월 내 대출된 경우,
      프랜차이즈의 가장 최근 대출일을 공유하여 최신순 상단에서 연관 책들이 나란히 묶여 나오도록 한다.
    - 유아기 등 오래된 책(recency_months 초과)은 끌어올리지 않고 원래 대출일 위치(아래쪽)에 유지한다.
    """
    # 1) 기본 프랜차이즈 감지 + 동적 공통 첫 단어 후보 집계 (서로 다른 시리즈가 2개 이상 공유할 때만)
    series_by_first_word: dict[str, set[str]] = {}
    for it in items:
        s_name = str(it.get(series_key) or "").strip()
        if not s_name:
            continue
        first_tok = re.split(r"[\s·:：\-]+", s_name)[0].strip()
        if len(first_tok) >= 2 and first_tok.lower() not in _GENERIC_PREFIX_STOPWORDS:
            series_by_first_word.setdefault(first_tok, set()).add(s_name)

    dynamic_brands = {
        tok for tok, sset in series_by_first_word.items() if len(sset) >= 2
    }

    # 항목별 후보 프랜차이즈 배정
    franchise_series_sets: dict[str, set[str]] = {}
    franchise_latest_date: dict[str, str] = {}
    item_raw_franchise: list[str] = []

    for it in items:
        fr = detect_franchise(
            str(it.get(title_key) or ""),
            str(it.get(series_key) or ""),
        )
        if not fr:
            s_name = str(it.get(series_key) or "").strip()
            if s_name:
                first_tok = re.split(r"[\s·:：\-]+", s_name)[0].strip()
                if first_tok in dynamic_brands:
                    fr = first_tok
        item_raw_franchise.append(fr)
        if fr:
            s_id = str(it.get(series_key) or it.get(title_key) or "")
            franchise_series_sets.setdefault(fr, set()).add(s_id)
            dt = str(it.get(date_key) or "")
            if dt > franchise_latest_date.get(fr, ""):
                franchise_latest_date[fr] = dt

    # 2개 이상의 서로 다른 시리즈/도서가 묶일 때만 유효 프랜차이즈로 활성화
    active_franchises = {
        fr for fr, sset in franchise_series_sets.items() if len(sset) >= 2
    }

    for it, fr in zip(items, item_raw_franchise):
        own_date = str(it.get(date_key) or "")
        if fr and fr in active_franchises:
            f_latest = franchise_latest_date.get(fr, own_date)
            if _date_within_months(own_date, f_latest, months=recency_months):
                it["franchise"] = fr
                it["related_sort_date"] = f_latest
            else:
                it["franchise"] = fr
                it["related_sort_date"] = own_date
        else:
            it["franchise"] = ""
            it["related_sort_date"] = own_date


def _compact_series_key(name: str, *, strip_possessive: bool = False) -> str:
    t = (name or "").replace("：", ":").replace("＆", "&").replace("＝", "=").lower()
    if strip_possessive:
        t = re.sub(r"의(?=\s)", "", t)
    return re.sub(r"[\s.\-·:,()\[\]\"'!?~]+", "", t)


def build_series_canonical_map(
    series_counts: dict[str, int],
    series_volumes: dict[str, set[int]] | None = None,
) -> dict[str, str]:
    """띄어쓰기·대소문자·'의' 차이, 앞 괄호 접두어 탈락, 꼬리말/번호 누수로 분리된 유사 시리즈를 통합한다."""
    if not series_counts:
        return {}
    vols_raw = series_volumes or {}

    # 0단계: 시리즈명 끝에 권수 숫자가 그대로 붙은 경우(예: '흔한남매 15', '비룡소의 그림동화 174') 사전 정리
    pre_map: dict[str, str] = {}
    base_names_compact = {_compact_series_key(n, strip_possessive=True) for n in series_counts}
    for name in series_counts:
        m_num = re.match(r"^(.+?)\s+(\d{1,3})$", name.strip())
        if m_num:
            stem = m_num.group(1).strip()
            num = int(m_num.group(2))
            vset = vols_raw.get(name, set())
            if _compact_series_key(stem, strip_possessive=True) in base_names_compact and (not vset or vset == {num}):
                pre_map[name] = stem
                continue
        pre_map[name] = name

    # 1단계: 띄어쓰기·대소문자·구두점·소유격 '의' 무시 동일 키끼리 대표명 선정
    by_compact: dict[str, list[str]] = {}
    for orig, cleaned in pre_map.items():
        ck = _compact_series_key(cleaned, strip_possessive=True)
        if not ck:
            continue
        by_compact.setdefault(ck, []).append(orig)

    stage1_map: dict[str, str] = {}
    stage1_counts: dict[str, int] = {}
    stage1_vols: dict[str, set[int]] = {}
    for ck, variants in by_compact.items():
        # 원래 끝 숫자가 잘린 stem이 있으면 우선, 권수 많은 표기 우선, 띄어쓰기/대문자 가독성 우선
        candidates = sorted(
            set(pre_map[v] for v in variants),
            key=lambda s: (
                sum(series_counts.get(v, 0) for v in variants if pre_map[v] == s),
                1 if " " in s else 0,
                sum(1 for c in s if c.isupper()),
                len(s),
            ),
            reverse=True,
        )
        canonical = candidates[0]
        total_c = sum(series_counts.get(v, 0) for v in variants)
        merged_v: set[int] = set()
        for v in variants:
            merged_v |= set(vols_raw.get(v, set()))
            stage1_map[v] = canonical
        stage1_counts[canonical] = total_c
        stage1_vols[canonical] = merged_v

    # 2단계: 짧은 시리즈명이 정확히 하나의 긴 시리즈명의 접미사인 경우 긴 시리즈명으로 통합
    canon_names = list(stage1_counts.keys())
    canon_compact = {n: _compact_series_key(n, strip_possessive=True) for n in canon_names}

    stage2_map: dict[str, str] = {}
    for short_name in canon_names:
        sc = canon_compact[short_name]
        if len(sc) < 2:
            continue
        matches: list[str] = []
        for long_name in canon_names:
            if long_name == short_name:
                continue
            lc = canon_compact[long_name]
            if len(lc) > len(sc) and lc.endswith(sc):
                if len(sc) >= 4:
                    matches.append(long_name)
                elif len(sc) == 3 and long_name.lower().endswith(" " + short_name.lower()):
                    matches.append(long_name)
                elif len(sc) == 2 and long_name.lower().endswith(" " + short_name.lower()) and detect_franchise(long_name):
                    matches.append(long_name)

        if len(matches) > 1:
            top_matches = [
                m
                for m in matches
                if not any(
                    other != m and canon_compact[other].endswith(canon_compact[m])
                    for other in matches
                )
            ]
            matches = top_matches

        if len(matches) == 1:
            stage2_map[short_name] = matches[0]

    # 3단계: 접두어 꼬리말 누수 통합 (예: '엉덩이 댄디 the young'(1권) -> '엉덩이 댄디'(2~7권))
    # 권수 겹침이 전혀 없고, 1권짜리 긴 이름이 다권 시리즈로 시작할 때만 안전하게 통합
    if vols_raw:
        active_names = sorted(set(stage2_map.get(n, n) for n in canon_names))
        # 병합 후 볼륨/카운트 재집계
        s2_counts: dict[str, int] = {}
        s2_vols: dict[str, set[int]] = {}
        for n in canon_names:
            t = stage2_map.get(n, n)
            s2_counts[t] = s2_counts.get(t, 0) + stage1_counts.get(n, 0)
            s2_vols.setdefault(t, set()).update(stage1_vols.get(n, set()))

        for long_name in active_names:
            lc = _compact_series_key(long_name, strip_possessive=True)
            l_vols = s2_vols.get(long_name, set())
            l_cnt = s2_counts.get(long_name, 0)
            # 3-a: 1권짜리 꼬리말 누수 -> 다권 본 시리즈로 통합 (단, '...의 ...' 형태 별개 서브시리즈 제외)
            if l_cnt == 1 and l_vols:
                cands = []
                for short_name in active_names:
                    if short_name == long_name or s2_counts.get(short_name, 0) < 2:
                        continue
                    sc = _compact_series_key(short_name, strip_possessive=True)
                    if len(sc) < 4 or not lc.startswith(sc):
                        continue
                    if long_name.startswith(short_name + "의"):
                        continue
                    if not (l_vols & s2_vols.get(short_name, set())):
                        cands.append(short_name)
                if len(cands) == 1:
                    stage2_map[long_name] = cands[0]
                    continue

            # 3-b: 짧은 이름이 '그림책'이 빠진 출판사명(예: '노란상상 그림' -> '노란상상 그림책', '사각사각' -> '사각사각 그림책')
            for short_name in active_names:
                if short_name == long_name:
                    continue
                if long_name in (short_name + "책", short_name + " 그림책"):
                    if not (s2_vols.get(short_name, set()) & l_vols):
                        stage2_map[short_name] = long_name

    # 최종 매핑 조합
    final_map: dict[str, str] = {}
    for orig, mid in stage1_map.items():
        target = stage2_map.get(mid, mid)
        for _ in range(4):
            if target in stage2_map and stage2_map[target] != target:
                target = stage2_map[target]
            else:
                break
        final_map[orig] = target
    return final_map


def normalize_book_dedup_key(
    title: str, series: str | None = None, volume: int | None = None
) -> str:
    """재대출 중복 제거용 정규화 도서 키를 생성한다."""
    def _compact(text: str) -> str:
        t = (text or "").replace("：", ":").replace("＆", "&").replace("＝", "=").lower()
        return re.sub(r"[\s.\-·:,()\[\]\"'!?~]+", "", t)

    norm_s = normalize_series_name(series)
    if norm_s and volume is not None:
        try:
            iv = int(volume)
            if iv > 0:
                return f"sv:{_compact(norm_s)}#{iv}"
        except (TypeError, ValueError):
            pass

    return f"t:{_compact(title)}"


def parse_series_and_volume(title: str) -> tuple[str | None, int | None]:
    """도서명에서 (시리즈명, 권수)를 추출한다. 시리즈가 아니면 (None, None)."""
    clean = re.sub(r"\s+", " ", (title or "").strip())
    if not clean:
        return None, None

    if _MAGAZINE_RE.search(clean):
        return None, None

    # 앞쪽 괄호 태그 제거 (예: "[큰글자도서] ", "(손오공의 한자 대탐험) ")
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

        series_name = normalize_series_name(raw_series)
        if not series_name:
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
                "seen_book_keys": {},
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
        s_name = normalize_series_name(s_name) or s_name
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

        bkey = int(vol)
        if bkey not in g["seen_book_keys"]:
            g["seen_book_keys"][bkey] = {
                "volume": int(vol),
                "title": title,
                "account": rec.get("account", ""),
                "loan_date": loan_date,
                "is_current": is_current,
                "loan_count": 1,
            }
            g["books"].append(g["seen_book_keys"][bkey])
        else:
            existing = g["seen_book_keys"][bkey]
            existing["loan_count"] = existing.get("loan_count", 1) + 1
            if is_current:
                existing["is_current"] = True
            if loan_date > (existing.get("loan_date") or ""):
                existing["loan_date"] = loan_date
                existing["account"] = rec.get("account", "") or existing["account"]

    for b in history_books:
        _add_record(b, is_current=False)
    for b in current_loans:
        _add_record(b, is_current=True)

    # 수동 JSON 임포트된 시리즈 병합
    for imp in imported_series or []:
        raw_imp_name = str(imp.get("series_name") or imp.get("name") or "").strip()
        s_name = normalize_series_name(raw_imp_name) or raw_imp_name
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

    # 각 시리즈의 원제들을 참고해 연관 프랜차이즈 및 '최신·연관순' 정렬 기준 부여
    for r in results:
        sample_titles = " ".join(str(b.get("title") or "") for b in r.get("books", [])[:5])
        r["_sample_titles"] = sample_titles
    annotate_related_sort_meta(
        results,
        date_key="latest_loan_date",
        title_key="_sample_titles",
        series_key="series_name",
        recency_months=18,
    )
    for r in results:
        r.pop("_sample_titles", None)

    # 기본 정렬: 최신·연관순 (프랜차이즈 최신 대출일 내림차순 -> 프랜차이즈명 -> 개별 최신 대출일 -> 읽은 권수)
    results.sort(
        key=lambda x: (
            x.get("related_sort_date") or x["latest_loan_date"],
            x.get("franchise") or "",
            x["latest_loan_date"],
            x["total_read"],
        ),
        reverse=True,
    )
    return results
