"""영상 누락·손상 프레임·만료 시각·재수신을 실제 시계 없이 검증한다."""
from types import SimpleNamespace
from kitting_dashboard.webcam_state import WebcamState


def test_fresh_stale_and_recovery():
    now = [0.0]
    store = WebcamState(2, clock=lambda: now[0])
    assert store.snapshot()['state'] == 'WAITING'
    frame = SimpleNamespace(width=2, height=1, step=6, data=b'123456')
    store.receive(frame)
    assert store.snapshot()['state'] == 'RECEIVING'
    now[0] = 3
    store.receive(SimpleNamespace(width=2, height=1, step=6, data=b''))
    assert store.snapshot()['state'] == 'STALE'
    store.receive(frame)
    assert store.snapshot()['state'] == 'RECEIVING'
    assert store.snapshot(False)['state'] == 'UNAVAILABLE'
