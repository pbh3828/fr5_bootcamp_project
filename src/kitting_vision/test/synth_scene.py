"""
==============================================================================
synth_scene.py (kitting_vision 시험 도우미)
로봇·카메라 없이 판정 모듈을 시험하려고, 위에서 내려다본 합성 장면을 컬러·깊이 영상으로 만든다.

[방법] 장면을 base XY 의 촘촘한 높이 지도(칸마다 높이와 색)로 그리고, 칸마다 점 하나를 카메라에
       투영해 가까운 점이 이기게(z-buffer) 영상에 찍는다. 옆면은 그리지 않으므로 블록 가장자리에
       깊이가 빈 픽셀이 조금 생긴다 (실물 D435 의 그림자와 비슷).
[사용] (test_geometry·test_marker·test_stock·test_locate_box·test_inspect_box)
  scene = Scene(x_range=(0.30, 0.50), y_range=(-0.10, 0.10))
  scene.add_block(0.40, 0.00, 0.0, (0.025, 0.025), 0.0, color_for(config, "yellow"))  # 윗면 25 mm
  bundle = scene.render((0.40, 0.0, 0.30))   # 바로 위 0.30 m 에서 내려다봄
[주의] 시험용이다. 패키지에 설치하지 않는다 (setup.py 가 test 폴더를 뺀다).
[!] 이 파일 이름은 test_ 로 시작하지 않아 pytest 가 시험으로 모으지 않는다.
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  np.ndarray: NumPy 의 n차원 배열(n-dimensional array). 같은 자료형 숫자를 표처럼 칸마다 담는다
  np: 배열 계산 패키지 NumPy 를 부르는 관례 별명 (import numpy as np)
  dtype: 배열 칸의 자료형(data type). 이름 끝 숫자는 비트 수 (uint8 은 8비트)
  uint, int, float: dtype 이름. 부호 없는 정수(uint8 은 0~255), 정수, 실수
  nan: 값 없음 표시(not a number). 깊이가 빈 픽셀처럼 잴 수 없는 칸
  arg 붙은 함수: 값 대신 그 위치 번호(argument)를 돌려준다. argsort 정렬 순서 번호
  meshgrid: 가로·세로 좌표 목록으로 격자 모양 좌표 배열 두 개를 만든다
  ravel: 여러 차원 배열을 한 줄로 편다
  default_rng: 난수 생성기(random number generator)를 만든다. 같은 seed 면 같은 난수
  cv2: 영상 처리 패키지 OpenCV 의 Python 모듈 이름 (판 번호와 상관없이 cv2)
  cvtColor: 색 공간 바꾸기(convert color). COLOR_HSV2BGR 는 HSV → BGR (2 는 to)
  ArUco: 흑백 칸 무늬로 번호를 나타내는 정사각 인식 마커 (OpenCV aruco 모듈)
  x, y, z: 3차원 좌표 성분 (m). 어느 좌표계인지는 변수 이름이나 주석에 적었다
  u, v: 2차원 좌표 성분. 영상에서는 픽셀 열·행 번호, 높이 지도에서는 지도 가로·세로 (m)
  yaw: z 축(위쪽) 둘레 회전각 (rad). 위에서 내려다볼 때 반시계 방향이 +
  BGR, RGB: 픽셀 색을 담는 순서. BGR 파랑·초록·빨강(OpenCV 기본), RGB 빨강·초록·파랑
  HSV: 색상(Hue, H)·채도(Saturation, S)·명도(Value, V) 로 나눈 색. OpenCV 는 H 0~179, S·V 0~255
  h_ranges, s_min, v_min: 색마다 H 범위, S 최솟값, V 최솟값 (vision.yaml 색 키를 따름)
  ID, _id: 식별 번호(identifier). 예: marker_id 마커 번호
  이름 끝 단위: _m 미터, _rad 라디안, _deg 도, _px 픽셀
  _: 받기만 하고 쓰지 않는 값 자리 (Python 관례)
==============================================================================
"""

from __future__ import annotations

import math

import cv2
import numpy as np

from kitting_vision.geometry import FrameBundle, Intrinsics, RigidTransform

#: 합성 카메라 (D435 컬러 1280×720 을 줄인 크기, 제안)
WIDTH, HEIGHT = 800, 600
#: 합성 카메라의 초점 거리 (픽셀). 가로(fx)와 세로(fy)에 같은 값을 쓴다
FOCAL_LENGTH_PX = 900.0
#: 바닥(테이블) 색: 채도가 낮아 어느 색에도 들지 않는다 (green s_min 37 보다 낮게)
FLOOR_BGR = (165, 172, 178)
WHITE = (250, 250, 250)


