"""
==============================================================================
tree/behaviours.py
행동 트리의 잎(leaf)이 되는 행동 세 가지와, 행동들이 함께 쓰는 블랙보드다.

    ServiceCall : 서비스 하나를 부르고 응답을 기다린다
    ActionCall  : 액션 goal 하나를 보내고 결과를 기다린다
    Check       : 함수 하나를 바로 불러 결과 코드를 받는다 (검사 지점 판정 등)

세 행동 모두 결과 코드를 블랙보드의 last_code 에 쓰고, 0이면 SUCCESS, 아니면
FAILURE 를 돌려준다 (D10 3.3). 어떤 요청을 보내고 응답을 어떻게 읽을지는
trees.py 가 함수로 넘겨준다. 그래서 이 파일은 인터페이스 종류를 모른다.

[!] 콜백 안에서 응답을 기다리지 않는다. call_async / send_goal_async 로 보내고,
    응답이 올 때까지 update() 가 RUNNING 을 돌려준다. 노드가 단일 스레드라
    기다리면 tick 과 다른 콜백이 모두 멈춘다 (D10 2.3).
[!] 시간 제한은 행동이 스스로 센다. 넘으면 액션은 취소를 요청하고
    206 NODE_TIMEOUT 으로 끝난다 (D10 2.3, D06 5.3).
[근거] D10 2.3, 3.3 / 11/18 확정: 행동 트리는 py_trees
[설계서와의 차이] py_trees 의 Blackboard 대신 같은 역할의 단순한 객체(Blackboard)를
    행동에 직접 넘긴다. 키 등록 절차 없이 읽고 쓰기 쉽게 하려는 것이다 (제안).
==============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

import py_trees
from py_trees.common import Status

from kitting_task_manager.codes import ResultCode
from kitting_task_manager.config import KittingConfig
from kitting_task_manager.order import HoleJob, OrderContext


@dataclass
class ActionProgress:
    """가장 최근에 보낸 액션이 어디까지 갔는지. 액션이 도중에 끝났을 때 node.py 가 읽는다."""

    #: 액션의 종류 (codes.ACTION_PICK, ACTION_PLACE). 그 밖의 액션(GoPose, 상자 옮기기)은 ""
    kind: str = ""
    #: B가 마지막으로 보낸 피드백의 stage (D07 7절). 받은 적이 없으면 ""
    stage: str = ""
    #: 결과 코드. 결과를 받기 전(진행 중이거나, 밖에서 멈춰 결과를 읽지 못함)이면 None
    code: int | None = None


@dataclass
class Blackboard:
    """행동들이 함께 읽고 쓰는 칠판. node.py 가 하나 만들어 모든 트리에 넘긴다."""

    #: 설정 (읽기 전용)
    cfg: KittingConfig
    #: 지금 주문. 주문 중이 아니면 None
    order: OrderContext | None = None
    #: 지금 작업 중인 구멍. 구멍 작업 중이 아니면 None
    job: HoleJob | None = None
    #: 지금 단계 이름 (order.STEP_*). TaskState.step 에 그대로 쓴다
    step: str = ""
    #: 마지막 호출·판정의 결과 코드 (ResultCode)
    last_code: int = 0
    #: 마지막으로 본 HoleInspection.verdict. 108의 사례(Q1·Q2)를 가를 때 쓴다
    last_verdict: int | None = None
    #: 가장 최근에 보낸 액션의 진행 상황. 액션을 보낼 때마다 새것으로 바뀐다
    action: ActionProgress = field(default_factory=ActionProgress)
    #: 응답 보관함. 뒤 단계가 앞 단계의 응답을 읽는다.
    #: 예: "detection"(집기 전 BlockDetection), "grip"(GripState), "held_code"
    data: dict[str, Any] = field(default_factory=dict)


class _CallBase(py_trees.behaviour.Behaviour):
    """ServiceCall 과 ActionCall 이 함께 쓰는 부분: 단계 이름, 시간 재기, 실패 처리."""

    def __init__(self, name: str, node: Any, bb: Blackboard, timeout_s: float, step: str) -> None:
        """
        [인자] node: rclpy 노드 (시계와 로거를 쓴다)
               timeout_s: 응답을 기다리는 최대 시간 (s, task.yaml timeouts_s)
               step: 이 행동이 시작될 때 블랙보드에 적을 단계 이름. 바꾸지 않으려면 ""
        """
        super().__init__(name)
        self._node = node
        self._bb = bb
        self._timeout_s = timeout_s
        self._step = step
        #: 호출을 보낸 시각 (s, ROS 시간)
        self._started_at = 0.0

    def _now(self) -> float:
        return self._node.get_clock().now().nanoseconds * 1e-9

    def _begin(self) -> None:
        """initialise() 에서 부른다: 단계 이름을 적고 시계를 시작한다."""
        if self._step:
            self._bb.step = self._step
        self._started_at = self._now()

    def _timed_out(self) -> bool:
        return self._now() - self._started_at > self._timeout_s

    def _finish(self, code: int) -> Status:
        """결과 코드를 블랙보드에 쓰고 SUCCESS/FAILURE 로 바꾼다."""
        self._bb.last_code = int(code)
        if code != ResultCode.OK:
            self._node.get_logger().warn(f"{self.name} 실패 ({int(code)}, 단계 {self._bb.step})")
        return Status.SUCCESS if code == ResultCode.OK else Status.FAILURE


class ServiceCall(_CallBase):
    """서비스 하나를 부르는 행동."""

    def __init__(
        self,
        name: str,
        node: Any,
        bb: Blackboard,
        client: Any,
        timeout_s: float,
        make_request: Callable[[], Any],
        on_response: Callable[[Any], int] | None = None,
        step: str = "",
    ) -> None:
        """
        [인자] client: node.create_client() 로 만든 클라이언트
               make_request: 요청 메시지를 만드는 함수. 행동이 시작될 때 부르므로
                             앞 단계가 블랙보드에 남긴 값을 읽어 채울 수 있다
               on_response: 응답을 읽어 결과 코드를 돌려주는 함수. 응답을 블랙보드에
                            보관하는 일도 여기서 한다. 없으면 응답의 code 를 그대로 쓴다
        """
        super().__init__(name, node, bb, timeout_s, step)
        self._client = client
        self._make_request = make_request
        self._on_response = on_response
        #: 응답을 기다리는 future. 서버가 없으면 None
        self._future: Any | None = None

    def initialise(self) -> None:
        """[호출] 이 행동이 처음 tick 될 때 py_trees 가 한 번 부른다."""
        self._begin()
        # 서버가 떠 있지 않으면 보내지 않는다. update() 가 206 으로 끝낸다 (X1).
        self._future = None
        if self._client.service_is_ready():
            self._future = self._client.call_async(self._make_request())

    def update(self) -> Status:
        """[호출] tick 마다 (10 Hz). 응답이 오면 끝나고, 아니면 RUNNING."""
        if self._future is None:
            return self._finish(ResultCode.NODE_TIMEOUT)
        if self._future.done():
            response = self._future.result()
            if response is None:
                return self._finish(ResultCode.NODE_TIMEOUT)
            code = self._on_response(response) if self._on_response else response.code
            return self._finish(code)
        if self._timed_out():
            self._future.cancel()
            return self._finish(ResultCode.NODE_TIMEOUT)
        return Status.RUNNING


class ActionCall(_CallBase):
    """액션 goal 하나를 보내는 행동 (GoPose, Pick, Place)."""

    def __init__(
        self,
        name: str,
        node: Any,
        bb: Blackboard,
        client: Any,
        timeout_s: float,
        make_goal: Callable[[], Any],
        on_result: Callable[[Any], int] | None = None,
        step: str = "",
        kind: str = "",
    ) -> None:
        """
        [인자] client: rclpy.action.ActionClient
               make_goal: goal 메시지를 만드는 함수 (행동이 시작될 때 부른다)
               on_result: 결과를 읽어 결과 코드를 돌려주는 함수. 없으면 result.code
               kind: 블록을 집거나 놓는 액션이면 codes.ACTION_PICK, ACTION_PLACE.
                     피드백의 단계로 '블록이 손에 있는지'를 가릴 액션에만 준다
        """
        super().__init__(name, node, bb, timeout_s, step)
        self._client = client
        self._make_goal = make_goal
        self._on_result = on_result
        self._kind = kind
        #: 이 액션의 진행 상황. 시작할 때 블랙보드의 action 에도 같은 객체를 둔다
        self._progress = ActionProgress(kind=kind)
        #: goal 수락을 기다리는 future
        self._goal_future: Any | None = None
        #: 수락된 goal 의 손잡이. 취소할 때 쓴다
        self._goal_handle: Any | None = None
        #: 결과를 기다리는 future
        self._result_future: Any | None = None

    def initialise(self) -> None:
        """[호출] 이 행동이 처음 tick 될 때 한 번."""
        self._begin()
        self._goal_future = None
        self._goal_handle = None
        self._result_future = None
        # 진행 상황을 새로 시작한다. 앞선 액션의 기록은 여기서 지워진다
        self._progress = ActionProgress(kind=self._kind)
        self._bb.action = self._progress
        if self._client.server_is_ready():
            self._goal_future = self._client.send_goal_async(
                self._make_goal(), feedback_callback=self._on_feedback
            )

    def _on_feedback(self, message: Any) -> None:
        """[호출] B가 이 액션의 피드백을 보낼 때마다. 지금 단계 이름을 적어 둔다 (D07 7절).

        [주의] 액션이 밖에서 멈춘 뒤에 늦게 도착한 피드백도 적는다. 멈춘 순간에 더 가까운
               값이기 때문이다. stage 가 없는 피드백이면 아무것도 적지 않는다.
        """
        stage = getattr(message.feedback, "stage", "")
        if stage:
            self._progress.stage = str(stage)

    def _done(self, code: int) -> Status:
        """결과 코드를 진행 상황에도 적고 끝낸다. 이 행동이 스스로 끝나는 모든 길에서 부른다."""
        self._progress.code = int(code)
        return self._finish(code)

    def update(self) -> Status:
        """[호출] tick 마다. 1) goal 수락 → 2) 결과 순서로 기다린다."""
        if self._goal_future is None:
            return self._done(ResultCode.NODE_TIMEOUT)  # 액션 서버가 없음
        # 1) goal 수락을 기다린다
        if self._goal_handle is None:
            if self._goal_future.done():
                handle = self._goal_future.result()
                if handle is None or not handle.accepted:
                    # B가 Goal 을 받지 않았다. 두 경우다: 다른 액션을 실행 중이거나 (D09 2.3),
                    # 화면 E-STOP 으로 잠겨 있다 (D07 6.3 "새 Goal 거부(잠금)").
                    # 거부에는 이유가 실리지 않으므로 어느 쪽이든 이동 실패(208)로 본다.
                    # 잠긴 경우는 곧 /robot/status 의 soft_estop 을 보고 창이 정지 해제
                    # 하나로 바뀐다 (node.py 머리말 15번)
                    return self._done(ResultCode.MOTION_FAILED)
                self._goal_handle = handle
                self._result_future = handle.get_result_async()
        # 2) 결과를 기다린다
        elif self._result_future is not None and self._result_future.done():
            wrapped = self._result_future.result()
            if wrapped is None:
                return self._done(ResultCode.NODE_TIMEOUT)
            result = wrapped.result
            code = self._on_result(result) if self._on_result else result.code
            self._goal_handle = None
            return self._done(code)
        if self._timed_out():
            self._cancel()
            return self._done(ResultCode.NODE_TIMEOUT)
        return Status.RUNNING

    def arrived_code(self) -> int | None:
        """결과가 이미 도착했지만 아직 update() 가 읽지 않았으면 그 결과 코드를 돌려준다.

        [호출] node.py 가 로봇 오류(RobotStatus.fault)를 봤을 때. B가 액션을 202 같은 코드로
               끝내며 fault 를 켠 것인지 알아보려는 것이다
        [반환] 결과 메시지의 code. 결과가 아직 없거나 이미 읽었으면 None
        [주의] 읽기만 한다. 결과를 처리하는 일(on_result, 블랙보드 기록)은 다음 update() 가 한다.
        """
        if self.status != Status.RUNNING or self._goal_handle is None:
            return None
        if self._result_future is None or not self._result_future.done():
            return None
        wrapped = self._result_future.result()
        return None if wrapped is None else int(wrapped.result.code)

    def terminate(self, new_status: Status) -> None:
        """[호출] 행동이 끝나거나 중단될 때 py_trees 가 부른다.

        INVALID 는 '끝나기 전에 밖에서 멈췄다'는 뜻이다 (정지, 화면 E-STOP 등).
        그때는 B에게 취소를 요청한다. B는 정지 명령을 보내고 209를 돌려준다 (D06 8절 6번).
        """
        if new_status == Status.INVALID:
            self._cancel()

    def _cancel(self) -> None:
        """진행 중인 goal 이 있으면 취소를 요청한다. 결과는 기다리지 않는다.

        [순서] 1) 수락된 goal 이 있으면 바로 취소를 요청한다
               2) 아직 수락 응답을 받지 못했으면, 응답이 오는 대로 취소를 요청하게 걸어 둔다
                  (걸어 두지 않으면 B는 그 Goal 을 수락해 끝까지 실행한다)
        [주의] 이미 끝난 goal 에는 요청하지 않는다. 끝난 행동은 _goal_handle 이 None 이고
               _result_future 가 남아 있다 (py_trees 는 트리를 멈출 때 끝난 행동에도
               terminate(INVALID) 를 부른다).
        """
        if self._goal_handle is not None:
            self._goal_handle.cancel_goal_async()
            self._goal_handle = None
        elif self._goal_future is not None and self._result_future is None:
            # add_done_callback: future 가 끝나면 그 함수를 부르게 한다 (이미 끝났으면 곧 부른다)
            self._goal_future.add_done_callback(self._cancel_when_accepted)
            self._goal_future = None

    # @staticmethod: self 를 쓰지 않는 함수. 객체 없이도 부를 수 있다.
    @staticmethod
    def _cancel_when_accepted(future: Any) -> None:
        """[호출] 정지한 뒤에 goal 수락 응답이 도착했을 때. 수락됐으면 취소를 요청한다."""
        handle = future.result()
        if handle is not None and handle.accepted:
            handle.cancel_goal_async()


class Check(py_trees.behaviour.Behaviour):
    """함수 하나를 바로 불러 결과 코드를 받는 행동.

    검사 지점 판정(policy.judge_*), 순서 계획, 재고 갱신처럼 기다릴 것이 없는 일에 쓴다.
    """

    def __init__(
        self, name: str, bb: Blackboard, fn: Callable[[], int | None], step: str = ""
    ) -> None:
        """
        [인자] fn: 결과 코드를 돌려주는 함수. None 을 돌려주면 0(성공)으로 본다
        """
        super().__init__(name)
        self._bb = bb
        self._fn = fn
        self._step = step

    def update(self) -> Status:
        """[호출] tick 한 번에 바로 끝난다."""
        if self._step:
            self._bb.step = self._step
        code = self._fn() or ResultCode.OK
        self._bb.last_code = int(code)
        return Status.SUCCESS if code == ResultCode.OK else Status.FAILURE
