"""
==============================================================================
test_camera.py
cv2 를 쓰는 부분(camera.py)의 시험이다: BGR → HSV 변환과 판단 영역 그리기.

[사용] cv2(OpenCV)가 설치된 환경에서만 돌아간다. 없으면 건너뛴다(skip).
         cd src/kitting_webcam && python3 -m pytest test/test_camera.py -q
[근거] D08 4.1 (OpenCV HSV, H 0~179), D12 7.4
[주의] 실물 웹캠은 쓰지 않는다. 만든 영상으로 색 변환과 판정이 이어지는지만 본다.
       웹캠을 열고 설정하는 부분(open_camera, apply_settings)은 실물에서 확인한다.
==============================================================================
"""

from dataclasses import replace

import numpy as np
import pytest

# importorskip: cv2 를 import 할 수 없으면 이 파일의 시험을 모두 건너뛴다.
pytest.importorskip("cv2")

from kitting_webcam import camera, held_block  # noqa: E402
from kitting_webcam.held_block import Roi  # noqa: E402

#: 시험에 쓰는 색 (BGR 순서, OpenCV 의 그림 형식)
BGR = {
    "yellow": (0, 220, 240),
    "purple": (200, 40, 150),
    "red": (30, 30, 220),
    "blue": (220, 90, 20),
}
GRAY = (120, 120, 120)  # 배경


def frame_with_block(color: str, roi: Roi, side: int) -> np.ndarray:
    """회색 640×360 영상의 판단 영역 가운데에 한 변 side 픽셀인 색 네모를 그린다."""
    frame = np.full((360, 640, 3), GRAY, dtype=np.uint8)
    cx, cy = roi.x + roi.width // 2, roi.y + roi.height // 2
    frame[cy - side // 2 : cy + side // 2, cx - side // 2 : cx + side // 2] = BGR[color]
    return frame


def test_bgr_frame_to_decision(cfg) -> None:
    """BGR 영상 → 판단 영역 HSV → 판정까지 이어진다 (색 범위는 실제 webcam.yaml)."""
    roi = Roi(260, 120, 120, 120)
    check = replace(cfg.check, roi=roi, min_block_area_px=200.0)
    for color, expected in [("yellow", "1x1_yellow"), ("purple", "1x1_purple"), ("red", "2x2_red")]:
        hsv = camera.to_hsv_roi(frame_with_block(color, roi, 40), roi)
        assert hsv.shape == (120, 120, 3)
        result = held_block.check_held_block(expected, hsv, check, cfg.items)
        assert result.code == 0 and result.detected_item == expected, color
    # 배경만 있으면 블록이 보이지 않는다 (103)
    empty = camera.to_hsv_roi(np.full((360, 640, 3), GRAY, dtype=np.uint8), roi)
    assert held_block.check_held_block("1x1_yellow", empty, check, cfg.items).code == 103


def test_draw_roi_keeps_original() -> None:
    """판단 영역 네모는 사본에만 그린다. 판정에 쓰는 원본은 그대로다."""
    frame = np.full((360, 640, 3), GRAY, dtype=np.uint8)
    marked = camera.draw_roi(frame, Roi(100, 100, 50, 50))
    assert (frame == GRAY).all()
    assert (marked != frame).any()
