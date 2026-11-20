"""
==============================================================================
test_config.py
설정 읽기(config.py)의 단위 시험이다: 단위 변환, 실제 YAML 읽기, 검사. ROS 없이 돌아간다.

[사용] cd src/kitting_vision && python3 -m pytest test/test_config.py -q
[근거] D08 8절, D06 2.4·6절, CONVENTIONS 3절 (설정 키 단위)
[주의] D08은 설정 시험에 번호를 주지 않았다. 그래서 이 파일의 시험에는 VT 번호가 없다.
==============================================================================
"""

import math
import shutil

# replace: frozen dataclass 의 일부 필드만 바꾼 새 객체를 만든다.
from dataclasses import replace

import pytest

from kitting_vision import config
from kitting_vision.color_seg import ColorRange


# ---------------- 단위 변환 (CONVENTIONS 3절) ----------------
def test_convert_units_renames_and_scales():
    """_mm 는 m 로, _deg 는 rad 로 바꾸고 키 이름도 바꾼다. _s 와 단위 없는 키는 그대로다."""
    out = config.convert_units(
        {"a_mm": 25, "b_deg": 180, "c_s": 0.3, "ratio": 0.6, "xy_mm": [-165, -86.5], "n": None}
    )
    assert out["a_m"] == pytest.approx(0.025)
    assert out["b_rad"] == pytest.approx(math.pi)
    assert out["c_s"] == 0.3 and out["ratio"] == 0.6 and out["n"] is None
    assert out["xy_m"] == pytest.approx([-0.165, -0.0865])
    assert "a_mm" not in out and "b_deg" not in out


def test_convert_units_keeps_null_and_recurses():
    """null(실측 전)은 그대로 두고, 안쪽 dict 와 목록 안의 dict 도 바꾼다."""
    out = config.convert_units({"outer": {"z_mm": None, "rows": [{"h_mm": 50}]}, "ok": True})
    assert out["outer"]["z_m"] is None
    assert out["outer"]["rows"][0]["h_m"] == pytest.approx(0.05)
    assert out["ok"] is True


# ---------------- 실제 설정 파일 ----------------
def test_real_vision_yaml_matches_d08_defaults(real_cfg):
    """저장소의 vision.yaml 이 읽히고, 값이 D08 8절의 기본값을 SI로 바꾼 것과 같다."""
    v = real_cfg.vision
    assert v.processing.settle_time_s == pytest.approx(0.3)
    assert v.processing.n_frames == 3
    assert v.processing.roi_half_size_m == pytest.approx(0.040)
    assert v.processing.top_band_m == pytest.approx(0.006)
    assert v.processing.max_invalid_depth_ratio == pytest.approx(0.3)
    assert v.block.size_tolerance_m == pytest.approx(0.005)
    assert v.block.tilt_max_rad == pytest.approx(math.radians(5))
    assert v.block.color_min_share == pytest.approx(0.6)
    assert v.block.finger_thickness_m == pytest.approx(0.018)
    assert v.block.finger_depth_m == pytest.approx(0.012)
    assert v.block.handle_drop_m == pytest.approx(0.025)
    assert v.stock.height_tolerance_m == pytest.approx(0.006)
    assert v.stock.min_visible_ratio == pytest.approx(0.9)
    assert v.stock.min_valid_depth_ratio == pytest.approx(0.8)
    assert v.stock.stray_min_height_m == pytest.approx(0.020)
    assert v.inspect.empty_margin_m == pytest.approx(0.005)
    assert v.inspect.seat_tolerance_m == pytest.approx(0.004)
    assert v.inspect.extra_min_height_m == pytest.approx(0.010)
    assert v.inspect.box_move_tolerance_m == pytest.approx(0.003)
    assert v.inspect.box_move_tolerance_rad == pytest.approx(math.radians(2))
    assert v.calibration.ref_marker_id == 0
    assert v.calibration.max_position_error_m == pytest.approx(0.003)
    assert v.calibration.max_angle_error_rad == pytest.approx(math.radians(2))
    assert v.markers.dictionary == "DICT_4X4_50"
    assert v.markers.ref_marker_size_m == pytest.approx(0.040)
    assert v.markers.box_marker_size_m == pytest.approx(0.030)
    assert [c.name for c in v.colors.ranges] == [
        "red",
        "orange",
        "yellow",
        "green",
        "blue",
        "purple",
    ]
    assert v.colors.ranges[0].h_ranges == ((0, 8), (170, 179))  # 빨강은 두 구간 (D08 4.1)


