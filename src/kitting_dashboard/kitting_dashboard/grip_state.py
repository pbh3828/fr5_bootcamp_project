"""/robot/status 의 그리퍼 간격을 저장한다. 화면 로봇 모델의 손가락을 여닫는 데만 쓴다.

[입력]  kitting_interfaces/msg/RobotStatus (B 가 10 Hz 로 발행, D07 5.3)
[출력]  snapshot(): 화면으로 보내는 그리퍼 묶음 (state, measured, width_mm 등)
[!] 값을 읽기만 한다. 그리퍼를 움직이는 명령은 보내지 않는다 (D06).
[설계서와의 차이] measured 판정은 문서에 없는 규칙이다 (제안). 이유는 snapshot 에 적었다.
"""
import math
import threading
import time

# kitting_interfaces/msg/GripState 의 state 상수 가운데 '간격을 믿을 수 없음' (D07 5.1)
GRIP_UNKNOWN = 3


class GripState:
    def __init__(self, timeout_s, clock=time.monotonic):
        self.timeout_s, self.clock = timeout_s, clock
        self.lock = threading.Lock()
        self.received_at = None
        self.connected = False
        self.width_mm = 0.0
        self.grip_state = GRIP_UNKNOWN
        self.verified = False

    def receive(self, status):
        """RobotStatus 한 건을 받는다. 간격이 숫자가 아니거나 음수면 버린다."""
        width = float(status.grip.width_mm)
        if not math.isfinite(width) or width < 0:
            return
        with self.lock:
            self.received_at = self.clock()
            self.connected = bool(status.connected)
            self.width_mm = width
            self.grip_state = int(status.grip.state)
            self.verified = bool(status.grip.verified)

    def snapshot(self, ros_ready=True):
        with self.lock:
            age = None if self.received_at is None else self.clock() - self.received_at
            if age is None:
                state = 'WAITING'
            else:
                state = 'RECEIVING' if age <= self.timeout_s else 'STALE'
            if not ros_ready:
                state = 'UNAVAILABLE'
            # measured: 이 간격을 화면 손가락에 반영해도 되는가 (제안).
            #   - 토픽이 끊겼거나 B 가 로봇과 연결되지 않았으면(connected=false) 마지막 값이라 쓰지 않는다.
            #   - 간격 0 mm 에 UNKNOWN 이면 아직 한 번도 읽지 않은 초기값으로 본다.
            #     실제로 읽은 값은 다 닫혀도 대응표의 최솟값(약 1 mm)이라 0 이 되지 않는다.
            unread = self.grip_state == GRIP_UNKNOWN and self.width_mm == 0.0
            measured = state == 'RECEIVING' and self.connected and not unread
            return dict(state=state, age_s=age, connected=self.connected, measured=measured,
                        width_mm=self.width_mm, grip_state=self.grip_state, verified=self.verified)
