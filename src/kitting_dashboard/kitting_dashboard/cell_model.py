"""화면용 로봇 모델(URDF)에 그리퍼·카메라와 셀 물건을 붙인다 (12-02 추가).

[역할]  팔만 있는 순정 URDF(fairino5_v6.urdf) 문자열에 아래를 고정 관절로 붙여 돌려준다.
        - 손목 끝: 플랜지 면, 그리퍼 몸통·손가락 두 개, 카메라 받침판·D435, TCP 점
        - 셀: 보관 테이블·보관판, 작업대, 상자 지그 자리, 상자 대기 자리, NG 판, 기준 마커
        - 고정 웹캠(C922): cell.yaml poses_deg.WEBCAM_CHECK 자세의 손가락 끝을 바라보는 자리
          (12-02 추가. 위치는 참고용 어림, WEBCAM_* 상수)
        값은 모두 cell.yaml·hand_eye.yaml·gripper.yaml 에서 읽는다.
        숫자를 이 파일에 옮겨 적지 않는다.
[순서]  server.py GET /api/robot-model.urdf → load_model_sources() → build_kitting_urdf()
        요청마다 설정 파일을 다시 읽으므로, cell.yaml 을 고치면 화면을 새로 고치는 것만으로
        모델이 따라 바뀐다.
        (colcon 으로 설치한 share 를 읽는 경우에는 colcon build 뒤에 바뀐다)
[사용]  python3 -m kitting_dashboard.cell_model <순정 urdf> <설정 폴더> > out.urdf   (확인용)
[설계서와의 차이]
        - 문서(D11)에는 화면 모델에 셀 물건을 그린다는 내용이 없다. 12-02 문강호 요청으로 더했다.
        - robot_state_publisher(kitting.launch)는 계속 순정 URDF 를 읽는다.
          여기서 붙인 링크는 화면에만 있고 TF 로 나가지 않는다. 그래서 이름에 kitting_ 을 붙여
          flange·tcp·camera_link TF 와 겹치지 않게 했다.
[이름 풀이]
        stock = 순정(수정하지 않은 원래 것), mount = 손목 끝에 붙는 것,
        footprint = 바닥에 닿는 사각형 자리

[!] 상자와 블록은 움직이므로 그리지 않는다.
    상자가 놓이는 자리(대기 자리, 지그)만 얇은 판으로 그린다.
[!] 값이 null 인 물건은 건너뛰고, 건너뛴 이유를 URDF 끝의 주석과 skipped 목록에 남긴다.
"""
from __future__ import annotations

import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import yaml

