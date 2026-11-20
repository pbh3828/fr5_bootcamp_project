"""
==============================================================================
test_config.py
webcam.yaml 읽기와 검사(config.py)의 단위 시험이다. ROS 와 cv2 없이 돌아간다.

저장소의 실제 webcam.yaml 을 읽으므로, YAML 을 잘못 고치면 이 시험이 먼저 알려 준다.

[사용] cd src/kitting_webcam && python3 -m pytest test/test_config.py -q
[근거] D06 6절 (webcam.yaml: 판단 영역, 색 범위), D12 7.4, D08 4.1 (색 범위 시작값),
       D11 2.3 (640×360 이하, 초당 10장 이하)
==============================================================================
"""

import pytest

from kitting_webcam import config
from kitting_webcam.config import ConfigError
from kitting_webcam.held_block import Roi


# ---------------- 실제 webcam.yaml ----------------
def test_real_yaml_camera_defaults(cfg) -> None:
    """실제 설정: 화면 기준(640×360 이하, 초당 10장 이하)을 넘지 않고 자동 기능은 꺼져 있다."""
    cam = cfg.camera
    assert cam.width_px <= 640 and cam.height_px <= 360 and cam.fps <= 10
    assert (cam.autofocus, cam.auto_exposure, cam.auto_white_balance) == (False, False, False)
    assert len(cam.fourcc) == 4 and cam.frame_id


def test_real_yaml_has_six_colors_from_spec(cfg) -> None:
    """실제 설정: 블록 여섯 색의 범위가 있고, 빨강은 두 구간이다 (D08 4.1)."""
    colors = cfg.check.colors
    assert set(colors) == {"red", "orange", "yellow", "green", "blue", "purple"}
    assert len(colors["red"].h_ranges) == 2
    # 색 구간이 서로 겹치지 않아야 한 픽셀을 두 색으로 세지 않는다
    spans = sorted(pair for rng in colors.values() for pair in rng.h_ranges)
    # zip(spans, spans[1:]): 이웃한 두 구간을 짝지어 돈다 (길이가 하나 달라 strict=False)
    for (_, high), (low, _) in zip(spans, spans[1:], strict=False):
        assert high < low


def test_real_yaml_items_cover_nine_products(cfg) -> None:
    """products.yaml 에서 품목 9종의 (크기, 색)을 읽는다."""
    assert len(cfg.items) == 9
    assert cfg.items["1x2_purple"] == ("1x2", "purple")
    assert cfg.items["2x2_green"] == ("2x2", "green")


def test_null_means_unmeasured_not_error(tmp_path) -> None:
    """실측 전(null)인 값은 오류가 아니라 None 이다. 영상 발행은 그대로 된다."""
    (tmp_path / "webcam.yaml").write_text(
        "colors:\n  yellow: {h: [[21, 35]], s_min: 80, v_min: 80}\n"
        "held_block_check:\n  roi_px: {x: null, y: null, width: null, height: null}\n"
        "  min_block_area_px: null\n  size_area_px: {1x1: null, 1x2: null, 2x2: null}\n",
        encoding="utf-8",
    )
    cfg = config.load_config(str(tmp_path))
    assert cfg.check.roi is None and cfg.check.min_block_area_px is None
    assert cfg.check.size_area_px == {} and cfg.check.ready is False
    assert cfg.check.missing() == [
        "held_block_check.roi_px",
        "held_block_check.min_block_area_px",
    ]
    assert cfg.camera == config.CameraConfig()  # camera 구역이 없으면 기본값
    assert cfg.items == {}  # products.yaml 이 없어도 된다


# ---------------- 값 채우기와 검사 ----------------
def _colors():
    """시험용 색 범위 하나."""
    return config.parse_colors({"yellow": {"h": [[21, 35]], "s_min": 80, "v_min": 80}})[0]


def test_measured_values_are_read() -> None:
    """실측값을 채우면 판정 준비가 된다."""
    check = config.parse_check(
        {
            "roi_px": {"x": 250, "y": 100, "width": 120, "height": 110},
            "min_block_area_px": 300,
            "size_area_px": {"1x1": 600, "1x2": None, "2x2": 1500},
            "size_tolerance": 0.25,
            "frame_max_age_s": 0.5,
        },
        _colors(),
    )
    assert check.roi == Roi(250, 100, 120, 110) and check.ready is True
    assert check.size_area_px == {"1x1": 600.0, "2x2": 1500.0}  # null 인 크기는 빠진다
    assert (check.size_tolerance, check.frame_max_age_s, check.dominant_ratio_min) == (
        0.25,
        0.5,
        0.6,
    )


# @pytest.mark.parametrize: 같은 시험을 값만 바꿔 여러 번 돌린다.
@pytest.mark.parametrize(
    "raw",
    [
        {"roi_px": {"x": 10, "y": 10, "width": None, "height": 50}},  # 일부만 적음
        {"roi_px": {"x": 10, "y": 10, "width": 0, "height": 50}},  # 크기 0
        {"min_block_area_px": "많이"},  # 숫자가 아님
        {"dominant_ratio_min": 0.2},  # 범위 밖
        {"size_tolerance": 0.9},
        {"size_area_px": {"3x3": 100}},  # 없는 크기
        {"frame_max_age_s": True},  # true/false 는 숫자가 아니다
    ],
)
def test_bad_check_values_stop_node(raw) -> None:
    """값이 틀리면 ConfigError 로 시작을 멈춘다 (틀린 기준으로 판정하지 않게)."""
    with pytest.raises(ConfigError):
        config.parse_check(raw, _colors())


@pytest.mark.parametrize(
    "raw",
    [
        {},  # 색이 하나도 없음
        {"yellow": {"s_min": 80}},  # h 없음
        {"yellow": {"h": [[35, 21]]}},  # 아래가 위보다 큼
        {"yellow": {"h": [[21, 200]]}},  # H 는 0~179
        {"yellow": {"h": [21, 35]}},  # [아래, 위] 의 목록이 아님
    ],
)
def test_bad_colors_stop_node(raw) -> None:
    """색 범위가 틀리면 ConfigError."""
    with pytest.raises(ConfigError):
        config.parse_colors(raw)


def test_camera_values() -> None:
    """camera: 장치는 번호나 경로 모두 받고, 범위를 벗어난 값은 막는다."""
    by_path = config.parse_camera({"device": "/dev/v4l/by-id/usb-C920-video-index0", "fps": 15})
    assert by_path.device.startswith("/dev/") and by_path.fps == 15.0
    assert config.parse_camera({"device": 2, "focus": 30}).focus == 30.0
    for bad in ({"fps": 120}, {"fourcc": "MJPEG"}, {"device": None}, {"width_px": "넓게"}):
        with pytest.raises(ConfigError):
            config.parse_camera(bad)


def test_missing_file_stops_node(tmp_path) -> None:
    """webcam.yaml 이 없거나 비었으면 ConfigError."""
    with pytest.raises(ConfigError):
        config.load_config(str(tmp_path))
    (tmp_path / "webcam.yaml").write_text("# 비어 있음\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        config.load_config(str(tmp_path))
