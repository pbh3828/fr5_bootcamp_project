"""
==============================================================================
test_fake_config.py
fake_config.py(가짜 노드용 설정 읽기)의 단위 시험이다. ROS 없이 돈다.

[사용] python -m pytest src/kitting_fake/test/test_fake_config.py -q
[근거] D10 9.1·9.2 (products, boxes 형식), D09 9.1 (cell 형식), CONVENTIONS 3절 (단위)
==============================================================================
"""

from __future__ import annotations

import math

import pytest
from conftest import CONFIG_DIR, boxes_data, products_data

from kitting_fake.fake_config import (
    DEFAULT_JOINT_NAMES,
    FakeConfigError,
    load_fake_config,
    parse_boxes,
    parse_cell,
    parse_products,
)


def test_products_units_and_lookup(cfg):
    """품목 9종을 읽고, stack_height_mm을 m로 바꾸며, 자리로 품목을 찾는다."""
    assert len(cfg.products) == 9
    assert cfg.products["1x1_yellow"].stack_height_m == pytest.approx(0.025)
    assert cfg.products["2x2_red"].stack_height_m == pytest.approx(0.050)
    assert cfg.products["2x2_red"].capacity == 2
    assert cfg.product_for_slot("S7").item_code == "1x2_purple"
    assert cfg.product_for_slot("S99") is None
    assert cfg.items_of_size("2x2") == ["2x2_red", "2x2_blue", "2x2_green"]


def test_products_missing_key_is_error():
    """꼭 있어야 하는 키(slot_id)가 빠지면 어디서 빠졌는지와 함께 오류를 낸다."""
    data = products_data()
    del data["products"][0]["slot_id"]
    # pytest.raises: 블록 안에서 그 예외가 나야 통과하는 문법
    with pytest.raises(FakeConfigError, match="slot_id"):
        parse_products(data)


def test_products_duplicate_item_is_error():
    """같은 item_code가 두 번 나오면 오류를 낸다."""
    data = products_data()
    data["products"].append(dict(data["products"][0]))
    with pytest.raises(FakeConfigError, match="두 번"):
        parse_products(data)


def test_boxes_units_and_order():
    """상자 2종의 구멍 9개를 읽고, xy_mm을 m로 바꾸며, 번호 순서로 정렬한다."""
    boxes = parse_boxes(boxes_data())
    assert set(boxes) == {"BASIC", "PREMIUM"}
    basic = boxes["BASIC"]
    assert basic.marker_id == 10
    assert [h.hole_index for h in basic.holes] == list(range(9))
    assert basic.hole(0).hole_size == "2x2"
    assert basic.hole(0).x_m == pytest.approx(-0.095)
    assert basic.hole(0).y_m == pytest.approx(0.0)
    assert basic.hole(3).y_m == pytest.approx(-0.0465)
    # 깊이와 끼운 높이는 structure 블록의 값을 구멍 크기로 찾아 넣는다 (D10 9.2)
    assert basic.hole(0).depth_m == pytest.approx(0.040)  # 2x2
    assert basic.hole(1).depth_m == pytest.approx(0.015)  # 1x2
    assert basic.hole(1).seated_top_m == pytest.approx(0.010)  # 1x2
    assert basic.hole(0).seated_top_m == pytest.approx(0.006)  # 2x2 는 크기별 표의 다른 값
    assert basic.hole(99) is None
    # PREMIUM 구성: 1x1 3개, 1x2 4개, 2x2 2개 (D07 2절, 11/23 확정)
    sizes = [h.hole_size for h in boxes["PREMIUM"].holes]
    assert (sizes.count("1x1"), sizes.count("1x2"), sizes.count("2x2")) == (3, 4, 2)


def test_boxes_structure_null_values_become_zero_and_are_listed():
    """boxes.yaml structure의 null(실측 전)은 0.0으로 읽고 키 이름을 null_keys에 모은다."""
    data = boxes_data()
    data["structure"]["seated_top_by_size_mm"] = {"1x1": None, "1x2": None, "2x2": None}
    data["structure"]["depth_by_size_mm"] = {"1x1": None, "1x2": None, "2x2": None}
    null_keys: list[str] = []
    boxes = parse_boxes(data, null_keys)

    assert boxes["BASIC"].hole(0).depth_m == 0.0
    assert boxes["PREMIUM"].hole(8).seated_top_m == 0.0
    # 크기마다 한 번씩만 적는다 (구멍 18개마다 되풀이하지 않는다)
    assert sorted(null_keys) == [
        "boxes.yaml structure.depth_by_size_mm.1x1",
        "boxes.yaml structure.depth_by_size_mm.1x2",
        "boxes.yaml structure.depth_by_size_mm.2x2",
        "boxes.yaml structure.seated_top_by_size_mm.1x1",
        "boxes.yaml structure.seated_top_by_size_mm.1x2",
        "boxes.yaml structure.seated_top_by_size_mm.2x2",
    ]


def test_boxes_without_structure_block_reads_zero():
    """structure 블록이 없어도 가짜 노드는 켜진다. 높이는 0.0으로 읽는다."""
    data = boxes_data()
    del data["structure"]
    boxes = parse_boxes(data)  # null_keys를 넘기지 않아도 된다
    assert boxes["BASIC"].hole(0).depth_m == 0.0
    assert boxes["BASIC"].hole(0).seated_top_m == 0.0