def bgr_from_hsv(hue: int, saturation: int, value: int) -> tuple[int, int, int]:
    """OpenCV HSV (H 0 ~ 179) 한 색 → BGR."""
    pixel = cv2.cvtColor(np.uint8([[[hue, saturation, value]]]), cv2.COLOR_HSV2BGR)[0, 0]
    return int(pixel[0]), int(pixel[1]), int(pixel[2])


def color_for(config, name: str) -> tuple[int, int, int]:
    """설정의 색 범위 한가운데 H 와 넉넉한 S·V 로 만든 BGR (색 범위를 바꿔도 시험이 맞게)."""
    color_range = config.colors[name]
    low, high = color_range.h_ranges[0]
    return bgr_from_hsv(
        (low + high) // 2, min(255, color_range.s_min + 80), min(255, color_range.v_min + 90)
    )


def _marker_image(dictionary_name: str, marker_id: int, size_px: int) -> np.ndarray:
    """ArUco 마커 그림 (size_px × size_px, 흑백). OpenCV 4.7 이상과 4.5 모두."""
    aruco = cv2.aruco
    dictionary = aruco.getPredefinedDictionary(getattr(aruco, dictionary_name))
    if hasattr(aruco, "generateImageMarker"):
        return aruco.generateImageMarker(dictionary, marker_id, size_px)
    return aruco.drawMarker(dictionary, marker_id, size_px)


