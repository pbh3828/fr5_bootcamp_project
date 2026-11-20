"""
==============================================================================
test_motions.py
도착 판정(RT-3), 높이 계산, GoPose·Pick·Place 단계 순서와 결과 코드의 단위 시험이다.
ROS 없이 돌아간다. 로봇은 이 파일의 FakeRobot 이 흉내 낸다.

[사용] cd src/kitting_motion && python3 -m pytest test/test_motions.py -q
[근거] D09 10.1 RT-3 / D09 3.4, 5.1~5.5, 6.1, 8.3, 8.4
       RT-8(한 주기), RT-9(오류 주입), RT-10(취소)은 가짜 Command Server 로 하는 통합
       시험이지만, 같은 순서와 결과 코드를 여기서 가짜 창구로 먼저 확인한다.
==============================================================================
"""

import math

import pytest
from conftest import filled_cell, filled_gripper, make_cfg

from kitting_motion import motions as m
from kitting_motion import pose_conv as pc
from kitting_motion import robot_io as io
from kitting_motion.codes import GripStateValue as G
from kitting_motion.codes import PickSource, PlaceTarget
from kitting_motion.codes import ResultCode as RC
from kitting_motion.state_bridge import RobotState

#: 가짜 로봇이 이동 하나를 끝내는 데 걸리는 걸음 수 (걸음 = sleep 한 번 = 상태 한 건)
MOVE_TICKS = 5
#: 가짜 그리퍼가 동작 하나를 끝내는 데 걸리는 걸음 수
GRIP_TICKS = 3


class FakeRobot:
    """motions.RobotPort 를 흉내 내는 가짜 로봇. 시간은 sleep() 으로만 흐른다."""

    def __init__(self, tcp=(300.0, 0.0, 400.0, 180.0, 0.0, 0.0), grip_percent=100.0):
        self.t = 0.0  # 가짜 시각 (s)
        self.seq = 0
        self.joints = [0.0] * 6  # 도
        self.tcp = list(tcp)  # mm, 도
        self.tool_num = 1
        self.motion_done = True
        self.grip_done = True
        self.point = None  # 마지막으로 등록한 목표 ("J" | "L", 값들)
        self.target = None  # 이동 중인 목표
        self.move_left = 0
        self.grip_target = None
        self.grip_left = 0
        self.grip_percent = grip_percent
        self.grip_fault = 0
        #: 잡을 블록이 있으면 닫을 때 멈추는 위치 %. 62.5 % = 25 mm
        self.block_percent = None
        self.sent = []  # 받은 명령 문자열
        self.stages = []  # 받은 피드백 stage
        self.progress = []
        self.logs = []
        self.grips = []
        self.soft = False
        self.cancel = False
        self.enable_request = True
        self.fields = {}  # 상태 필드 덮어쓰기 (emg, abnormal_stop 등)
        self.reject = set()  # 거부할 명령 이름
        self.no_answer = set()  # 응답하지 않을 명령 이름
        self.stale = False  # 상태가 끊겼나
        self.never_arrive = False
        self.grip_signal_drops = True  # grip_motion_done 이 0으로 내려가는가
        self.on_tick = None  # 걸음마다 부를 함수 (오류 주입용)

    # ---- RobotPort ----
    def send(self, cmd):
        name, _, rest = cmd.partition("(")
        args = [a for a in rest.rstrip(")").split(",") if a]
        self.sent.append(cmd)
        if name in self.no_answer:
            raise io.CommandTimeout(cmd)
        if name in self.reject:
            return io.parse_response("-1")
        if name == "JNTPoint":
            self.point = ("J", [float(a) for a in args[1:]])
        elif name == "CARTPoint":
            self.point = ("L", [float(a) for a in args[1:]])
        elif name in ("MoveJ", "MoveL"):
            self.target, self.move_left, self.motion_done = self.point, MOVE_TICKS, False
        elif name == "MoveGripper":
            self.grip_target, self.grip_left = float(args[1]), GRIP_TICKS
            self.grip_done = not self.grip_signal_drops
        elif name == "GetGripperCurPosition":
            return io.parse_response(f"0,{self.grip_fault},{self.grip_percent}")
        elif name == "StopMotion":
            self.target, self.motion_done = None, True
        return io.parse_response("0")

    def snapshot(self):
        f = self.fields
        state = RobotState(
            seq=self.seq,
            joints_deg=tuple(self.joints),
            tcp_cmd=tuple(self.tcp),
            tool_num=self.tool_num,
            work_num=0,
            motion_done=self.motion_done,
            grip_done=self.grip_done,
            emg=bool(f.get("emg", 0)),
            main_error=f.get("main_error", 0),
            sub_error=f.get("sub_error", 0),
            abnormal_stop=f.get("abnormal_stop", 0),
            gripper_fault=f.get("gripper_fault", 0),
            gripper_error=0,
        )
        return state, (10.0 if self.stale else 0.0)

    def soft_estop(self):
        return self.soft

    def cancel_requested(self):
        return self.cancel

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds
        self.seq += 1
        if self.on_tick is not None:
            self.on_tick(self)
        if self.target is not None and not self.never_arrive:
            self.move_left -= 1
            if self.move_left <= 0:
                kind, values = self.target
                if kind == "J":
                    self.joints = list(values)
                else:
                    self.tcp = list(values)
                self.target, self.motion_done = None, True
        if self.grip_target is not None:
            self.grip_left -= 1
            if self.grip_left <= 0:
                stop_at = self.grip_target
                if self.block_percent is not None:
                    stop_at = max(stop_at, self.block_percent)
                self.grip_percent, self.grip_target, self.grip_done = stop_at, None, True

    def feedback(self, stage, progress):
        if not self.stages or self.stages[-1] != stage:
            self.stages.append(stage)
        self.progress.append(progress)

    def take_enable_request(self):
        need, self.enable_request = self.enable_request, False
        return need

    def report_grip(self, reading):
        self.grips.append(reading)

    def log(self, level, text):
        self.logs.append((level, text))

    # ---- 시험에서 쓰는 도우미 ----
    def names(self):
        """받은 명령의 이름만."""
        return [c.split("(")[0] for c in self.sent]

    def line_targets(self):
        """받은 CARTPoint 의 (x, y, z) mm 목록."""
        out = []
        for c in self.sent:
            if c.startswith("CARTPoint("):
                v = [float(a) for a in c[len("CARTPoint(") : -1].split(",")]
                out.append((v[1], v[2], v[3]))
        return out

    def line_speeds(self):
        """받은 MoveL 의 속도 % 목록."""
        return [int(c.split(",")[1]) for c in self.sent if c.startswith("MoveL(")]


