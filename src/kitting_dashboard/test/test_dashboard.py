"""실제 각도 전달과 미수신/지연 판정을 검증한다. 로봇에는 명령하지 않는다."""
import math
from fastapi.testclient import TestClient
from kitting_dashboard.joint_state import JointStateStore
from kitting_dashboard.server import create_app, load_config


def test_joint_mapping_partial_and_stale():
    now = [0.0]
    store = JointStateStore(['j1', 'j2'], 2, lambda: now[0])
    store.set_ros_status('SUBSCRIBED')
    assert store.snapshot()['state'] == 'WAITING'
    store.update(['j2'], [0.4])
    assert store.snapshot()['state'] == 'WAITING'
    store.update(['j1'], [1.2])
    assert store.snapshot()['positions'] == {'j1': 1.2, 'j2': 0.4}
    assert store.snapshot()['state'] == 'RECEIVING'
    now[0] = 3
    store.update(['j1'], [0.1])
    assert store.snapshot()['state'] == 'STALE'
    store.update(['j2'], [0.2])
    assert store.snapshot()['state'] == 'RECEIVING'
    assert not store.update(['j1'], [math.nan])
    assert not store.update(['j1', 'j1'], [0, 0])
    assert not store.update(['j1'], [])
    assert store.snapshot()['positions']['j1'] == 0.1


def test_static_health_and_websocket():
    config = load_config()
    store = JointStateStore(config['joint_names'], 2)
    store.set_ros_status('SUBSCRIBED')
    with TestClient(create_app(config, store, enable_ros=False)) as client:
        assert client.get('/').status_code == 200
        page = client.get('/camera.html')
        assert page.status_code == 200
        # 브라우저가 예전 화면 파일을 쓰지 않도록 매번 재검사시킨다 (12-02 FreshStaticFiles)
        assert page.headers['cache-control'] == 'no-cache'
        assert client.get('/js/realsense.js').headers['cache-control'] == 'no-cache'
        again = client.get('/camera.html', headers={'If-None-Match': page.headers['etag']})
        assert again.status_code == 304
        assert client.get('/api/health').json()['state'] == 'WAITING'
        viewer = client.get('/api/viewer-config').json()
        assert client.get(viewer['model_url']).status_code == 200
        assert client.get(viewer['packages']['fairino_description'] + '/meshes/fairino5_v6/base_link.STL').status_code == 200
        with client.websocket_connect('/ws/joint-states') as socket:
            assert socket.receive_json()['state'] == 'WAITING'
            store.update(list(reversed(config['joint_names'])), [0.6,0.5,0.4,0.3,0.2,0.1])
            packet = socket.receive_json()
            assert packet['state'] == 'RECEIVING'
            assert packet['positions']['j1'] == 0.1
        store.set_ros_status('UNAVAILABLE', 'test')
        assert client.get('/api/health').json()['state'] == 'UNAVAILABLE'


def test_reject_other_browser_origin():
    import pytest
    from starlette.websockets import WebSocketDisconnect
    with TestClient(create_app(enable_ros=False)) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect('/ws/joint-states', headers={'origin': 'https://other.example'}):
                pass