class Scene:
    """base XY 사각형 범위의 높이 지도 장면."""

    def __init__(
        self,
        x_range: tuple[float, float],
        y_range: tuple[float, float],
        floor_z: float = 0.0,
        resolution: float = 0.00025,
    ) -> None:
        self.x_start, self.y_start = x_range[0], y_range[0]
        self.resolution = resolution
        cell_count_x = int(round((x_range[1] - x_range[0]) / resolution))
        cell_count_y = int(round((y_range[1] - y_range[0]) / resolution))
        x_values = self.x_start + (np.arange(cell_count_x) + 0.5) * resolution
        y_values = self.y_start + (np.arange(cell_count_y) + 0.5) * resolution
        self.x, self.y = np.meshgrid(x_values, y_values)
        self.z = np.full(self.x.shape, floor_z, dtype=np.float64)
        self.bgr = np.zeros(self.x.shape + (3,), dtype=np.uint8)
        self.bgr[:] = FLOOR_BGR

    # ---------------- 그리기 ----------------
    def _to_local(
        self, center_x: float, center_y: float, yaw: float
    ) -> tuple[np.ndarray, np.ndarray]:
        cos_yaw, sin_yaw = math.cos(yaw), math.sin(yaw)
        offset_x, offset_y = self.x - center_x, self.y - center_y
        return cos_yaw * offset_x + sin_yaw * offset_y, -sin_yaw * offset_x + cos_yaw * offset_y

    def rectangle(
        self, center_x: float, center_y: float, yaw: float, size_x: float, size_y: float
    ) -> np.ndarray:
        """중심·방향·크기 (size_x 는 yaw 방향) 사각형 안의 칸 (bool)."""
        u, v = self._to_local(center_x, center_y, yaw)
        return (np.abs(u) <= size_x / 2.0) & (np.abs(v) <= size_y / 2.0)

    def fill(
        self, center_x, center_y, yaw, size_x, size_y, z, bgr=None, tilt_deg: float = 0.0
    ) -> None:
        """사각형을 높이 z 로 채운다 (블록 윗면, 판, 구멍 바닥). tilt_deg: yaw 방향으로 기울임."""
        mask = self.rectangle(center_x, center_y, yaw, size_x, size_y)
        u, _ = self._to_local(center_x, center_y, yaw)
        self.z[mask] = z + np.tan(math.radians(tilt_deg)) * u[mask]
        if bgr is not None:
            self.bgr[mask] = bgr

    def add_block(
        self, center_x, center_y, yaw, size, bottom_z, bgr, tilt_deg: float = 0.0
    ) -> None:
        """블록 하나 (윗면 = bottom_z + 25 mm). size = (yaw 방향, 직각 방향) m."""
        self.fill(center_x, center_y, yaw, size[0], size[1], bottom_z + 0.025, bgr, tilt_deg)

    def add_2x2(self, center_x, center_y, yaw, bottom_z, bgr) -> None:
        """2x2: 50×50 바탕(25 mm) + 가운데 25×25 손잡이(위로 25 mm)."""
        self.fill(center_x, center_y, yaw, 0.050, 0.050, bottom_z + 0.025, bgr)
        self.fill(center_x, center_y, yaw, 0.025, 0.025, bottom_z + 0.050, bgr)

    def add_marker(
        self, center_x, center_y, yaw, size, marker_id, z, dictionary="DICT_4X4_50"
    ) -> None:
        """평평한 ArUco 마커 (흰 여백 포함). 마커 +x(위쪽 변 왼→오) 가 yaw 방향이다."""
        self.fill(center_x, center_y, yaw, size * 1.6, size * 1.6, z, WHITE)
        marker_pixels = 240
        image = _marker_image(dictionary, marker_id, marker_pixels)
        mask = self.rectangle(center_x, center_y, yaw, size, size)
        u, v = self._to_local(center_x, center_y, yaw)
        column = np.clip(((u[mask] / size + 0.5) * marker_pixels).astype(int), 0, marker_pixels - 1)
        row = np.clip(((0.5 - v[mask] / size) * marker_pixels).astype(int), 0, marker_pixels - 1)
        value = image[row, column]
        self.bgr[mask] = np.stack([value, value, value], axis=-1)
        self.z[mask] = z

    # ---------------- 찍기 ----------------
    def render(
        self,
        camera_xyz: tuple[float, float, float],
        depth_noise_m: float = 0.0002,
        seed: int = 0,
        camera_yaw: float = 0.0,
    ) -> FrameBundle:
        """위에서 수직으로 내려다보는 카메라로 찍는다.

        카메라 광학 좌표: x → base +x(yaw 회전), y → base −y, z → base −z (내려다봄).
        """
        random_generator = np.random.default_rng(seed)
        cos_yaw, sin_yaw = math.cos(camera_yaw), math.sin(camera_yaw)
        rotation_z = np.array([[cos_yaw, -sin_yaw, 0.0], [sin_yaw, cos_yaw, 0.0], [0.0, 0.0, 1.0]])
        rotation = rotation_z @ np.array([[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, -1.0]])
        base_from_camera = RigidTransform(rotation, np.asarray(camera_xyz, dtype=np.float64))
        intrinsics = Intrinsics(
            FOCAL_LENGTH_PX, FOCAL_LENGTH_PX, WIDTH / 2.0, HEIGHT / 2.0, WIDTH, HEIGHT, ()
        )
        points = np.stack([self.x.ravel(), self.y.ravel(), self.z.ravel()], axis=-1)
        camera_points = base_from_camera.inverse().apply(points)
        z = camera_points[:, 2]
        u = np.round(FOCAL_LENGTH_PX * camera_points[:, 0] / z + WIDTH / 2.0).astype(np.int64)
        v = np.round(FOCAL_LENGTH_PX * camera_points[:, 1] / z + HEIGHT / 2.0).astype(np.int64)
        inside_image = (z > 0) & (u >= 0) & (u < WIDTH) & (v >= 0) & (v < HEIGHT)
        u, v, z = u[inside_image], v[inside_image], z[inside_image]
        colors = self.bgr.reshape(-1, 3)[inside_image]
        # 먼 점부터 쓰고 가까운 점이 나중에 덮어쓴다 (z-buffer)
        order = np.argsort(-z)
        depth = np.full((HEIGHT, WIDTH), np.nan, dtype=np.float32)
        color = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)
        depth[v[order], u[order]] = z[order]
        color[v[order], u[order]] = colors[order]
        depth = depth + random_generator.normal(0.0, depth_noise_m, depth.shape).astype(np.float32)
        return FrameBundle(color, depth, intrinsics, base_from_camera, 0.0, "synthetic_optical")


#: 상자 판·벽 색 (채도가 낮은 밝은 나무색)
BOX_BGR = (190, 200, 210)