def pick_plan(cfg, source=PickSource.SLOT):
    """S1의 1x1 블록(윗면 z = 0.125 m)을 집는 계획."""
    depth = m.pick_grip_depth(
        cfg.gripper.grip_depth_m["1x1"], source, cfg.seated_top_m, cfg.heights.release_above_plate_m
    )
    return m.PickPlan(0.40, 0.10, 0.0, m.pick_heights(0.125, depth, cfg.heights), 0.025)


def place_plan(cfg, target=PlaceTarget.HOLE, surface_z=0.140):
    """상자 구멍(윗판 z = 0.140 m)에 놓는 계획."""
    return m.PlacePlan(0.30, -0.20, 0.0, m.place_heights(target, surface_z, cfg.heights), 0.025)


def run_pick(robot, cfg=None, timeout_s=58.0):
    """Pick 을 가짜 로봇으로 돌린다."""
    cfg = cfg or make_cfg()
    return m.run_pick(m.MotionExecutor(cfg, robot, timeout_s), cfg, robot, pick_plan(cfg))


def run_place(robot, plan=None, cfg=None):
    """Place 를 가짜 로봇으로 돌린다."""
    cfg = cfg or make_cfg()
    plan = plan or place_plan(cfg)
    return m.run_place(m.MotionExecutor(cfg, robot, 88.0), cfg, robot, plan)


def run_go_pose(robot, name, cfg=None):
    """GoPose 를 가짜 로봇으로 돌린다."""
    cfg = cfg or make_cfg()
    return m.run_go_pose(m.MotionExecutor(cfg, robot, 58.0), cfg, robot, name)


