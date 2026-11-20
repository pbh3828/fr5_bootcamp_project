"""
==============================================================================
timeutil.py
시각을 UTC 문자열로 저장하고, 화면과 보고서 파일에서만 한국 시간으로 바꾼다.

기록 규칙은 하나다 (11/18 확정, D06 7.3, D10 8.3).
  - SQLite 와 WebSocket·REST 응답: UTC, ISO 8601 문자열
  - 보고서 파일(JSON, CSV)과 날짜 폴더, 화면: 한국 시간(KST = UTC+9)
이 파일이 두 표기를 오가는 유일한 곳이다. 다른 모듈은 직접 더하거나 빼지 않는다.

[사용] iso = stamp_to_utc_iso(sec, nanosec)   # "2026-11-25T05:02:11.000000Z"
       to_kst_text(iso)                       # "2026-11-25 14:02:11"
[근거] D06 7.3, D10 8.3·8.4, D11 1.2·9.2, 시험 DT-1·DT-2
[설계서와의 차이] 없음. 저장 형식의 자릿수(마이크로초 6자리 + Z)는 설계서에 없어 여기서
    정했다. 자릿수가 늘 같아야 SQL의 문자열 비교(>=, <)가 시간 순서와 맞기 때문이다.
==============================================================================
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

#: 한국 시간대 (UTC+9, 서머타임 없음)
KST = timezone(timedelta(hours=9), name="KST")

#: 저장 형식. 항상 27글자라서 문자열로 비교해도 시간 순서가 맞는다
UTC_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"

#: 보고서 파일과 화면의 한국 시간 형식 (D10 8.4 의 예 "2026-11-25 14:02:11")
KST_FORMAT = "%Y-%m-%d %H:%M:%S"

#: 날짜만 적은 값 "2026-11-25" 인지 가리는 식 (기간 조회 인자)
_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------- 만들기 ----------------
def datetime_to_utc_iso(moment: datetime) -> str:
    """datetime → 저장 형식 UTC 문자열.

    [인자] moment: 시간대가 없으면 UTC 로 본다
    """
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime(UTC_FORMAT)


def stamp_to_utc_iso(sec: int, nanosec: int = 0) -> str:
    """ROS 시각(builtin_interfaces/Time 의 sec, nanosec) → 저장 형식 UTC 문자열.

    [반환] 예: "2026-11-25T05:02:11.250000Z". sec 와 nanosec 이 모두 0이면 "" 이다.
    [주의] 0은 '아직 잰 적 없음'으로 본다 (한 번도 관찰하지 않은 자리의 measured_at 등).
           1970년으로 저장하면 화면에 엉뚱한 날짜가 보이기 때문이다.
    """
    if int(sec) == 0 and int(nanosec) == 0:
        return ""
    # timedelta 로 더한다. float 로 바꾸면 마이크로초 자리에서 오차가 생긴다.
    moment = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(
        seconds=int(sec), microseconds=int(nanosec) // 1000
    )
    return moment.strftime(UTC_FORMAT)


def msg_stamp_to_utc_iso(stamp: Any) -> str:
    """메시지의 stamp 객체(sec, nanosec 속성) → 저장 형식 UTC 문자열. None 이면 ""."""
    if stamp is None:
        return ""
    return stamp_to_utc_iso(getattr(stamp, "sec", 0), getattr(stamp, "nanosec", 0))


def utc_iso_now() -> str:
    """지금 시각(운영체제 시계)의 저장 형식 UTC 문자열."""
    return datetime_to_utc_iso(datetime.now(timezone.utc))


# ---------------- 읽기 ----------------
def parse_utc_iso(text: str) -> datetime:
    """ISO 8601 문자열 → 시간대가 UTC 인 datetime.

    [인자] text: "…Z", "…+09:00", 시간대 없는 값(UTC 로 봄) 모두 받는다
    [예외] 형식이 틀리면 ValueError
    """
    value = text.strip()
    if value.endswith(("Z", "z")):
        value = value[:-1] + "+00:00"  # Python 3.10 의 fromisoformat 은 Z 를 모른다
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def to_kst_text(utc_iso: str) -> str:
    """저장 형식 UTC 문자열 → 한국 시간 "YYYY-MM-DD HH:MM:SS". 빈 값이면 ""."""
    if not utc_iso:
        return ""
    return parse_utc_iso(utc_iso).astimezone(KST).strftime(KST_FORMAT)


def kst_date(utc_iso: str) -> str:
    """저장 형식 UTC 문자열 → 한국 시간 날짜 "YYYY-MM-DD" (보고서 날짜 폴더, D06 7.1)."""
    return to_kst_text(utc_iso)[:10]


def duration_s(start_iso: str, end_iso: str) -> float:
    """두 시각 사이의 초. 둘 중 하나라도 비었으면 0.0."""
    if not start_iso or not end_iso:
        return 0.0
    return (parse_utc_iso(end_iso) - parse_utc_iso(start_iso)).total_seconds()


# ---------------- 기간 조회 인자 (D11 9.2 의 from, to) ----------------
def range_bound(text: str | None, *, end: bool = False) -> str | None:
    """REST 의 from·to 값을 SQL 비교에 쓸 저장 형식 UTC 문자열로 바꾼다.

    [호출] web.py 의 /api/orders, /api/events, /api/stats, /api/export.csv
    [인자] text: 1) ISO 8601 시각 (브라우저는 UTC 로 보낸다)
                 2) 날짜만 "2026-11-25" → 한국 시간의 그 날로 본다 (화면이 한국 시간이므로)
           end: 인자 목록의 * 뒤라 이름을 붙여 넘긴다. True 면 to 쪽이다.
                날짜만 적은 to 는 그 날 끝(다음 날 0시)까지를 뜻한다.
    [반환] 비교는 from <= 시각 < to 로 한다. text 가 비었으면 None (제한 없음)
    [예외] 형식이 틀리면 ValueError (web.py 가 400 으로 돌려준다)
    """
    if text is None or not text.strip():
        return None
    value = text.strip()
    if _DATE_ONLY.match(value):
        day = datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=KST)
        if end:
            day += timedelta(days=1)
        return datetime_to_utc_iso(day)
    return datetime_to_utc_iso(parse_utc_iso(value))
