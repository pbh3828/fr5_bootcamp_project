"""
==============================================================================
test_config.py (kitting_vision)
config.py 가 설정 다섯 파일(vision·hand_eye·cell·boxes·products)을 맞게 읽고, 틀린 값을 막는지
확인한다.

[사용] cd src/kitting_vision && python3 -m pytest -q test/test_config.py
[근거] D08 9.1, CONVENTIONS 3절 (판단 로직은 순수 Python 으로 시험)
[주의] 저장소의 실제 YAML 을 읽는다. 실측 값을 채우면 '보정 전' 시험의 기대가 바뀌므로
       그때는 test_repo_config_loads 의 hand_eye 줄과 test_cell_not_measured 를 함께 고친다.
[이력] 11-27 빈 틀 (vision·hand_eye 두 파일).
       11-28 비전 다음 단계: 다섯 파일 복사, 새 키 두 개(block_min_height_mm, corner_refine),
       cell·boxes·products 읽기 시험 추가
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  qx, qy, qz, qw (xyzw): 쿼터니언(quaternion, 사원수) 성분. 회전을 숫자 4개로, w 가 실수부
  HSV: 색상(Hue, H)·채도(Saturation, S)·명도(Value, V) 로 나눈 색. OpenCV 는 H 0~179, S·V 0~255
  h_ranges, s_min, v_min: 색마다 H 범위, S 최솟값, V 최솟값 (vision.yaml 색 키를 따름)
  ID, _id: 식별 번호(identifier). 예: slot_id 자리 이름(S1 등)
  이름 끝 단위: _m 미터, _mm 밀리미터, _rad 라디안
  공유 yaml 키를 따른 짧은 이름: n 개수(number), ref 기준(reference), quat 쿼터니언
  pytest.approx: 작은 오차를 허용하는 같음 비교 (approximately). abs 는 허용 오차
  tmp_path: pytest 가 시험마다 만들어 주는 빈 임시 폴더
==============================================================================
"""

import math
import shutil
from pathlib import Path

import pytest
import yaml

from kitting_vision.config import (
    BOXES_FILE,
    CELL_FILE,
    HAND_EYE_FILE,
    PRODUCTS_FILE,
    VISION_FILE,
    ColorRange,
    VisionConfigError,
    load_vision_config,
)

#: load_vision_config 가 읽는 다섯 파일. 하나라도 없으면 시작하지 않는다
ALL_FILES = (VISION_FILE, HAND_EYE_FILE, CELL_FILE, BOXES_FILE, PRODUCTS_FILE)


def _copy_config(source: str, destination: Path) -> Path:
    """실제 설정 다섯 파일을 임시 폴더에 복사한다 (원본은 건드리지 않는다).

    [주의] 11-27 빈 틀은 두 파일만 복사했다. 다음 단계부터 config.py 가 다섯 파일을 모두 읽으므로
           다섯 개를 복사하지 않으면 '설정 파일이 없습니다' 로 시험이 실패한다.
    """
    for name in ALL_FILES:
        shutil.copy(Path(source) / name, destination / name)
    return destination


