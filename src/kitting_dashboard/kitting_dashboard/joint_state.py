"""표시용 관절 상태만 저장한다. 제어 명령은 발행하지 않는다 (D06)."""
import math
import threading
import time


class JointStateStore:
    def __init__(self, joint_names, stale_timeout_s, clock=time.monotonic):
        self.joint_names = tuple(joint_names)
        self.stale_timeout_s = stale_timeout_s
        self.clock = clock
        self.lock = threading.Lock()
        self.positions = {}
        self.received = {}
        self.ros_status = 'STARTING'
        self.ros_detail = ''

    def set_ros_status(self, status, detail=''):
        with self.lock:
            self.ros_status, self.ros_detail = status, detail

    def update(self, names, positions):
        # 이름 순서는 고정하지 않고 메시지의 name과 position을 함께 매핑한다.
        if len(names) != len(positions) or len(set(names)) != len(names):
            return False
        if not all(math.isfinite(value) for value in positions):
            return False
        now = self.clock()
        with self.lock:
            for name, value in zip(names, positions):
                if name in self.joint_names:
                    self.positions[name] = float(value)
                    self.received[name] = now
        return True

    def snapshot(self):
        with self.lock:
            now = self.clock()
            all_received = all(name in self.received for name in self.joint_names)
            age = max((now - self.received[name] for name in self.joint_names), default=0) if all_received else None
            fresh = all_received and age <= self.stale_timeout_s
            state = ('RECEIVING' if fresh else 'STALE') if all_received else 'WAITING'
            if self.ros_status != 'SUBSCRIBED':
                state = 'UNAVAILABLE'
            return dict(type='joint_state', state=state, ros_status=self.ros_status,
                        detail=self.ros_detail, age_s=age,
                        positions=dict(self.positions), expected_names=list(self.joint_names),
                        units='rad', source='ROS_TOPIC')
