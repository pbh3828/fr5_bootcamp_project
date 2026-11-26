"""
==============================================================================
ros_fakes.py
node.py 를 ROS 통신 없이 시험하기 위한 가짜 셀과 시험 도구다 (test_node.py 가 쓴다).

진짜 KittingTaskManager 노드를 하나 만들고, 그 노드의 서비스·액션 클라이언트와
발행기를 이 파일의 가짜로 바꿔 끼운다. 시험은 타이머를 기다리지 않고 tick 을 직접
부른다. 그래서 '주문 → 정지 → 버튼 → 보고서' 같은 흐름을 한 프로세스 안에서 빠르게
돌려 볼 수 있다.

    FakeCell : A·B·W 를 흉내 내는 작은 세계 (자리 개수, 구멍, 손에 든 블록, 로봇 상태)
    NodeRig  : 노드 + FakeCell 을 묶어 tick, 주문, 버튼을 넣는 도구

[사용] rig = NodeRig(config_dir); rig.boot(); rig.submit(); rig.run_until(...)
[주의] kitting_fake 패키지와는 별개다. 그쪽은 launch 로 띄우는 가짜 노드이고, 여기는
       노드 안에 직접 끼우는 시험용 가짜다. 필요한 만큼만 흉내 낸다.
[주의] B는 한 번에 액션 하나만 받는다 (D09 2.3). FakeCell 도 진행 중에 온 Goal 은 거부한다.
[근거] D06 4절 (호출 순서), D07 6~7절 (서비스·액션), D09 2.3
==============================================================================
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Callable

from geometry_msgs.msg import Pose
from std_srvs.srv import Trigger

from kitting_interfaces import action, msg, srv
from kitting_task_manager.codes import TaskStateValue

#: 액션 하나가 끝나기까지 걸리는 tick 수 (FakeCell.step 호출 횟수). 기본값
ACTION_TICKS = 2


class Deferred:
    """나중에 끝나는 호출을 흉내 내는 future. set() 을 부르면 done() 이 True 가 된다."""

    def __init__(self) -> None:
        self._done = False
        self._value: Any = None
        #: 끝날 때 부를 함수들 (rclpy 의 Future.add_done_callback 과 같다)
        self._callbacks: list[Callable[[Any], None]] = []

    def set(self, value: Any) -> None:
        self._value = value
        self._done = True
        for callback in self._callbacks:
            callback(self)

    def add_done_callback(self, callback: Callable[[Any], None]) -> None:
        """끝나면 callback(future) 를 부른다. 이미 끝났으면 바로 부른다."""
        if self._done:
            callback(self)
        else:
            self._callbacks.append(callback)

    def done(self) -> bool:
        return self._done

    def result(self) -> Any:
        return self._value

    def cancel(self) -> None:
        pass


def _ready(value: Any) -> Deferred:
    """이미 끝난 future 를 만든다 (서비스 응답처럼 바로 돌아오는 호출)."""
    future = Deferred()
    future.set(value)
    return future


class FakeService:
    """서비스 클라이언트 흉내: 요청을 적어 두고 responder(요청) 의 답을 바로 돌려준다."""

    def __init__(self, responder: Callable[[Any], Any]) -> None:
        self._responder = responder
        #: 지금까지 받은 요청 (순서대로)
        self.requests: list[Any] = []

    def service_is_ready(self) -> bool:
        return True

    def call_async(self, request: Any) -> Deferred:
        self.requests.append(request)
        return _ready(self._responder(request))


class FakeAction:
    """액션 클라이언트 흉내. Goal 은 FakeCell 이 받아 몇 tick 뒤에 끝낸다."""

    def __init__(self, cell: FakeCell, name: str) -> None:
        self._cell = cell
        #: 액션 이름: "go_pose" | "pick" | "place"
        self.name = name

    def server_is_ready(self) -> bool:
        return True

    def send_goal_async(self, goal: Any, feedback_callback: Any = None) -> Deferred:
        return _ready(self._cell.accept_goal(self.name, goal, feedback_callback))


class Recorder:
    """발행기 흉내: publish 로 받은 메시지를 목록에 쌓는다."""

    def __init__(self) -> None:
        self.messages: list[Any] = []

    def publish(self, message: Any) -> None:
        self.messages.append(message)


def _pose(x: float, y: float, z: float) -> Pose:
    pose = Pose()
    pose.position.x, pose.position.y, pose.position.z = float(x), float(y), float(z)
    return pose


class FakeCell:
    """A·B·W 를 흉내 내는 작은 세계.

    [주의] 응답을 바꾸고 싶으면 fail 에 코드를 넣는다. 예: cell.fail["go_pose"] = [208]
           이면 다음 GoPose 한 번이 208로 끝난다 (목록의 앞에서부터 하나씩 쓴다).
           InspectBox 의 구멍 판정은 verdicts 로 바꾼다 (구멍 번호 → 다음 판정들).
           끼운 블록이 빠져 상자 위에 떨어지는 상황은 drops_after_place 로 만든다.
    """

    def __init__(self, cfg: Any) -> None:
        self.cfg = cfg
        #: slot_id → 지금 쌓인 개수 (시작은 가득)
        self.counts: dict[str, int] = {p.slot_id: p.capacity for p in cfg.products.values()}
        #: hole_index → 들어 있는 품목 코드
        self.holes: dict[int, str] = {}
        #: 손에 든 품목 코드. 빈손이면 ""
        self.held: str = ""
        #: 상자 대기 자리에 놓인(로봇이 꺼낼) 상자 종류
        self.box_type: str = "BASIC"
        #: 그 상자가 지금 있는 곳: "stage"(상자 대기 자리) | "hand"(그리퍼) | "jig"(지그) | ""(없음)
        self.box_at: str = "stage"
        #: 로봇이 마지막으로 도착한 이름 붙은 자세. LocateBox 가 어디를 보는지 정한다
        self.view: str = ""
        #: 진행 중인 액션. 없으면 None. {"name", "goal", "left", "result"}
        self.busy: dict[str, Any] | None = None
        #: 액션 하나가 걸리는 tick 수
        self.action_ticks: int = ACTION_TICKS
        #: 이름("go_pose", "pick", "place", "detect_block" 등) → 다음 응답 코드들.
        #: 상자를 집고 놓는 액션은 "box_pick", "box_place", 상자 대기 자리의 LocateBox 는
        #: "locate_stage" 로 따로 센다 (블록을 집는 "pick" 의 순서가 밀리지 않게)
        self.fail: dict[str, list[int]] = {}
        #: 자세 이름 → 그 자세로 가는 GoPose 의 다음 응답 코드들. fail["go_pose"] 보다 먼저 본다
        self.fail_pose: dict[str, list[int]] = {}
        #: 구멍 번호 → 다음 InspectBox 에서 돌려줄 판정들 (앞에서부터 하나씩 쓴다)
        self.verdicts: dict[int, list[int]] = {}
        #: slot_id → 그 자리에서 집을 때 블록이 하나 더 사라지는 횟수 (T2: 높이가 두 개만큼 줄어듦).
        #: 집은 블록은 손에 그대로 있다
        self.lose_extra: dict[str, int] = {}
        #: slot_id → 그 자리에서 집을 때 들다가 놓쳐 블록이 제자리에 남는 횟수 (T1).
        #: Pick 은 성공으로 끝나지만 개수는 줄지 않고 손은 빈다
        self.drop_back: dict[str, int] = {}
        #: 그리퍼 간격을 믿을 수 있는지 (GripState.verified). False 면 state 는 UNKNOWN 으로 나간다
        self.grip_verified: bool = True
        #: 다음 Place(TARGET_HOLE) 몇 번 동안 끼운 블록이 빠져 상자 위에 떨어질지 (0이면 없음)
        self.drops_after_place: int = 0
        #: 상자 위에 떨어져 있는 블록의 품목 코드 (모두 집을 수 있는 자세로 본다)
        self.on_box: list[str] = []
        #: CheckReach 에서 닿지 않는다고 답할 목표의 순번 → 사유. 비어 있으면 모두 닿는다
        self.unreachable: dict[int, str] = {}
        #: 받은 CheckReach 요청 기록
        self.reach_requests: list[Any] = []
        #: 받은 Goal 기록 (이름, goal, 수락했는지)
        self.goals: list[tuple[str, Any, bool]] = []
        #: 취소 요청을 받은 횟수
        self.cancels: int = 0
        #: /robot/status 로 나갈 값
        self.status = msg.RobotStatus(connected=True)
        #: 액션이 이 코드로 끝나면 로봇 오류(RobotStatus.fault)도 함께 켠다 (보호 정지, 로봇 오류)
        self.fault_codes: tuple[int, ...] = (202, 207)
        #: 오류 깃발을 액션 결과보다 몇 tick 먼저 켤지 (0이면 결과와 같은 tick)
        self.fault_lead_ticks: int = 0

    # ---------------- 도우미 ----------------
    def _code(self, name: str) -> int:
        """그 이름의 다음 응답 코드를 꺼낸다. 정해 둔 것이 없으면 0."""
        queue = self.fail.get(name)
        return queue.pop(0) if queue else 0

    def _action_key(self, name: str, goal: Any) -> str:
        """액션의 기록·실패 목록 이름. 상자를 집고 놓는 액션은 box_pick, box_place 다."""
        if name == "pick" and goal.source_type == action.Pick.Goal.SOURCE_BOX:
            return "box_pick"
        if name == "place" and goal.target_type == action.Place.Goal.TARGET_JIG:
            return "box_place"
        return name

    def _action_code(self, busy: dict[str, Any], peek: bool = False) -> int:
        """진행 중인 액션의 응답 코드. 자세별 목록(fail_pose)을 먼저 본다.

        [인자] peek: True 면 꺼내지 않고 다음 코드만 본다
        """
        queue = None
        if busy["name"] == "go_pose":
            queue = self.fail_pose.get(busy["goal"].pose_name)
        if not queue:
            queue = self.fail.get(busy["key"])
        if not queue:
            return 0
        return queue[0] if peek else queue.pop(0)

    def _product(self, slot_id: str) -> Any:
        return next(p for p in self.cfg.products.values() if p.slot_id == slot_id)

    def _top_height(self, slot_id: str) -> float:
        floor = self.cfg.slots[slot_id].floor_z_m or 0.0
        return floor + self.counts[slot_id] * self._product(slot_id).stack_height_m

    def _grip(self, state: int) -> Any:
        """GripState 를 만든다. 간격을 믿을 수 없으면(grip_verified 가 False) UNKNOWN 으로 낸다."""
        if not self.grip_verified:
            return msg.GripState(state=msg.GripState.UNKNOWN, verified=False)
        return msg.GripState(state=state, verified=True)

    def goal_names(self) -> list[str]:
        """받은 Goal 을 읽기 쉬운 이름으로 돌려준다. 예: "go_pose:HOME", "pick", "place"."""
        names = []
        for name, goal, _ in self.goals:
            names.append(f"go_pose:{goal.pose_name}" if name == "go_pose" else name)
        return names

    # ---------------- 액션 (B) ----------------
    def accept_goal(self, name: str, goal: Any, feedback_callback: Any = None) -> Any:
        """Goal 하나를 받는다. 진행 중이거나 잠겨 있으면 거부한다 (D09 2.3, D07 6.3).

        [인자] feedback_callback: 피드백을 받을 함수. send_feedback 이 이 함수로 단계를 보낸다
        """
        rejected = self.busy is not None or self.status.soft_estop
        key = self._action_key(name, goal)
        self.goals.append((key, goal, not rejected))  # 상자 액션은 box_pick, box_place 로 적는다
        if rejected:
            return SimpleNamespace(accepted=False)
        result = Deferred()
        self.busy = {
            "name": name,
            "key": key,
            "goal": goal,
            "left": self.action_ticks,
            "result": result,
            "feedback": feedback_callback,
        }
        return SimpleNamespace(
            accepted=True,
            get_result_async=lambda: result,
            cancel_goal_async=self.cancel,
        )

    def send_feedback(self, stage: str) -> None:
        """진행 중인 액션의 피드백으로 단계 이름을 보낸다 (D07 7절). 예: "lift", "retreat"."""
        callback = self.busy["feedback"] if self.busy is not None else None
        if callback is not None:
            callback(SimpleNamespace(feedback=SimpleNamespace(stage=stage)))

    def cancel(self) -> None:
        """진행 중인 액션을 취소한다. 209로 끝내고 다음 Goal 을 받을 수 있게 한다."""
        self.cancels += 1
        if self.busy is not None:
            self._finish(209)

    def step(self) -> None:
        """tick 한 번: 진행 중인 액션의 남은 시간을 줄이고, 다 되면 끝낸다."""
        if self.busy is None:
            return
        self.busy["left"] -= 1
        # 곧 오류 코드로 끝날 액션이면, 정해 둔 tick 수만큼 먼저 오류 깃발을 켠다
        upcoming = self._action_code(self.busy, peek=True)
        if upcoming in self.fault_codes and self.busy["left"] <= self.fault_lead_ticks:
            self.status.fault = True
        if self.busy["left"] <= 0:
            self._finish(self._action_code(self.busy))

    def _finish(self, code: int) -> None:
        """진행 중인 액션을 code 로 끝낸다. 성공이면 세계에 반영한다."""
        busy, self.busy = self.busy, None
        name, goal = busy["name"], busy["goal"]
        holding = self._grip(msg.GripState.HOLDING)
        if name == "go_pose":
            if code == 0:
                self.view = goal.pose_name
            result = action.GoPose.Result(code=code)
        elif name == "pick":
            if code == 0 and goal.source_type == action.Pick.Goal.SOURCE_BOX:
                self.box_at = "hand"  # 상자 대기 자리의 상자를 집었다
            elif code == 0:
                if goal.source_type != action.Pick.Goal.SOURCE_SLOT:
                    pass
                elif self.drop_back.get(goal.slot_id, 0) > 0:
                    # 들다가 놓쳐 블록이 집은 자리에 그대로 있다 (T1). 개수는 줄지 않는다
                    self.drop_back[goal.slot_id] -= 1
                else:
                    self.counts[goal.slot_id] -= 1
                    self.held = self._product(goal.slot_id).item_code
                    if self.lose_extra.get(goal.slot_id, 0) > 0:
                        # 집는 동안 자리에서 블록이 하나 더 사라졌다 (어디로 갔는지 모름)
                        self.lose_extra[goal.slot_id] -= 1
                        self.counts[goal.slot_id] -= 1
                if goal.source_type == action.Pick.Goal.SOURCE_SLOT:
                    pass
                elif goal.source_type == action.Pick.Goal.SOURCE_HOLE:
                    self.held = self.holes.pop(goal.hole_index, "")
                elif self.on_box:
                    self.held = self.on_box.pop(0)  # SOURCE_POSE: 상자 위에 떨어진 블록
                else:
                    self.held = goal.item_code or "unknown"
            result = action.Pick.Result(code=code, grip=holding)
        else:
            if code == 0 and goal.target_type == action.Place.Goal.TARGET_JIG:
                self.box_at = "jig"  # 상자를 지그에 놓았다
            elif code == 0:
                if goal.target_type != action.Place.Goal.TARGET_HOLE:
                    pass  # NG 트레이나 자리에 놓았다. 손만 비운다
                elif self.drops_after_place > 0:
                    # 끼운 블록이 빠져 상자 위에 떨어졌다 (구멍은 빈 채로 남는다)
                    self.drops_after_place -= 1
                    self.on_box.append(self.held)
                else:
                    self.holes[goal.hole_index] = self.held
                self.held = ""
            result = action.Place.Result(code=code, grip_above_target=holding)
        busy["result"].set(SimpleNamespace(result=result))

    # ---------------- 서비스 (A, B, W) ----------------
    def check_calibration(self, request: Any) -> Any:
        return srv.CheckCalibration.Response(code=self._code("check_calibration"))

    def get_grip_state(self, request: Any) -> Any:
        grip = self._grip(msg.GripState.HOLDING if self.held else msg.GripState.EMPTY)
        return srv.GetGripState.Response(code=self._code("get_grip_state"), grip=grip)

    def detect_block(self, request: Any) -> Any:
        code = self._code("detect_block")
        if code == 0 and self.counts[request.slot_id] == 0:
            code = 301
        res = srv.DetectBlock.Response(code=code)
        res.detection.top_height = self._top_height(request.slot_id)
        # 고른 블록의 위치: 개수가 달라지면 다른 블록이 보인다 (펼쳐 둔 블록, 30 mm 간격)
        x = 0.3 + 0.03 * self.counts[request.slot_id]
        res.detection.top_pose = _pose(x, 0.1, res.detection.top_height)
        # 개수는 정상일 때만 채운다 (D08 5.2). 그 밖의 코드에서는 0으로 비어 간다
        if code == 0:
            res.detection.count_estimate = self.counts[request.slot_id]
        return res

    def estimate_stock(self, request: Any) -> Any:
        res = srv.EstimateStock.Response(code=self._code("estimate_stock"))
        for slot_id in list(request.slot_ids) or list(self.counts):
            stock = msg.SlotStock(slot_id=slot_id, item_matches=True)
            stock.count = self.counts[slot_id]
            if stock.count == 0:
                stock.level = msg.SlotStock.LEVEL_EMPTY
            stock.top_height = self._top_height(slot_id)
            res.slots.append(stock)
        return res

    def locate_box(self, request: Any) -> Any:
        """상자를 찾는다. 어디를 보는지는 로봇이 마지막으로 도착한 자세로 정한다.

        상자 대기 자리(BOX_STAGE_VIEW): box_pose 만 돌려주고 holes 는 비운다 (D07 6.1).
        상자가 없으면 204에 box_type 을 비우고(K1), 다른 종류면 204에 box_type 을 채운다(K2).
        지그(BOX_VIEW): 상자가 지그에 있으면 구멍 위치를 돌려주고, 없으면 204다 (T6).
        """
        if self.view == "BOX_STAGE_VIEW":
            res = srv.LocateBox.Response(code=self._code("locate_stage"))
            if res.code == 0 and self.box_at != "stage":
                res.code = 204  # 상자 대기 자리에 상자가 없다 (K1)
            elif res.code == 0 and self.box_type != request.expected_box_type:
                res.code, res.box_type = 204, self.box_type  # 다른 종류다 (K2)
            elif res.code == 0:
                res.box_type = self.box_type
                res.box_pose = _pose(0.2, -0.3, 0.03)
            return res
        res = srv.LocateBox.Response(code=self._code("locate_box"), box_type=self.box_type)
        if res.code == 0 and self.box_at != "jig":
            res.code, res.box_type = 204, ""  # 지그에 상자가 없다 (T6)
            return res
        for hole in self.cfg.boxes[self.box_type].holes:
            target = msg.HoleTarget(hole_index=hole.hole_index, hole_size=hole.hole_size)
            target.pose = _pose(0.4 + hole.xy_m[0], hole.xy_m[1], 0.05)
            target.occupied = hole.hole_index in self.holes
            res.holes.append(target)
        return res

    def check_reach(self, request: Any) -> Any:
        count = len(request.targets)
        self.reach_requests.append(request)
        return srv.CheckReach.Response(
            code=self._code("check_reach"),
            reachable=[i not in self.unreachable for i in range(count)],
            reasons=[self.unreachable.get(i, "") for i in range(count)],
        )

    def inspect_box(self, request: Any) -> Any:
        res = srv.InspectBox.Response(code=self._code("inspect_box"))
        for item in request.expected:
            queue = self.verdicts.get(item.hole_index)
            if queue:
                verdict = queue.pop(0)
            elif self.holes.get(item.hole_index) == item.item_code:
                verdict = msg.HoleInspection.VERDICT_OK
            else:
                verdict = msg.HoleInspection.VERDICT_EMPTY
            res.holes.append(msg.HoleInspection(hole_index=item.hole_index, verdict=verdict))
        # 상자 위에 떨어진 블록은 남는 블록으로 싣는다 (위치는 순번으로 정한 가짜 값)
        for number, _ in enumerate(self.on_box):
            res.extra_block_poses.append(_pose(0.4 + 0.03 * number, 0.2, 0.07))
            res.extra_block_graspable.append(True)
        return res

    def check_held_block(self, request: Any) -> Any:
        return srv.CheckHeldBlock.Response(code=self._code("check_held_block"))

    def reset_stop(self, request: Any) -> Any:
        """화면 E-STOP 잠금을 푼다 (/motion/reset_stop)."""
        self.status.soft_estop = False
        return Trigger.Response(success=True)

    def clear_fault(self) -> None:
        """티칭 펜던트에서 로봇 오류를 해제한 것처럼 fault 를 끈다."""
        self.status.fault = False

    def swap_box(self, box_type: str = "") -> None:
        """관리자가 다 채운 상자를 꺼내고, 상자 대기 자리에 빈 상자를 놓은 것처럼 바꾼다."""
        self.holes.clear()
        self.box_at = "stage"
        if box_type:
            self.box_type = box_type

    def soft_estop(self) -> None:
        """화면 E-STOP 을 누른 것처럼 잠근다. 진행 중인 액션은 210으로 끝난다 (D07 6.3)."""
        self.status.soft_estop = True
        if self.busy is not None:
            self._finish(210)


#: BASIC 주문 예 (구멍 번호, 품목). boxes.yaml BASIC 구멍 표와 맞는다
BASIC_ITEMS = [
    (0, "2x2_blue"),
    (1, "1x2_yellow"),
    (2, "1x2_orange"),
    (3, "1x1_yellow"),
    (4, "1x1_purple"),
    (5, "1x1_orange"),
    (6, "1x1_yellow"),
    (7, "1x1_purple"),
    (8, "1x1_orange"),
]


class NodeRig:
    """KittingTaskManager 노드 하나를 FakeCell 에 물려 돌리는 시험 도구.

    [주의] rclpy.init 은 부르는 쪽(시험의 fixture)이 한다. 설정 폴더도 그때 파라미터로 넘긴다.
    """

    def __init__(self) -> None:
        # 노드를 만드는 데 py_trees 와 rclpy 가 필요하다. 이 파일을 import 한 뒤에 부른다.
        from kitting_task_manager.node import KittingTaskManager

        self.node = KittingTaskManager()
        self.cell = FakeCell(self.node.cfg)
        node, cell = self.node, self.cell
        # 1) 클라이언트를 가짜로 바꿔 끼운다
        node.cl_check_calibration = FakeService(cell.check_calibration)
        node.cl_detect_block = FakeService(cell.detect_block)
        node.cl_estimate_stock = FakeService(cell.estimate_stock)
        node.cl_locate_box = FakeService(cell.locate_box)
        node.cl_inspect_box = FakeService(cell.inspect_box)
        node.cl_check_held_block = FakeService(cell.check_held_block)
        node.cl_check_reach = FakeService(cell.check_reach)
        node.cl_get_grip_state = FakeService(cell.get_grip_state)
        node.cl_reset_stop = FakeService(cell.reset_stop)
        node.ac_go_pose = FakeAction(cell, "go_pose")
        node.ac_pick = FakeAction(cell, "pick")
        node.ac_place = FakeAction(cell, "place")
        # 2) 발행기를 기록기로 바꿔 끼운다
        self.states, self.events, self.prompts = Recorder(), Recorder(), Recorder()
        self.reports, self.inventories = Recorder(), Recorder()
        node._pub_state, node._pub_event, node._pub_prompt = self.states, self.events, self.prompts
        node._pub_report, node._pub_inventory = self.reports, self.inventories

    # ---------------- 돌리기 ----------------
    @property  # @property: 괄호 없이 rig.state 처럼 읽게 해 준다.
    def state(self) -> int:
        """지금 셀 상태 (TaskStateValue, 시작 전에는 -1)."""
        return self.node.machine.state

    def tick(self, count: int = 1) -> None:
        """tick 을 count 번 돌린다. 한 번마다 로봇 상태를 보내고 가짜 액션을 진행시킨다."""
        for _ in range(count):
            self.node._on_robot_status(self.cell.status)
            self.cell.step()
            self.node._on_tick()

    def run_until(self, condition: Callable[[], bool], max_ticks: int = 3000) -> bool:
        """condition() 이 참이 될 때까지 tick 을 돌린다. [반환] 참이 됐으면 True"""
        for _ in range(max_ticks):
            if condition():
                return True
            self.tick()
        return condition()

    def boot(self) -> None:
        """자가 점검과 시작 재고파악을 지나 IDLE 이 될 때까지 돌린다."""
        assert self.run_until(lambda: self.state == TaskStateValue.IDLE), "IDLE 에 오지 못함"
        self.settle()

    def settle(self, max_ticks: int = 50) -> None:
        """돌고 있는 트리(HOME 복귀 등)가 끝날 때까지 돌린다."""
        self.run_until(lambda: self.node._tree is None and self.cell.busy is None, max_ticks)

    # ---------------- 주문과 버튼 ----------------
    def submit(self, items: list[tuple[int, str]] | None = None) -> Any:
        """/order/submit 을 부른다. [반환] 응답 (code, order_id, reason)"""
        request = srv.SubmitOrder.Request(box_type="BASIC")
        request.items = [msg.OrderItem(hole_index=i, item_code=c) for i, c in items or BASIC_ITEMS]
        return self.node._on_submit_order(request, srv.SubmitOrder.Response())

    @property
    def prompt(self) -> Any:
        """지금 열린 버튼 창 (PromptSpec). 없으면 None."""
        return self.node.prompts.current

    def press(self, command: str) -> int:
        """지금 열린 창의 버튼을 누르고 tick 을 한 번 돌린다. [반환] 응답 코드 (0 또는 404)"""
        request = srv.OperatorCommand.Request(
            prompt_id=self.prompt.prompt_id if self.prompt else "",
            command=command,
            area_clear_confirmed=True,
        )
        code = self.node._on_operator_command(request, srv.OperatorCommand.Response()).code
        self.tick()
        return code

    def wait_prompt(self, max_ticks: int = 3000) -> Any:
        """버튼이 있는 창이 열릴 때까지 돌린다. [반환] 그 창 (PromptSpec)"""
        assert self.run_until(lambda: self.prompt is not None and self.prompt.allowed, max_ticks)
        return self.prompt

    def wait_report(self, max_ticks: int = 6000) -> Any:
        """보고서가 나올 때까지 돌린다. [반환] 마지막 OrderReport 메시지"""
        before = len(self.reports.messages)
        assert self.run_until(lambda: len(self.reports.messages) > before, max_ticks), "보고서 없음"
        return self.reports.messages[-1]