def state(seq, done=True):
    """도착 판정 시험용 상태 한 건."""
    return RobotState(seq, (0.0,) * 6, (0.0,) * 6, 1, 0, done, True, False, 0, 0, 0, 0, 0)


# ---------------- RT-3 도착 판정 (D09 3.4) ----------------
def test_rt3_three_consecutive_done():
    """RT-3: robot_motion_done 이 연속 3번 1이어야 도착이다."""
    checker = m.ArrivalChecker(3)
    assert [checker.update(state(i), True) for i in range(1, 4)] == [False, False, True]


def test_rt3_zero_resets_the_count():
    """RT-3: 중간에 0이 한 번 나오면 처음부터 다시 센다."""
    checker = m.ArrivalChecker(3)
    done = [True, True, False, True, True, True]
    got = [checker.update(state(i, d), True) for i, d in enumerate(done)]
    assert got == [False, False, False, False, False, True]


def test_rt3_tolerance_must_hold_too():
    """RT-3: 연속 3번을 채워도 오차가 기준 밖이면 도착이 아니다 (이동 시작 전의 1 신호)."""
    checker = m.ArrivalChecker(3)
    within = [False, False, False, False, True]
    assert [checker.update(state(i), w) for i, w in enumerate(within)] == [False] * 4 + [True]


def test_rt3_same_message_is_not_counted_twice():
    """RT-3: 같은 상태 메시지(seq)를 여러 번 읽어도 한 번으로 센다."""
    checker = m.ArrivalChecker(3)
    assert [checker.update(state(1), True) for _ in range(5)] == [False] * 5
    assert not checker.update(state(2), True)
    assert checker.update(state(3), True)


def test_rt3_tolerance_boundaries():
    """RT-3: 관절 0.5°, 위치 1 mm, 자세 1° 경계값은 안으로, 조금 넘으면 밖으로 본다."""
    tol = math.radians(0.5)
    target = [0.1] * 6
    assert m.joints_within([0.1 + math.radians(0.5)] + [0.1] * 5, target, tol)
    assert not m.joints_within([0.1 + math.radians(0.51)] + [0.1] * 5, target, tol)
    assert not m.joints_within([0.1] * 5 + [0.1 - math.radians(0.6)], target, tol)

    q = pc.top_down_quat(0.0)
    one_deg = math.radians(1.0)
    assert m.pose_within((0.001, 0, 0), q, (0, 0, 0), q, 0.001, one_deg)
    assert not m.pose_within((0.00101, 0, 0), q, (0, 0, 0), q, 0.001, one_deg)
    assert m.pose_within((0, 0, 0), pc.top_down_quat(one_deg), (0, 0, 0), q, 0.001, one_deg)
    turned = pc.top_down_quat(math.radians(1.01))
    assert not m.pose_within((0, 0, 0), turned, (0, 0, 0), q, 0.001, one_deg)


def test_progress_ratio():
    """D09 5.2의 3번: progress 는 남은 관절 거리의 비율이다."""
    assert m.progress_ratio(2.0, 2.0) == 0.0
    assert m.progress_ratio(2.0, 0.5) == pytest.approx(0.75)
    assert m.progress_ratio(2.0, 0.0) == 1.0
    assert m.progress_ratio(0.0, 0.0) == 1.0  # 처음부터 목표에 있음
    assert m.progress_ratio(1.0, 1.5) == 0.0  # 멀어져도 0 아래로 내려가지 않는다


# ---------------- 높이 계산 (D09 5.1, 5.3, 5.4) ----------------
def test_pick_heights(full_cfg):
    """D09 5.3: 접근 = 윗면 + 60 mm, 잡는 높이 = 윗면 − grip_depth, 이송 = 안전 높이."""
    h = m.pick_heights(0.125, 0.012, full_cfg.heights)
    assert (h.approach_z, h.grasp_z, h.transit_z) == pytest.approx((0.185, 0.113, 0.30))
    high = m.pick_heights(0.28, 0.012, full_cfg.heights)  # 접근 높이가 안전 높이보다 높은 경우
    assert high.transit_z == pytest.approx(0.34)


