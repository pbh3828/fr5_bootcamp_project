"""
==============================================================================
test_timeutil.py
UTC 저장 형식과 한국 시간 표시의 단위 시험이다. ROS 없이 돌아간다.

[사용] cd src/kitting_dashboard && python3 -m pytest test/test_timeutil.py -q
[근거] D06 7.3, D10 8.3·8.4 (시각은 UTC 로 저장, 화면과 보고서 파일만 한국 시간),
       D10 10절 DT-1(UTC)·DT-2(한국 시간)
==============================================================================
"""

from types import SimpleNamespace

import pytest

from kitting_dashboard import timeutil as tu

#: 2026-11-25 05:02:11 UTC = 2026-11-25 14:02:11 KST (D10 8.4 예시의 시작 시각)
SEC = 1795582931


def test_dt1_stamp_is_stored_as_utc() -> None:
    """DT-1: ROS 시각은 UTC ISO 8601 문자열로 바뀌고 자릿수가 늘 같다."""
    iso = tu.stamp_to_utc_iso(SEC, 250_000_000)
    assert iso == "2026-11-25T05:02:11.250000Z"
    assert len(iso) == len(tu.stamp_to_utc_iso(SEC, 0)) == 27


def test_zero_stamp_means_never_measured() -> None:
    """sec 와 nanosec 이 모두 0이면 '잰 적 없음'이라 빈 문자열이다 (1970년으로 남기지 않는다)."""
    assert tu.stamp_to_utc_iso(0, 0) == ""
    assert tu.msg_stamp_to_utc_iso(None) == ""
    assert tu.msg_stamp_to_utc_iso(SimpleNamespace(sec=SEC, nanosec=0)).startswith("2026-11-25T05")


def test_dt2_kst_text_and_date() -> None:
    """DT-2: 보고서 파일과 화면의 시각은 한국 시간(UTC+9)이다."""
    assert tu.to_kst_text("2026-11-25T05:02:11.000000Z") == "2026-11-25 14:02:11"
    # UTC 로는 전날이지만 한국 시간으로는 다음 날인 시각 → 날짜 폴더는 한국 날짜다
    assert tu.kst_date("2026-11-24T15:30:00.000000Z") == "2026-11-25"
    assert tu.to_kst_text("") == ""


def test_parse_accepts_z_and_offset() -> None:
    """Z, +09:00, 시간대 없는 값을 모두 같은 UTC 시각으로 읽는다."""
    a = tu.parse_utc_iso("2026-11-25T05:02:11Z")
    b = tu.parse_utc_iso("2026-11-25T14:02:11+09:00")
    c = tu.parse_utc_iso("2026-11-25T05:02:11")
    assert a == b == c
    with pytest.raises(ValueError):
        tu.parse_utc_iso("어제")


def test_duration() -> None:
    """두 시각 사이의 초. 하나라도 비면 0 이다."""
    assert tu.duration_s("2026-11-25T05:02:11.000000Z", "2026-11-25T05:09:47.000000Z") == 456.0
    assert tu.duration_s("", "2026-11-25T05:09:47.000000Z") == 0.0


def test_range_bound_date_only_is_kst_day() -> None:
    """날짜만 적은 from·to 는 한국 시간의 그 날이다. to 는 그 날 끝(다음 날 0시)이다."""
    assert tu.range_bound("2026-11-25") == "2026-11-24T15:00:00.000000Z"
    assert tu.range_bound("2026-11-25", end=True) == "2026-11-25T15:00:00.000000Z"
    assert tu.range_bound("2026-11-25T05:00:00Z") == "2026-11-25T05:00:00.000000Z"
    assert tu.range_bound(None) is None and tu.range_bound("  ") is None
    with pytest.raises(ValueError):
        tu.range_bound("11/25")


def test_strings_sort_like_time() -> None:
    """저장 형식은 글자 순서가 시간 순서와 같다 (SQL 의 문자열 비교에 기대는 성질)."""
    offsets = [(0, 0), (0, 5_000_000), (1, 0), (60, 0)]
    stamps = [tu.stamp_to_utc_iso(SEC + s, n) for s, n in offsets]
    assert stamps == sorted(stamps)
