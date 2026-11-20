"""
==============================================================================
synth.py
시험용 가짜 장면을 그린다: 위에서 내려다보는 카메라의 깊이 영상과 HSV 영상.

실물 영상 자료(D08 9.1)가 모이기 전에도 판정 로직을 시험하려고 만들었다. 블록은
'윗면만 있는 평평한 판'으로 그린다 (옆면은 그리지 않는다). 카메라가 바로 위에 있으면
옆면이 거의 보이지 않으므로 판정 시험에는 충분하다.

[사용] cam = Camera(center_xy=(0.3, 0.1), height=0.37)
       scene = render(cam, block_patches("1x1", "yellow", (0.3, 0.1), 0.02), floor_z=0.02)
[근거] D08 9.1 (로봇 없이 pytest), 4.2 (윗면 찾기)
[주의] 이 파일의 장면에는 깊이 잡음, 가장자리 번짐, 그림자가 없다. 실물 영상이 모이면
       그 자료로 같은 시험을 한 번 더 돌린다.
       TODO(A): [실측 필요] M1에 저장한 실물 영상 묶음으로 VT-1~VT-3, VT-6 시험을 더한다
==============================================================================
"""

from __future__ import annotations

import math

# dataclass: 필드 선언만으로 __init__ 등을 만들어 주는 데코레이터.
from dataclasses import dataclass

import numpy as np

from kitting_vision import geometry
from kitting_vision.geometry import Intrinsics, Scene

#: 색 이름 → 시험에 쓸 HSV 값 (vision.yaml 시작 범위의 가운데쯤, OpenCV 기준)
HSV_OF: dict[str, tuple[int, int, int]] = {
    "red": (4, 200, 200),
    "orange": (14, 200, 200),
    "yellow": (28, 200, 220),
    "green": (60, 180, 160),
    "blue": (105, 180, 160),
    "purple": (145, 150, 140),
    "gray": (0, 0, 120),  # 보관 판, 가이드, 상자 윗판 (어느 색 범위에도 들지 않는다)
}

#: 블록 한 변 (m)
UNIT = 0.025


@dataclass(frozen=True)
class Patch:
    """평평한 사각형 면 하나 (블록 윗면, 가이드, 상자 윗판 등)."""

    #: 중심 (x, y), m
    center_xy: tuple[float, float]
    #: (첫 축 방향 길이, 그와 직각 방향 길이), m
    size: tuple[float, float]
    #: 면의 높이 (m). 기울이면 중심의 높이
    z: float
    #: 색 이름 (HSV_OF 의 키)
    color: str = "gray"
    #: 첫 축의 방향 (rad)
    yaw: float = 0.0
    #: 첫 축 방향으로 기운 각도 (rad). 0이면 수평
    tilt: float = 0.0
    #: 그리는 순서. 큰 값이 나중에 그려져 덮어쓴다. 윗판(0)에 뚫린 구멍 바닥(1)처럼
    #: 더 낮은 면이 보여야 할 때 쓴다
    layer: int = 0
    #: 이 높이(m)의 '창'을 지나는 시선에만 보이는 면이다. 구멍 바닥에 쓴다: 시선이 윗판
    #: 높이에서 구멍 입구 안을 지나야 바닥이 보인다. None 이면 면 자체의 범위로 가린다
    window_z: float | None = None


@dataclass(frozen=True)
class Camera:
    """바로 아래를 보는 핀홀 카메라. 영상의 오른쪽이 base +x, 아래쪽이 base -y 다."""

    center_xy: tuple[float, float]
    #: 카메라 높이 (m, base z)
    height: float
    width: int = 480
    rows: int = 480
    #: 초점 거리 (픽셀). 0.35 m 거리에서 1픽셀이 약 0.3 mm 가 되는 값 (D08 7.2와 비슷)
    focal: float = 1100.0

    # @property: 괄호 없이 값처럼 읽는 함수.
    @property
    def intr(self) -> Intrinsics:
        """카메라 내부 값."""
        return Intrinsics(
            self.focal, self.focal, self.width / 2.0, self.rows / 2.0, self.width, self.rows
        )

    @property
    def t_base_cam(self) -> np.ndarray:
        """base_link 에서 본 광학 좌표계. 광학 z(앞)가 base -z(아래)를 향한다."""
        rotation = np.diag([1.0, -1.0, -1.0])
        return geometry.make_transform(rotation, np.array([*self.center_xy, self.height]))


def render_depth(
    cam: Camera, patches: list[Patch], floor_z: float
) -> tuple[np.ndarray, np.ndarray]:
    """깊이 영상 (m)과 HSV 영상을 그린다. 픽셀마다 가장 높은 면이 보인다."""
    intr = cam.intr
    u = (np.arange(intr.width) - intr.cx) / intr.fx
    v = (np.arange(intr.height) - intr.cy) / intr.fy
    uu, vv = np.meshgrid(u, v)
    rays = np.stack([uu, -vv, -np.ones_like(uu)], axis=-1)  # base 좌표의 시선 방향
    origin = np.array([*cam.center_xy, cam.height])

    depth = (origin[2] - floor_z) * np.ones_like(uu)  # 바닥까지의 광학 z 거리
    hsv = np.zeros((*uu.shape, 3), dtype=np.uint8)
    hsv[:] = HSV_OF["gray"]
    # 낮은 면부터 그려 높은 면이 덮어쓰게 한다 (layer 가 다르면 layer 순서가 먼저다).
    # lambda: 이름 없는 한 줄 함수. 여기서는 정렬 기준(layer, 면의 높이)을 꺼낸다.
    for patch in sorted(patches, key=lambda p: (p.layer, p.z)):
        axis = np.array([math.cos(patch.yaw), math.sin(patch.yaw), 0.0])
        normal = np.array([0.0, 0.0, 1.0]) * math.cos(patch.tilt) - axis * math.sin(patch.tilt)
        center = np.array([*patch.center_xy, patch.z])
        t = ((center - origin) @ normal) / (rays @ normal)
        hit = origin + rays * t[..., None]
        seen = hit
        if patch.window_z is not None:
            seen = origin + rays * ((patch.window_z - origin[2]) / rays[..., 2])[..., None]
        coords = geometry.rect_coords(seen[..., :2], patch.center_xy, patch.yaw)
        inside = (np.abs(coords[..., 0]) <= patch.size[0] / 2.0) & (
            np.abs(coords[..., 1]) <= patch.size[1] / 2.0
        )
        depth[inside] = t[inside]
        hsv[inside] = HSV_OF[patch.color]
    return depth.astype(np.float32), hsv


