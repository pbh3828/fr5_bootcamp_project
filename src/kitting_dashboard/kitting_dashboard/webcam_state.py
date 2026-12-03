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


class CameraInfoState(WebcamState):
    """D435 처럼 큰 영상은 파이썬에서 매 장면을 풀지 않고 camera_info(작은 메시지)로 수신 여부만 본다.

    camera_info 는 드라이버가 컬러 영상과 같은 주기로 발행한다 (D11 3절: 2초 안에 들어왔는지로 연결 점을 정함).
    """

    def receive(self, info):
        if info.width <= 0 or info.height <= 0:
            return
        with self.lock:
            self.received_at = self.clock()
            self.width, self.height = info.width, info.height