def test_pick_grip_depth_from_hole(full_cfg):
    """D09 5.3: 구멍에서 뺄 때 깊이는 min(grip_depth, 나온 높이 10 − 3) = 7 mm. 2x2도 같다."""
    seated, keep = full_cfg.seated_top_m, full_cfg.heights.release_above_plate_m
    depth = full_cfg.gripper.grip_depth_m
    assert m.pick_grip_depth(depth["1x1"], PickSource.SLOT, seated, keep) == pytest.approx(0.012)
    assert m.pick_grip_depth(depth["2x2"], PickSource.SLOT, seated, keep) == pytest.approx(0.015)
    assert m.pick_grip_depth(depth["1x1"], PickSource.HOLE, seated, keep) == pytest.approx(0.007)
    assert m.pick_grip_depth(depth["2x2"], PickSource.HOLE, seated, keep) == pytest.approx(0.007)


def test_place_heights(full_cfg):
    """D09 5.4: 구멍은 윗판 + 3 mm, 자리는 + 2 mm, NG 트레이는 바닥 + 30 mm 에서 놓는다."""
    hole = m.place_heights(PlaceTarget.HOLE, 0.140, full_cfg.heights)
    assert (hole.release_z, hole.approach_z) == pytest.approx((0.143, 0.200))
    assert hole.slow_start_z == pytest.approx(0.158)  # 놓는 높이 + slow_zone 15 mm
    shelf = m.place_heights(PlaceTarget.SHELF_SLOT, 0.125, full_cfg.heights)
    assert shelf.release_z == pytest.approx(0.127)
    tray = m.place_heights(PlaceTarget.NG_TRAY, 0.05, full_cfg.heights)
    assert (tray.release_z, tray.approach_z) == pytest.approx((0.08, 0.11))
    assert tray.slow_start_z is None  # 끼우기 단계가 없다
    assert hole.transit_z == shelf.transit_z == tray.transit_z == pytest.approx(0.30)
    with pytest.raises(ValueError):
        m.place_heights(9, 0.1, full_cfg.heights)


def test_heights_need_safe_height():
    """안전 높이를 모르면 높이를 계산하지 않는다 (부르기 전에 208로 거른다)."""
    cell = filled_cell()
    cell["heights"]["safe_height_m"] = None
    cfg = make_cfg(cell)
    with pytest.raises(ValueError):
        m.pick_heights(0.1, 0.012, cfg.heights)
    with pytest.raises(ValueError):
        m.place_heights(PlaceTarget.HOLE, 0.1, cfg.heights)


def test_result_codes_from_grip():
    """D09 5.3, 5.4: 간격 상태를 Pick 결과와 Place 의 '구멍 위' 판정으로 바꾼다."""
    from kitting_motion.gripper import GripReading

    def reading(value):
        return GripReading(0.0, value, value != G.UNKNOWN)

    assert m.pick_result_code(reading(G.HOLDING)) == RC.OK
    assert m.pick_result_code(reading(G.EMPTY)) == RC.EMPTY_GRASP  # 103 (P5)
    assert m.pick_result_code(reading(G.ABNORMAL)) == RC.GRASP_WIDTH_ABNORMAL  # 104 (P6)
    assert m.pick_result_code(reading(G.UNKNOWN)) == RC.OK  # 판정하지 않음
    assert m.place_blocked_code(reading(G.EMPTY)) == RC.DROPPED_UNKNOWN  # 203 (T5)
    for ok in (G.HOLDING, G.ABNORMAL, G.UNKNOWN):
        assert m.place_blocked_code(reading(ok)) == RC.OK


