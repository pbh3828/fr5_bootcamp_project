"""
==============================================================================
test_demo_mode.py
시연 모드(task.yaml demo_mode, 12-02 박봉현) 설정 읽기와 검사를 ROS 없이 본다.

[사용] cd src/kitting_task_manager && python3 -m pytest -q test/test_demo_mode.py
       노드 흐름(주문 → 순서표대로 Pick·Place)은 test_node.py 의 test_demo_mode_* 가 본다 (ROS 필요).
==============================================================================
"""

from dataclasses import replace

import pytest

from kitting_task_manager.config import ConfigError, _parse_demo_sequence, check_config

#: 12-02 정한 시연 순서 (작은 것부터, 구멍 8 → 0)
EXPECTED = (
    ("S2", 8), ("S1", 7), ("S3", 6), ("S7", 5), ("S6", 4),
    ("S8", 3), ("S5", 2), ("S9", 1), ("S4", 0),
)


def _demo(cfg, **changes):
    return replace(cfg, task=replace(cfg.task, **changes))


def test_repo_task_yaml_demo_sequence(cfg):
    """저장소 task.yaml 의 순서표가 읽히고 검사를 통과한다."""
    assert cfg.task.demo_box_type == "PREMIUM"
    assert cfg.task.demo_sequence == EXPECTED
    assert cfg.task.demo_box_pick is True  # 12-02: 주문 → 상자 꺼내기 → 블록
    check_config(_demo(cfg, demo_mode=True))


def test_demo_sequence_sizes_match_holes(cfg):
    """순서표의 모든 줄에서 자리 품목 크기와 구멍 크기가 같다."""
    box = cfg.boxes[cfg.task.demo_box_type]
    sizes = {hole.hole_index: hole.hole_size for hole in box.holes}
    for slot_id, hole_index in cfg.task.demo_sequence:
        assert cfg.product_in_slot(slot_id).size == sizes[hole_index], (slot_id, hole_index)
    assert sorted(h for _, h in cfg.task.demo_sequence) == sorted(sizes)  # 구멍을 한 번씩 다 채운다


def test_parse_demo_sequence_format():
    assert _parse_demo_sequence(None) == ()
    assert _parse_demo_sequence([{"slot": "s2", "hole": 8}]) == (("S2", 8),)
    for bad in ({"slot": "S2"}, "S2:8", [{"slot": "S2", "hole": "8"}], [{"hole": 8}]):
        with pytest.raises(ConfigError):
            _parse_demo_sequence(bad if isinstance(bad, list) else [bad] if isinstance(bad, dict) else bad)


@pytest.mark.parametrize(
    "sequence, message",
    [
        ((("S2", 0),), "넣을 수 없습니다"),  # 1x1 을 2x2 구멍에
        ((("S2", 8), ("S1", 8)), "두 번"),  # 같은 구멍 두 번
        ((("S2", 42),), "구멍 42"),  # 없는 구멍
        ((("S99", 8),), "S99"),  # 품목이 없는 자리
        ((), "비어"),
    ],
)
def test_bad_demo_sequence_is_rejected(cfg, sequence, message):
    with pytest.raises(ConfigError, match=message):
        check_config(_demo(cfg, demo_mode=True, demo_sequence=sequence))


def test_bad_demo_box_type_is_rejected(cfg):
    with pytest.raises(ConfigError, match="demo_box_type"):
        check_config(_demo(cfg, demo_mode=True, demo_box_type="NOPE"))


def test_demo_off_ignores_sequence(cfg):
    """demo_mode: false 면 순서표가 틀려도 검사하지 않는다 (원래 흐름)."""
    check_config(_demo(cfg, demo_mode=False, demo_sequence=(("S2", 0),)))


def test_demo_box_halt_buttons():
    """시연 모드 상자 꺼내기 정지 창: 재시도·확인 후 계속·주문 중단 (건너뛰기 없음)."""
    from kitting_task_manager import prompt
    from kitting_task_manager.codes import CMD_ABORT, CMD_MANUAL_DONE, CMD_NEXT, CMD_RETRY

    allowed = prompt.ALLOWED[prompt.SIT_DEMO_BOX_HALT]
    assert allowed == (CMD_RETRY, CMD_MANUAL_DONE, CMD_ABORT)
    assert CMD_NEXT not in allowed
    # 화면 E-STOP 해제 뒤 창은 재시도·주문 중단만
    assert prompt.after_reset_allowed(prompt.SIT_DEMO_BOX_HALT) == (CMD_RETRY, CMD_ABORT)
