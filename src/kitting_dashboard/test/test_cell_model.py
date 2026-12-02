"""화면 모델(cell_model.py)이 cell.yaml 값을 따라가는지 본다 (12-02 추가). ROS 없이 돈다."""
import math
import xml.etree.ElementTree as ET
from pathlib import Path

from kitting_dashboard.cell_model import build_kitting_urdf, load_model_sources

ROOT = Path(__file__).resolve().parents[1]
STOCK = ROOT / 'static/assets/robots/fr5/fairino_description/urdf/fairino5_v6.urdf'
CONFIG = ROOT.parent / 'kitting_bringup/config'


def _joints(text):
    robot = ET.fromstring(text.split('?>', 1)[1])
    return {j.get('name'): j for j in robot.findall('joint')}, robot


def _xyz(joint):
    return [float(v) for v in joint.find('origin').get('xyz').split()]


def test_repo_config_builds_and_keeps_stock_joints():
    sources = load_model_sources([CONFIG])
    text, _ = build_kitting_urdf(STOCK.read_text(encoding='utf-8'), sources)
    joints, robot = _joints(text)
    for name in ('j1', 'j2', 'j3', 'j4', 'j5', 'j6'):
        assert joints[name].get('type') == 'revolute'
    names = {link.get('name') for link in robot.findall('link')}
    assert {'kitting_gripper_body', 'kitting_camera_body', 'kitting_tcp_point'} <= names
    # 손가락 끝 = cell.yaml tcp 길이 (플랜지 기준)
    tcp_mm = sources['cell']['tcp']['xyz_mm'][2]
    assert math.isclose(_xyz(joints['kitting_tcp_point_joint'])[2], tcp_mm / 1000.0)
    # 이름이 TF(flange, tcp, camera_link)와 겹치지 않는다
    assert not names & {'flange', 'tcp', 'camera_link'}


def test_values_follow_cell_yaml():
    sources = load_model_sources([CONFIG])
    cell = sources['cell']
    cell['box_jig'] = {'xyz_m': [-0.3, 0.5, 0.0], 'yaw_deg': 90.0}
    cell['box_stage'] = {'PREMIUM': {'xyz_m': [-0.1, -0.4, -0.045], 'yaw_deg': -90.0},
                         'BASIC': {'xyz_m': [None, None, None], 'yaw_deg': None}}
    cell['robot']['tool_num'] = 0
    cell['ng_tray'] = {'center_xy_m': [0.2, 0.4], 'floor_z_m': 0.125}
    text, skipped = build_kitting_urdf(STOCK.read_text(encoding='utf-8'), sources)
    joints, _ = _joints(text)
    jig = joints['kitting_box_jig_joint']
    assert _xyz(jig)[:2] == [-0.3, 0.5]
    assert math.isclose(float(jig.find('origin').get('rpy').split()[2]), math.pi / 2, rel_tol=1e-5)
    assert _xyz(joints['kitting_stage_PREMIUM_joint'])[:2] == [-0.1, -0.4]
    assert 'kitting_stage_BASIC_joint' not in joints
    assert any('BASIC' in line for line in skipped)
    # tool_num 0: ng_tray floor_z_m(Tool 0 보정) - tcp 155 mm = 실제 판 윗면 -0.030
    board = joints['kitting_ng_board_joint']
    size_z = 0.005
    assert math.isclose(_xyz(board)[2] + size_z / 2, 0.125 - 0.155, abs_tol=1e-9)


def test_all_null_cell_still_builds():
    sources = load_model_sources([CONFIG])
    cell = sources['cell']
    for key in ('box_jig', 'ng_tray', 'ref_marker'):
        cell[key] = {}
    cell['box_stage'] = {}
    cell['slots'] = {}
    text, skipped = build_kitting_urdf(STOCK.read_text(encoding='utf-8'), sources)
    joints, _ = _joints(text)
    assert 'kitting_worktable_joint' not in joints
    assert any('작업대' in line for line in skipped)


def test_webcam_follows_webcam_check():
    """웹캠은 WEBCAM_CHECK 손가락 끝을 바라보고, 자세를 바꾸면 따라 움직인다. 없으면 건너뛴다.

    [이력] 12-02 문강호 추가 (화면 모델에 고정 웹캠 C922)
    """
    from kitting_dashboard.cell_model import WEBCAM_DISTANCE_M, webcam_target

    sources = load_model_sources([CONFIG])
    cell = sources['cell']
    stock = STOCK.read_text(encoding='utf-8')
    # 순정 FR5 는 관절 0 이면 팔이 -x 로 누운 자세다 (손가락 끝 x 약 -0.82 m)
    cell['poses_deg']['WEBCAM_CHECK'] = [0.0] * 6
    lying = webcam_target(_joints(build_kitting_urdf(stock, sources)[0])[1], cell)
    assert lying is not None and lying[0] < -0.7
    cell['poses_deg']['WEBCAM_CHECK'] = [-158.902, -74.329, 85.019, -100.773, -89.306, 8.017]
    text, skipped = build_kitting_urdf(stock, sources)
    joints, robot = _joints(text)
    target = webcam_target(robot, cell)
    # 12-02 값의 손가락 끝 (WebApp 플랜지 527, 314, 388 mm - 손가락 155 mm). 5 mm 안
    assert all(abs(a - b) < 0.005 for a, b in zip(target, (0.527, 0.315, 0.233), strict=True))
    body = _xyz(joints['kitting_webcam_body_joint'])
    assert math.isclose(math.dist(body[:2], target[:2]), WEBCAM_DISTANCE_M, abs_tol=1e-6)
    assert math.isclose(body[2], target[2], abs_tol=1e-6)
    assert not any('웹캠' in line for line in skipped)
    cell['poses_deg']['WEBCAM_CHECK'] = None
    text, skipped = build_kitting_urdf(stock, sources)
    assert 'kitting_webcam_body_joint' not in _joints(text)[0]
    assert any('웹캠' in line for line in skipped)
