"""hole_status.py 시험: 보통 모드(06 검사)와 시연 모드(검사 없음)의 구멍 상태 (12-03 추가)."""

from kitting_recorder.hole_status import hole_status


def attempt(hole_index: int, stage: str, code: int) -> dict:
    """시험용 시도 기록 한 줄 (필요한 키만)."""
    return {"hole_index": hole_index, "stage": stage, "code": code}


def test_normal_mode_uses_last_inspection() -> None:
    attempts = [
        attempt(1, "inspect", 0),  # 구멍 확인 합격
        attempt(1, "inspect", 203),  # 06 검사 1회 불합격
        attempt(2, "inspect", 0),
    ]
    assert hole_status(1, "1x1_red", attempts, set(), set())["status"] == "FAILED"
    second = hole_status(2, "1x1_red", attempts, set(), set())
    assert second["status"] == "DONE" and second["inspect_code"] == 0


def test_demo_mode_place_success_is_done() -> None:
    # 시연 모드: 06 검사 없이 집기 → 놓기로 끝난다. 성공 기록의 stage 는 place 다
    attempts = [attempt(8, "pick", 102), attempt(8, "place", 0), attempt(4, "place", 0)]
    row = hole_status(8, "1x1_purple", attempts, set(), set())
    assert row["status"] == "DONE"
    assert row["inspect_code"] is None


def test_failed_skipped_manual_and_not_started() -> None:
    attempts = [attempt(3, "place", 202)]
    assert hole_status(3, "x", attempts, set(), set())["status"] == "FAILED"  # 놓기 실패로 끝남
    assert hole_status(5, "x", attempts, set(), set())["status"] == "FAILED"  # 시작 못 함 (주문 중단)
    assert hole_status(3, "x", attempts, {3}, set())["status"] == "SKIPPED"
    assert hole_status(3, "x", attempts, set(), {3})["status"] == "MANUAL"