# ---------------- Pick (D09 5.3) ----------------
def test_pick_sequence_and_success():
    """D09 5.3: approach → descend → close → lift 순서로 명령을 보내고 0과 HOLDING 을 돌려준다."""
    robot = FakeRobot()
    robot.block_percent = 62.5  # 25 mm 블록
    code, reading = run_pick(robot)
    assert code == RC.OK and reading.state == G.HOLDING
    assert reading.width_m == pytest.approx(0.025)
    assert robot.stages == ["approach", "descend", "close", "lift"]
    # 첫 동작 명령 전에 RobotEnable, Mode, SetSpeed 를 보낸다 (D09 3.2)
    assert robot.sent[:4] == ["RobotEnable(1)", "Mode(0)", "SetSpeed(10)", "MoveGripper(1,100)"]
    # 이미 안전 높이 위(z = 400)라 먼저 올리지 않는다. 목표 위 → 접근 → 잡기 → 접근 → 안전 높이
    assert robot.line_targets() == [
        (400.0, 100.0, 300.0),
        (400.0, 100.0, 185.0),
        (400.0, 100.0, 113.0),
        (400.0, 100.0, 185.0),
        (400.0, 100.0, 300.0),
    ]
    assert robot.line_speeds() == [20, 20, 5, 20, 20]  # 내리기만 느리게
    assert robot.names().count("MoveGripper") == 2 and "MoveGripper(1,0)" in robot.sent
    assert robot.names().count("GetGripperCurPosition") == 2  # 닫은 직후, 들어 올린 직후
    assert "StopMotion()" not in robot.sent
    assert len(robot.grips) == 2  # /robot/status 에 반영


def test_pick_lifts_first_when_below_safe_height():
    """D06 8절 9번: 안전 높이보다 낮게 있으면 옆으로 가기 전에 먼저 수직으로 올린다."""
    robot = FakeRobot(tcp=(250.0, -50.0, 150.0, 180.0, 0.0, 0.0))
    robot.block_percent = 62.5
    code, _ = run_pick(robot)
    assert code == RC.OK
    assert robot.line_targets()[0] == (250.0, -50.0, 300.0)  # 지금 x, y 그대로 z만
    assert robot.line_targets()[1] == (400.0, 100.0, 300.0)


def test_pick_empty_and_abnormal():
    """D09 5.3: 빈손이면 103, 폭이 이상하면 104 를 돌려준다."""
    empty = FakeRobot()  # 블록이 없어 끝까지 닫힌다
    code, reading = run_pick(empty)
    assert (code, reading.state) == (RC.EMPTY_GRASP, G.EMPTY)
    wide = FakeRobot()
    wide.block_percent = 87.5  # 35 mm
    code, reading = run_pick(wide)
    assert (code, reading.state) == (RC.GRASP_WIDTH_ABNORMAL, G.ABNORMAL)


def test_pick_unverified_reports_unknown_and_ok():
    """D09 5.3: verified 가 false 면 판정하지 않고 OK 에 UNKNOWN 을 담는다."""
    cfg = make_cfg(grip=filled_gripper(verified=False))
    code, reading = run_pick(FakeRobot(), cfg)  # 빈손이어도 103을 내지 않는다
    assert (code, reading.state, reading.verified) == (RC.OK, G.UNKNOWN, False)


def test_enable_is_sent_only_when_requested():
    """D09 3.2, 8.4의 5번: RobotEnable·Mode 는 첫 동작 전과 오류 해제 뒤에만 보낸다."""
    robot = FakeRobot()
    robot.block_percent = 62.5
    run_pick(robot)
    robot.sent.clear()
    run_pick(robot)
    assert "RobotEnable(1)" not in robot.sent
    robot.enable_request = True  # 노드가 오류를 본 뒤 다시 켠 표시
    robot.sent.clear()
    run_pick(robot)
    assert robot.sent[:3] == ["RobotEnable(1)", "Mode(0)", "SetSpeed(10)"]


# ---------------- 취소와 오류 (D09 5.5, 8.3, 8.4) ----------------
def when_descending(action):
    """느린 내리기(MoveL 속도 5)를 보낸 뒤 한 번 action 을 부르는 on_tick 함수를 만든다."""
    fired = []

    def on_tick(robot):
        if not fired and "MoveL(CART1,5,1,0)" in robot.sent:
            fired.append(True)
            action(robot)

    return on_tick


def test_rt10_cancel_sends_stop_and_returns_209():
    """RT-10: Pick 도중 취소하면 정지 명령을 보내고 209로 끝난다. 그리퍼는 그대로 둔다."""
    robot = FakeRobot()
    robot.on_tick = when_descending(lambda r: setattr(r, "cancel", True))
    code, reading = run_pick(robot)
    assert code == RC.CANCELED and reading is None
    assert robot.sent[-1] == "StopMotion()"
    assert "MoveGripper(1,0)" not in robot.sent  # 닫지 않았다
    assert robot.logs[-1][0] == "info"


