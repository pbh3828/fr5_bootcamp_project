"""image_capture.py 시험: 남길 순간 판단, 영상 변환, 파일 이름, JPEG 저장 (12-03 추가)."""

from pathlib import Path

import numpy as np
import pytest

from kitting_recorder import image_capture as capture


def test_capture_reason() -> None:
    assert capture.capture_reason("HALT", 102, "구멍 3: 못 잡음", False) == "fail"
    assert capture.capture_reason("WARN", 101, "구멍 3: 재시도 2/3", False) == "fail"
    assert capture.capture_reason("INFO", 0, "06 검사 1회: 9개 중 9개 합격", False) == "inspect"
    assert capture.capture_reason("INFO", 0, "구멍 8 완료", False) == "hole_done"
    assert capture.capture_reason("INFO", 0, "구멍 8: 손으로 끼운 블록 확인됨", False) == "hole_done"
    assert capture.capture_reason("INFO", 0, "주문 ORD-0005 접수", False) is None
    assert capture.capture_reason("WARN", 0, "구멍 8 완료", False) is None  # 코드 0 경고
    assert capture.capture_reason("CRITICAL", 301, "1x1 노랑 재고 0", True) is None  # 재고 메시지


def test_hole_from_text() -> None:
    assert capture.hole_from_text("구멍 7: 빈손으로 집음(P5), 재시도 2/3") == 7
    assert capture.hole_from_text("06 검사 1회: 9개 중 8개 합격") is None


@pytest.mark.parametrize(  # 같은 시험을 encoding 마다 한 번씩 돈다
    "encoding, pixel",
    [("bgr8", [10, 20, 30]), ("rgb8", [30, 20, 10]), ("bgra8", [10, 20, 30, 255]),
     ("rgba8", [30, 20, 10, 255])],
)
def test_image_to_bgr_color_order(encoding: str, pixel: list) -> None:
    width, height, padding = 3, 2, 2
    row = bytes(pixel * width) + bytes(padding)  # 줄 끝 빈 바이트 2개
    image = capture.image_to_bgr(encoding, height, width, len(row), row * height)
    assert image.shape == (2, 3, 3)
    assert image[1, 2].tolist() == [10, 20, 30]  # 언제나 B, G, R


def test_image_to_bgr_mono_and_errors() -> None:
    image = capture.image_to_bgr("mono8", 1, 2, 2, bytes([7, 9]))
    assert image[0, 1].tolist() == [9, 9, 9]
    with pytest.raises(ValueError):
        capture.image_to_bgr("16UC1", 1, 1, 2, bytes(2))
    with pytest.raises(ValueError):
        capture.image_to_bgr("bgr8", 2, 2, 6, bytes(6))  # 한 줄 모자람


def test_path_and_save(tmp_path: Path) -> None:
    relative = capture.image_relative_path(
        "ORD-0005", "2026-12-03 18:20:05", "fail", 102, "webcam"
    )
    assert relative == "images/2026-12-03/ORD-0005_182005_fail_102_webcam.jpg"
    assert capture.image_relative_path("", "2026-12-03 18:20:05", "fail", 211, "judge").startswith(
        "images/2026-12-03/SYS_182005"
    )
    path = tmp_path / relative
    capture.save_jpeg(np.zeros((4, 6, 3), dtype=np.uint8), path)
    assert path.read_bytes()[:2] == b"\xff\xd8"  # JPEG 시작 표시
    assert capture.unique_path(path).name == "ORD-0005_182005_fail_102_webcam_2.jpg"
