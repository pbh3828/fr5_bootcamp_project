"""그리퍼 간격의 수신·만료·미측정 판정과 화면 전달을 실제 시계 없이 검증한다."""
from types import SimpleNamespace

from fastapi.testclient import TestClient

from kitting_dashboard.grip_state import GRIP_UNKNOWN, GripState
from kitting_dashboard.joint_state import JointStateStore
from kitting_dashboard.server import create_app, load_config

HOLDING = 0  # kitting_interfaces/msg/GripState.HOLDING


def status(width_mm, state=GRIP_UNKNOWN, connected=True, verified=False):
    """RobotStatus 에서 이 모듈이 읽는 필드만 흉내 낸다."""
    return SimpleNamespace(connected=connected,
                           grip=SimpleNamespace(width_mm=width_mm, state=state, verified=verified))


def test_measured_stale_and_recovery():
    now = [0.0]
    grip = GripState(2, clock=lambda: now[0])
    assert grip.snapshot()['state'] == 'WAITING'
    assert not grip.snapshot()['measured']
    grip.receive(status(25.0))
    assert grip.snapshot()['state'] == 'RECEIVING'
    assert grip.snapshot()['measured']
    assert grip.snapshot()['width_mm'] == 25.0
    now[0] = 3
    assert grip.snapshot()['state'] == 'STALE'
    assert not grip.snapshot()['measured']
    grip.receive(status(10.0, HOLDING, verified=True))
    assert grip.snapshot()['measured']
    assert grip.snapshot(False)['state'] == 'UNAVAILABLE'
    assert not grip.snapshot(False)['measured']


def test_unread_disconnected_and_bad_values():
    grip = GripState(2, clock=lambda: 0.0)
    # 한 번도 읽지 않은 초기값(0 mm, UNKNOWN)은 측정값으로 보지 않는다.
    grip.receive(status(0.0))
    assert grip.snapshot()['state'] == 'RECEIVING'
    assert not grip.snapshot()['measured']
    # 빈손으로 끝까지 닫힌 0 mm(가짜 로봇의 EMPTY)는 측정값이다.
    grip.receive(status(0.0, state=1, verified=True))
    assert grip.snapshot()['measured']
    # 로봇과 끊긴 동안의 값은 마지막 값이라 쓰지 않는다.
    grip.receive(status(25.0, connected=False))
    assert not grip.snapshot()['measured']
    # 숫자가 아니거나 음수인 간격은 버리고 앞의 값을 지킨다.
    grip.receive(status(30.0))
    grip.receive(status(float('nan')))
    grip.receive(status(-1.0))
    assert grip.snapshot()['width_mm'] == 30.0


def test_viewer_config_and_websocket_carry_gripper():
    config = load_config()
    store = JointStateStore(config['joint_names'], 2)
    store.set_ros_status('SUBSCRIBED')
    app = create_app(config, store, enable_ros=False)
    with TestClient(app) as client:
        viewer = client.get('/api/viewer-config').json()
        assert viewer['gripper_joints'] == ['finger_left_joint', 'finger_right_joint']
        assert viewer['gripper_open_width_mm'] == 40.0
        # 화면용 URDF 에 설정의 손가락 관절이 실제로 있어야 한다.
        urdf = client.get(viewer['model_url']).text
        assert all(f'name="{name}"' in urdf for name in viewer['gripper_joints'])
        with client.websocket_connect('/ws/joint-states') as socket:
            assert socket.receive_json()['gripper']['state'] == 'WAITING'
            app.state.grip_state.receive(status(25.0))
            gripper = socket.receive_json()['gripper']
            assert gripper['measured']
            assert gripper['width_mm'] == 25.0
