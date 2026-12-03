"""
==============================================================================
debug_view.py (kitting_vision)
판정 결과를 컬러 영상 위에 그린다. node.py 가 /vision/debug_image 로 발행한다 (개발용).

[단계] 2단계부터 (서비스를 하나 살릴 때마다 그 서비스의 그림 함수를 쓴다)
[하는 일]
  - 자리 영역, 블록 윗면, 마커 테두리, 상자 구멍을 base 좌표에서 영상으로 투영해 선으로 그린다.
  - 왼쪽 위에 서비스 이름, 결과 코드, 한 줄 요약을 쓴다.
[색] 초록 = 정상(잡을 수 있음, OK), 빨강 = 문제(못 잡음, 틀림), 노랑 = 영역, 분홍 = 마커,
     회색 = 건너뜀, 주황 = 상자 위·자리 밖 블록
[사용] (node.py)
  image = debug_view.draw_detect(bundle, config, slot_id, result)
  → sensor_msgs/Image(bgr8) 로 바꿔 /vision/debug_image 에 발행
  보기: ros2 run rqt_image_view rqt_image_view /vision/debug_image
[근거] D08 2.1 (발행 /vision/debug_image, C 와 D 는 이 토픽에 의존하지 않음),
       vision.yaml processing.publish_debug_image
[!] cv2.putText 는 한글을 그리지 못한다(물음표로 나옴). 영상 위 글자는 영문·숫자만 쓴다.
    자세한 이유는 노드 로그(한글)에 남긴다.
[!] rclpy 를 import 하지 않는다. 그림만 만들고 발행은 node.py 가 한다.
[설계서와의 차이] D08 2.2 모듈 표에 없는 파일이다 (제안). node.py 가 길어지지 않게 나눴다.
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  np.ndarray: NumPy 의 n차원 배열(n-dimensional array). 같은 자료형 숫자를 표처럼 칸마다 담는다
  np: 배열 계산 패키지 NumPy 를 부르는 관례 별명 (import numpy as np)
  (H, W), (N, 3): 배열 모양. H 세로 픽셀 수, W 가로 픽셀 수, N·M 개수, 3 은 x·y·z 세 성분
  dtype: 배열 칸의 자료형(data type). 이름 끝 숫자는 비트 수 (uint8 은 8비트)
  uint, int, float: dtype 이름. 부호 없는 정수(uint8 은 0~255), 정수, 실수
  cv2: 영상 처리 패키지 OpenCV 의 Python 모듈 이름 (판 번호와 상관없이 cv2)
  FONT_HERSHEY_SIMPLEX: OpenCV 기본 글꼴. LINE_AA: 계단 없이 부드럽게 그린 선(anti-aliased)
  polylines: 점 여러 개를 차례로 잇는 꺾은선을 그린다
  x, y, z: 3차원 좌표 성분 (m). 어느 좌표계인지는 변수 이름이나 주석에 적었다
  yaw: z 축(위쪽) 둘레 회전각 (rad). 위에서 내려다볼 때 반시계 방향이 +
  BGR, RGB: 픽셀 색을 담는 순서. BGR 파랑·초록·빨강(OpenCV 기본), RGB 빨강·초록·파랑
  rclpy: ROS 2 의 Python 클라이언트 라이브러리 (ROS Client Library for Python)
  ROI: 관심 영역(region of interest). 영상이나 지도에서 실제로 살펴보는 부분
  ID, _id: 식별 번호(identifier). 예: marker_id 마커 번호, slot_id 자리 이름(S1 등)
  이름 끝 단위: _m 미터, _rad 라디안, _px 픽셀
  공유 yaml 키를 따른 짧은 이름: n 개수(number)
==============================================================================
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING

import cv2
import numpy as np

from kitting_vision import codes
from kitting_vision.geometry import FrameBundle, PlanarPose, project_base_points, rectangle_corners
from kitting_vision.marker import hole_footprint

# 아래 이름은 타입 표시에만 쓴다. 실행할 때는 import 하지 않으므로 2단계(marker 만 있을 때)에도
# 이 파일을 그대로 쓸 수 있다. TYPE_CHECKING 은 타입 검사 도구가 읽을 때만 True 다.
if TYPE_CHECKING:
    from kitting_vision.block_analyzer import Block
    from kitting_vision.config import VisionConfig
    from kitting_vision.inspector import InspectResult
    from kitting_vision.marker import CalibrationResult, LocateResult, MarkerPose
    from kitting_vision.stock import DetectResult, StockResult

# ---------------- 색 (BGR) ----------------
GREEN = (0, 200, 0)
RED = (0, 0, 255)
YELLOW = (0, 220, 255)
MAGENTA = (255, 0, 255)
GRAY = (160, 160, 160)
ORANGE = (0, 140, 255)
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)

#: 글자 크기 (영상 너비 1280 기준 0.6, 제안)
FONT_SCALE = 0.6
FONT = cv2.FONT_HERSHEY_SIMPLEX


# ---------------- 기본 그리기 ----------------
def _to_pixels(bundle: FrameBundle, points_base: np.ndarray) -> np.ndarray | None:
    """base 점들 → 정수 픽셀 (N, 2). 하나라도 카메라 뒤면 None (그리지 않음)."""
    uv, front = project_base_points(bundle, points_base)
    if not np.all(front):
        return None
    return np.round(uv).astype(np.int32)


def put_label(image: np.ndarray, text: str, origin: Sequence[int], color=WHITE) -> None:
    """검은 바탕 상자 위에 글자를 쓴다 (어느 바탕에서도 읽히게).

    [!] 글자 테두리(굵은 검정 + 가는 색)로 그리면 OpenCV 5 에서 굵기에 따라 글자 폭이 달라져
        두 글자가 어긋난다. 그래서 바탕 상자를 먼저 칠한다 (4.5 와 5 모두 같은 모양).
    """
    x, y = int(origin[0]), int(origin[1])
    (text_width, text_height), base = cv2.getTextSize(text, FONT, FONT_SCALE, 1)
    cv2.rectangle(image, (x - 2, y - text_height - 3), (x + text_width + 2, y + base), BLACK, -1)
    cv2.putText(image, text, (x, y), FONT, FONT_SCALE, color, 1, cv2.LINE_AA)


def draw_base_rectangle(
    image: np.ndarray,
    bundle: FrameBundle,
    center_xy: Sequence[float],
    z: float,
    yaw: float,
    half_u: float,
    half_v: float,
    color,
    label: str = "",
    thickness: int = 2,
) -> None:
    """base 의 회전 사각형(높이 z)을 영상에 그린다. label 은 사각형 왼쪽 위에."""
    pixels = _to_pixels(bundle, rectangle_corners(center_xy, half_u, half_v, yaw, z))
    if pixels is None:
        return
    cv2.polylines(image, [pixels.reshape(-1, 1, 2)], True, color, thickness, cv2.LINE_AA)
    if label:
        put_label(image, label, (pixels[:, 0].min(), pixels[:, 1].min() - 4), color)


def draw_point(image: np.ndarray, bundle: FrameBundle, pose: PlanarPose, color, label="") -> None:
    """base 점 하나를 원으로 그린다."""
    pixel = _to_pixels(bundle, np.array([[pose.x, pose.y, pose.z]]))
    if pixel is None:
        return
    cv2.circle(image, (int(pixel[0, 0]), int(pixel[0, 1])), 8, color, 2, cv2.LINE_AA)
    if label:
        put_label(image, label, (pixel[0, 0] + 10, pixel[0, 1]), color)


def draw_marker(image: np.ndarray, pose: MarkerPose | None, color=MAGENTA) -> None:
    """마커 테두리와 번호, +x 방향(첫 변)을 그린다."""
    if pose is None:
        return
    corners = np.round(pose.corners_px).astype(np.int32)
    cv2.polylines(image, [corners.reshape(-1, 1, 2)], True, color, 2, cv2.LINE_AA)
    cv2.line(
        image,
        tuple(int(coordinate) for coordinate in corners[0]),
        tuple(int(coordinate) for coordinate in corners[1]),
        RED,
        3,
        cv2.LINE_AA,
    )
    put_label(
        image,
        f"id {pose.marker_id} {pose.method}",
        (corners[:, 0].max() + 6, corners[:, 1].min()),
        color,
    )


def draw_header(image: np.ndarray, lines: Iterable[str]) -> None:
    """왼쪽 위에 여러 줄 글자."""
    y = 24
    for line in lines:
        put_label(image, line, (10, y))
        y += 24


def draw_blocks(image: np.ndarray, bundle: FrameBundle, blocks: Iterable[Block]) -> None:
    """블록 윗면 사각형. 초록 = 잡을 수 있음, 빨강 = 못 잡음 (기울기, 틈, 크기 모름)."""
    for block in blocks:
        rectangle = block.face.rectangle
        color = GREEN if block.graspable else RED
        name = block.item_code or f"{block.size or '?'}_{block.color or '?'}"
        draw_base_rectangle(
            image,
            bundle,
            (block.pose.x, block.pose.y),
            block.pose.z,
            block.pose.yaw,
            rectangle.short_m / 2.0,
            rectangle.long_m / 2.0,
            color,
            f"{name} x{block.levels}",
        )


def _slot_rectangle(
    image, bundle: FrameBundle, config: VisionConfig, slot_id: str, color, label=""
) -> None:
    """자리 영역 (roi_half_size_mm 정사각형, 자리 바닥 높이)."""
    slot = config.slots.get(slot_id)
    if slot is None or not slot.measured:
        return
    half = config.processing.roi_half_size_m
    draw_base_rectangle(
        image,
        bundle,
        slot.center_xy_m,  # type: ignore[arg-type]
        slot.floor_z_m,  # type: ignore[arg-type]
        slot.yaw_rad or 0.0,
        half,
        half,
        color,
        label,
        1,
    )


# ---------------- 서비스별 그림 ----------------
def draw_calibration(bundle: FrameBundle, result: CalibrationResult) -> np.ndarray:
    """check_calibration: 기준 마커와 오차."""
    image = bundle.color_bgr.copy()
    draw_marker(image, result.pose, GREEN if result.code == codes.OK else RED)
    draw_header(
        image,
        [
            f"check_calibration code {result.code}",
            f"position error {result.position_error_m * 1000:.2f} mm, "
            f"angle error {math.degrees(result.angle_error_rad):.2f} deg",
        ],
    )
    return image


def draw_detect(
    bundle: FrameBundle, config: VisionConfig, slot_id: str, result: DetectResult
) -> np.ndarray:
    """detect_block: 자리 영역, 찾은 블록, 고른 블록(굵은 초록 원)."""
    image = bundle.color_bgr.copy()
    _slot_rectangle(image, bundle, config, slot_id, YELLOW, slot_id)
    if result.view is not None:
        draw_blocks(image, bundle, result.view.blocks)
    if result.chosen is not None:
        draw_point(image, bundle, result.chosen.pose, GREEN, "pick")
    draw_header(
        image,
        [
            f"detect_block {slot_id} code {result.code}",
            f"found {result.found} match {result.matches} count {result.count_estimate} "
            f"item {result.detected_item or '-'}",
        ],
    )
    return image


def draw_stock(bundle: FrameBundle, config: VisionConfig, result: StockResult) -> np.ndarray:
    """estimate_stock: 자리마다 영역과 '개수 / 단계', 자리 밖 블록.

    보관대 전체 세기(vision.yaml stock.count_whole_shelf)이면 보관대 범위도 얇은 흰 선으로 그린다.
    이 선 밖으로 윗면 중심이 나간 블록만 자리 밖 블록이다.
    [이력] 12-02 문강호 보관대 범위 선 추가
    """
    image = bundle.color_bgr.copy()
    if result.shelf is not None:
        shelf = result.shelf
        draw_base_rectangle(
            image,
            bundle,
            shelf.center_xy,
            shelf.floor_z,
            0.0,
            shelf.half_x,
            shelf.half_y,
            WHITE,
            "shelf",
            1,
        )
    level_name = {codes.LEVEL_OK: "ok", codes.LEVEL_EMPTY: "empty", codes.LEVEL_UNKNOWN: "?"}
    for slot in result.slots:
        if slot.level == codes.LEVEL_UNKNOWN:
            color = GRAY
        elif not slot.item_matches or slot.tilted:
            color = RED
        else:
            color = GREEN
        label = f"{slot.slot_id} {slot.count} {level_name.get(slot.level, slot.level)}"
        if not slot.item_matches:
            label += f" {slot.detected_item}"
        _slot_rectangle(image, bundle, config, slot.slot_id, color, label)
    for pose in result.strays:
        draw_point(image, bundle, pose, ORANGE, "stray")
    draw_header(image, [f"estimate_stock code {result.code} slots {len(result.slots)}"])
    return image


def _hole_rectangle(
    image, bundle: FrameBundle, config: VisionConfig, size: str, pose: PlanarPose, color, label
):
    half_u, half_v = hole_footprint(size, config.block.unit_m)
    draw_base_rectangle(
        image, bundle, (pose.x, pose.y), pose.z, pose.yaw, half_u, half_v, color, label, 1
    )


def draw_locate(bundle: FrameBundle, config: VisionConfig, result: LocateResult) -> np.ndarray:
    """locate_box: 상자 마커, 구멍(찬 구멍은 빨강)."""
    image = bundle.color_bgr.copy()
    draw_marker(image, result.marker)
    for hole in result.holes:
        _hole_rectangle(
            image,
            bundle,
            config,
            hole.hole_size,
            hole.pose,
            RED if hole.occupied else GREEN,
            str(hole.hole_index),
        )
    draw_header(
        image,
        [
            f"locate_box {result.view} code {result.code} box {result.box_type or '-'}",
            f"2x2 pockets {result.n_2x2 if result.n_2x2 is not None else '-'}",
        ],
    )
    return image


def draw_inspect(bundle: FrameBundle, config: VisionConfig, result: InspectResult) -> np.ndarray:
    """inspect_box: 구멍마다 판정 (OK 초록, 건너뜀 회색, 나머지 빨강), 상자 위 블록."""
    image = bundle.color_bgr.copy()
    draw_marker(image, result.marker)
    short = {
        codes.VERDICT_OK: "OK",
        codes.VERDICT_WRONG_COLOR: "COLOR",
        codes.VERDICT_WRONG_SIZE: "SIZE",
        codes.VERDICT_NOT_SEATED: "HIGH",
        codes.VERDICT_EMPTY: "EMPTY",
        codes.VERDICT_SKIPPED: "SKIP",
    }
    box = config.boxes.get(result.box_type)
    if box is not None and result.box_pose is not None:
        box_pose = result.box_pose
        cos_yaw, sin_yaw = math.cos(box_pose.yaw), math.sin(box_pose.yaw)
        seat_top = max(config.box_structure.seated_top_by_size_m.values())
        for verdict in result.holes:
            hole = box.hole(verdict.hole_index)
            pose = PlanarPose(
                box_pose.x + cos_yaw * hole.x_m - sin_yaw * hole.y_m,
                box_pose.y + sin_yaw * hole.x_m + cos_yaw * hole.y_m,
                box_pose.z + seat_top,
                box_pose.yaw + hole.yaw_rad,
            )
            color = {codes.VERDICT_OK: GREEN, codes.VERDICT_SKIPPED: GRAY}.get(verdict.verdict, RED)
            _hole_rectangle(
                image,
                bundle,
                config,
                hole.hole_size,
                pose,
                color,
                f"{verdict.hole_index} {short[verdict.verdict]}",
            )
    for pose, graspable in result.extras:
        draw_point(image, bundle, pose, ORANGE, "extra" + ("" if graspable else " (no grasp)"))
    draw_header(image, [f"inspect_box code {result.code} box {result.box_type or '-'}"])
    return image