def test_soft_estop_returns_210():
    """D09 8.5: 화면 E-STOP 이면 210으로 끝나고, 움직이던 중이면 정지 명령을 보낸다."""
    robot = FakeRobot()
    robot.on_tick = when_descending(lambda r: setattr(r, "soft", True))
    code, _ = run_pick(robot)
    assert code == RC.SOFT_ESTOP and robot.sent[-1] == "StopMotion()"


def test_rt9_estop_and_protective_stop_do_not_send_stop():
    """RT-9: 비상정지 207, 보호 정지 202. 컨트롤러가 이미 세웠으므로 정지 명령은 안 보낸다."""
    for field, expected in (("emg", RC.ROBOT_FAULT), ("abnormal_stop", RC.PROTECTIVE_STOP)):
        robot = FakeRobot()
        robot.on_tick = when_descending(lambda r, f=field: r.fields.update({f: 1}))
        code, _ = run_pick(robot)
        assert code == expected
        assert "StopMotion()" not in robot.sent


def test_rt9_robot_fault_and_gripper_fault():
    """RT-9: 그 밖의 로봇 오류는 207, 그리퍼 오류 값은 206. 움직이던 중이라 정지 명령을 보낸다."""
    for field, expected in (("main_error", RC.ROBOT_FAULT), ("gripper_fault", RC.NODE_TIMEOUT)):
        robot = FakeRobot()
        robot.on_tick = when_descending(lambda r, f=field: r.fields.update({f: 3}))
        code, _ = run_pick(robot)
        assert code == expected and robot.sent[-1] == "StopMotion()"


def test_rt9_state_lost_returns_206():
    """RT-9: 액션 중 상태가 끊기면(connected false) 206 이다."""
    robot = FakeRobot()
    robot.on_tick = when_descending(lambda r: setattr(r, "stale", True))
    code, _ = run_pick(robot)
    assert code == RC.NODE_TIMEOUT
    assert "StopMotion()" in robot.sent  # 끊겨도 정지 명령은 보내 본다


def test_rt9_command_rejected_returns_208():
    """RT-9: 명령 거부(응답의 첫 값이 0이 아님)는 208 이다. 움직이지 않았으니 정지 명령도 없다."""
    robot = FakeRobot()
    robot.reject = {"MoveL"}
    code, _ = run_pick(robot)
    assert code == RC.MOTION_FAILED
    assert "StopMotion()" not in robot.sent


def test_rt9_command_no_answer_returns_206():
    """RT-9: 명령 응답이 오지 않으면 206 이다."""
    robot = FakeRobot()
    robot.no_answer = {"CARTPoint"}
    code, _ = run_pick(robot)
    assert code == RC.NODE_TIMEOUT


def test_not_arriving_within_time_limit_returns_208():
    """D09 3.4: 시간 제한 안에 도착하지 않으면 정지 명령을 보내고 208 이다."""
    robot = FakeRobot()
    robot.never_arrive = True
    code, _ = run_pick(robot, timeout_s=5.0)
    assert code == RC.MOTION_FAILED
    assert robot.sent[-1] == "StopMotion()"
    assert robot.t >= 5.0


def test_gripper_timeout_returns_206():
    """D09 6.1: 그리퍼 완료 신호가 3 s 안에 오지 않으면 206 이다 (S1)."""
    robot = FakeRobot()
    robot.on_tick = lambda r: setattr(r, "grip_left", 10**6)  # 끝나지 않는 그리퍼
    code, _ = run_pick(robot)
    assert code == RC.NODE_TIMEOUT
    assert robot.names() == ["RobotEnable", "Mode", "SetSpeed", "MoveGripper"]


def test_gripper_fault_in_position_answer_returns_206():
    """D09 6.1: GetGripperCurPosition 응답의 fault 가 0이 아니면 206 이다."""
    robot = FakeRobot()
    robot.block_percent = 62.5
    robot.grip_fault = 2
    code, reading = run_pick(robot)
    assert code == RC.NODE_TIMEOUT and reading is None