def test_real_products_and_boxes(real_cfg):
    """품목 9종과 키트 2종이 읽히고, 블록 높이와 구멍 값이 m 로 바뀌어 있다."""
    assert len(real_cfg.products) == 9
    assert real_cfg.products["1x1_yellow"].stack_height_m == pytest.approx(0.025)
    assert real_cfg.products["2x2_red"].stack_height_m == pytest.approx(0.050)
    assert real_cfg.product_for_slot("S7").item_code == "1x2_purple"
    basic = real_cfg.boxes["BASIC"]
    assert basic.marker_id == 10 and len(basic.holes) == 9
    assert basic.holes[0].xy_m == pytest.approx((-0.165, -0.0865))
    assert basic.holes[0].depth_m == pytest.approx(0.040)
    assert basic.holes[1].seated_top_m == pytest.approx(0.010)
    assert real_cfg.box_for_marker(11).box_type == "PREMIUM"
    assert real_cfg.box_for_marker(99) is None


def test_unmeasured_values_become_warnings_not_errors(real_cfg):
    """실측 전 값(null)은 시작을 막지 않고 warnings 로 모인다. 색 범위 시작값도 알린다."""
    assert all(w.startswith("[실측 필요]") for w in real_cfg.warnings)
    if not real_cfg.hand_eye.measured:
        assert any("hand_eye.yaml" in w for w in real_cfg.warnings)
    if real_cfg.vision.colors.measured_on is None:
        assert any("colors" in w for w in real_cfg.warnings)


def test_hand_eye_frames(real_cfg):
    """hand_eye.yaml 의 좌표계 이름이 읽힌다. 자식은 camera_link (11/18 확정)."""
    assert real_cfg.hand_eye.child_frame == "camera_link"
    assert real_cfg.hand_eye.parent_frame  # 미정 (초기값 tool0)


# ---------------- 검사 ----------------
def test_check_rejects_overlapping_hue(cfg):
    """색끼리 h 구간이 겹치면 시작하지 않는다 (D13 6.3의 2)."""
    ranges = cfg.vision.colors.ranges + (ColorRange("pink", ((165, 175),), 50, 50),)
    bad = replace(cfg, vision=replace(cfg.vision, colors=replace(cfg.vision.colors, ranges=ranges)))
    # pytest.raises: 블록 안에서 그 예외가 나야 통과한다.
    with pytest.raises(config.ConfigError, match="겹칩니다"):
        config.check_config(bad)


def test_check_rejects_bad_ratio_and_quaternion(cfg):
    """비율이 0 ~ 1을 벗어나거나 쿼터니언 크기가 1이 아니면 오류로 모아서 알린다."""
    stock = replace(cfg.vision.stock, min_visible_ratio=1.5)
    hand_eye = replace(
        cfg.hand_eye, translation_m=(0.0, 0.0, 0.1), rotation_quat_xyzw=(0.0, 0.0, 0.0, 2.0)
    )
    bad = replace(cfg, vision=replace(cfg.vision, stock=stock), hand_eye=hand_eye)
    with pytest.raises(config.ConfigError) as err:
        config.check_config(bad)
    assert "min_visible_ratio" in str(err.value) and "rotation_quat_xyzw" in str(err.value)


def test_check_rejects_marker_id_clash(cfg):
    """상자 마커 번호가 기준 마커 번호와 같으면 오류다 (D08 6절)."""
    boxes = dict(cfg.boxes)
    boxes["BASIC"] = replace(boxes["BASIC"], marker_id=cfg.vision.calibration.ref_marker_id)
    with pytest.raises(config.ConfigError, match="기준 마커"):
        config.check_config(replace(cfg, boxes=boxes))


def test_missing_key_names_the_place(tmp_path, config_dir):
    """vision.yaml 에 키가 빠지면 어느 구역의 무슨 키인지 알려 준다."""
    for name in ("vision.yaml", "hand_eye.yaml", "products.yaml", "boxes.yaml", "cell.yaml"):
        shutil.copy(f"{config_dir}/{name}", tmp_path / name)
    path = tmp_path / "vision.yaml"
    text = path.read_text(encoding="utf-8").replace("  n_frames: 3\n", "")
    path.write_text(text, encoding="utf-8")
    with pytest.raises(config.ConfigError, match="processing.*n_frames"):
        config.load_config(str(tmp_path))


def test_missing_file_is_an_error(tmp_path):
    """설정 파일이 없으면 ConfigError 다. 노드는 시작하지 않는다."""
    with pytest.raises(config.ConfigError, match="설정 파일이 없습니다"):
        config.load_config(str(tmp_path))


def test_cell_slots_are_parsed_with_units():
    """cell.yaml slots 의 yaw_deg 는 rad 로 바뀌고, null 이 섞인 자리는 실측 전으로 본다."""
    data = config.convert_units(
        {
            "slots": {
                "S1": {"center_xy_m": [0.3, 0.1], "floor_z_m": 0.02, "yaw_deg": 90},
                "S2": {"center_xy_m": [None, None], "floor_z_m": None, "yaw_deg": None},
            },
            "ref_marker": {"id": 0, "xyz_m": [None, None, None]},
        }
    )
    slots, ref = config.parse_cell(data)
    assert slots["S1"].measured and slots["S1"].yaw_rad == pytest.approx(math.pi / 2)
    assert not slots["S2"].measured and slots["S2"].center_xy_m is None
    assert ref.marker_id == 0 and ref.xyz_m is None