# =====================================================================
# 어림값 (설정 파일에 없는 크기). 실측하면 여기만 고친다
# =====================================================================
#: 그리퍼(DH-Robotics PGEA-100-40) 몸통 크기 [닫히는 방향 x, 그와 직각 y] (m).
#: 높이는 TCP 길이에서 손가락을 뺀 값
GRIPPER_BODY_XY_M = (0.090, 0.050)
#: 손가락 하나의 크기 [두께 x, 폭 y, 길이 z] (m). 손가락 끝은 cell.yaml tcp 위치에 맞춘다
FINGER_SIZE_M = (0.010, 0.020, 0.047)
#: 카메라 받침판 두께 (m). cell.yaml collision_objects wrist_camera 주석: 흰 판 106 × 64 × 9 mm
CAMERA_PLATE_THICKNESS_M = 0.009
#: 받침판 가운데의 축에서 떨어진 거리 (m). 같은 주석: 판은 축에서 16 ~ 80 mm → 가운데 48 mm
CAMERA_PLATE_OFFSET_M = 0.048
#: 받침판 윗면 높이 (플랜지에서, m). 같은 주석: 상자 가운데 z 0.0995, 높이 0.035 → 윗면 0.082
CAMERA_MOUNT_CENTER_Z_M = 0.0995
#: D435 몸통 [길이, 깊이, 높이] (m). 같은 주석: 카메라 85 × 22 × 26 mm
CAMERA_BODY_M = (0.085, 0.022, 0.026)
#: 상자 바깥 크기 [길이, 폭] (m). boxes.yaml 주석 250 × 150 mm
BOX_FOOTPRINT_M = (0.250, 0.150)
#: 상자 좌표(마커 중심)에서 본 상자 가운데 [x, y] (m). PREMIUM 은 마커가 가운데 띠에 있어 0.
#: BASIC 은 마커가 2x2 옆이라 가운데가 1x1 쪽으로 약 85 mm, 반대편 벽 쪽으로 약 35 mm
#: (12-02 대기 자리 사진 어림. boxes.yaml 에 마커 위치 칸이 생기면 그 값을 쓴다)
BOX_CENTER_FROM_MARKER_M = {'PREMIUM': (0.0, 0.0), 'BASIC': (0.085, 0.035)}
#: 마커 면에서 상자 바닥(책상 면)까지 (m). boxes.yaml 받침판 25 + 바닥판 4 mm
MARKER_ABOVE_DESK_M = 0.029
#: 보관판(가상, 테이프) 크기 [x, y] (m). README 7.2.6: 420 × 260 mm, 긴 변이 base y
SHELF_PLATE_M = (0.260, 0.420)
#: NG 판(캘리브레이션 판) 크기 (m). 사진 어림 (12-02).
#: collision_objects ng_tray size_m 를 재면 그 값을 쓴다
NG_BOARD_M = (0.250, 0.300, 0.005)
#: 테이블을 어림으로 그릴 때 물건 둘레에 더하는 여유 (m)
TABLE_MARGIN_M = 0.06
TABLE_THICKNESS_M = 0.03
#: 고정 웹캠 Logitech C922 몸통 [앞뒤 x, 가로 y, 높이 z] (m, 제품 규격 24 × 95 × 29 mm)
WEBCAM_BODY_M = (0.024, 0.095, 0.029)
#: 웹캠이 WEBCAM_CHECK 손가락 끝에서 떨어진 거리 (m, 어림). 로봇 바닥 중심에서 손가락 끝으로 가는
#: 방향의 바깥쪽(로봇 도달 범위 밖, cell.yaml collision_objects 주석)에 같은 높이로 둔다
WEBCAM_DISTANCE_M = 0.30
#: 웹캠 받침대(삼각대) 기둥 길이 (m, 어림)
WEBCAM_STAND_M = 0.15
#: 화면 모델의 관절 이름 (순정 URDF). WEBCAM_CHECK 의 J1 ~ J6 순서와 같다
ARM_JOINTS = ('j1', 'j2', 'j3', 'j4', 'j5', 'j6')

COLORS = {
    'gripper': (0.30, 0.32, 0.36, 1.0),
    'finger': (0.15, 0.15, 0.17, 1.0),
    'plate': (0.95, 0.95, 0.95, 1.0),
    'camera': (0.10, 0.10, 0.12, 1.0),
    'lens': (0.55, 0.75, 0.95, 1.0),
    'tcp': (0.90, 0.15, 0.15, 1.0),
    'shelf_table': (0.86, 0.80, 0.68, 0.55),   # 어림 크기는 반투명
    'shelf_plate': (0.98, 0.98, 0.96, 0.9),
    'worktable': (0.90, 0.90, 0.92, 0.55),
    'jig': (0.18, 0.55, 0.35, 0.9),            # 녹색 테이프
    'stage': (0.25, 0.45, 0.85, 0.6),
    'ng': (0.85, 0.30, 0.30, 0.7),
    'marker': (0.05, 0.05, 0.05, 1.0),
    'slot': (0.60, 0.60, 0.62, 0.8),
    'webcam': (0.12, 0.12, 0.13, 1.0),
    'webcam_view': (0.95, 0.75, 0.20, 0.5),   # 웹캠이 보는 방향 (가는 선)
}


# =====================================================================
# 설정 읽기
# =====================================================================
def load_model_sources(config_dirs: Sequence[Path]) -> Dict[str, Any]:
    """cell·hand_eye·gripper·boxes yaml 을 읽는다. 폴더를 차례로 보고 처음 찾은 파일을 쓴다.

    [반환] {'cell': dict, 'hand_eye': dict|None, 'gripper': dict|None, 'boxes': dict|None}
    [주의] cell.yaml 이 없으면 FileNotFoundError (서버는 순정 URDF 로 돌아간다)
    """
    found: Dict[str, Any] = {'cell': None, 'hand_eye': None, 'gripper': None, 'boxes': None}
    for name in found:
        for folder in config_dirs:
            path = Path(folder) / f'{name}.yaml'
            if path.is_file():
                with path.open(encoding='utf-8') as stream:
                    found[name] = yaml.safe_load(stream)
                break
    if found['cell'] is None:
        folders = ', '.join(str(d) for d in config_dirs)
        raise FileNotFoundError('cell.yaml 을 찾지 못했습니다: ' + folders)
    return found


