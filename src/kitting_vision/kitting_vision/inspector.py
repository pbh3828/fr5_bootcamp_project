"""
==============================================================================
inspector.py (kitting_vision)
상자 구멍마다 끼운 상태를 판정하고(verdict), 상자 위에 남거나 떨어진 블록을 찾는다.

[단계] 5단계 (inspect_box)
[순서] (D08 5.5)
  1) 상자 안 마커를 다시 재서 지그에서 잰 LocateBox 때와 비교한다.
     box_move_tolerance(3 mm, 2°)를 넘게 움직였으면 204 BOX_PROBLEM.
  2) 상자 좌표 높이 지도를 만들고, expected 의 구멍마다(skipped_holes 는 SKIPPED)
     아래 순서로 판정한다.
       1 구멍 안 높이 ≤ 놓이는 면 + empty_margin                          → VERDICT_EMPTY
       2 윗면이 기대 높이보다 반 칸(12.5 mm) 넘게 낮음 (2x2 구멍에 1x1·1x2),
         또는 윗면 윤곽이 구멍과 다름 (1x2 구멍에 1x1, 2x2 구멍에 손잡이 아님) → VERDICT_WRONG_SIZE
       3 윗면이 기대 높이 + seat_tolerance 보다 높음                      → VERDICT_NOT_SEATED
       4 윗면 색이 주문 색과 다름 (색 모름도 다름으로 봄)                    → VERDICT_WRONG_COLOR
       5 그 외                                                            → VERDICT_OK
     기대 높이 = 마커 면 + boxes.yaml seated_top_by_size_mm, 놓이는 면 = 받침판(2x2 는 상자 바닥).
  3) 상자 위 블록: 구멍 밖(가운데 띠, 가이드 벽 위)에 있거나 끼운 윗면보다
     extra_min_height 넘게 높은 블록 크기의 덩어리를 extra 로 돌려준다.
     자세는 윗면 중심이다 (Pick top_pose 와 같은 기준, D08 4.3).
[근거] D08 5.5, D08 4.3, InspectBox.srv, HoleInspection.msg, boxes.yaml structure
[!] rclpy 를 import 하지 않는다 (D08 2.2).
[주의] 구멍 안 점이 너무 적어(가려짐) 판정할 수 없으면 그 구멍을 추측하지 않고 요청 전체를 204 로
       돌려준다. 빈 구멍으로 잘못 보면 블록 위에 다시 끼우려 하기 때문이다 (제안).
[설계서와의 차이]
  - 앞서 지그에서 LocateBox 를 부르지 않았으면 움직임 비교 없이 판정한다 (경고 로그).
    InspectBox.srv [순서] 는 LocateBox 를 먼저 부른다고 정한다.
  - 색을 모르는("") 윗면은 WRONG_COLOR 로 본다. 품질검사에서 '모름'을 OK 로 넘기지
    않기 위해서다 (제안).
[이름 풀이] 바깥 패키지가 정한 이름, 짧게 둔 이름과 기호 (한 줄에 하나)
  np.ndarray: NumPy 의 n차원 배열(n-dimensional array). 같은 자료형 숫자를 표처럼 칸마다 담는다
  np: 배열 계산 패키지 NumPy 를 부르는 관례 별명 (import numpy as np)
  isfinite: nan 이나 무한대가 아닌 보통 숫자인지 (is finite)
  math.hypot: 원점까지 거리 √(x² + y²) (hypotenuse, 빗변)
  x, y, z: 3차원 좌표 성분 (m). 어느 좌표계인지는 변수 이름이나 주석에 적었다
  yaw: z 축(위쪽) 둘레 회전각 (rad). 위에서 내려다볼 때 반시계 방향이 +
  rclpy: ROS 2 의 Python 클라이언트 라이브러리 (ROS Client Library for Python)
  ID, _id: 식별 번호(identifier). 예: marker_id 마커 번호
  이름 끝 단위: _m 미터, _rad 라디안
==============================================================================
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from kitting_vision import codes
from kitting_vision.block_analyzer import find_blocks, size_class
from kitting_vision.color_segmentation import ColorLabels, majority_color
from kitting_vision.config import BoxSpecification, VisionConfig
from kitting_vision.geometry import (
    FrameBundle,
    PlanarPose,
    fit_rectangle,
    from_local,
    wrap_pi,
)
from kitting_vision.marker import (
    MarkerPose,
    box_height_map,
    box_marker_sizes,
    box_planar_pose,
    hole_footprint,
    hole_interior,
    measure_markers,
)

#: 구멍 안 칸 중 점이 있는 칸이 이보다 적으면 판정하지 않는다 (제안)
HOLE_MIN_COVERAGE = 0.5
#: 구멍 안 '윗면 높이' 로 쓸 백분위수 (제안). 가장자리 번진 점 몇 개에 흔들리지 않게
HOLE_TOP_PERCENTILE = 90.0
#: 1x1·1x2 구멍에서 윗면이 구멍 안쪽을 덮어야 하는 최소 비율 (제안). 1x2 구멍에 1x1 이면 약 0.5
WRONG_SIZE_MIN_COVERAGE = 0.7


@dataclass(frozen=True)
class BoxReference:
    """지그에서 LocateBox 로 잰 상자 (node.py 가 기억해 둔다, D08 5.4의 5)."""

    box_type: str
    pose: PlanarPose


@dataclass
class HoleVerdict:
    """구멍 하나의 판정 (HoleInspection.msg 로 옮긴다)."""

    hole_index: int
    expected_item: str
    verdict: int
    detected_item: str = ""
    #: 윗면 높이 (m, base z). EMPTY·SKIPPED 이면 0
    top_height: float = 0.0
    detail: str = ""


@dataclass
class InspectResult:
    """inspect_box 의 결과."""

    code: int
    holes: list[HoleVerdict] = field(default_factory=list)
    #: 상자 위 블록 (윗면 자세, 잡을 수 있는지)
    extras: list[tuple[PlanarPose, bool]] = field(default_factory=list)
    box_type: str = ""
    box_pose: PlanarPose | None = None
    detail: str = ""
    marker: MarkerPose | None = None


def _percentile(values: np.ndarray, percent: float) -> float:
    """정렬해서 고르는 백분위수 (numpy 1.21 과 2.x 에서 같은 결과)."""
    sorted_values = np.sort(values)
    return float(sorted_values[int(round(percent / 100.0 * (len(sorted_values) - 1)))])


def judge_hole(
    height_map,
    labels: ColorLabels,
    config: VisionConfig,
    box_pose: PlanarPose,
    box: BoxSpecification,
    hole_index: int,
    item_code: str,
    image_shape: tuple[int, int],
) -> HoleVerdict | None:
    """구멍 하나를 판정한다 (D08 5.5 표). 구멍 안이 거의 안 보이면 None."""
    hole_specification = box.hole(hole_index)
    out = HoleVerdict(hole_index, item_code, codes.VERDICT_EMPTY)
    if hole_specification is None:
        out.detail = f"{box.box_type} 에 구멍 {hole_index} 이 없음"
        return out
    structure = config.box_structure
    inspect_rules = config.inspect
    band = config.processing.top_band_m
    mask = hole_interior(height_map, config, box_pose, hole_specification)
    z = height_map.z[mask]
    have = np.isfinite(z)
    if mask.sum() == 0 or np.mean(have) < HOLE_MIN_COVERAGE:
        return None
    seat_z = box_pose.z + structure.seat_z(hole_specification.hole_size)
    expect_top = box_pose.z + structure.seated_top_by_size_m[hole_specification.hole_size]
    top = _percentile(z[have], HOLE_TOP_PERCENTILE)

    # 1) 빈 구멍 (Q4)
    if top <= seat_z + inspect_rules.empty_margin_m:
        out.detail = (
            f"윗면 {top:.3f} ≤ 놓이는 면 {seat_z:.3f} + "
            f"{inspect_rules.empty_margin_m * 1000:.0f} mm"
        )
        return out
    out.top_height = top
    face = mask & np.isfinite(height_map.z) & (height_map.z >= top - band)
    indices = height_map.cell_points(face, top - band, top + band)
    # 2) 크기 (Q2)
    size_guess = hole_specification.hole_size
    wrong_size = False
    if top < expect_top - config.block.unit_m / 2.0:
        wrong_size, size_guess = True, ""
        out.detail = f"윗면이 기대보다 {(expect_top - top) * 1000:.0f} mm 낮음"
    elif hole_specification.hole_size == "2x2":
        rectangle = fit_rectangle(height_map.points[indices, :2]) if len(indices) >= 3 else None
        if rectangle is None or size_class(rectangle, config) != "1x1":
            wrong_size, size_guess = True, ""
            out.detail = "2x2 구멍인데 손잡이(25×25) 윗면이 아님"
    else:
        cover = float(np.count_nonzero(face)) / float(
            np.count_nonzero(mask & np.isfinite(height_map.z))
        )
        if cover < WRONG_SIZE_MIN_COVERAGE:
            wrong_size = True
            size_guess = "1x1" if hole_specification.hole_size == "1x2" else ""
            out.detail = f"윗면이 구멍 안쪽의 {cover:.0%} 만 덮음"
    color, share = majority_color(labels, height_map.pixel_mask(indices, image_shape), config)
    guess = f"{size_guess}_{color}" if size_guess and color else ""
    out.detected_item = guess if guess in config.products else ""
    if wrong_size:
        out.verdict = codes.VERDICT_WRONG_SIZE
        return out
    # 3) 덜 끼움 (Q3, I1)
    if top > expect_top + inspect_rules.seat_tolerance_m:
        out.verdict = codes.VERDICT_NOT_SEATED
        out.detail = f"윗면이 기대보다 {(top - expect_top) * 1000:.1f} mm 높음"
        return out
    # 4) 색 (Q1)
    want = config.products.get(item_code)
    if want is None or color != want.color:
        out.verdict = codes.VERDICT_WRONG_COLOR
        out.detail = f"색 {color or '모름'}({share:.0%}), 주문 {want.color if want else item_code}"
        return out
    out.verdict = codes.VERDICT_OK
    out.detail = f"윗면 {top:.3f}, 색 {color}({share:.0%})"
    return out


def _inside_any_hole(
    config: VisionConfig, box: BoxSpecification, box_pose: PlanarPose, x: float, y: float
) -> bool:
    """점 (x, y) 가 어느 구멍 영역(블록 + 여유) 안인지."""
    for hole in box.holes:
        half_u, half_v = hole_footprint(hole.hole_size, config.block.unit_m)
        grow = config.inspect.hole_clearance_m / 2.0
        hole_x, hole_y = from_local(
            np.array(hole.x_m), np.array(hole.y_m), (box_pose.x, box_pose.y), box_pose.yaw
        )
        yaw = box_pose.yaw + hole.yaw_rad
        cos_yaw, sin_yaw = math.cos(yaw), math.sin(yaw)
        offset_u, offset_v = (
            cos_yaw * (x - hole_x) + sin_yaw * (y - hole_y),
            -sin_yaw * (x - hole_x) + cos_yaw * (y - hole_y),
        )
        if abs(offset_u) <= half_u + grow and abs(offset_v) <= half_v + grow:
            return True
    return False


def inspect_box(
    bundle: FrameBundle,
    labels: ColorLabels,
    config: VisionConfig,
    expected: list[tuple[int, str]],
    skipped: set[int],
    reference: BoxReference | None,
) -> InspectResult:
    """상자 구멍을 검사한다 (D08 5.5).

    [인자] expected: [(구멍 번호, 품목 코드), ...] (InspectBox 요청 expected)
           skipped: 건너뛴 구멍 번호 (skipped_holes)
           reference: 지그에서 잰 LocateBox 결과. 없으면 None
    [반환] OK + 구멍별 판정과 상자 위 블록 / 204 (마커 없음, 상자가 움직임, 구멍이 안 보임)
    """
    sizes = box_marker_sizes(config)
    found = measure_markers(bundle, sizes, config.markers.dictionary, config.markers.corner_refine)
    if reference is not None:
        box = config.boxes.get(reference.box_type)
        pose = found.get(box.marker_id) if box is not None else None
    else:
        ids = sorted(found)
        box = config.box_by_marker(ids[0]) if ids else None
        pose = found[ids[0]] if ids else None
    if box is None or pose is None:
        return InspectResult(codes.BOX_PROBLEM, detail="상자 마커를 찾지 못함")
    box_pose = box_planar_pose(pose, config)
    result = InspectResult(codes.OK, box_type=box.box_type, box_pose=box_pose, marker=pose)
    if reference is not None:
        moved = math.hypot(box_pose.x - reference.pose.x, box_pose.y - reference.pose.y)
        turned = abs(wrap_pi(box_pose.yaw - reference.pose.yaw))
        if (
            moved > config.inspect.box_move_tolerance_m
            or turned > config.inspect.box_move_tolerance_rad
        ):
            result.code = codes.BOX_PROBLEM
            result.detail = (
                f"상자가 움직임: {moved * 1000:.1f} mm, {math.degrees(turned):.1f}° "
                f"(기준 {config.inspect.box_move_tolerance_m * 1000:.0f} mm, "
                f"{math.degrees(config.inspect.box_move_tolerance_rad):.0f}°)"
            )
            return result
    height_map = box_height_map(bundle, config, box, box_pose, config.inspect.extra_search_margin_m)
    hidden = []
    for hole_index, item_code in expected:
        if hole_index in skipped:
            result.holes.append(HoleVerdict(hole_index, item_code, codes.VERDICT_SKIPPED))
            continue
        verdict = judge_hole(
            height_map, labels, config, box_pose, box, hole_index, item_code, bundle.shape
        )
        if verdict is None:
            hidden.append(hole_index)
            continue
        result.holes.append(verdict)
    if hidden:
        result.code = codes.BOX_PROBLEM
        result.detail = f"구멍 {hidden} 안이 거의 보이지 않아 판정하지 않음"
        return result

    # 상자 위 블록 (Q5, 끼운 뒤 떨어진 블록)
    seated_max = box_pose.z + max(config.box_structure.seated_top_by_size_m.values())
    for block in find_blocks(height_map, labels, config, box_pose.z, bundle.shape):
        if not block.size:
            continue  # 벽·가이드 벽 같은 가는 덩어리
        high = block.pose.z > seated_max + config.inspect.extra_min_height_m
        outside = not _inside_any_hole(config, box, box_pose, block.pose.x, block.pose.y)
        if high or outside:
            result.extras.append((block.pose, block.graspable))
    result.detail = (
        f"{box.box_type}: "
        + ", ".join(f"{verdict.hole_index}={verdict.verdict}" for verdict in result.holes)
        + f", 상자 위 블록 {len(result.extras)}개"
    )
    return result
