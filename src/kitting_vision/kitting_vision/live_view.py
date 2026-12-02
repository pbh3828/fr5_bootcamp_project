"""
==============================================================================
live_view.py (kitting_vision)
대시보드 [실시간 검출] 화면에 보낼 영상을 만든다. node.py 가 /vision/live_image 로 발행한다.

[단계] 12-02 추가 (서비스 다섯 개와 따로 도는 보기 전용 기능)
       12-02 수정: 검출(느림)과 덧그리기(빠름)를 나눠, 영상은 카메라 장마다 끊김 없이 나간다
[하는 일] 두 단계로 나눈다.
  가) 검출 build_overlay (live_view_hz, 기본 2 Hz): 최신 컬러·깊이 한 장(FrameBundle)으로
      1) 상자 마커: 보이는 상자 마커마다 상자 종류를 쓰고, boxes.yaml 구멍 경계를 투영해 그린다
         (빈 구멍 초록, 찬 구멍 빨강. marker.measure_holes, locate_box 지그와 같은 판정).
      2) 기준 마커(cell.yaml ref_marker): 노랑 테두리와 'ref'.
      3) 색 블록: vision.yaml colors 로 색을 나눈 뒤 색마다 덩어리를 찾아
         축 정렬 사각형(bounding box)과 '색 크기'(예: red 1x2)를 그린다. 크기는 덩어리 깊이로
         mm 를 구해 블록 한 칸(25 mm)과 견준다. 구멍 번호를 덮도록 1·2 다음에 그린다.
      이 그림은 영상이 아니라 '표시만 있는 판'(LiveOverlay: 그림판 + 표시 자리 마스크)에 그린다.
  나) 덧그리기 compose (live_view_fps, 기본 15 장/s): 새 컬러 장이 올 때마다 마지막 판을
      그대로 얹고, 왼쪽 위에 LIVE, 주기, 찾은 블록 수, 상자 종류, TF 상태를 쓴다.
      판이 STALE_OVERLAY_S 보다 오래되면 얹지 않고 'detecting...' 만 쓴다.
[색] 블록 상자 = 그 블록의 색, 구멍 초록 = 빔, 빨강 = 참, 분홍 = 상자 마커, 노랑 = 기준 마커
[사용] (node.py)
  overlay = live_view.build_overlay(bundle, config, tf_ok)     # 검출 타이머
  image = live_view.compose(color_bgr, stamp_s, overlay, fps, hz)  # 영상 타이머
  → sensor_msgs/Image(bgr8) 로 바꿔 /vision/live_image 에 발행
  보기: 대시보드 camera 화면 [실시간 검출]
        또는 ros2 run rqt_image_view rqt_image_view /vision/live_image
  draw_live(bundle, config, ...) 는 두 단계를 한 장에 한 번에 한다 (시험·한 장 확인용)
[근거] 12-02 문강호 요청 (리얼센스 칸에 실시간 영상과 검출 표시, 비전 시험 때의 구멍 경계 그림.
       debug_image 는 서비스 한 번에 한 장이라 정지 화면처럼 보이므로 영상으로)
[!] 판정 결과가 아니라 보기용이다. C 와 D 의 작업 흐름은 이 그림을 쓰지 않는다.
    블록 개수·종류의 판정은 여전히 detect_block·estimate_stock·inspect_box 가 한다.
[!] 표시는 검출한 장의 자리에 그려져 있다. 로봇이 움직이는 동안은 표시가 영상보다
    최대 1/live_view_hz 초 늦게 따라온다 (서 있으면 꼭 맞다).
[!] cv2.putText 는 한글을 그리지 못한다. 영상 위 글자는 영문·숫자만 쓴다 (debug_view.py 와 같음).
[!] rclpy 를 import 하지 않는다. 그림만 만들고 발행은 node.py 가 한다.
[주의] TF 를 못 받으면(tf_ok False) node.py 가 base = 카메라 좌표로 둔 묶음을 넘긴다. 마커와 구멍은
       같은 좌표에서 재고 다시 투영하므로 그림 위치는 그대로 맞다. 머리글에 'no TF' 를 쓴다.
[설계서와의 차이] D08 2.2 모듈 표에 없는 파일이다 (제안). 서비스와 따로 도는 보기 전용 기능이다.
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  np.ndarray: NumPy 의 n차원 배열(n-dimensional array). 같은 자료형 숫자를 표처럼 칸마다 담는다
  np: 배열 계산 패키지 NumPy 를 부르는 관례 별명 (import numpy as np)
  (H, W): 배열 모양. H 세로 픽셀 수, W 가로 픽셀 수
  cv2: 영상 처리 패키지 OpenCV 의 Python 모듈 이름 (판 번호와 상관없이 cv2)
  connectedComponentsWithStats: 붙어 있는 픽셀 덩어리마다 번호와 사각형·면적을 구한다 (OpenCV)
  minAreaRect: 점들을 감싸는 가장 작은 회전 사각형 (OpenCV)
  morphologyEx, MORPH_OPEN, MORPH_CLOSE: 마스크의 작은 점 지우기(열기)와 작은 구멍 메우기(닫기)
  bounding box: 덩어리를 감싸는 축 정렬 사각형 (영상 가로·세로에 나란한 사각형)
  overlay: 영상 위에 얹는 '표시만 있는 판'. layer 그림판, mask 표시가 있는 픽셀 (True)
  fps: 1초에 몇 장 (frames per second)
  fx: 카메라 가로 초점 거리 (픽셀). 깊이 z(m)에서 픽셀 p 개 = p × z / fx 미터
  BGR: 픽셀 색을 담는 순서 (파랑·초록·빨강, OpenCV 기본)
  TF: ROS 2 의 좌표 변환 체계 (base_link ← 카메라)
  Hz: 1초에 몇 번
  ID, _id: 식별 번호(identifier). 예: marker_id 마커 번호
  이름 끝 단위: _m 미터, _mm 밀리미터, _px 픽셀, _hz 1초에 몇 번
==============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np

from kitting_vision import marker
from kitting_vision.color_segmentation import label_image
from kitting_vision.debug_view import (
    BLACK,
    GREEN,
    MAGENTA,
    RED,
    WHITE,
    YELLOW,
    _hole_rectangle,
    draw_header,
    draw_marker,
    put_label,
)
from kitting_vision.geometry import FrameBundle

if TYPE_CHECKING:
    from kitting_vision.config import VisionConfig

# ---------------- 색 블록 찾기 기준 (모두 제안, 보기용) ----------------
#: 이보다 작은 덩어리는 버린다 (픽셀). 1280×720, 0.5 m 에서 25 mm 윗면이 약 2300 픽셀이다
MIN_BLOB_AREA_PX = 250
#: 마스크 다듬기 칸 크기 (픽셀, 홀수). 가장자리 잡음과 작은 틈을 없앤다
CLEAN_KERNEL_PX = 5
#: 블록으로 볼 짧은 변 범위 (mm). 테이프 선(가늘다)과 책상 같은 큰 면을 뺀다
BLOB_SHORT_SIDE_MM = (12.0, 65.0)
#: 블록으로 볼 긴 변 상한 (mm). 2x2 바탕 50 mm 에 여유를 둔다
BLOB_LONG_SIDE_MAX_MM = 110.0
#: 덩어리 면적 / 회전 사각형 면적의 하한. 블록 윗면은 사각형에 가깝다
BLOB_MIN_FILL = 0.55
#: 크기 이름을 붙일 때 허용 오차의 하한 (mm). vision.yaml block.size_tolerance_mm 와 큰 쪽을 쓴다
SIZE_TOLERANCE_FLOOR_MM = 8.0
#: 한 장에 그릴 블록 수 상한 (큰 것부터). 잡음이 많아도 화면이 덮이지 않게 한다
MAX_BLOBS = 30

#: 표시판 바탕색 (BGR). 표시에 쓰지 않는 색이라, 이 색이 아닌 픽셀이 곧 표시다
OVERLAY_KEY_BGR = (1, 2, 3)
#: 이보다 오래된 표시판은 얹지 않는다 (s, 카메라 시각 차). 서비스 처리 중이나 검출 실패가 길어질 때
#: 지난 자리 표시가 영상 위에 남지 않게 한다 (제안)
STALE_OVERLAY_S = 3.0
#: 표시판이 이보다 오래되면 머리글에 몇 초 전 검출인지 쓴다 (s, 제안)
SHOW_AGE_AFTER_S = 1.0

#: 색 이름 → 그릴 색 (BGR). vision.yaml colors 에 없는 이름은 흰색
DRAW_COLORS = {
    "red": (40, 40, 235),
    "orange": (0, 140, 255),
    "yellow": (0, 220, 255),
    "green": (60, 200, 60),
    "blue": (235, 140, 30),
    "purple": (200, 60, 170),
}


@dataclass(frozen=True)
class ColorBlob:
    """영상에서 찾은 색 덩어리 하나 (블록 윗면 후보)."""

    #: 색 이름 (vision.yaml colors)
    color: str
    #: 축 정렬 사각형 (x, y, 너비, 높이) 픽셀
    box_px: tuple[int, int, int, int]
    #: (짧은 변, 긴 변) mm. 깊이를 못 읽었으면 None
    sides_mm: tuple[float, float] | None
    #: 크기 이름 1x1 | 1x2 | 2x2. 모르면 ""
    size: str
    #: 덩어리 면적 (픽셀)
    area_px: int


def size_name(sides_mm: tuple[float, float], unit_mm: float, tolerance_mm: float) -> str:
    """(짧은 변, 긴 변) mm → 1x1 | 1x2 | 2x2. 어느 것과도 tolerance_mm 안으로 맞지 않으면 ""."""
    short_mm, long_mm = sides_mm
    for name, (short_units, long_units) in (("1x1", (1, 1)), ("1x2", (1, 2)), ("2x2", (2, 2))):
        if (
            abs(short_mm - short_units * unit_mm) <= tolerance_mm
            and abs(long_mm - long_units * unit_mm) <= tolerance_mm
        ):
            return name
    return ""


def find_color_blobs(bundle: FrameBundle, config: VisionConfig) -> list[ColorBlob]:
    """색마다 덩어리를 찾아 블록 크기에 맞는 것만 돌려준다 (큰 것부터, MAX_BLOBS 개까지).

    [순서] label_image → 색마다 마스크 열기·닫기 → 덩어리 → 깊이 중앙값으로 변 길이(mm)
           → 짧은 변·긴 변·채움 비율로 거르기 → 크기 이름
    """
    labels = label_image(bundle.color_bgr, config.colors)
    kernel = np.ones((CLEAN_KERNEL_PX, CLEAN_KERNEL_PX), dtype=np.uint8)
    fx = bundle.intrinsics.fx
    unit_mm = config.block.unit_m * 1000.0
    tolerance_mm = max(config.block.size_tolerance_m * 1000.0, SIZE_TOLERANCE_FLOOR_MM)
    blobs: list[ColorBlob] = []
    for index, name in enumerate(labels.names):
        mask = (labels.labels == index).astype(np.uint8)
        if not mask.any():
            continue
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        count, component, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        for number in range(1, count):  # 0 은 배경
            x, y, width, height, area = (int(value) for value in stats[number])
            if area < MIN_BLOB_AREA_PX:
                continue
            rows, columns = np.nonzero(component[y : y + height, x : x + width] == number)
            points = np.column_stack([columns + x, rows + y]).astype(np.float32)
            (_, _), (side_a, side_b), _ = cv2.minAreaRect(points)
            rect_area = max(side_a * side_b, 1.0)
            if area / rect_area < BLOB_MIN_FILL:
                continue
            depth = bundle.depth_m[rows + y, columns + x]
            depth = depth[np.isfinite(depth) & (depth > 0.0)]
            sides_mm = None
            size = ""
            if depth.size:
                z_m = float(np.median(depth))
                short_mm = min(side_a, side_b) * z_m / fx * 1000.0
                long_mm = max(side_a, side_b) * z_m / fx * 1000.0
                low, high = BLOB_SHORT_SIDE_MM
                if not low <= short_mm <= high or long_mm > BLOB_LONG_SIDE_MAX_MM:
                    continue
                sides_mm = (short_mm, long_mm)
                size = size_name(sides_mm, unit_mm, tolerance_mm)
            blobs.append(ColorBlob(name, (x, y, width, height), sides_mm, size, area))
    blobs.sort(key=lambda blob: blob.area_px, reverse=True)
    return blobs[:MAX_BLOBS]


def draw_blob(image: np.ndarray, blob: ColorBlob) -> None:
    """덩어리의 축 정렬 사각형과 '색 크기' 글자를 그린다. 크기를 모르면 '색 ?'."""
    x, y, width, height = blob.box_px
    color = DRAW_COLORS.get(blob.color, WHITE)
    cv2.rectangle(image, (x, y), (x + width, y + height), BLACK, 4, cv2.LINE_AA)
    cv2.rectangle(image, (x, y), (x + width, y + height), color, 2, cv2.LINE_AA)
    put_label(image, f"{blob.color} {blob.size or '?'}", (x, max(14, y - 5)), color)


@dataclass(frozen=True)
class LiveOverlay:
    """검출 한 번의 표시판. 새 컬러 장마다 compose 로 얹는다."""

    #: 표시를 그린 그림판 (H, W, 3) BGR. 표시 없는 픽셀은 OVERLAY_KEY_BGR
    layer: np.ndarray
    #: 표시가 있는 픽셀 (H, W) bool
    mask: np.ndarray
    #: 한 줄 요약 (예: blocks 9 (sized 9), boxes PREMIUM(1/9))
    summary: str
    #: 검출한 컬러 장의 시각 (s, 카메라 시각)
    stamp_s: float


def build_overlay(bundle: FrameBundle, config: VisionConfig, tf_ok: bool = True) -> LiveOverlay:
    """최신 한 장에서 마커·구멍·색 블록을 찾아 표시판을 만든다 (느린 단계, live_view_hz).

    [인자] tf_ok: base ← 카메라 TF 를 받았는지 (False 면 요약 끝에 'no TF')
    """
    canvas = np.empty_like(bundle.color_bgr)
    canvas[:] = OVERLAY_KEY_BGR

    # 1) 마커: 상자 마커와 기준 마커를 한 번에 잰다 (번호가 겹치지 않음, config 검사)
    sizes = dict(marker.box_marker_sizes(config))
    reference_id = config.calibration.ref_marker_id
    sizes.setdefault(reference_id, config.markers.ref_marker_size_m)
    found = marker.measure_markers(
        bundle, sizes, config.markers.dictionary, config.markers.corner_refine
    )
    boxes = []
    for marker_id, pose in sorted(found.items()):
        box = config.box_by_marker(marker_id)
        if box is None:
            draw_marker(canvas, pose, YELLOW)
            corners = np.round(pose.corners_px).astype(np.int32)
            put_label(canvas, "ref", (corners[:, 0].min(), corners[:, 1].max() + 18), YELLOW)
            continue
        box_pose = marker.box_planar_pose(pose, config)
        holes = marker.measure_holes(bundle, config, box, box_pose)
        for hole in holes:
            _hole_rectangle(
                canvas,
                bundle,
                config,
                hole.hole_size,
                hole.pose,
                RED if hole.occupied else GREEN,
                str(hole.hole_index),
            )
        draw_marker(canvas, pose, MAGENTA)
        corners = np.round(pose.corners_px).astype(np.int32)
        busy = sum(hole.occupied for hole in holes)
        put_label(
            canvas,
            f"{box.box_type} {busy}/{len(holes)} filled",
            (corners[:, 0].min(), corners[:, 1].max() + 18),
            MAGENTA,
        )
        boxes.append(f"{box.box_type}({busy}/{len(holes)})")

    # 2) 색 블록. 구멍 번호 글자를 덮도록 마커·구멍 다음에 그린다
    blobs = find_color_blobs(bundle, config)
    for blob in blobs:
        draw_blob(canvas, blob)

    sized = sum(1 for blob in blobs if blob.size)
    summary = (
        f"blocks {len(blobs)} (sized {sized}), boxes {' '.join(boxes) or '-'}"
        f"{'' if tf_ok else ', no TF'}"
    )
    mask = np.any(canvas != np.array(OVERLAY_KEY_BGR, dtype=np.uint8), axis=2)
    return LiveOverlay(canvas, mask, summary, bundle.stamp_s)


def compose(
    color_bgr: np.ndarray,
    stamp_s: float,
    overlay: LiveOverlay | None,
    fps: float = 0.0,
    hz: float = 0.0,
) -> np.ndarray:
    """컬러 한 장에 마지막 표시판을 얹고 머리글을 쓴다 (빠른 단계, 새 컬러 장마다).

    [인자] stamp_s: 이 컬러 장의 시각 (s). 표시판이 얼마나 오래됐는지 잰다
           fps, hz: 머리글에 쓸 영상 주기와 검출 주기
    [반환] 새 BGR 영상 (H, W, 3). color_bgr 는 바꾸지 않는다
    """
    image = color_bgr.copy()
    lines = [f"LIVE {fps:.0f} fps, detect {hz:g} Hz"]
    age_s = None if overlay is None else stamp_s - overlay.stamp_s
    usable = (
        overlay is not None
        and overlay.mask.shape == image.shape[:2]
        and age_s is not None
        and age_s <= STALE_OVERLAY_S
    )
    if usable:
        np.copyto(image, overlay.layer, where=overlay.mask[..., None])
        summary = overlay.summary
        if age_s > SHOW_AGE_AFTER_S:
            summary += f" ({age_s:.1f} s ago)"
        lines.append(summary)
    else:
        lines.append("detecting...")
    draw_header(image, lines)
    return image


def draw_live(
    bundle: FrameBundle, config: VisionConfig, tf_ok: bool = True, hz: float = 0.0
) -> tuple[np.ndarray, str]:
    """검출과 덧그리기를 한 장에 한 번에 한다 (시험·한 장 확인용).

    [인자] tf_ok: base ← 카메라 TF 를 받았는지 (False 면 요약 끝에 'no TF')
           hz: 머리글에 쓸 검출 주기
    [반환] (BGR 영상 (H, W, 3), 요약 문장)
    """
    overlay = build_overlay(bundle, config, tf_ok)
    image = compose(bundle.color_bgr, bundle.stamp_s, overlay, 0.0, hz)
    return image, overlay.summary