def test_gripper_signal_that_never_drops_is_accepted_after_grace():
    """머리말 3번: 완료 신호가 0으로 내려가지 않아도 done_grace_s 뒤에는 끝난 것으로 본다."""
    robot = FakeRobot()
    robot.block_percent = 62.5
    robot.grip_signal_drops = False
    code, reading = run_pick(robot)
    assert code == RC.OK and reading.state == G.HOLDING


def test_stop_command_missing_is_logged_not_raised():
    """정지 명령 이름이 없어도 예외로 죽지 않고 로그를 남긴다 (실행 전에 208로 거르는 값)."""
    cell = filled_cell()
    cell["robot"]["stop_command"] = None
    cfg = make_cfg(cell)
    robot = FakeRobot()
    robot.on_tick = when_descending(lambda r: setattr(r, "cancel", True))
    code, _ = run_pick(robot, cfg)
    assert code == RC.CANCELED
    assert "StopMotion()" not in robot.sent
    assert any("정지 명령" in text for level, text in robot.logs if level == "error")


# ---------------- Place (D09 5.4) ----------------
def test_place_sequence_into_hole():
    """D09 5.4: transit → above_target → descend → release → retreat. 윗판 + 3 mm 에서 놓는다."""
    robot = FakeRobot(grip_percent=62.5)  # 블록을 들고 있다
    code, reading = run_place(robot)
    assert code == RC.OK and reading.state == G.HOLDING  # '구멍 위'에서 읽은 간격
    assert robot.stages == ["transit", "above_target", "descend", "release", "retreat"]
    assert robot.line_targets() == [
        (300.0, -200.0, 300.0),  # 안전 높이로 목표 위
        (300.0, -200.0, 200.0),  # 접근 높이 (윗판 + 60)
        (300.0, -200.0, 158.0),  # slow_zone 위까지 빠르게
        (300.0, -200.0, 143.0),  # 윗판 + 3 mm 까지 느리게
        (300.0, -200.0, 200.0),
        (300.0, -200.0, 300.0),
    ]
    assert robot.line_speeds() == [20, 20, 20, 5, 20, 20]
    # 간격은 내려가기 전에 한 번 읽고, 그리퍼는 놓는 높이에 도착한 뒤에 연다
    read_at = robot.sent.index("GetGripperCurPosition()")
    open_at = robot.sent.index("MoveGripper(1,100)")
    slow_at = robot.sent.index("MoveL(CART1,5,1,0)")
    assert read_at < slow_at < open_at
    assert robot.grip_percent == 100.0


def test_place_does_not_descend_when_gripper_is_closed():
    """D09 5.4: 구멍 위에서 간격이 닫혀 있으면 내려가지 않고 203 이다 (T5)."""
    robot = FakeRobot(grip_percent=0.0)  # 블록을 놓쳤다
    code, reading = run_place(robot)
    assert code == RC.DROPPED_UNKNOWN and reading.state == G.EMPTY
    assert min(z for _x, _y, z in robot.line_targets()) == 200.0  # 접근 높이 아래로 안 감
    assert "MoveGripper(1,100)" not in robot.sent and "StopMotion()" not in robot.sent


def test_place_unverified_gripper_still_descends():
    """verified 가 false 면 '구멍 위' 판정을 하지 않고 계속한다 (C가 끼운 직후 확인으로 판단)."""
    cfg = make_cfg(grip=filled_gripper(verified=False))
    code, reading = run_place(FakeRobot(grip_percent=0.0), cfg=cfg)
    assert code == RC.OK and reading.state == G.UNKNOWN


def test_place_on_ng_tray_has_no_slow_stage():
    """D09 5.4: NG 트레이는 바닥 위 30 mm 에서 놓고 끼우기(느린 구간)가 없다."""
    cfg = make_cfg()
    plan = place_plan(cfg, PlaceTarget.NG_TRAY, surface_z=0.05)
    robot = FakeRobot(grip_percent=62.5)
    code, _ = run_place(robot, plan, cfg)
    assert code == RC.OK
    assert [z for _x, _y, z in robot.line_targets()] == [300.0, 110.0, 80.0, 110.0, 300.0]
    assert 5 not in robot.line_speeds()


