"""주문 → 구멍 배정과 작업 API 를 ROS 없이 검증한다. 로봇에는 명령하지 않는다."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from kitting_dashboard.server import create_app, load_config, load_order_tables
from kitting_dashboard.task_link import (OrderError, TaskStore, build_order_items,
                                         order_message)

CONFIG = load_config()
BOXES, PRODUCTS = load_order_tables(CONFIG)

BASIC_PICK = {  # 화면의 베이직 예시: 참치 6, 햄 2, 기름 1
    '1x1_yellow': 4, '1x1_purple': 1, '1x1_orange': 1,
    '1x2_yellow': 1, '1x2_purple': 1, '1x2_orange': 0,
    '2x2_red': 1, '2x2_blue': 0, '2x2_green': 0,
}


def test_basic_order_fills_every_hole_by_size():
    items = build_order_items('BASIC', BASIC_PICK, BOXES, PRODUCTS)
    assert [item['hole_index'] for item in items] == list(range(9))
    sizes = {hole['hole_index']: hole['hole_size'] for hole in BOXES['BASIC']['holes']}
    size_of = {p['item_code']: p['size'] for p in PRODUCTS}
    assert all(size_of[item['item_code']] == sizes[item['hole_index']] for item in items)
    assert items[0] == {'hole_index': 0, 'item_code': '2x2_red'}
    assert sum(item['item_code'] == '1x1_yellow' for item in items) == 4


def test_premium_order_and_wrong_counts():
    premium = {'1x1_yellow': 3, '1x2_yellow': 2, '1x2_orange': 2, '2x2_blue': 1, '2x2_green': 1}
    items = build_order_items('PREMIUM', premium, BOXES, PRODUCTS)
    assert len(items) == 9 and {item['item_code'] for item in items[:2]} == {'2x2_blue', '2x2_green'}
    with pytest.raises(OrderError):
        build_order_items('BASIC', premium, BOXES, PRODUCTS)  # 크기별 개수가 다름
    with pytest.raises(OrderError):
        build_order_items('BASIC', {**BASIC_PICK, 'nope': 1}, BOXES, PRODUCTS)
    with pytest.raises(OrderError):
        build_order_items('BOX9', BASIC_PICK, BOXES, PRODUCTS)


def test_order_messages_follow_d11():
    assert order_message(0, 'ORD-0007') == '주문 ORD-0007을 받았습니다. 작업을 시작합니다.'
    assert '진행 중인 작업' in order_message(403)


class FakeBridge:
    """RosBridge 대신 쓰는 가짜. 받은 요청을 기억하고 정해진 응답을 돌려준다."""

    def __init__(self, response=None, error=''):
        self.response, self.error, self.calls = response, error, []

    def start(self):
        pass

    def stop(self):
        pass

    def submit_order(self, box_type, items):
        self.calls.append((box_type, items))
        return self.response, self.error

    def operator_command(self, prompt_id, command, area_clear):
        self.calls.append((prompt_id, command, area_clear))
        return self.response, self.error

    def emergency_stop(self):
        self.calls.append('estop')
        return self.response, self.error


def _client(bridge, tasks=None):
    return TestClient(create_app(CONFIG, enable_ros=True, tasks=tasks, bridge=bridge))


def test_submit_order_calls_task_manager():
    bridge = FakeBridge(SimpleNamespace(code=0, order_id='ORD-0001', reason=''))
    with _client(bridge) as client:
        reply = client.post('/api/orders', json={'set': 'basic', 'quantities': BASIC_PICK}).json()
    assert reply['ok'] and reply['order_id'] == 'ORD-0001'
    box_type, items = bridge.calls[0]
    assert box_type == 'BASIC' and len(items) == 9


def test_submit_order_rejections():
    bridge = FakeBridge(SimpleNamespace(code=403, order_id='', reason='busy'))
    with _client(bridge) as client:
        busy = client.post('/api/orders', json={'set': 'basic', 'quantities': BASIC_PICK}).json()
        bad = client.post('/api/orders', json={'set': 'basic', 'quantities': {'1x1_yellow': 1}}).json()
        foreign = client.post('/api/orders', json={'set': 'basic', 'quantities': BASIC_PICK},
                              headers={'origin': 'https://other.example'}).json()
    assert not busy['ok'] and busy['code'] == 403
    assert not bad['ok'] and bad['code'] is None and len(bridge.calls) == 1  # C 에 보내지 않음
    assert not foreign['ok'] and len(bridge.calls) == 1
    timeout = FakeBridge(None, 'timeout')
    with _client(timeout) as client:
        reply = client.post('/api/orders', json={'set': 'basic', 'quantities': BASIC_PICK}).json()
    assert not reply['ok'] and '응답하지 않습니다' in reply['message']


def test_task_snapshot_and_operator_command():
    tasks = TaskStore(clock=lambda: 100.0)
    tasks.set_state({'state': 'RUNNING', 'order_id': 'ORD-0001'})
    tasks.add_event({'level': 'INFO', 'text': 'first', 'time': None})
    tasks.add_event({'level': 'WARN', 'text': 'second', 'time': None})
    bridge = FakeBridge(SimpleNamespace(code=0, reason=''))
    with _client(bridge, tasks) as client:
        snapshot = client.get('/api/task').json()
        reply = client.post('/api/operator-command',
                            json={'prompt_id': 'P1', 'command': 'RETRY', 'area_clear_confirmed': True}).json()
        config = client.get('/api/order-config').json()
    assert snapshot['task_manager_alive'] and snapshot['state']['order_id'] == 'ORD-0001'
    assert [event['text'] for event in snapshot['events']] == ['second', 'first']
    assert reply['ok'] and bridge.calls[0] == ('P1', 'RETRY', True)
    assert config['ready'] and len(config['boxes']['BASIC']) == 9


def test_emergency_stop_calls_motion():
    """화면 E-stop: /api/estop → B /motion/emergency_stop (12-03 박봉현)."""
    bridge = FakeBridge(SimpleNamespace(success=True, message='로봇 정지 명령 전송 및 소프트 잠금 완료'))
    with _client(bridge) as client:
        reply = client.post('/api/estop').json()
    assert reply['ok'] and bridge.calls == ['estop']

    failed = FakeBridge(None, 'timeout')
    with _client(failed) as client:
        reply = client.post('/api/estop').json()
    assert not reply['ok'] and '본체 비상정지' in reply['message']

    with TestClient(create_app(CONFIG, enable_ros=False)) as client:
        assert not client.post('/api/estop').json()['ok']
