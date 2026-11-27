"""
==============================================================================
test_config.py (kitting_vision)
config.py 가 vision.yaml·hand_eye.yaml 을 맞게 읽고, 틀린 값을 막는지 확인한다.

[사용] cd src/kitting_vision && python3 -m pytest -q
[근거] D08 9.1, CONVENTIONS 3절 (판단 로직은 순수 Python 으로 시험)
[주의] 저장소의 실제 YAML 을 읽는다. 실측 값을 채우면 '보정 전' 시험의 기대가 바뀌므로
       그때는 test_repo_config_loads 의 hand_eye 줄을 함께 고친다.
==============================================================================
"""

import math
import shutil
from pathlib import Path

import pytest
import yaml

from kitting_vision.config import (
    HAND_EYE_FILE,
    VISION_FILE,
    ColorRange,
    VisionConfigError,
    load_vision_config,
)


def _copy_config(src: str, dst: Path) -> Path:
    """실제 설정 두 파일을 임시 폴더에 복사한다 (원본은 건드리지 않는다)."""
    for name in (VISION_FILE, HAND_EYE_FILE):
        shutil.copy(Path(src) / name, dst / name)
    return dst


def _edit(path: Path, change) -> None:
    """YAML 을 읽어 change(dict) 로 고친 뒤 다시 쓴다. 주석은 사라져도 된다 (시험용 복사본)."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


def test_repo_config_loads(config_dir):
    """저장소 설정을 읽고 SI 로 바꾼다."""
    cfg = load_vision_config(config_dir)
    assert cfg.base_frame == "base_link"
    assert cfg.topics.color.endswith("color/image_raw")
    # 40 mm → 0.04 m, 3 mm → 0.003 m, 2도 → rad
    assert cfg.markers.ref_marker_size_m == pytest.approx(0.040)
    assert cfg.calibration.max_position_error_m == pytest.approx(0.003)
    assert cfg.calibration.max_angle_error_rad == pytest.approx(math.radians(2.0))
    assert cfg.calibration.fail_code == 211
    # 색 여섯 개. 범위 값은 실측(hsv_check)으로 바뀌므로 여기서는 값을 보지 않는다 (11-27)
    assert set(cfg.colors) == {"red", "orange", "yellow", "green", "blue", "purple"}
    assert all(c.h_ranges for c in cfg.colors.values())
    # 11-27 현재 Hand-Eye 는 보정 전이다 (값을 채우면 이 줄을 고친다)
    assert cfg.hand_eye.parent_frame == "flange"
    assert not cfg.hand_eye.ready
    assert any(HAND_EYE_FILE in r for r in cfg.not_ready())


def test_hand_eye_filled(config_dir, tmp_path):
    """보정 값을 채우면 ready 가 되고 not_ready 에서 빠진다."""
    d = _copy_config(config_dir, tmp_path)

    def fill(data):
        data["translation_m"] = [0.0, -0.08, 0.04]
        data["rotation_quat_xyzw"] = [0.0, 0.0, 0.0, 1.0]
        data["measured_on"] = "2026-11-28"

    _edit(d / HAND_EYE_FILE, fill)
    cfg = load_vision_config(str(d))
    assert cfg.hand_eye.ready
    assert cfg.hand_eye.translation_m == (0.0, -0.08, 0.04)
    assert cfg.hand_eye.measured_on == "2026-11-28"
    assert not any(HAND_EYE_FILE in r for r in cfg.not_ready())


# @pytest.mark.parametrize: 같은 시험을 아래 값마다 한 번씩 돌린다.
@pytest.mark.parametrize(
    "translation, rotation, words",
    [
        ([0.0, 0.0, 0.1], None, "함께"),  # 하나만 채움
        ([0.0, 0.1], [0, 0, 0, 1], "3개"),  # 위치 길이 틀림
        ([0.0, 0.0, 0.1], [0, 0, 0, 2], "크기"),  # 쿼터니언 크기 1 아님
    ],
)
def test_hand_eye_rejects(config_dir, tmp_path, translation, rotation, words):
    """잘못 옮긴 보정 값이면 노드를 시작하지 않는다."""
    d = _copy_config(config_dir, tmp_path)

    def bad(data):
        data["translation_m"] = translation
        data["rotation_quat_xyzw"] = rotation

    _edit(d / HAND_EYE_FILE, bad)
    # pytest.raises: 블록 안에서 그 예외가 나야 통과한다. match 는 문구 일부.
    with pytest.raises(VisionConfigError, match=words):
        load_vision_config(str(d))


def test_color_range_wraps_around():
    """0 과 179 를 넘나드는 색은 두 구간으로 두고, 두 구간 모두 그 색으로 본다."""
    red = ColorRange("red", ((0, 8), (170, 179)), 100, 70)
    assert red.contains_h(175) and red.contains_h(3)
    assert not red.contains_h(30)


def test_color_overlap_rejected(config_dir, tmp_path):
    """두 색의 H 범위가 겹치면 시작하지 않는다 (vision.yaml colors 머리말)."""
    d = _copy_config(config_dir, tmp_path)

    def overlap(data):
        # 실측 값과 상관없이 두 색만 두고 H 8 에서 겹치게 한다
        data["colors"] = {
            "measured_on": None,
            "red": {"h": [[0, 8]], "s_min": 100, "v_min": 70},
            "orange": {"h": [[8, 20]], "s_min": 100, "v_min": 70},
        }

    _edit(d / VISION_FILE, overlap)
    with pytest.raises(VisionConfigError, match="H 8"):
        load_vision_config(str(d))


def test_missing_file(tmp_path):
    """설정 파일이 없으면 경로를 알려 준다."""
    with pytest.raises(VisionConfigError, match="설정 파일이 없습니다"):
        load_vision_config(str(tmp_path))
