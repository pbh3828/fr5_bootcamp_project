"""
==============================================================================
test_live_view.py (kitting_vision)
대시보드 실시간 검출 그림(live_view: build_overlay, compose, draw_live)과
vision.yaml processing.live_view_hz, live_view_fps 를 본다.

[사용] cd src/kitting_vision && python3 -m pytest -q test/test_live_view.py
[근거] 12-02 문강호 요청 (리얼센스 칸 실시간 검출 표시)
[이력] 12-02 문강호 추가
==============================================================================
"""

import dataclasses
import math
import shutil
from pathlib import Path

import numpy as np
import pytest
import yaml
from synth_scene import Scene, add_kit_box, color_for

from kitting_vision import live_view
from kitting_vision.config import BoxPlace, VisionConfigError, load_vision_config

#: 상자 바닥 높이 (base z, m). 받침판 윗면(마커 면)이 z = 0 (test_locate_box 와 같음)
FLOOR_Z = -0.029
#: 시험용 지그 자리
JIG = (0.40, 0.0, 0.0)


@pytest.fixture(scope="module")
def jig_bundle(vision_config):
    """지그의 PREMIUM 상자 (구멍 3 에 1x2 보라) + 상자 밖 블록 셋 (1x1 빨강, 1x2 노랑, 2x2 초록)."""
    config = dataclasses.replace(vision_config, box_jig=BoxPlace(JIG, 0.0))
    scene = Scene((0.20, 0.62), (-0.20, 0.20), floor_z=FLOOR_Z)
    add_kit_box(scene, config, "PREMIUM", JIG, math.radians(1.5), {3: ("1x2_purple", "ok")})
    scene.add_block(0.27, 0.115, 0.0, (0.025, 0.025), FLOOR_Z, color_for(config, "red"))
    scene.add_block(0.35, 0.115, 0.0, (0.050, 0.025), FLOOR_Z, color_for(config, "yellow"))
    scene.add_2x2(0.47, 0.112, 0.0, FLOOR_Z, color_for(config, "green"))
    return config, scene.render((0.40, 0.0, 0.40))


def test_size_name():
    assert live_view.size_name((24.0, 26.0), 25.0, 8.0) == "1x1"
    assert live_view.size_name((26.0, 49.0), 25.0, 8.0) == "1x2"
    assert live_view.size_name((48.0, 52.0), 25.0, 8.0) == "2x2"
    assert live_view.size_name((25.0, 80.0), 25.0, 8.0) == ""


def test_color_blobs_have_color_and_size(jig_bundle):
    """상자 밖 세 블록이 색과 크기 이름으로 잡히고, 구멍 3 의 보라 1x2 도 잡힌다."""
    config, bundle = jig_bundle
    found = {(blob.color, blob.size) for blob in live_view.find_color_blobs(bundle, config)}
    assert {("red", "1x1"), ("yellow", "1x2"), ("green", "2x2"), ("purple", "1x2")} <= found


def test_draw_live_marks_box_holes(jig_bundle, tmp_path):
    """상자 마커로 PREMIUM 구멍 9 개를 그리고, 찬 구멍 하나를 센다. 그림 크기는 영상과 같다."""
    config, bundle = jig_bundle
    image, summary = live_view.draw_live(bundle, config, tf_ok=False, hz=2.0)
    assert image.shape == bundle.color_bgr.shape
    assert "PREMIUM(1/9)" in summary
    assert "no TF" in summary
    assert (image != bundle.color_bgr).any()


def test_overlay_rides_on_new_frames(jig_bundle):
    """검출 표시판을 다른(새) 컬러 장에 얹는다. 표시 밖 픽셀은 새 장 그대로, 표시 자리는 판의 색."""
    config, bundle = jig_bundle
    overlay = live_view.build_overlay(bundle, config, tf_ok=True)
    assert overlay.mask.shape == bundle.color_bgr.shape[:2]
    assert overlay.mask.any()
    assert "PREMIUM(1/9)" in overlay.summary and "no TF" not in overlay.summary
    newer = np.full_like(bundle.color_bgr, 90)  # 다음 장 대신 회색 한 장
    image = live_view.compose(newer, bundle.stamp_s + 0.5, overlay, fps=15.0, hz=2.0)
    assert (newer == 90).all()  # 원래 장은 바꾸지 않는다
    lower = image[100:]  # 머리글(왼쪽 위 두 줄) 아래만 본다
    mask = overlay.mask[100:]
    assert (lower[~mask] == 90).all()
    assert (lower[mask] == overlay.layer[100:][mask]).all()


def test_stale_overlay_is_not_drawn(jig_bundle):
    """표시판이 STALE_OVERLAY_S 보다 오래되거나 크기가 다르면 얹지 않는다."""
    config, bundle = jig_bundle
    overlay = live_view.build_overlay(bundle, config)
    newer = np.full_like(bundle.color_bgr, 90)
    late = bundle.stamp_s + live_view.STALE_OVERLAY_S + 0.1
    assert (live_view.compose(newer, late, overlay)[100:] == 90).all()
    small = np.full((120, 160, 3), 90, dtype=np.uint8)
    assert live_view.compose(small, bundle.stamp_s, overlay).shape == small.shape
    assert (live_view.compose(newer, bundle.stamp_s, None)[100:] == 90).all()


def _copy_config(source: str, destination: Path) -> Path:
    folder = destination / "config"
    shutil.copytree(source, folder)
    return folder


def _set_processing(folder: Path, key: str, value) -> None:
    path = folder / "vision.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if value is None:
        data["processing"].pop(key, None)
    else:
        data["processing"][key] = value
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


def _set_live_hz(folder: Path, value) -> None:
    _set_processing(folder, "live_view_hz", value)


def test_live_view_hz_default_and_range(config_dir, tmp_path):
    """키가 없으면 2.0 Hz, 0 은 끔, 범위 밖·문자열은 시작하지 않는다."""
    folder = _copy_config(config_dir, tmp_path)
    assert load_vision_config(config_dir).processing.live_view_hz == pytest.approx(2.0)
    _set_live_hz(folder, None)
    assert load_vision_config(str(folder)).processing.live_view_hz == pytest.approx(2.0)
    _set_live_hz(folder, 0)
    assert load_vision_config(str(folder)).processing.live_view_hz == 0.0
    for bad in (9.0, -1.0, "fast"):
        _set_live_hz(folder, bad)
        with pytest.raises(VisionConfigError, match="live_view_hz"):
            load_vision_config(str(folder))


def test_live_view_fps_default_and_range(config_dir, tmp_path):
    """키가 없으면 15 장/s, 0·음수·30 초과·문자열은 시작하지 않는다 (끄기는 live_view_hz 0)."""
    folder = _copy_config(config_dir, tmp_path)
    assert load_vision_config(config_dir).processing.live_view_fps == pytest.approx(15.0)
    _set_processing(folder, "live_view_fps", None)
    assert load_vision_config(str(folder)).processing.live_view_fps == pytest.approx(15.0)
    _set_processing(folder, "live_view_fps", 30)
    assert load_vision_config(str(folder)).processing.live_view_fps == pytest.approx(30.0)
    for bad in (0, -1.0, 60.0, "smooth"):
        _set_processing(folder, "live_view_fps", bad)
        with pytest.raises(VisionConfigError, match="live_view_fps"):
            load_vision_config(str(folder))
