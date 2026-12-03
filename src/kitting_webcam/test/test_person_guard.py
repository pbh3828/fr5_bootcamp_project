"""사람 감지 정지의 판단 부분 시험 (ROS·YOLO 없이). 12-03 박봉현."""
import pytest

from kitting_webcam.guard_logic import GuardLogic, boxes_in_roi, parse_watch_states, roi_ok


def test_boxes_in_roi_filters_confidence_and_area():
    boxes = [((10, 10, 50, 100), 0.9),    # 왼쪽, ROI 밖
             ((400, 50, 500, 300), 0.8),  # ROI 안
             ((420, 50, 480, 300), 0.4)]  # ROI 안이지만 신뢰도 낮음
    hits = boxes_in_roi(boxes, [0.5, 0.0, 1.0, 1.0], 640, 360, 0.6)
    assert hits == [((400, 50, 500, 300), 0.8)]
    # 걸쳐 있으면 센다
    assert boxes_in_roi([((300, 0, 330, 100), 0.7)], [0.5, 0.0, 1.0, 1.0], 640, 360, 0.6)


def test_stop_once_after_consecutive_frames():
    logic = GuardLogic(consecutive_frames=3)
    assert [logic.update(True, hit) for hit in (True, True, False, True, True)] == [False] * 5
    assert logic.update(True, True) is True       # 연속 3번째
    assert logic.update(True, True) is False      # 한 번만
    assert logic.update(False, True) is False     # 감시 밖(정지 창 등)으로 나가면 초기화
    assert [logic.update(True, True) for _ in range(3)] == [False, False, True]


def test_not_watching_never_stops_and_retry():
    logic = GuardLogic(consecutive_frames=2)
    assert not any(logic.update(False, True) for _ in range(10))
    logic.update(True, True)
    assert logic.update(True, True) is True
    logic.retry_later()                            # 정지 요청 실패
    assert logic.update(True, True) is True        # 다음 프레임에 다시 요청


def test_config_checks():
    mapping = dict(IDLE=0, RUNNING=1)
    assert parse_watch_states(["running"], mapping) == {1}
    with pytest.raises(ValueError):
        parse_watch_states(["WALKING"], mapping)
    assert roi_ok([0, 0, 1, 1]) is None
    assert roi_ok([0.5, 0, 0.4, 1]) is not None
    assert roi_ok([0, 0, 1]) is not None


def test_resolve_model_path(tmp_path):
    """상대 경로는 share → 소스 → 홈 순서로 찾고, 처음 있는 파일을 쓴다 (12-03)."""
    from kitting_webcam.guard_logic import resolve_model_path

    share, source = tmp_path / "share", tmp_path / "source"
    (source / "models").mkdir(parents=True)
    (source / "models" / "yolo11n.pt").write_bytes(b"x")
    path, tried = resolve_model_path("models/yolo11n.pt", [str(share), str(source)])
    assert path == str(source / "models" / "yolo11n.pt") and len(tried) == 2
    (share / "models").mkdir(parents=True)
    (share / "models" / "yolo11n.pt").write_bytes(b"x")
    assert resolve_model_path("models/yolo11n.pt", [str(share), str(source)])[0].startswith(str(share))
    assert resolve_model_path(str(tmp_path / "none.pt"), [str(share)])[0] is None