def add_kit_box(
    scene: Scene,
    config,
    box_type: str,
    origin: tuple[float, float, float],
    yaw: float,
    contents: dict | None = None,
    blocked_2x2: tuple[int, ...] = (),
    marker_turn: float | None = None,
) -> None:
    """키트 상자 하나를 그린다. origin = 상자 안 마커 중심 (받침판 윗면 높이), yaw = 상자 x 방향.

    [인자] contents: {구멍 번호: (품목 코드, 상태)}. 상태 "ok" | "high"(8 mm 덜 끼움) |
                     "small"(1x2 구멍에 1x1 을 한쪽에) | "bottom"(2x2 구멍 바닥에 1x2)
           blocked_2x2: 받침판 높이까지 막은 2x2 구멍 번호 (K2 시험)
           marker_turn: 마커 +x 에서 상자 +x 까지의 각 (rad). None 이면 설정
                        (vision.yaml markers.box_marker_yaw_deg) 대로 붙인 상자를 그린다.
                        값을 주면 설정과 다르게 붙인 상자를 그릴 수 있다 (12-01 마커 방향 시험)
    [!] 구멍 xy 는 boxes.yaml 값, 높이는 structure 값을 쓴다 (설계와 같은 모양).
    """
    from kitting_vision.marker import hole_footprint

    box = config.boxes[box_type]
    structure = config.box_structure
    unit = config.block.unit_m
    origin_x, origin_y, origin_z = origin
    cos_yaw, sin_yaw = math.cos(yaw), math.sin(yaw)

    def to_base(x: float, y: float) -> tuple[float, float]:
        return origin_x + cos_yaw * x - sin_yaw * y, origin_y + sin_yaw * x + cos_yaw * y

    x_values = [hole.x_m for hole in box.holes]
    y_values = [hole.y_m for hole in box.holes]
    pad = 0.030 + 0.004  # 구멍 중심에서 가장 먼 가장자리 + 벽까지의 여유
    box_x_min, box_x_max = min(x_values) - pad, max(x_values) + pad
    box_y_min, box_y_max = min(y_values) - pad, max(y_values) + pad
    box_center_x, box_center_y = to_base(
        (box_x_min + box_x_max) / 2.0, (box_y_min + box_y_max) / 2.0
    )
    # 바깥 벽(윗면) → 안쪽 받침판
    scene.fill(
        box_center_x,
        box_center_y,
        yaw,
        box_x_max - box_x_min,
        box_y_max - box_y_min,
        origin_z + box.wall_top_m,
        BOX_BGR,
    )
    scene.fill(
        box_center_x,
        box_center_y,
        yaw,
        box_x_max - box_x_min - 0.006,
        box_y_max - box_y_min - 0.006,
        origin_z,
        BOX_BGR,
    )
    clear = config.inspect.hole_clearance_m
    for hole in box.holes:
        half_u, half_v = hole_footprint(hole.hole_size, unit)
        hole_x, hole_y = to_base(hole.x_m, hole.y_m)
        hole_yaw = yaw + hole.yaw_rad
        # 가이드 벽 (구멍 둘레 2 mm) → 구멍 안 (놓이는 면)
        scene.fill(
            hole_x,
            hole_y,
            hole_yaw,
            2 * half_u + clear + 0.004,
            2 * half_v + clear + 0.004,
            origin_z + structure.guide_wall_m,
            BOX_BGR,
        )
        seat = origin_z + structure.seat_z(hole.hole_size)
        if hole.hole_index in blocked_2x2:
            seat = origin_z
        scene.fill(hole_x, hole_y, hole_yaw, 2 * half_u + clear, 2 * half_v + clear, seat, BOX_BGR)
    if marker_turn is None:
        marker_turn = config.markers.box_marker_yaw_rad.get(box.marker_id, 0.0)
    # 상자 yaw = 마커 yaw + marker_turn 이므로 마커는 yaw − marker_turn 으로 붙인다
    scene.add_marker(
        *to_base(0.0, 0.0),
        yaw - marker_turn,
        config.markers.box_marker_size_m,
        box.marker_id,
        origin_z,
    )
    for index, (item, state) in (contents or {}).items():
        hole = box.hole(index)
        product = config.products[item]
        bgr = color_for(config, product.color)
        hole_x, hole_y = to_base(hole.x_m, hole.y_m)
        hole_yaw = yaw + hole.yaw_rad
        seat = origin_z + structure.seat_z(hole.hole_size)
        lift = 0.008 if state == "high" else 0.0
        if state == "bottom":  # 2x2 구멍 바닥에 1x2 (25 낮음)
            scene.add_block(hole_x, hole_y, hole_yaw, (unit, 2 * unit), seat, bgr)
        elif state == "small":  # 1x2 구멍 한쪽 끝에 1x1
            edge_x, edge_y = hole_x - sin_yaw * unit / 2.0, hole_y + cos_yaw * unit / 2.0
            scene.add_block(edge_x, edge_y, hole_yaw, (unit, unit), seat, bgr)
        elif product.size == "2x2":
            scene.add_2x2(hole_x, hole_y, hole_yaw, seat + lift, bgr)
        else:
            half_u, half_v = hole_footprint(product.size, unit)
            scene.add_block(hole_x, hole_y, hole_yaw, (2 * half_u, 2 * half_v), seat + lift, bgr)