def test_cell_null_values_become_zero_and_are_listed():
    """cell.yaml의 null(실측 전)은 0.0으로 읽고 키 이름을 null_keys에 모은다."""
    data = {
        "slots": {
            "S1": {
                "center_xy_m": [None, None],
                "floor_z_m": None,
                "yaw_deg": None,
                "camera_side": "+x",
            },
            "S2": {"center_xy_m": [0.30, -0.10], "floor_z_m": 0.02, "yaw_deg": 90.0},
        },
        "ng_tray": {"center_xy_m": [None, None], "floor_z_m": None},
        "poses_deg": {"HOME": [0, -90, 90, -90, -90, 0], "BOX_VIEW": None},
    }
    slots, ng_tray, poses, joints, null_keys = parse_cell(data, ["S1", "S2", "S3"])

    assert slots["S1"].floor_z_m == 0.0
    assert slots["S2"].x_m == pytest.approx(0.30)
    assert slots["S2"].floor_z_m == pytest.approx(0.02)
    assert slots["S2"].yaw_rad == pytest.approx(math.pi / 2)
    # cell.yaml에 없는 자리(S3)도 0.0으로 만들어 준다.
    assert slots["S3"].floor_z_m == 0.0
    assert "slots.S1.floor_z_m" in null_keys
    assert "slots.S3" in null_keys
    assert not any(key.startswith("slots.S2") for key in null_keys)
    assert ng_tray == (0.0, 0.0, 0.0)
    assert poses["HOME"][1] == pytest.approx(-math.pi / 2)
    # 티칭 전(null) 자세는 None으로 둔다.
    assert poses["BOX_VIEW"] is None
    assert joints == DEFAULT_JOINT_NAMES


def test_load_missing_folder_is_error(tmp_path):
    """설정 파일이 없으면 어느 파일이 없는지와 함께 오류를 낸다."""
    # tmp_path: pytest가 시험마다 만들어 주는 빈 임시 폴더
    with pytest.raises(FakeConfigError, match="products.yaml"):
        load_fake_config(tmp_path)


# 설정 파일은 모두 kitting_bringup/config 에 있다. 파일이 없으면 이 시험은 건너뛴다.
@pytest.mark.skipif(
    not (CONFIG_DIR / "products.yaml").is_file()
    or not (CONFIG_DIR / "boxes.yaml").is_file()
    or not (CONFIG_DIR / "cell.yaml").is_file(),
    reason="kitting_bringup/config에 products·boxes·cell.yaml이 아직 없음",
)
def test_load_real_config_files():
    """저장소의 실제 설정 파일을 가짜 노드가 읽을 수 있는지 확인한다."""
    cfg = load_fake_config(CONFIG_DIR)
    assert cfg.products, "품목이 하나도 없음"
    assert cfg.boxes, "상자가 하나도 없음"
    for product in cfg.products.values():
        assert product.slot_id in cfg.slots
        assert product.stack_height_m > 0
    # 구멍 표는 2x2 쪽부터 번호를 매긴다 (D10 9.2)
    assert [h.hole_size for h in cfg.boxes["BASIC"].holes[:3]] == ["2x2", "1x2", "1x2"]
    assert [h.hole_size for h in cfg.boxes["PREMIUM"].holes[:2]] == ["2x2", "2x2"]
    # 상자 높이는 실측값이 들어 있다. 11/27 BASIC 2x2 구멍에 4 mm 판을 깔아 세 크기 윗면이 같다
    basic = cfg.boxes["BASIC"]
    assert all(h.seated_top_m > 0.0 for h in basic.holes)
    assert basic.hole(0).seated_top_m == pytest.approx(basic.hole(1).seated_top_m)  # 2x2 = 1x2
    assert not any(key.startswith("boxes.yaml structure") for key in cfg.null_keys)
    # cell.yaml 의 자리 값은 아직 실측 전이라 null 로 알린다
    assert "slots.S1.floor_z_m" in cfg.null_keys


def test_box_stage_null_values_become_zero_and_are_listed():
    """cell.yaml box_stage 의 null(실측 전)은 0.0으로 읽고 키 이름을 null_keys에 모은다."""
    from kitting_fake.fake_config import parse_box_stage

    data = {
        "box_stage": {
            "BASIC": {"xyz_m": [None, None, None], "yaw_deg": None},
            "PREMIUM": {"xyz_m": [0.2, -0.3, 0.03], "yaw_deg": 90.0},
        }
    }
    null_keys: list[str] = []
    stage = parse_box_stage(data, null_keys)
    assert stage["BASIC"] == (0.0, 0.0, 0.0, 0.0)
    assert stage["PREMIUM"] == pytest.approx((0.2, -0.3, 0.03, math.pi / 2))
    assert "box_stage.BASIC.xyz_m[0]" in null_keys and "box_stage.BASIC.yaw_deg" in null_keys
    assert not any(key.startswith("box_stage.PREMIUM") for key in null_keys)
    assert parse_box_stage({}, []) == {}  # 키가 없으면 빈 사전