def _edit(path: Path, change) -> None:
    """YAML 을 읽어 change(dict) 로 고친 뒤 다시 쓴다. 주석은 사라져도 된다 (시험용 복사본)."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


def test_repo_config_loads(config_dir):
    """저장소 설정을 읽고 SI 로 바꾼다."""
    config = load_vision_config(config_dir)
    assert config.base_frame == "base_link"
    assert config.topics.color.endswith("color/image_raw")
    # 40 mm → 0.04 m, 3 mm → 0.003 m, 2도 → rad
    assert config.markers.ref_marker_size_m == pytest.approx(0.040)
    assert config.calibration.max_position_error_m == pytest.approx(0.003)
    assert config.calibration.max_angle_error_rad == pytest.approx(math.radians(2.0))
    assert config.calibration.fail_code == 211
    # 11-28 새 키 두 개 (D08 8절 예시에 있던 키)
    assert config.processing.block_min_height_m == pytest.approx(0.010)
    assert config.markers.corner_refine == "SUBPIX"
    # 색 여섯 개. 범위 값은 실측(hsv_check)으로 바뀌므로 여기서는 값을 보지 않는다 (11-27)
    assert set(config.colors) == {"red", "orange", "yellow", "green", "blue", "purple"}
    assert all(color_range.h_ranges for color_range in config.colors.values())
    # 11-27 현재 Hand-Eye 는 보정 전이다 (값을 채우면 이 줄을 고친다)
    assert config.hand_eye.parent_frame == "flange"
    # 보정을 했든 안 했든 ready 와 not_ready 는 서로 맞아야 한다 (값에 매이지 않는 시험, 12-01)
    hand_eye_reason = any(HAND_EYE_FILE in reason for reason in config.not_ready())
    assert config.hand_eye.ready == (not hand_eye_reason)


def test_hand_eye_filled(config_dir, tmp_path):
    """보정 값을 채우면 ready 가 되고 not_ready 에서 빠진다."""
    config_copy = _copy_config(config_dir, tmp_path)

    def fill(data):
        data["translation_m"] = [0.0, -0.08, 0.04]
        data["rotation_quat_xyzw"] = [0.0, 0.0, 0.0, 1.0]
        data["measured_on"] = "2026-11-28"

    _edit(config_copy / HAND_EYE_FILE, fill)
    config = load_vision_config(str(config_copy))
    assert config.hand_eye.ready
    assert config.hand_eye.translation_m == (0.0, -0.08, 0.04)
    assert config.hand_eye.measured_on == "2026-11-28"
    assert not any(HAND_EYE_FILE in reason for reason in config.not_ready())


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
    config_copy = _copy_config(config_dir, tmp_path)

    def bad(data):
        data["translation_m"] = translation
        data["rotation_quat_xyzw"] = rotation

    _edit(config_copy / HAND_EYE_FILE, bad)
    # pytest.raises: 블록 안에서 그 예외가 나야 통과한다. match 는 문구 일부.
    with pytest.raises(VisionConfigError, match=words):
        load_vision_config(str(config_copy))


def test_color_range_wraps_around():
    """0 과 179 를 넘나드는 색은 두 구간으로 두고, 두 구간 모두 그 색으로 본다."""
    red = ColorRange("red", ((0, 8), (170, 179)), 100, 70)
    assert red.contains_hue(175) and red.contains_hue(3)
    assert not red.contains_hue(30)


def test_color_overlap_rejected(config_dir, tmp_path):
    """두 색의 H 범위가 겹치면 시작하지 않는다 (vision.yaml colors 머리말)."""
    config_copy = _copy_config(config_dir, tmp_path)

    def overlap(data):
        # 실측 값과 상관없이 두 색만 두고 H 8 에서 겹치게 한다
        data["colors"] = {
            "measured_on": None,
            "red": {"h": [[0, 8]], "s_min": 100, "v_min": 70},
            "orange": {"h": [[8, 20]], "s_min": 100, "v_min": 70},
        }

    _edit(config_copy / VISION_FILE, overlap)
    with pytest.raises(VisionConfigError, match="H 8"):
        load_vision_config(str(config_copy))


def test_missing_file(tmp_path):
    """설정 파일이 없으면 경로를 알려 준다."""
    with pytest.raises(VisionConfigError, match="설정 파일이 없습니다"):
        load_vision_config(str(tmp_path))


@pytest.mark.parametrize(
    "key_path, value, words",
    [
        (("markers", "corner_refine"), "SUBPIXEL", "corner_refine"),  # 이름 틀림
        (("processing", "block_min_height_mm"), -5, "block_min_height_mm"),  # 0 이하
    ],
)
def test_new_keys_rejected(config_dir, tmp_path, key_path, value, words):
    """11-28 새 키 두 개도 틀린 값이면 시작하지 않는다."""
    config_copy = _copy_config(config_dir, tmp_path)

    def bad(data):
        section, key = key_path
        data[section][key] = value

    _edit(config_copy / VISION_FILE, bad)
    with pytest.raises(VisionConfigError, match=words):
        load_vision_config(str(config_copy))


def test_other_part_files(config_dir):
    """cell·boxes·products 에서 A 가 쓰는 값을 읽는다 (읽기만 함)."""
    config = load_vision_config(config_dir)
    # 자리 아홉 개와 품목 아홉 개, 품목마다 자리가 있다
    assert set(config.slots) == {f"S{number}" for number in range(1, 10)}
    assert len(config.products) == 9
    assert all(product.slot_id in config.slots for product in config.products.values())
    # 상자 두 종류. 마커 10 BASIC, 11 PREMIUM, 2x2 구멍 1·2개, 구멍 9개
    assert config.box_by_marker(10).box_type == "BASIC"
    assert config.box_by_marker(11).box_type == "PREMIUM"
    assert config.boxes["BASIC"].n_2x2 == 1 and config.boxes["PREMIUM"].n_2x2 == 2
    assert all(len(box.holes) == 9 for box in config.boxes.values())
    # 받침판 25 mm, 가이드 벽 11 mm (11-27 실물)
    assert config.box_structure.plate_above_floor_m == pytest.approx(0.025)
    assert config.box_structure.guide_wall_m == pytest.approx(0.011)


def test_cell_not_measured(config_dir, tmp_path):
    """cell.yaml 실측 값이 null 이면 not_ready 에 자리·기준 마커·지그가 나온다.

    [!] 저장소 cell.yaml 은 B 가 채워 가므로, 복사본에서 값을 null 로 바꿔 시험한다 (12-01).
    """
    config_copy = _copy_config(config_dir, tmp_path)

    def clear(data):
        for row in data["slots"].values():
            row["center_xy_m"] = [None, None]
            row["floor_z_m"] = None
        data["ref_marker"]["xyz_m"] = [None, None, None]
        data["box_jig"] = {"xyz_m": [None, None, None], "yaw_deg": None}

    _edit(config_copy / CELL_FILE, clear)
    config = load_vision_config(str(config_copy))
    reasons = " ".join(config.not_ready())
    assert "ref_marker" in reasons
    assert "box_jig" in reasons
    assert not any(slot.measured for slot in config.slots.values())


def test_boxes_rejects_wrong_n_2x2(config_dir, tmp_path):
    """n_2x2 가 실제 2x2 구멍 수와 다르면 시작하지 않는다 (상자를 잘못 알아보게 되므로)."""
    config_copy = _copy_config(config_dir, tmp_path)

    def bad(data):
        data["boxes"]["BASIC"]["n_2x2"] = 2

    _edit(config_copy / BOXES_FILE, bad)
    with pytest.raises(VisionConfigError, match="n_2x2"):
        load_vision_config(str(config_copy))


def test_products_rejects_duplicate_item(config_dir, tmp_path):
    """같은 item_code 가 두 번 나오면 시작하지 않는다 (C 노드와 같은 규칙, 12-02).

    [!] 그냥 두면 사전에서 뒤 줄이 앞 줄을 덮어 한 자리가 품목 없음이 된다.
        같은 크기·색을 두 자리에 둘 때는 S5 1x2_yellow_2 처럼 코드를 다르게 한다.
    """
    config_copy = _copy_config(config_dir, tmp_path)

    def duplicate(data):
        for row in data["products"]:
            if row["item_code"] == "1x2_yellow_2":
                row["item_code"] = "1x2_yellow"

    _edit(config_copy / PRODUCTS_FILE, duplicate)
    with pytest.raises(VisionConfigError, match="두 번"):
        load_vision_config(str(config_copy))


# ---------------- markers.box_marker_yaw_deg (12-01) ----------------
def test_box_marker_yaw_loaded(config_dir, tmp_path):
    """{마커 번호: 도} 를 rad 로 읽고, 키가 없으면 빈 사전(모두 0°)이다."""
    config_copy = _copy_config(config_dir, tmp_path)

    def set_turn(data):
        data["markers"]["box_marker_yaw_deg"] = {10: 0.0, 11: 180.0}

    _edit(config_copy / VISION_FILE, set_turn)
    config = load_vision_config(str(config_copy))
    assert config.markers.box_marker_yaw_rad == {10: 0.0, 11: pytest.approx(math.pi)}

    def drop_turn(data):
        data["markers"].pop("box_marker_yaw_deg", None)

    _edit(config_copy / VISION_FILE, drop_turn)
    assert load_vision_config(str(config_copy)).markers.box_marker_yaw_rad == {}


@pytest.mark.parametrize(
    ("value", "words"),
    [
        ({99: 180.0}, "마커 99"),
        ({11: "거꾸로"}, "숫자가 아닙니다"),
        ({11: 400.0}, "−360 ~ 360"),
        ([11, 180.0], "사전이어야"),
    ],
)
def test_box_marker_yaw_rejects(config_dir, tmp_path, value, words):
    """상자 마커가 아닌 번호, 숫자가 아닌 값, 범위 밖, 사전이 아닌 값은 노드가 시작하지 않는다."""
    config_copy = _copy_config(config_dir, tmp_path)

    def set_turn(data):
        data["markers"]["box_marker_yaw_deg"] = value

    _edit(config_copy / VISION_FILE, set_turn)
    with pytest.raises(VisionConfigError, match=words):
        load_vision_config(str(config_copy))


def test_calibration_check_switch(config_dir, tmp_path):
    """calibration.check_enabled: 없으면 켬, false 면 끔(not_ready 에 알림), 문자열은 거부.

    [이력] 12-02 문강호 추가
    """
    config_copy = _copy_config(config_dir, tmp_path)

    def drop(data):
        data["calibration"].pop("check_enabled", None)

    _edit(config_copy / VISION_FILE, drop)
    assert load_vision_config(str(config_copy)).calibration.check_enabled is True

    def turn_off(data):
        data["calibration"]["check_enabled"] = False

    _edit(config_copy / VISION_FILE, turn_off)
    config = load_vision_config(str(config_copy))
    assert config.calibration.check_enabled is False
    assert any("check_enabled" in reason for reason in config.not_ready())

    def text_value(data):
        data["calibration"]["check_enabled"] = "false"

    _edit(config_copy / VISION_FILE, text_value)
    with pytest.raises(VisionConfigError, match="check_enabled"):
        load_vision_config(str(config_copy))


def test_stock_shelf_keys(config_dir, tmp_path):
    """stock.count_whole_shelf·shelf_margin_mm·allowed_colors: 저장소 값, 키가 없을 때 기본값.

    [이력] 12-02 문강호 추가 (보관대 전체 세기)
    """
    stock_rules = load_vision_config(config_dir).stock
    assert stock_rules.count_whole_shelf is True
    assert stock_rules.shelf_margin_m == pytest.approx(0.020)
    assert dict(stock_rules.allowed_colors) == {
        "1x1": ("yellow", "orange", "purple"),
        "1x2": ("yellow", "orange", "purple"),
        "2x2": ("red", "green", "blue"),
    }
    config_copy = _copy_config(config_dir, tmp_path)

    def drop(data):
        for key in ("count_whole_shelf", "shelf_margin_mm", "allowed_colors"):
            data["stock"].pop(key, None)

    _edit(config_copy / VISION_FILE, drop)
    defaults = load_vision_config(str(config_copy)).stock
    assert defaults.count_whole_shelf is True
    assert defaults.shelf_margin_m == pytest.approx(0.020)
    assert dict(defaults.allowed_colors) == dict(stock_rules.allowed_colors)


@pytest.mark.parametrize(
    "key, value, words",
    [
        ("count_whole_shelf", "false", "count_whole_shelf"),  # 따옴표 문자열
        ("shelf_margin_mm", 500, "shelf_margin_mm"),  # 0 ~ 200 밖
        ("allowed_colors", {"3x3": ["red"]}, "모르는 크기"),
        ("allowed_colors", {"1x1": ["pink"]}, "colors 에 없는 색"),
        ("allowed_colors", ["yellow"], "allowed_colors"),  # 크기별 사전이 아님
    ],
)
def test_stock_shelf_keys_rejected(config_dir, tmp_path, key, value, words):
    """보관대 전체 세기 키가 틀리면 시작하지 않는다 (12-02 추가)."""
    config_copy = _copy_config(config_dir, tmp_path)

    def bad(data):
        data["stock"][key] = value

    _edit(config_copy / VISION_FILE, bad)
    with pytest.raises(VisionConfigError, match=words):
        load_vision_config(str(config_copy))