def _numbers(value: Any, count: int) -> Optional[Tuple[float, ...]]:
    """[a, b, ...] 가 숫자 count 개면 튜플, 아니면 None (null 이 섞인 값 포함)."""
    if not isinstance(value, (list, tuple)) or len(value) != count:
        return None
    if any(v is None or isinstance(v, bool) or not isinstance(v, (int, float)) for v in value):
        return None
    return tuple(float(v) for v in value)


def _number(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _collision(cell: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    for row in cell.get('collision_objects') or []:
        if isinstance(row, Mapping) and row.get('name') == name:
            return row
    return {}


# =====================================================================
# URDF 조각 만들기
# =====================================================================
class _Builder:
    """링크와 고정 관절을 순정 URDF 의 <robot> 아래에 붙인다."""

    def __init__(self, robot: ET.Element):
        self.robot = robot
        self.names: List[str] = []

    def add(self, name: str, parent: str, xyz: Sequence[float], rpy: Sequence[float],
            shape: str, size: Sequence[float], color: str) -> None:
        """[호출] 붙일 물건마다 한 번.

        shape = box(size=[x,y,z]) | sphere(size=[r]) | cylinder(size=[r, 길이])
        """
        link = ET.SubElement(self.robot, 'link', name=name)
        visual = ET.SubElement(link, 'visual')
        ET.SubElement(visual, 'origin', xyz='0 0 0', rpy='0 0 0')
        geometry = ET.SubElement(visual, 'geometry')
        if shape == 'box':
            ET.SubElement(geometry, 'box', size=_fmt(size))
        elif shape == 'sphere':
            ET.SubElement(geometry, 'sphere', radius=_fmt(size[:1]))
        else:
            ET.SubElement(geometry, 'cylinder', radius=_fmt(size[:1]), length=_fmt(size[1:2]))
        material = ET.SubElement(visual, 'material', name=f'{name}_color')
        ET.SubElement(material, 'color', rgba=_fmt(COLORS[color]))
        joint = ET.SubElement(self.robot, 'joint', name=f'{name}_joint', type='fixed')
        ET.SubElement(joint, 'origin', xyz=_fmt(xyz), rpy=_fmt(rpy))
        ET.SubElement(joint, 'parent', link=parent)
        ET.SubElement(joint, 'child', link=name)
        self.names.append(name)


def _fmt(values: Sequence[float]) -> str:
    return ' '.join(f'{float(v):.6g}' for v in values)


def _yaw_rpy(yaw_deg: float) -> Tuple[float, float, float]:
    return (0.0, 0.0, math.radians(yaw_deg))


def _rotate(x: float, y: float, yaw_deg: float) -> Tuple[float, float]:
    c, s = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    return c * x - s * y, s * x + c * y


def _footprint_corners(center: Sequence[float], size: Sequence[float],
                       yaw_deg: float) -> List[Tuple[float, float]]:
    hx, hy = size[0] / 2.0, size[1] / 2.0
    out = []
    for sx, sy in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
        dx, dy = _rotate(sx * hx, sy * hy, yaw_deg)
        out.append((center[0] + dx, center[1] + dy))
    return out


def _box_center(marker_xy: Sequence[float], yaw_deg: float, box_type: str) -> Tuple[float, float]:
    """상자 마커 위치와 방향으로 상자 가운데 [x, y] (base_link) 를 구한다."""
    dx, dy = _rotate(*BOX_CENTER_FROM_MARKER_M.get(box_type, (0.0, 0.0)), yaw_deg)
    return marker_xy[0] + dx, marker_xy[1] + dy


def _add_table(build: _Builder, name: str, points: List[Tuple[float, float]],
               top_z: float, color: str) -> None:
    """점들을 감싸는 사각형(여유 TABLE_MARGIN_M)으로 테이블 윗판을 그린다. 윗면 높이 = top_z."""
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    x0, x1 = min(xs) - TABLE_MARGIN_M, max(xs) + TABLE_MARGIN_M
    y0, y1 = min(ys) - TABLE_MARGIN_M, max(ys) + TABLE_MARGIN_M
    build.add(name, 'base_link', ((x0 + x1) / 2, (y0 + y1) / 2, top_z - TABLE_THICKNESS_M / 2),
              (0, 0, 0), 'box', (x1 - x0, y1 - y0, TABLE_THICKNESS_M), color)


def _add_hand(build: _Builder, sources: Mapping[str, Any], skipped: List[str]) -> None:
    """손목 끝: 플랜지 → 그리퍼 몸통·손가락, 카메라 받침판·D435·렌즈, TCP 점."""
    cell = sources['cell']
    flange = cell.get('flange') or {}
    parent = flange.get('parent_link') or 'wrist3_link'
    flange_xyz = _numbers(flange.get('xyz_mm'), 3)
    flange_rpy = _numbers(flange.get('rpy_deg'), 3) or (0.0, 0.0, 0.0)
    if flange_xyz is None:
        skipped.append('손목 끝: cell.yaml flange.xyz_mm 가 없음')
        return
    build.add('kitting_flange_face', parent,
              tuple(v / 1000.0 for v in flange_xyz), tuple(math.radians(v) for v in flange_rpy),
              'cylinder', (0.031, 0.002), 'gripper')
    mount = 'kitting_flange_face'

    tcp_xyz = _numbers((cell.get('tcp') or {}).get('xyz_mm'), 3)
    tcp_z = (tcp_xyz[2] / 1000.0) if tcp_xyz else None
    if not tcp_z or tcp_z <= FINGER_SIZE_M[2]:
        skipped.append('그리퍼: cell.yaml tcp.xyz_mm 가 없음')
    else:
        body_h = tcp_z - FINGER_SIZE_M[2]
        build.add('kitting_gripper_body', mount, (0, 0, body_h / 2), (0, 0, 0), 'box',
                  (GRIPPER_BODY_XY_M[0], GRIPPER_BODY_XY_M[1], body_h), 'gripper')
        open_mm = _number((sources.get('gripper') or {}).get('open_width_mm')) or 40.0
        half = open_mm / 2000.0 + FINGER_SIZE_M[0] / 2
        for side, sign in (('left', 1), ('right', -1)):
            finger_z = tcp_z - FINGER_SIZE_M[2] / 2
            build.add(f'kitting_finger_{side}', mount, (sign * half, 0, finger_z),
                      (0, 0, 0), 'box', FINGER_SIZE_M, 'finger')
        build.add('kitting_tcp_point', mount, (tcp_xyz[0] / 1000.0, tcp_xyz[1] / 1000.0, tcp_z),
                  (0, 0, 0), 'sphere', (0.005,), 'tcp')

    hand_eye = sources.get('hand_eye') or {}
    lens = _numbers(hand_eye.get('translation_m'), 3)
    side = -1.0 if (lens and lens[1] < 0) else 1.0   # 카메라가 붙은 쪽 (hand_eye y 부호)
    camera = _collision(cell, 'wrist_camera')
    size = _numbers(camera.get('size_m'), 3)
    default_center = (0.0, side * CAMERA_PLATE_OFFSET_M, CAMERA_MOUNT_CENTER_Z_M)
    center = _numbers(camera.get('xyz_m'), 3) or default_center
    if size is None:
        skipped.append('카메라: cell.yaml collision_objects wrist_camera.size_m 가 없음')
        return
    plate_z = center[2] - size[2] / 2 + CAMERA_PLATE_THICKNESS_M / 2
    build.add('kitting_camera_plate', mount, (center[0], center[1], plate_z), (0, 0, 0), 'box',
              (size[0], size[1], CAMERA_PLATE_THICKNESS_M), 'plate')
    body_y = lens[1] if lens else center[1]
    body_z = center[2] - size[2] / 2 + CAMERA_PLATE_THICKNESS_M + CAMERA_BODY_M[2] / 2
    build.add('kitting_camera_body', mount, (center[0], body_y, body_z), (0, 0, 0), 'box',
              CAMERA_BODY_M, 'camera')
    if lens:
        # hand_eye.yaml 로 잰 카메라 원점 (렌즈 쪽).
        # 실제 보정 결과가 어디인지 보이게 작은 점으로 그린다
        build.add('kitting_camera_lens', mount, lens, (0, 0, 0), 'sphere', (0.004,), 'lens')
    else:
        skipped.append('카메라 렌즈 점: hand_eye.yaml translation_m 가 없음')


def _add_cell(build: _Builder, sources: Mapping[str, Any], skipped: List[str]) -> None:
    """셀 물건 (base_link 에 고정). 상자·블록은 움직이므로 그리지 않는다."""
    cell = sources['cell']
    tool_num = _number((cell.get('robot') or {}).get('tool_num'))
    tcp_xyz = _numbers((cell.get('tcp') or {}).get('xyz_mm'), 3)

    # ---- 보관 테이블 · 보관판 · 자리 ----
    slots = []
    for slot_id, row in sorted((cell.get('slots') or {}).items()):
        xy = _numbers((row or {}).get('center_xy_m'), 2)
        z = _number((row or {}).get('floor_z_m'))
        if xy is None or z is None:
            skipped.append(f'보관 자리 {slot_id}: center_xy_m·floor_z_m 가 없음')
            continue
        slots.append((slot_id, xy, z))
        build.add(f'kitting_slot_{slot_id}', 'base_link', (xy[0], xy[1], z + 0.001), (0, 0, 0),
                  'box', (0.030, 0.030, 0.002), 'slot')
    shelf_points: List[Tuple[float, float]] = []
    shelf_z = None
    if slots:
        shelf_z = sum(s[2] for s in slots) / len(slots)
        cx = sum(s[1][0] for s in slots) / len(slots)
        cy = sum(s[1][1] for s in slots) / len(slots)
        build.add('kitting_shelf_plate', 'base_link', (cx, cy, shelf_z + 0.0005), (0, 0, 0), 'box',
                  (SHELF_PLATE_M[0], SHELF_PLATE_M[1], 0.001), 'shelf_plate')
        shelf_points += _footprint_corners((cx, cy), SHELF_PLATE_M, 0.0)

    # ---- 상자 대기 자리 (마커 중심, 상자 바닥 = 마커 - 29 mm) ----
    for box_type, row in sorted((cell.get('box_stage') or {}).items()):
        xyz = _numbers((row or {}).get('xyz_m'), 3)
        yaw = _number((row or {}).get('yaw_deg'))
        if xyz is None or yaw is None:
            skipped.append(f'상자 대기 자리 {box_type}: xyz_m·yaw_deg 가 없음')
            continue
        floor = xyz[2] - MARKER_ABOVE_DESK_M
        center = _box_center(xyz, yaw, str(box_type))
        build.add(f'kitting_stage_{box_type}', 'base_link', (center[0], center[1], floor + 0.001),
                  _yaw_rpy(yaw), 'box', (BOX_FOOTPRINT_M[0], BOX_FOOTPRINT_M[1], 0.002), 'stage')
        build.add(f'kitting_stage_{box_type}_marker', 'base_link', (xyz[0], xyz[1], floor + 0.002),
                  _yaw_rpy(yaw), 'box', (0.015, 0.015, 0.002), 'marker')
        shelf_points += _footprint_corners(center, BOX_FOOTPRINT_M, yaw)
        shelf_z = floor if shelf_z is None else shelf_z
    table = _collision(cell, 'shelf_table')
    if _numbers(table.get('size_m'), 3) and _numbers(table.get('xyz_m'), 3):
        build.add('kitting_shelf_table', 'base_link', _numbers(table['xyz_m'], 3),
                  _yaw_rpy(_number(table.get('yaw_deg')) or 0.0), 'box',
                  _numbers(table['size_m'], 3),
                  'shelf_table')
    elif shelf_points and shelf_z is not None:
        _add_table(build, 'kitting_shelf_table', shelf_points, shelf_z, 'shelf_table')
    else:
        skipped.append('보관 테이블: slots·box_stage 가 모두 null')

    # ---- 작업대 · 지그 · NG 판 · 기준 마커 ----
    work_points: List[Tuple[float, float]] = []
    work_z = None
    ref = _numbers((cell.get('ref_marker') or {}).get('xyz_m'), 3)
    if ref:
        build.add('kitting_ref_marker', 'base_link', (ref[0], ref[1], ref[2] + 0.0005), (0, 0, 0),
                  'box', (0.040, 0.040, 0.001), 'marker')
        work_points.append((ref[0], ref[1]))
        work_z = ref[2]
    jig = cell.get('box_jig') or {}
    jig_xyz, jig_yaw = _numbers(jig.get('xyz_m'), 3), _number(jig.get('yaw_deg'))
    if jig_xyz is not None and jig_yaw is not None:
        jig_size = _numbers(_collision(cell, 'box_jig').get('size_m'), 3) or (0.26, 0.16, 0.056)
        floor = jig_xyz[2] - MARKER_ABOVE_DESK_M
        build.add('kitting_box_jig', 'base_link', (jig_xyz[0], jig_xyz[1], floor + 0.001),
                  _yaw_rpy(jig_yaw), 'box', (jig_size[0], jig_size[1], 0.002), 'jig')
        work_points += _footprint_corners(jig_xyz, jig_size, jig_yaw)
        work_z = floor if work_z is None else work_z
    else:
        skipped.append('상자 지그: box_jig.xyz_m·yaw_deg 가 없음')
    ng = cell.get('ng_tray') or {}
    ng_xy, ng_floor = _numbers(ng.get('center_xy_m'), 2), _number(ng.get('floor_z_m'))
    if ng_xy is not None and ng_floor is not None:
        # [!] robot.tool_num 0 이면 floor_z_m 은 손가락 길이를 더한 Tool 0 보정값이다
        #     (cell.yaml ng_tray [이력]).
        #     화면에는 실제 판 높이(= 값 - tcp z)로 그린다
        board_top = ng_floor - (tcp_xyz[2] / 1000.0 if (tool_num == 0 and tcp_xyz) else 0.0)
        ng_size = _numbers(_collision(cell, 'ng_tray').get('size_m'), 3) or NG_BOARD_M
        build.add('kitting_ng_board', 'base_link', (ng_xy[0], ng_xy[1], board_top - ng_size[2] / 2),
                  (0, 0, 0), 'box', ng_size, 'ng')
        work_points += _footprint_corners(ng_xy, ng_size, 0.0)
        work_z = board_top - ng_size[2] if work_z is None else work_z
    else:
        skipped.append('NG 판: ng_tray.center_xy_m·floor_z_m 가 없음')
    table = _collision(cell, 'worktable')
    if _numbers(table.get('size_m'), 3) and _numbers(table.get('xyz_m'), 3):
        build.add('kitting_worktable', 'base_link', _numbers(table['xyz_m'], 3),
                  _yaw_rpy(_number(table.get('yaw_deg')) or 0.0), 'box',
                  _numbers(table['size_m'], 3),
                  'worktable')
    elif work_points and work_z is not None:
        _add_table(build, 'kitting_worktable', work_points, work_z, 'worktable')
    else:
        skipped.append('작업대: ref_marker·box_jig·ng_tray 가 모두 null')


# =====================================================================
# 고정 웹캠 (12-02 추가): WEBCAM_CHECK 자세의 손가락 끝을 순정 URDF 로 계산한다
# =====================================================================
Matrix = List[List[float]]


def _matmul(a: Matrix, b: Matrix) -> Matrix:
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _apply(rotation: Matrix, vector: Sequence[float]) -> List[float]:
    return [sum(rotation[i][k] * vector[k] for k in range(3)) for i in range(3)]


def _rpy_matrix(roll: float, pitch: float, yaw: float) -> Matrix:
    """URDF rpy (rad) → 회전 행렬 Rz(yaw)·Ry(pitch)·Rx(roll)."""
    cr, sr = math.cos(roll), math.sin(roll)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cy, sy = math.cos(yaw), math.sin(yaw)
    return [[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
            [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
            [-sp, cp * sr, cp * cr]]


def _axis_matrix(axis: Sequence[float], angle: float) -> Matrix:
    """축 axis(단위 벡터) 둘레로 angle(rad) 돌리는 회전 행렬 (로드리게스 공식)."""
    x, y, z = axis
    c, s, t = math.cos(angle), math.sin(angle), 1.0 - math.cos(angle)
    return [[t * x * x + c, t * x * y - s * z, t * x * z + s * y],
            [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
            [t * x * z - s * y, t * y * z + s * x, t * z * z + c]]


def _compose(pose: Tuple[Matrix, List[float]], rotation: Matrix,
             offset: Sequence[float]) -> Tuple[Matrix, List[float]]:
    """pose(회전, 위치) 뒤에 (offset 만큼 옮기고 rotation 만큼 돌리기) 를 잇는다."""
    base_rotation, base_position = pose
    moved = _apply(base_rotation, offset)
    return (_matmul(base_rotation, rotation),
            [base_position[i] + moved[i] for i in range(3)])


def _xyz_rpy(element: Optional[ET.Element]) -> Tuple[List[float], List[float]]:
    if element is None:
        return [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
    xyz = [float(v) for v in element.get('xyz', '0 0 0').split()]
    rpy = [float(v) for v in element.get('rpy', '0 0 0').split()]
    return xyz, rpy


def link_pose(robot: ET.Element, link: str,
              joint_deg: Mapping[str, float]) -> Optional[Tuple[Matrix, List[float]]]:
    """순정 URDF 관절 사슬로 base_link 에서 본 link 의 (회전 행렬, 위치 m) 를 구한다.

    [인자] joint_deg: 관절 이름 → 각도 (도). 없는 관절은 0
    [반환] 사슬이 base_link 에 닿지 않으면 None
    """
    by_child = {}
    for joint in robot.findall('joint'):
        child = joint.find('child')
        if child is not None:
            by_child[child.get('link')] = joint
    chain = []
    current = link
    while current != 'base_link':
        joint = by_child.get(current)
        if joint is None:
            return None
        chain.append(joint)
        current = joint.find('parent').get('link')
    pose: Tuple[Matrix, List[float]] = (_rpy_matrix(0, 0, 0), [0.0, 0.0, 0.0])
    for joint in reversed(chain):
        xyz, rpy = _xyz_rpy(joint.find('origin'))
        pose = _compose(pose, _rpy_matrix(*rpy), xyz)
        if joint.get('type') in ('revolute', 'continuous'):
            axis_element = joint.find('axis')
            axis = [float(v) for v in (axis_element.get('xyz') if axis_element is not None
                                       else '1 0 0').split()]
            angle = math.radians(joint_deg.get(joint.get('name'), 0.0))
            pose = _compose(pose, _axis_matrix(axis, angle), (0.0, 0.0, 0.0))
    return pose


def webcam_target(robot: ET.Element, cell: Mapping[str, Any]) -> Optional[List[float]]:
    """WEBCAM_CHECK 자세에서 손가락 끝(TCP) 위치 [x, y, z] (m, base_link). 값이 없으면 None.

    [순서] 순정 URDF 로 wrist3_link → cell.yaml flange (xyz_mm, rpy_deg) → tcp.xyz_mm
    """
    joints = _numbers((cell.get('poses_deg') or {}).get('WEBCAM_CHECK'), 6)
    flange = cell.get('flange') or {}
    flange_xyz = _numbers(flange.get('xyz_mm'), 3)
    tcp_xyz = _numbers((cell.get('tcp') or {}).get('xyz_mm'), 3)
    if joints is None or flange_xyz is None or tcp_xyz is None:
        return None
    wrist = link_pose(robot, flange.get('parent_link') or 'wrist3_link',
                      dict(zip(ARM_JOINTS, joints, strict=True)))
    if wrist is None:
        return None
    flange_rpy = _numbers(flange.get('rpy_deg'), 3) or (0.0, 0.0, 0.0)
    face = _compose(wrist, _rpy_matrix(*(math.radians(v) for v in flange_rpy)),
                    [v / 1000.0 for v in flange_xyz])
    tip = _compose(face, _rpy_matrix(0, 0, 0), [v / 1000.0 for v in tcp_xyz])
    return tip[1]


def _add_webcam(build: _Builder, sources: Mapping[str, Any], skipped: List[str]) -> None:
    """고정 웹캠 C922: WEBCAM_CHECK 손가락 끝에서 바깥쪽 WEBCAM_DISTANCE_M, 같은 높이.

    몸통·렌즈·받침대와, 렌즈에서 손가락 끝까지 보는 방향을 가는 선으로 그린다.
    [!] 위치는 참고용 어림이다 (웹캠 실측 위치는 설정 파일에 없음, 12-02 문강호 '위치 참고 용도').
        WEBCAM_CHECK 를 다시 잡으면 웹캠도 따라 움직인다.
    """
    target = webcam_target(build.robot, sources['cell'])
    if target is None:
        skipped.append('웹캠: cell.yaml poses_deg.WEBCAM_CHECK·flange·tcp 가 없음')
        return
    reach = math.hypot(target[0], target[1])
    if reach < 1e-6:
        skipped.append('웹캠: WEBCAM_CHECK 손가락 끝이 로봇 바닥 중심 위라 방향을 정할 수 없음')
        return
    out_x, out_y = target[0] / reach, target[1] / reach
    center = (target[0] + WEBCAM_DISTANCE_M * out_x, target[1] + WEBCAM_DISTANCE_M * out_y,
              target[2])
    yaw = math.atan2(-out_y, -out_x)   # 몸통 +x 가 손가락 끝을 본다
    build.add('kitting_webcam_body', 'base_link', center, (0.0, 0.0, yaw), 'box',
              WEBCAM_BODY_M, 'webcam')
    lens_gap = WEBCAM_BODY_M[0] / 2
    build.add('kitting_webcam_lens', 'base_link',
              (center[0] - lens_gap * out_x, center[1] - lens_gap * out_y, center[2]),
              (0.0, 0.0, 0.0), 'sphere', (0.009,), 'lens')
    build.add('kitting_webcam_stand', 'base_link',
              (center[0], center[1], center[2] - WEBCAM_BODY_M[2] / 2 - WEBCAM_STAND_M / 2),
              (0.0, 0.0, 0.0), 'cylinder', (0.006, WEBCAM_STAND_M), 'webcam')
    view = WEBCAM_DISTANCE_M - lens_gap
    middle = WEBCAM_DISTANCE_M - lens_gap - view / 2
    # 원기둥 축(z)을 눕혀(pitch 90°) 보는 방향(yaw)으로 돌린다
    build.add('kitting_webcam_view', 'base_link',
              (target[0] + middle * out_x, target[1] + middle * out_y, target[2]),
              (0.0, math.pi / 2, yaw), 'cylinder', (0.0015, view), 'webcam_view')


def build_kitting_urdf(stock_urdf: str, sources: Mapping[str, Any]) -> Tuple[str, List[str]]:
    """순정 URDF 에 손목 끝과 셀 물건을 붙인 URDF 문자열과 건너뛴 물건 목록을 돌려준다.

    [호출] server.py /api/robot-model.urdf, 시험(test_cell_model.py)
    [주의] 순정 URDF 의 링크·관절은 건드리지 않는다 (관절 이름 j1 ~ j6 그대로)
    """
    # 문자열에 <?xml ... encoding?> 선언이 있으면 ElementTree 가 받지 않으므로 떼고 읽는다
    robot = ET.fromstring(re.sub(r'^\s*<\?xml[^>]*\?>', '', stock_urdf))
    build = _Builder(robot)
    skipped: List[str] = []
    _add_hand(build, sources, skipped)
    _add_cell(build, sources, skipped)
    _add_webcam(build, sources, skipped)
    made = ', '.join(build.names)
    robot.append(ET.Comment(f' cell_model.py 가 설정 yaml 에서 만든 링크: {made} '))
    if skipped:
        robot.append(ET.Comment(' 건너뜀: ' + ' / '.join(skipped) + ' '))
    ET.indent(robot, space='  ')
    body = ET.tostring(robot, encoding='unicode')
    return '<?xml version="1.0" encoding="utf-8"?>\n' + body + '\n', skipped


def main(argv: Sequence[str]) -> int:
    if len(argv) != 3:
        usage = '사용: python3 -m kitting_dashboard.cell_model <순정 urdf> <설정 폴더>'
        print(usage, file=sys.stderr)
        return 2
    stock = Path(argv[1]).read_text(encoding='utf-8')
    text, skipped = build_kitting_urdf(stock, load_model_sources([Path(argv[2])]))
    sys.stdout.write(text)
    for line in skipped:
        print('[건너뜀] ' + line, file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