def render(cam: Camera, patches: list[Patch], floor_z: float) -> Scene:
    """Scene(base_link 점, HSV, 내부 값, 카메라 자세)을 만든다."""
    depth, hsv = render_depth(cam, patches, floor_z)
    points = geometry.depth_to_points(depth, cam.intr, cam.t_base_cam)
    return Scene(points, hsv, cam.intr, cam.t_base_cam)


# ---------------- 블록과 셀 부품 ----------------
def block_patches(
    size: str,
    color: str,
    center_xy: tuple[float, float],
    floor_z: float,
    count: int = 1,
    yaw: float = 0.0,
    tilt: float = 0.0,
) -> list[Patch]:
    """자리에 count 개 쌓인 더미에서 위에서 보이는 면들을 만든다.

    [인자] size: "1x1" | "1x2" | "2x2". yaw: 짧은 축(손가락이 닫히는 방향)의 각도
    [반환] 1x1·1x2는 맨 위 윗면 하나. 2x2는 맨 위 블록의 바탕(50×50)과 손잡이(25×25)
    """
    if count <= 0:
        return []
    if size == "2x2":
        top = floor_z + count * 2 * UNIT
        return [
            Patch(center_xy, (2 * UNIT, 2 * UNIT), top - UNIT, color, yaw),
            Patch(center_xy, (UNIT, UNIT), top, color, yaw, tilt),
        ]
    long_side = 2 * UNIT if size == "1x2" else UNIT
    return [Patch(center_xy, (UNIT, long_side), floor_z + count * UNIT, color, yaw, tilt)]


def guide_patches(
    size: str, center_xy: tuple[float, float], floor_z: float, height: float = 0.025
) -> list[Patch]:
    """자리의 가이드 두 개 (D12 5.4): 길이 20 mm, 두께 5 mm, 안쪽 간격은 블록 + 2 mm."""
    half_gap = (UNIT if size == "1x1" else 2 * UNIT) / 2.0 + 0.001
    cx, cy = center_xy
    return [
        Patch((cx, cy + sign * (half_gap + 0.0025)), (0.020, 0.005), floor_z + height)
        for sign in (1.0, -1.0)
    ]


def box_patches(
    t_base_box: np.ndarray,
    holes: list,
    contents: dict[int, tuple[str, str, float]],
    hole_clearance: float = 0.002,
) -> list[Patch]:
    """상자 윗판, 구멍 바닥, 구멍에 든 블록을 만든다 (D12 6.1의 층 구조).

    [인자] t_base_box: base_link 에서 본 상자 마커 (4×4). 윗판이 상자 z = 0 이다
           holes: config.HoleSpec 목록 (boxes.yaml)
           contents: hole_index → (블록 크기, 색, 덜 끼운 높이 m). 없는 구멍은 비어 있다
    [반환] Patch 목록. 블록은 구멍 바닥에 앉은 높이로 그린다
           (1x1·1x2 를 2x2 구멍에 넣으면 바닥까지 내려가 윗면이 25 mm 낮다)
    """
    box_yaw = geometry.yaw_of(t_base_box[:3, :3])
    base_z = float(t_base_box[2, 3])

    def to_base(xy: tuple[float, float]) -> tuple[float, float]:
        p = geometry.transform_points(t_base_box, np.array([xy[0], xy[1], 0.0]))
        return float(p[0]), float(p[1])

    patches = [Patch(to_base((-0.0825, -0.047)), (0.33, 0.24), base_z, "gray", box_yaw)]
    units = {"1x1": (1, 1), "1x2": (1, 2), "2x2": (2, 2)}
    for hole in holes:
        center = to_base(hole.xy_m)
        yaw = box_yaw + hole.yaw_rad
        ua, ub = units[hole.hole_size]
        opening = (ua * UNIT + hole_clearance, ub * UNIT + hole_clearance)
        patches.append(
            Patch(center, opening, base_z - hole.depth_m, "gray", yaw, layer=1, window_z=base_z)
        )
        if hole.hole_index not in contents:
            continue
        size, color, lift = contents[hole.hole_index]
        bottom = base_z - hole.depth_m + lift
        if size == "2x2":
            patches.append(Patch(center, (2 * UNIT, 2 * UNIT), bottom + UNIT, color, yaw, layer=2))
            patches.append(Patch(center, (UNIT, UNIT), bottom + 2 * UNIT, color, yaw, layer=2))
        else:
            long_side = 2 * UNIT if size == "1x2" else UNIT
            patches.append(Patch(center, (UNIT, long_side), bottom + UNIT, color, yaw, layer=2))
    return patches
