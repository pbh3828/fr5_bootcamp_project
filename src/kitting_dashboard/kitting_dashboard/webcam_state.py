"""최근 영상의 수신 시각만 저장해 정지된 화면을 연결 상태로 오인하지 않게 한다."""
import threading
import time


class WebcamState:
    def __init__(self, timeout_s, clock=time.monotonic):
        self.timeout_s, self.clock = timeout_s, clock
        self.lock = threading.Lock()
        self.received_at = None
        self.width = self.height = 0

    def receive(self, image):
        if image.width <= 0 or image.height <= 0 or image.step <= 0:
            return
        if len(image.data) != image.height * image.step:
            return
        with self.lock:
            self.received_at = self.clock()
            self.width, self.height = image.width, image.height

    def snapshot(self, ros_ready=True):
        with self.lock:
            age = None if self.received_at is None else self.clock() - self.received_at
            state = 'WAITING' if age is None else ('RECEIVING' if age <= self.timeout_s else 'STALE')
            if not ros_ready:
                state = 'UNAVAILABLE'
            return dict(state=state, age_s=age, width=self.width, height=self.height)