def test_place_back_on_shelf_slot():
    """D09 5.4: 보관 자리로 되돌릴 때는 target_pose + 2 mm 에서 놓는다."""
    cfg = make_cfg()
    plan = place_plan(cfg, PlaceTarget.SHELF_SLOT, surface_z=0.125)
    robot = FakeRobot(grip_percent=62.5)
    code, _ = run_place(robot, plan, cfg)
    assert code == RC.OK
    assert min(z for _x, _y, z in robot.line_targets()) == 127.0


def test_place_protective_stop_while_descending():
    """D09 5.4: 내려가다 보호 정지가 나면 202 다 (I2). '구멍 위' 간격은 그대로 돌려준다."""
    robot = FakeRobot(grip_percent=62.5)
    robot.on_tick = when_descending(lambda r: r.fields.update({"abnormal_stop": 1}))
    code, reading = run_place(robot)
    assert code == RC.PROTECTIVE_STOP and reading.state == G.HOLDING
    assert "MoveGripper(1,100)" not in robot.sent  # 그리퍼를 열지 않는다


# ---------------- GoPose (D09 5.2) ----------------
def test_go_pose_named_pose():
    """D09 5.2: 이름 붙은 자세는 JNTPoint 뒤 MoveJ 로 가고 progress 가 1로 끝난다."""
    robot = FakeRobot()
    code = run_go_pose(robot, "HOME")
    assert code == RC.OK
    assert robot.sent[-2:] == ["JNTPoint(1,0,-90,90,-90,-90,0)", "MoveJ(JNT1,30,1,0)"]
    assert robot.line_targets() == []  # 이미 안전 높이 위라 SAFE_LIFT 가 필요 없다
    assert robot.stages == ["moving"]
    assert robot.progress[0] == 0.0 and robot.progress[-1] == 1.0
    assert all(0.0 <= p <= 1.0 for p in robot.progress)
    assert robot.joints == [0.0, -90.0, 90.0, -90.0, -90.0, 0.0]


def test_go_pose_lifts_before_joint_move_when_low():
    """D09 5.2의 2번: TCP가 안전 높이보다 낮으면 먼저 SAFE_LIFT 를 한다."""
    robot = FakeRobot(tcp=(300.0, 0.0, 120.0, 180.0, 0.0, 0.0))
    assert run_go_pose(robot, "HOME") == RC.OK
    assert robot.line_targets() == [(300.0, 0.0, 300.0)]
    assert robot.names().index("MoveL") < robot.names().index("MoveJ")


def test_go_pose_safe_lift():
    """D09 5.2의 1번: SAFE_LIFT 는 z만 안전 높이로 올린다. 이미 높으면 움직이지 않는다."""
    low = FakeRobot(tcp=(250.0, 80.0, 143.0, 180.0, 0.0, 45.0))
    assert run_go_pose(low, "SAFE_LIFT") == RC.OK
    assert low.sent[-2:] == ["CARTPoint(1,250,80,300,180,0,45)", "MoveL(CART1,20,1,0)"]
    assert "MoveGripper" not in low.names() and "MoveJ" not in low.names()  # 그리퍼는 그대로
    high = FakeRobot(tcp=(250.0, 80.0, 310.0, 180.0, 0.0, 45.0))
    assert run_go_pose(high, "SAFE_LIFT") == RC.OK
    assert high.sent == []  # 아무 명령도 보내지 않는다


def test_go_pose_refuses_wrong_tool_number():
    """머리말 2번: 상태의 tool 번호가 설정과 다르면 TCP 자세를 믿지 않고 208로 끝낸다."""
    robot = FakeRobot(tcp=(250.0, 80.0, 143.0, 180.0, 0.0, 0.0))
    robot.tool_num = 0
    assert run_go_pose(robot, "SAFE_LIFT") == RC.MOTION_FAILED
    assert robot.sent == []


def test_rt7_go_pose_with_untaught_pose_is_208():
    """RT-7: 티칭하지 않은 자세(null)와 모르는 이름은 움직이지 않고 208 이다."""
    for name in ("TRANSIT", "NO_SUCH_POSE"):
        robot = FakeRobot()
        assert run_go_pose(robot, name) == RC.MOTION_FAILED
        assert robot.sent == []
