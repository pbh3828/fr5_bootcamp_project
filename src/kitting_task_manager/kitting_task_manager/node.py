"""
==============================================================================
node.py
작업 흐름 노드 kitting_task_manager 의 ROS 부분이다 (파트 C).

주문을 받고, 행동 트리를 tick 하고, 결과 코드에 따라 재시도·정지·보충 대기를
가르고, 상태·이벤트·버튼 창·재고·보고서를 발행한다. 판단 자체는 순수 모듈
(validate, planner, policy, prompt, inventory, report)에 있고, 이 파일은
그 판단을 ROS 토픽·서비스·액션에 잇는 일만 한다.

[연결]
  발행 (C → D)
    /task/state         TaskState       reliable, transient local, depth 1
    /task/event         TaskEvent       reliable, depth 50
    /task/prompt        OperatorPrompt  reliable, transient local, depth 1
    /task/order_report  OrderReport     reliable, transient local, depth 10
    /inventory/state    InventoryState  reliable, transient local, depth 1
  구독
    /robot/status       RobotStatus     B가 10 Hz로 발행
  서비스 서버 (D가 호출)
    /order/submit, /operator/command, /inventory/request_scan
  서비스 클라이언트
    A: /vision/check_calibration, detect_block, estimate_stock, locate_box, inspect_box
    W: /webcam/check_held_block
    B: /motion/check_reach, /motion/get_grip_state, /motion/reset_stop (C만 호출)
  액션 클라이언트 (B)
    /motion/go_pose, /motion/pick, /motion/place
[설정] 파라미터 config_dir: kitting_bringup/config 폴더 (비우면 설치된 패키지에서 찾음)
       그 안의 products.yaml, boxes.yaml, cell.yaml, task.yaml
[사용] ros2 run kitting_task_manager task_manager
       보통은 ros2 launch kitting_bringup kitting.launch.py mode:=fake
[근거] D10 2~8절, D06 3~5절, D07, FR-1xx·2xx·5xx
[!] 단일 스레드 실행기로 돌린다. 서비스 콜백과 tick 이 같은 스레드에서 차례로
    돌아 셀 상태를 동시에 바꾸는 일이 없다 (D10 2.3).
[!] C는 로봇을 직접 움직이지 않는다. B의 액션과 서비스만 부른다 (D05 3절).
[설계서와의 차이]
    1) 주문 트리를 Plan·BoxPick·Overview·Hole·Inspect 토막으로 나눠 이 파일이 차례로 돌린다
       (trees.py 참고).
    2) 07 복구는 '불합격 구멍을 PENDING 으로 되돌리고 구멍 트리를 다시 돌리는' 방식이다.
       그동안 그 구멍의 hole_status 는 PENDING → ACTIVE → DONE 으로 다시 바뀌고 done_holes 가
       줄어든다. 고칠 구멍과 정지 여부는 policy.plan_recovery 가 정한다 (제안, D06 4.3).
    3) total_holes 와 hole_status 는 주문을 수락한 때부터 채운다 (수락 직후 모두 PENDING).
       TaskState.msg 는 total_holes 를 '순서 계획을 통과하면 채운다'고 적었다 (제안).
    4) 보충 창의 버튼(보충 완료, 주문 중단)은 보충 대기에 들어가며 시작한 HOME 이동이 끝난
       뒤에 처리한다. 보충 대기 중 주문 중단은 SAFE_LIFT 없이 HOME 에서 보고서를 낸다 (제안).
    5) 06 정지 창의 RETRY: 검사 한도로 멈췄으면 07 복구부터, 2xx나 검사 실패로 멈췄으면
       검사부터 다시 한다 (제안).
    6) 06 정지 창의 MANUAL_DONE: 다시 검사해 합격한 구멍만 MANUAL 로 두고, 불합격인 구멍은
       FAILED 로 두며 보고서 결과는 FAILED 다 (제안).
    7) 06에서 주문을 중단하면 마지막 검사에서 불합격인 구멍도 FAILED 로 둔다 (제안).
    8) '확인 후 계속' 뒤 확인을 마치지 못하고 멈췄을 때(화면 E-STOP 등)의 RETRY 는 그 확인을
       다시 한다 (제안).
    9) 08 기록: 검사가 끝나면 먼저 DONE 으로 가고(전이 14), 보고서를 낸 뒤 GoPose(HOME) 을
       DONE(phase 8) 안에서 하며, 도착하면 IDLE 로 간다 (전이 15, D10 3.4, 11/25 정함).
       그 HOME 이동이 실패하거나 화면 E-STOP 으로 멈추면 DONE 에서 WAITING_OPERATOR 로
       가서 재시도 하나인 창을 열고, 재시도는 DONE 으로 돌아가 HOME 복귀를 다시 한다
       (제안, D06 전이표에 없음. cell_state.EXTRA_TRANSITIONS).
   10) 주문 중단 뒤의 동작이 실패하면 ABORTED 에서 다시 WAITING_OPERATOR 로 가서 주문 중단
       버튼만 있는 창을 연다 (제안, D06 전이표에 없음).
   11) 화면 E-STOP 을 해제한 뒤의 창은 멈춘 단계가 처리할 수 있는 버튼만 보인다. 구멍 작업
       중이 아닌 단계의 구성은 제안이다 (prompt.after_reset_allowed).
   12) 호출 결과를 기다리지 않고 멈춘 정지(화면 E-STOP 등)에도 구멍 작업 중이면 기록을
       하나 남기고, 관리자 버튼은 그 기록에 적는다. 구멍을 모르는 정지의 버튼은 기록에
       적지 않는다 (제안).
   13) 로봇 오류(RobotStatus 의 fault·estop)를 봤을 때, 진행 중 액션의 결과가 이미 2xx 로
       와 있으면 207이 아니라 그 코드로 정지한다 (보호 정지 202 → 사례 P7·I2). 결과가 아직
       없으면 한 tick 기다린 뒤 정한다 (제안, D07 3절·D02 7절은 코드와 사례만 정했다).
   14) 구멍 작업 중 204(상자가 어긋남)로 멈춘 뒤의 RETRY 는 SAFE_LIFT 뒤 GoPose(BOX_VIEW) 와
       LocateBox 로 구멍 위치를 다시 구하고 나서 멈춘 구멍을 이어 간다 (D10 6.4의 2번).
       다시 재는 동작이 실패하면 재개 동작이 실패한 것으로 보고 버튼 창을 다시 연다.
       D10 6.4는 구멍 작업의 RETRY 만 적었다. 204 뒤의 NEXT·MANUAL_DONE, 그리고 06 품질검사가
       204(Q6)로 멈춘 뒤의 RETRY·MANUAL_DONE 도 똑같이 다시 구한다 (제안). 다시 재지 않으면
       다음 구멍의 확인이나 다시 하는 검사에서 같은 204가 되풀이된다.
   16) 05 상자 꺼내기: 정지 창은 재시도·주문 중단 둘이고(D10 6.1), 화면 E-STOP 을 해제한
       뒤에도 그 둘만 보인다 (제안. 건너뛸 구멍이 없다). 상자를 든 채 멈춰도 NG 트레이로
       가지 않는다. 관리자가 상자를 내려놓는다 (11/25 임현진 님 답).
   17) 상자 꺼내기의 기록(AttemptRecord): stage box_pick, hole_index -1, attempt 1 이고
       item_code 에는 상자 종류를 적는다 (제안). 성공하면 하나, 정지하면 그때마다 하나 남긴다.
   18) 05 처음의 전체 보기가 실패하면 정지해 재시도·주문 중단 창을 연다 (제안. D10 6.1에 없다).
   19) cell.yaml box_jig·box_stage 가 null 인 동안 0으로 계산하고 시작할 때 경고한다 (제안, 임시).
   15) 정지 창이 열려 있는 동안(WAITING_OPERATOR) 화면 E-STOP 이 걸리면 그 창을 정지 해제
       하나로 바꾼다 (D07 6.3, D06 3.1, 11/19 확정). 이때 처음 정지의 원인과 다시 시작할
       단계는 그대로 두어, 해제 뒤의 창은 처음 원인을 다시 보인다 (제안. 명세는 해제 뒤 창의
       버튼만 정했다). WAITING_RESTOCK·IDLE·DONE·ABORTED 에서 걸린 경우는 여기서 다루지
       않는다. D06 전이표에 그 전이가 없다 (미정, D06 전이 16). WAITING_RESTOCK 은 26)이 다룬다.
   20) 재개의 첫 동작 SAFE_LIFT 를 마치지 못하고 다시 멈추면(이동 실패, 화면 E-STOP 등),
       처음 정지의 원인과 단계를 그대로 두고 창에만 새 원인을 보인다. 다음 RETRY 는 처음
       정지 기준으로 다시 시작한다. SAFE_LIFT 만 하다 멈췄으므로 블록과 구멍의 상태는 처음
       정지 때와 같기 때문이다 (제안. D10 6.4는 '다시 버튼 창을 열고 RETRY'만 정했다).
       SAFE_LIFT 뒤의 동작(NG 트레이 놓기, 상자 다시 재기, HOME)에서 멈췄으면 새 원인으로 바꾼다.
   21) 구멍 작업의 RETRY 가 주는 한 번은 SAFE_LIFT 를 마친 뒤에 준다 (D10 6.3 "SAFE_LIFT 뒤").
       주는 방법은 그 구멍의 시도 한도를 '지금 attempt + 1'로 두는 것이다 (HoleJob.retry_limit,
       D06 5.1 "한 번만 더 시도합니다. 실패하면 바로 버튼 창으로 돌아갑니다", 11/26 팀과 정함).
       D10 5.1·6.3의 extra_attempts 는 쓰지 않는다. SAFE_LIFT 가 실패해 RETRY 를 다시 눌러도
       attempt 가 그대로라 한도도 그대로다.
   22) 주문 중 정지 창의 버튼(RETRY, NEXT, MANUAL_DONE, ABORT)을 처리하기 전에 GetGripState 를
       한 번 부르고, 간격을 믿을 수 있고(verified) 든 상태가 OrderContext.holding 과 다르면
       GetGripState 를 따른다 (D10 6.3). D10에 없어서 정한 것 (제안): 응답을 받지 못하면
       (서버 없음, 시간 초과, 코드가 OK 가 아님) holding 을 그대로 두고 버튼을 처리한다.
       상자 꺼내기에서 멈췄을 때는 부르지 않는다. 그리퍼가 문 것이 상자일 수 있어 블록을
       든 것으로 잘못 보게 되기 때문이다.
   23) 자리에서 집는 동작(pick 단계)이 도중에 끝나 정지했으면 블록을 들고 있다고 본다
       (제안, policy.pick_outcome_unknown). Pick 의 결과를 받지 못했거나 결과가 2xx라
       집었는지 알 수 없기 때문이다. 22)의 GetGripState 가 믿을 수 있는 값을 주면 그 값으로
       바로잡고, 믿을 수 없으면(verified 가 false) 들고 있다고 본 채로 둔다. 그 뒤의 RETRY 는
       재관찰부터 다시 해서 자리 관찰로 가린다 (policy.resume_point 의 5번).
   24) Pick·Place 가 도중에 끝나 정지했으면, B가 마지막으로 보낸 피드백의 단계(D07 7절)로
       든 상태를 먼저 정한다 (제안, policy.holding_by_progress). 정할 수 없는 단계이거나
       피드백을 받지 못했으면 23)을 따른다. 구멍에 놓는 Place 가 그리퍼를 연 뒤(retreat)에
       멈췄으면 블록은 이미 구멍에 있으므로, RETRY 가 끼운 직후 확인부터 하도록 멈춘 단계를
       post_insert_check 로 적는다. 화면에 나가는 단계 이름과 기록은 place 그대로다.
   25) /motion/reset_stop 의 서버가 떠 있지 않거나 응답이 시간 안에(task.yaml timeouts_s.vision)
       오지 않으면 해제에 실패한 것으로 보고 RESET 창을 다시 연다. D10 6.3은 "실패하면 RESET
       창을 그대로 둠"만 정했다. 응답이 없는 경우를 실패로 보는 것과 기다리는 시간은 제안이다.
   26) 보충 대기(WAITING_RESTOCK) 중의 정지 (제안. D06 전이표에 없다): HOME 으로 물러나는 이동이
       실패하거나, 화면 E-STOP·로봇 오류·연결 끊김이 생기면 WAITING_OPERATOR 로 가서 재시도·
       주문 중단 창을 연다 (화면 E-STOP 이면 먼저 정지 해제 창). 재시도는 보충 대기로 돌아가
       SAFE_LIFT → HOME 을 한 뒤 보충 창을 다시 연다. 주문 중단은 다른 정지와 같이 SAFE_LIFT →
       HOME 뒤에 보고서를 낸다. 보충 대기 중 로봇은 HOME 에 있어야 한다 (D06 8절 7번).
       [보충 완료]나 [주문 중단]을 받은 뒤의 HOME 이동이 실패한 경우도 창을 연다: 보충 완료
       뒤면 구멍 작업의 정지 창, 주문 중단 뒤면 주문 중단 하나인 창이다 (10번).
==============================================================================
"""

from __future__ import annotations

import json
import os
from typing import Any, Callable

import py_trees
import rclpy
from ament_index_python.packages import get_package_share_directory
from py_trees.common import Status
from rclpy.action import ActionClient
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rclpy.time import Time
from std_srvs.srv import Trigger

from kitting_interfaces.action import GoPose, Pick, Place
from kitting_interfaces.msg import AttemptRecord as AttemptRecordMsg
from kitting_interfaces.msg import (
    GripState,
    InventoryState,
    OperatorPrompt,
    OrderItem,
    OrderReport,
    RobotStatus,
    SlotStock,
    TaskEvent,
    TaskState,
)
from kitting_interfaces.srv import (
    CheckCalibration,
    CheckHeldBlock,
    CheckReach,
    DetectBlock,
    EstimateStock,
    GetGripState,
    InspectBox,
    LocateBox,
    OperatorCommand,
    RequestInventoryScan,
    SubmitOrder,
)
from kitting_task_manager import codes, policy, prompt
from kitting_task_manager.cell_state import (
    BOOT,
    CellStateMachine,
    Event,
    InvalidTransition,
    state_name,
)
from kitting_task_manager.codes import EventLevel, GripStateValue, ResultCode, StockLevel
from kitting_task_manager.codes import TaskStateValue as S
from kitting_task_manager.config import ConfigError, load_config
from kitting_task_manager.inventory import InventoryTable, SlotRecord, StockNotice
from kitting_task_manager.order import (
    HOLE_ACTIVE,
    HOLE_DONE,
    HOLE_FAILED,
    HOLE_MANUAL,
    HOLE_PENDING,
    HOLE_SKIPPED,
    STEP_BOX_LOCATE,
    STEP_BOX_PICK,
    STEP_BOX_PLACE,
    STEP_INSPECT,
    STEP_MANUAL_CHECK,
    STEP_OBSERVE_SLOT,
    STEP_PICK,
    STEP_PLACE,
    STEP_POST_INSERT_CHECK,
    HoleJob,
    OrderContext,
)
from kitting_task_manager.planner import remaining_jobs
from kitting_task_manager.report import STAGE_BOX_PICK as STAGE_BOX_PICK_RECORD
from kitting_task_manager.report import STEP_TO_STAGE, AttemptRecord, build_report, stage_for
from kitting_task_manager.tree import trees
from kitting_task_manager.tree.behaviours import ActionCall, Blackboard
from kitting_task_manager.validate import validate_order

# ---------------- 지금 돌리는 트리의 종류 ----------------
#: 이 값으로 트리가 끝났을 때 다음에 할 일을 고른다 (_on_tree_done)
STAGE_NONE = ""
STAGE_SELF_CHECK = "self_check"  # 00 자가 점검
STAGE_SCAN_OVERVIEW = "scan_overview"  # 재고파악 1단계: 전체 관찰
STAGE_SCAN_SLOTS = "scan_slots"  # 재고파악 2단계: 자리별 관찰
STAGE_PLAN = "plan"  # 04 순서 계획
STAGE_BOX_PICK = "box_pick"  # 05 처음: 상자 대기 자리의 상자를 꺼내 지그에 놓기
STAGE_OVERVIEW = "overview"  # 05 처음: 높은 곳에서 재고 전체 보기 (주문마다 한 번)
STAGE_HOLE = "hole"  # 05 구멍 하나
STAGE_MANUAL_CHECK = "manual_check"  # '확인 후 계속' 뒤 손으로 끼운 구멍 확인
STAGE_INSPECT = "inspect"  # 06 품질검사
STAGE_CLEAR_EXTRA = "clear_extra"  # 07 복구: 포장 위 남는 블록을 NG 트레이로 치우기
STAGE_FINISH = "finish"  # 08 기록: DONE 에서 보고서를 낸 뒤 HOME 복귀 (도착하면 IDLE)
STAGE_RESUME = "resume"  # 정지 뒤 SAFE_LIFT 등
STAGE_HOME = "home"  # 보충 대기에 들어가며 하는 HOME 이동
STAGE_RESTOCK = (
    "restock"  # 보충 대기 중에 멈춤 (HOME 이동 실패, 화면 E-STOP 등). 정지 단계로만 쓴다
)


#: AttemptRecord.operator_action 에 적는 버튼 (D07 5.2)
RECORDED_COMMANDS = (codes.CMD_RETRY, codes.CMD_NEXT, codes.CMD_ABORT, codes.CMD_MANUAL_DONE)


def _latched(depth: int) -> QoSProfile:
    """늦게 켠 구독자도 마지막 값을 받는 QoS (reliable + transient local, D07 2절)."""
    return QoSProfile(
        depth=depth,
        reliability=ReliabilityPolicy.RELIABLE,
        durability=DurabilityPolicy.TRANSIENT_LOCAL,
    )


class KittingTaskManager(Node):
    """작업 흐름 노드. 노드 이름은 kitting_task_manager (11/18 확정)."""

    def __init__(self) -> None:
        super().__init__("kitting_task_manager")

        # ---------------- 1) 설정 읽기 ----------------
        #: 설정 폴더. 비우면 설치된 kitting_bringup 의 config 를 쓴다 (default: "")
        self.declare_parameter("config_dir", "")
        config_dir = self.get_parameter("config_dir").get_parameter_value().string_value
        if not config_dir:
            config_dir = os.path.join(get_package_share_directory("kitting_bringup"), "config")
        try:
            self.cfg = load_config(config_dir)
        except ConfigError as e:
            # 설정이 틀리면 시작하지 않는다 (D10 9.3). 이유는 fatal 로그로 남긴다.
            self.get_logger().fatal(str(e))
            raise
        self._warn_unmeasured()

        # ---------------- 2) 판단 모듈 ----------------
        #: 셀 상태 기계. 상태는 _go() 로만 바꾼다
        self.machine = CellStateMachine()
        #: 재고 표. 시작할 때는 모든 자리가 UNKNOWN 이다
        self.inventory = InventoryTable(self.cfg.products)
        #: 버튼 창 관리
        self.prompts = prompt.PromptBook()
        #: 행동들이 함께 쓰는 블랙보드
        self.bb = Blackboard(cfg=self.cfg)

        # ---------------- 3) 실행 상태 ----------------
        #: 지금 돌리는 트리. 없으면 None
        self._tree: py_trees.trees.BehaviourTree | None = None
        #: 지금 트리의 종류 (STAGE_*)
        self._stage: str = STAGE_NONE
        #: 정지했을 때의 트리 종류. 버튼을 처리할 때 '무엇을 하다 멈췄는지' 알려 준다
        self._halt_stage: str = STAGE_NONE
        #: 정지를 일으킨 결과 코드. RETRY 뒤 다시 시작할 곳을 고르는 데 쓴다.
        #: 재개의 첫 동작(SAFE_LIFT)에서 다시 멈췄을 때는 바꾸지 않는다 (처음 정지의 코드 그대로)
        self._halt_code: int = 0
        #: 정지했을 때의 단계 이름 (order.STEP_*). RETRY 뒤 다시 시작할 곳을 고르는 데 쓴다.
        #: _halt_code 와 함께 바뀐다
        self._halt_step: str = ""
        #: STAGE_RESUME 트리가 성공한 뒤 이어서 할 일
        self._then: Callable[[], None] | None = None
        #: 보충 대기의 HOME 이동(STAGE_HOME)이 끝난 뒤 이어서 할 일 (그동안 누른 버튼). 없으면 None
        self._after_home: Callable[[], None] | None = None
        #: 마지막으로 연 정지 창의 상황 (prompt.SIT_*). 같은 창을 다시 열 때 쓴다
        self._prompt_situation: str = ""
        #: 정지를 일으킨 시도의 기록. 관리자가 누른 버튼을 여기에 적는다 (D07 5.2).
        #: 구멍과 관계없는 정지(04 순서 계획 등)에는 기록이 없어 None 이다
        self._halt_record: AttemptRecord | None = None
        #: 지금 재고파악이 모든 자리를 실제로 재는 것인지 (InventoryState.full_scan)
        self._scan_full: bool = False
        #: 지금 열린 정지 창의 문장을 만든 재료 (prompt.build_text 의 인자, situation 제외).
        #: 같은 정지에서 창을 다시 열 때(오류 해제 뒤, RESET 뒤) 문장을 다시 만드는 데 쓴다
        self._halt_info: dict[str, Any] = {}
        #: 지금 구멍 트리 앞쪽의 '재시도 전 동작' 개수 (그 안의 실패는 정지로 본다)
        self._pre_count: int = 0
        #: 방금 끝난 트리에서 실패한 자식의 순번. 없으면 -1
        self._failed_index: int = -1
        #: 콜백이 받아 둔 버튼. 다음 tick 에서 처리한다 (D10 6.2)
        self._pending_command: str = ""
        #: /motion/reset_stop 응답을 기다리는 future
        self._reset_future: Any | None = None
        #: 그 요청을 보낸 시각 (s). 응답이 너무 늦으면 해제 실패로 본다
        self._reset_asked_at: float = 0.0
        #: 보충 창을 다시 열 때 쓸 재료: (구멍, 결과 코드, 사례 번호, 그 시도의 기록).
        #: 보충 대기에 들어갈 때 적는다 (_wait_restock)
        self._restock: tuple[Any, int, str, Any] | None = None
        #: 가장 최근 정지 때 돌던 트리의 종류 (STAGE_*). _halt_stage 와 달리 재개 동작
        #: (STAGE_RESUME) 중의 정지면 STAGE_RESUME 이다
        self._halt_tree: str = STAGE_NONE
        #: 버튼 처리 전에 부른 GetGripState 의 응답을 기다리는 future. 기다리지 않으면 None
        self._grip_future: Any | None = None
        #: 그 응답을 받은 뒤 처리할 버튼
        self._grip_command: str = ""
        #: 그 요청을 보낸 시각 (s). 시간 제한(task.yaml timeouts_s.vision)에 쓴다
        self._grip_asked_at: float = 0.0
        #: 06에서 MANUAL_DONE 을 누른 뒤의 검사인지 (또 불합격이면 FAILED 로 끝낸다)
        self._manual_inspect: bool = False
        #: 06에서 MANUAL_DONE 을 누를 때 불합격이던 구멍 번호. 다음 검사에서 합격하면 MANUAL 이 된다
        self._manual_pending: list[int] = []
        #: 07 복구에서 남는 블록을 치운 뒤에 고칠 구멍 번호 (STAGE_CLEAR_EXTRA 동안 보관)
        self._recovery_holes: tuple[int, ...] = ()
        #: 재고 스캔을 시작한 시각 (s). 전체 시간 제한(task.yaml timeouts_s.scan)에 쓴다
        self._scan_started_at: float = 0.0
        #: 마지막 재고파악에서 본 자리 밖 블록 (geometry_msgs/Pose 목록)
        self._stray_blocks: list[Any] = []
        #: 마지막 /robot/status 와 받은 시각
        self.robot: RobotStatus | None = None
        self._robot_seen_at: float = 0.0
        #: connected 가 false 가 된 시각. 연결 중이면 None
        self._disconnected_since: float | None = None
        #: 로봇 오류를 보고 진행 중 액션의 결과를 한 tick 기다린 뒤인지 (_halt_on_robot_fault)
        self._fault_waited: bool = False
        #: 정지 해제(/motion/reset_stop)가 성공한 뒤, soft_estop 이 꺼진 /robot/status 를 아직
        #: 받지 못했는지. 그동안의 soft_estop 은 해제 전의 낡은 값이라 새 E-STOP 으로 보지 않는다
        self._await_unlock: bool = False
        #: 주문이 없을 때의 phase (자가 점검 0)
        self._phase: int = 0
        #: /task/state 의 text
        self._state_text: str = ""
        #: 마지막으로 발행한 상태의 요약. 바뀌었는지 비교하는 데 쓴다
        self._last_state_key: tuple | None = None

        # ---------------- 4) 발행 5개 (D07 4절) ----------------
        self._pub_state = self.create_publisher(TaskState, "/task/state", _latched(1))
        self._pub_event = self.create_publisher(
            TaskEvent, "/task/event", QoSProfile(depth=50, reliability=ReliabilityPolicy.RELIABLE)
        )
        self._pub_prompt = self.create_publisher(OperatorPrompt, "/task/prompt", _latched(1))
        self._pub_report = self.create_publisher(OrderReport, "/task/order_report", _latched(10))
        self._pub_inventory = self.create_publisher(InventoryState, "/inventory/state", _latched(1))

        # ---------------- 5) 서비스 서버 3개 (D07 6.4) ----------------
        self.create_service(SubmitOrder, "/order/submit", self._on_submit_order)
        self.create_service(OperatorCommand, "/operator/command", self._on_operator_command)
        self.create_service(RequestInventoryScan, "/inventory/request_scan", self._on_request_scan)

        # ---------------- 6) A·B·W 클라이언트 (D07 6~7절) ----------------
        self.cl_check_calibration = self.create_client(
            CheckCalibration, "/vision/check_calibration"
        )
        self.cl_detect_block = self.create_client(DetectBlock, "/vision/detect_block")
        self.cl_estimate_stock = self.create_client(EstimateStock, "/vision/estimate_stock")
        self.cl_locate_box = self.create_client(LocateBox, "/vision/locate_box")
        self.cl_inspect_box = self.create_client(InspectBox, "/vision/inspect_box")
        self.cl_check_held_block = self.create_client(CheckHeldBlock, "/webcam/check_held_block")
        self.cl_check_reach = self.create_client(CheckReach, "/motion/check_reach")
        self.cl_get_grip_state = self.create_client(GetGripState, "/motion/get_grip_state")
        #: 화면 E-STOP 잠금 해제. C만 부른다 (11/19 확정). emergency_stop 은 D가 B를 직접 부른다
        self.cl_reset_stop = self.create_client(Trigger, "/motion/reset_stop")
        self.ac_go_pose = ActionClient(self, GoPose, "/motion/go_pose")
        self.ac_pick = ActionClient(self, Pick, "/motion/pick")
        self.ac_place = ActionClient(self, Place, "/motion/place")

        # ---------------- 7) 구독과 타이머 ----------------
        self.create_subscription(RobotStatus, "/robot/status", self._on_robot_status, 10)
        #: 트리 tick (task.yaml tick_hz, 기본 10 Hz)
        self.create_timer(1.0 / self.cfg.task.tick_hz, self._on_tick)
        #: 바뀌지 않아도 /task/state 를 다시 발행 (task.yaml state_period_s, 기본 1초)
        self.create_timer(self.cfg.task.state_period_s, self.publish_state)

        self.publish_inventory()  # 모든 자리 UNKNOWN 인 첫 재고표
        self.get_logger().info(f"kitting_task_manager 시작 (설정: {config_dir})")

    # ==================== 도우미 ====================
    def now(self) -> float:
        """지금 ROS 시각 (s)."""
        return self.get_clock().now().nanoseconds * 1e-9

    def _stamp(self, seconds: float) -> Any:
        """초(float)를 builtin_interfaces/Time 메시지로 바꾼다."""
        return Time(nanoseconds=int(seconds * 1e9)).to_msg()

    def floor_z(self, slot_id: str) -> float:
        """자리 바닥 높이 (m). cell.yaml 실측 전(null)에는 0.0 으로 본다 (임시).

        [주의] 개수 계산에는 쓰지 않는다 (개수는 A가 센다, D10 7.1). 자리가 비었을 때
               재고의 top_height 에 넣을 값으로만 쓴다.
        """
        value = self.cfg.slots[slot_id].floor_z_m
        return 0.0 if value is None else value

    def _warn_unmeasured(self) -> None:
        """설정에 null 로 남은 실측 값을 시작할 때 한 번 알린다."""
        if self.cfg.task.demo_mode:
            order = ", ".join(f"{slot}→{hole}" for slot, hole in self.cfg.task.demo_sequence)
            self.get_logger().warn(
                f"[시연 모드] task.yaml demo_mode: true. 주문 내용과 상관없이 "
                f"{self.cfg.task.demo_box_type} 구멍에 고정 자세로 끼웁니다: {order}"
            )
        missing = [s for s, spec in self.cfg.slots.items() if spec.floor_z_m is None]
        if missing:
            self.get_logger().warn(
                f"cell.yaml slots 의 floor_z_m 이 null 입니다: {', '.join(missing)}. "
                "빈 자리의 높이를 0.0 으로 둡니다 (실측 전 임시 처리)."
            )
        # 04 순서 계획은 box_jig 로 구멍 위치를 계산한다 (D10 4.2). 재기 전에는 0으로 계산한다
        places = {"box_jig": self.cfg.box_jig}
        places |= {f"box_stage.{name}": place for name, place in self.cfg.box_stage.items()}
        unmeasured = [name for name, place in places.items() if not place.measured]
        if unmeasured:
            self.get_logger().warn(
                f"cell.yaml 의 {', '.join(unmeasured)} 이(가) null 입니다. 0 으로 계산합니다 "
                "(실측 전 임시 처리). 실물에서는 값을 채워야 주문을 시작할 수 있습니다."
            )
        # 벽 두께를 재기 전에는 상자를 집고 놓는 Goal 에 어림값 대신 0을 보낸다 (제안)
        if self.cfg.box_structure.wall_thickness_m is None:
            self.get_logger().warn(
                "boxes.yaml structure.grip.wall_thickness_mm 이 null 입니다. "
                "Pick(SOURCE_BOX)·Place(TARGET_JIG)의 expected_width_mm 에 0을 보냅니다 "
                "(실측 전 임시 처리)."
            )

    def _go(self, event: Event) -> bool:
        """상태 전이 한 번. 로그를 남기고 /task/state 를 발행한다.

        [반환] 전이했으면 True. 전이표에 없는 조합이면 상태를 그대로 두고 False (D10 3.4)
        """
        before = self.machine.state
        try:
            after = self.machine.go(event)
        except InvalidTransition as e:
            self.get_logger().error(f"상태 전이 거부: {e}")
            self.emit(EventLevel.WARN, f"내부 오류: {e}")
            return False
        # 상태 전이는 반드시 info 로 남긴다 (CONVENTIONS 3절)
        self.get_logger().info(
            f"상태 전이: {state_name(before)} → {state_name(after)} ({event.name})"
        )
        self.publish_state()
        return True

    # ==================== 발행 ====================
    def publish_state(self) -> None:
        """/task/state 를 발행한다.

        [호출] 전이할 때, tick 에서 내용이 바뀌었을 때, 1초 타이머 (D10 2.3)
        """
        if self.machine.state == BOOT:
            return  # 시작 전 내부 상태는 TaskState 에 없는 값이라 발행하지 않는다
        order, job = self.bb.order, self.bb.job
        msg = TaskState()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.state = int(self.machine.state)
        msg.order_id = order.order_id if order else ""
        msg.box_type = order.box_type if order else ""
        msg.phase = order.phase if order else self._phase
        msg.step = self.bb.step
        msg.current_hole = job.hole_index if job else -1
        msg.current_item = job.item_code if job else ""
        msg.attempt = job.attempt if job else 0
        msg.max_attempts = self.cfg.task.max_attempts
        msg.done_holes = order.done_holes if order else 0
        # 구멍 수와 구멍별 상태는 주문을 수락한 때부터 채운다 (수락 직후에는 모두 PENDING).
        # 주문이 없으면 0과 빈 배열이다. hole_status 의 순서는 hole_index, 길이는 total_holes.
        msg.total_holes = len(order.holes) if order else 0
        msg.hole_status = order.hole_status_list() if order else []
        msg.last_code = int(self.bb.last_code)
        msg.text = self._state_text
        self._pub_state.publish(msg)
        self._last_state_key = self._state_key()

    def _state_key(self) -> tuple:
        """상태, phase, 구멍, 시도 번호, 단계, 구멍별 상태 가운데 하나라도 바뀌었는지 보는 요약.

        [호출] tick 마다. 이 값이 마지막 발행 때와 다르면 /task/state 를 다시 발행한다.
        """
        order, job = self.bb.order, self.bb.job
        return (
            self.machine.state,
            order.phase if order else self._phase,
            job.hole_index if job else -1,
            job.attempt if job else 0,
            self.bb.step,
            order.done_holes if order else 0,
            # tuple(...): 리스트는 == 비교는 되지만 값이 바뀌지 않게 묶어 둔다
            tuple(order.hole_status_list()) if order else (),
        )

    def emit(
        self,
        level: int,
        text: str,
        code: int = 0,
        case_id: str = "",
        popup: bool = False,
        with_stock: bool = False,
    ) -> None:
        """/task/event 로 로그·알림 한 건을 낸다 (D10 8.2).

        [인자] level: EventLevel (INFO, WARN, CRITICAL, HALT)
               with_stock: 재고 메시지면 그 시점 재고표를 stock_snapshot 에 싣는다
        [주의] 문장은 C가 정하고 화면은 그대로 보여 준다 (D11 5.3).
        """
        msg = TaskEvent()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.level = int(level)
        msg.order_id = self.bb.order.order_id if self.bb.order else ""
        msg.code = int(code)
        msg.case_id = case_id
        msg.text = text
        msg.popup = popup
        if with_stock:
            msg.stock_snapshot = [self._slot_msg(r) for r in self.inventory.records()]
        self._pub_event.publish(msg)
        self.get_logger().info(f"[event {EventLevel(level).name}] {text}")

    def emit_info(self, text: str) -> None:
        """INFO 이벤트를 낸다 (트리가 부른다)."""
        self.emit(EventLevel.INFO, text)

    def _publish_prompt(self, spec: prompt.PromptSpec | None) -> None:
        """/task/prompt 로 버튼 창을 열거나 닫는다."""
        if spec is None:
            return
        msg = OperatorPrompt()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.active = spec.active
        msg.prompt_id = spec.prompt_id
        msg.code = int(spec.code)
        msg.case_id = spec.case_id
        msg.text = spec.text
        msg.allowed = list(spec.allowed)
        msg.need_area_clear_check = spec.need_area_clear_check
        self._pub_prompt.publish(msg)

    def _slot_msg(self, rec: SlotRecord) -> SlotStock:
        """재고 한 줄을 SlotStock 메시지로 바꾼다."""
        msg = SlotStock()
        msg.slot_id = rec.slot_id
        msg.item_code = rec.item_code
        msg.count = int(rec.count)
        msg.capacity = int(rec.capacity)
        msg.level = int(rec.level)
        msg.top_height = float(rec.top_height_m)
        msg.item_matches = rec.item_matches
        msg.detected_item = rec.detected_item
        msg.offset_mm = float(rec.offset_mm)
        msg.tilted = rec.tilted
        msg.measured_at = self._stamp(rec.measured_at)
        msg.source = rec.source
        return msg

    def publish_inventory(self, full_scan: bool = False) -> None:
        """/inventory/state 를 발행한다. 바뀐 자리가 하나여도 전체 자리를 싣는다 (D10 7.3).

        [인자] full_scan: 재고파악 모드로 모든 자리를 이번에 실제로 잰 값이면 true
        """
        msg = InventoryState()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.slots = [self._slot_msg(r) for r in self.inventory.records()]
        msg.full_scan = full_scan
        msg.stray_blocks = list(self._stray_blocks)
        self._pub_inventory.publish(msg)

    def _publish_report(self) -> None:
        """/task/order_report 로 보고서 한 건을 낸다 (08 기록, FR-601)."""
        data = build_report(self.bb.order, self.now())
        msg = OrderReport()
        msg.order_id = data.order_id
        msg.box_type = data.box_type
        msg.items = [OrderItem(hole_index=i, item_code=c) for i, c in data.items]
        msg.result = int(data.result)
        msg.skipped_holes = data.skipped_holes
        msg.manual_holes = data.manual_holes
        msg.started_at = self._stamp(data.started_at)
        msg.finished_at = self._stamp(data.finished_at)
        for a in data.attempts:
            rec = AttemptRecordMsg()
            rec.stamp = self._stamp(a.stamp)
            rec.hole_index = a.hole_index
            rec.item_code = a.item_code
            rec.attempt = a.attempt
            rec.stage = a.stage
            rec.code = int(a.code)
            rec.case_id = a.case_id
            rec.operator_action = a.operator_action
            msg.attempts.append(rec)
        self._pub_report.publish(msg)
        self.get_logger().info(f"보고서 발행: {data.order_id} 결과 {int(data.result)}")

    # ==================== 재고 (트리가 부른다) ====================
    def _apply_notices(self, notices: list[StockNotice]) -> None:
        """재고 표가 돌려준 알림을 이벤트로 내고 재고를 발행한다 (D10 7.4)."""
        for n in notices:
            self.emit(n.level, n.text, popup=n.popup, with_stock=True)
        self.publish_inventory()

    def observe_slot(self, slot_id: str, count: int, top_height_m: float) -> None:
        """집으러 가며 관찰한 개수(count_estimate)로 그 자리 재고를 고친다 (source "pick")."""
        self._apply_notices(
            self.inventory.observe(
                slot_id,
                count=count,
                top_height_m=top_height_m,
                source=codes.SOURCE_PICK,
                now=self.now(),
            )
        )

    def minus_one(self, slot_id: str, count_after: int | None, top_height_m: float) -> None:
        """재관찰을 통과했을 때 재고를 하나 줄인다 (source "pick_minus_one", FR-202).

        [인자] count_after: 재관찰에서 A가 센 개수 (얻지 못했으면 None). 이전 개수가
               UNKNOWN 일 때만 쓴다 (D10 7.3)
        """
        self._apply_notices(
            self.inventory.minus_one(
                slot_id, count_after=count_after, top_height_m=top_height_m, now=self.now()
            )
        )

    def apply_scan(self, slots: Any, stray_blocks: Any) -> None:
        """EstimateStock 결과를 재고 표에 합친다 (D10 7.5).

        [인자] slots: SlotStock[] (A는 개수와 EMPTY·UNKNOWN만 정한다. 경고 단계는 C가 계산)
               stray_blocks: 자리 밖 블록의 Pose[]. 로봇은 치우지 않고 관리자가 치운다 (제안)
        """
        now = self.now()
        notices: list[StockNotice] = []
        for s in slots:
            if s.slot_id not in self.cfg.slots:
                continue
            if s.level == StockLevel.UNKNOWN:
                self.inventory.mark_unknown(s.slot_id, now=now)  # 가려졌거나 판정이 애매함
                continue
            if not s.item_matches:
                self.inventory.mark_unknown(s.slot_id, now=now, detected_item=s.detected_item)
                self.emit(
                    EventLevel.WARN,
                    f"자리 {s.slot_id}에 다른 품목({s.detected_item})이 있습니다",
                )
                continue
            notices += self.inventory.observe(
                s.slot_id,
                count=s.count,
                top_height_m=s.top_height,
                source=codes.SOURCE_SCAN,
                now=now,
                tilted=s.tilted,
                offset_mm=s.offset_mm,
            )
            if abs(s.offset_mm) / 1000.0 > self.cfg.task.stock_offset_warn_m:
                self.emit(
                    EventLevel.WARN,
                    f"자리 {s.slot_id}의 블록이 자리 경계를 {s.offset_mm:.0f} mm 벗어나 있습니다",
                )
        self._stray_blocks = list(stray_blocks)
        if self._stray_blocks:
            self.emit(EventLevel.WARN, f"자리 밖에 블록 {len(self._stray_blocks)}개가 있습니다")
        self._apply_notices(notices)

    # ==================== 서비스 콜백 (D가 호출) ====================
    def _on_submit_order(self, request: Any, response: Any) -> Any:
        """/order/submit: 01~03을 이 콜백 안에서 끝낸다 (D10 3.1).

        [호출] 대시보드의 [주문 넣기]. 로봇은 여기서 움직이지 않는다.
        [반환] code: 0 OK / 401 / 402 / 403
        """
        if self.cfg.task.demo_mode:
            return self._submit_demo_order(request, response)
        items = [(int(i.hole_index), i.item_code) for i in request.items]
        check = validate_order(
            cell_is_idle=self.machine.is_idle(),
            box_type=request.box_type,
            items=items,
            cfg=self.cfg,
            last_counts=self.inventory.last_counts(),
        )
        response.code = int(check.code)
        response.reason = check.reason
        if check.code != ResultCode.OK:
            # 거부한 주문도 WARN 이벤트로 남겨 기록 화면에서 볼 수 있게 한다 (제안, FR-102)
            self.emit(EventLevel.WARN, f"주문 거부: {check.reason}", code=check.code)
            return response

        order = OrderContext(
            order_id=self._next_order_id(),
            box_type=request.box_type,
            holes=check.holes,
            started_at=self.now(),
        )
        self.bb.order = order
        self.bb.job = None
        self.bb.data.clear()
        response.order_id = order.order_id
        self._go(Event.ORDER_ACCEPTED)  # 전이 5: phase 4부터. 상자는 phase 5 처음에 꺼낸다
        self.emit_info(f"주문 {order.order_id} 수락 ({order.box_type}, 구멍 {len(order.holes)}개)")
        for text in check.warnings:
            self.emit(EventLevel.WARN, text)
        self._start(STAGE_PLAN, trees.build_plan_tree(self))
        return response

    def _submit_demo_order(self, request: Any, response: Any) -> Any:
        """시연 모드의 /order/submit (12-02 박봉현, 문서 밖 추가).

        [순서] 1) 셀이 IDLE 인지만 본다. 주문 내용(세트, 품목)은 기록만 하고 검사하지 않는다
               2) task.yaml demo_sequence 로 구멍 작업을 만든다. rank 는 순서표 순서다
               3) 04 순서 계획(CheckReach)·재고 전체 보기를 건너뛴다. demo_box_pick 이면 상자를
                  고정 자세로 꺼내 지그에 놓고, 아니면 바로 첫 구멍을 시작한다
        [반환] code: 0 OK / 403 BUSY
        """
        task = self.cfg.task
        if not self.machine.is_idle():
            response.code = int(ResultCode.BUSY)
            response.reason = "지금은 작업 중이라 주문을 받을 수 없습니다"
            self.emit(EventLevel.WARN, f"주문 거부: {response.reason}", code=ResultCode.BUSY)
            return response
        box = self.cfg.boxes[task.demo_box_type]
        sizes = {hole.hole_index: hole.hole_size for hole in box.holes}
        holes: list[HoleJob] = []
        for rank, (slot_id, hole_index) in enumerate(task.demo_sequence):
            product = self.cfg.product_in_slot(slot_id)  # check_config 가 있는지 확인했다
            holes.append(
                HoleJob(
                    hole_index=hole_index,
                    hole_size=sizes[hole_index],
                    item_code=product.item_code,
                    slot_id=slot_id,
                    rank=rank,
                )
            )
        order = OrderContext(
            order_id=self._next_order_id(),
            box_type=task.demo_box_type,
            holes=sorted(holes, key=lambda job: job.hole_index),  # 목록은 hole_index 순서
            started_at=self.now(),
        )
        self.bb.order = order
        self.bb.job = None
        self.bb.data.clear()
        response.code = int(ResultCode.OK)
        response.reason = ""
        response.order_id = order.order_id
        self._go(Event.ORDER_ACCEPTED)  # 전이 5
        asked = ", ".join(f"{i.hole_index}:{i.item_code}" for i in request.items)
        self.emit_info(
            f"주문 {order.order_id} 수락 [시연 모드] 받은 주문({request.box_type}: {asked or '-'}) 대신 "
            f"고정 순서 {len(holes)}개를 끼웁니다"
        )
        order.phase = 5  # 04 순서 계획·재고 전체 보기를 건너뛴다
        if task.demo_box_pick:
            self._start_demo_box_pick()  # 상자를 고정 자세로 꺼내 지그에 놓은 뒤 첫 구멍
        else:
            self._next_hole()  # 상자는 사람이 지그에 미리 둔다
        return response

    def _on_operator_command(self, request: Any, response: Any) -> Any:
        """/operator/command: 관리자 버튼을 받는다 (D10 6.2).

        [!] 로봇 동작은 이 콜백 안에서 하지 않는다. 버튼을 적어 두고 다음 tick 에서 처리한다.
        [반환] code: 0 OK / 404 NOT_ALLOWED_NOW
        """
        robot = self.robot
        code, reason = self.prompts.check_command(
            prompt_id=request.prompt_id,
            command=request.command,
            area_clear_confirmed=request.area_clear_confirmed,
            robot_fault=bool(robot and robot.fault),
            robot_estop=bool(robot and robot.estop),
        )
        response.code = code
        response.reason = reason
        if code != ResultCode.OK:
            return response
        self._publish_prompt(self.prompts.close())  # 창을 닫는다. 다른 화면의 늦은 클릭은 거부된다
        self._pending_command = request.command
        # 누른 버튼은 정지를 일으킨 시도의 기록에 적는다 (D10 6.2). 적는 버튼은 RETRY, NEXT,
        # ABORT, MANUAL_DONE 넷이다 (D07 5.2). RESET 과 RESTOCK_DONE 은 적지 않는다.
        if self._halt_record is not None and request.command in RECORDED_COMMANDS:
            self._halt_record.operator_action = request.command
        self.emit_info(f"관리자 {request.command} ({request.prompt_id})")
        return response

    def _on_request_scan(self, request: Any, response: Any) -> Any:
        """/inventory/request_scan: 재고 파악 버튼 (SC-03, FR-205).

        [반환] code: 0 OK(스캔 시작) / 403 BUSY / 404 NOT_ALLOWED_NOW
        """
        robot = self.robot
        if not self.machine.is_idle():
            response.code = int(ResultCode.BUSY)
            response.reason = "주문 처리 중이거나 보충 대기 중에는 재고파악을 할 수 없습니다"
        elif not request.area_clear_confirmed:
            response.code = int(ResultCode.NOT_ALLOWED_NOW)
            response.reason = "'작업 영역에 사람 없음'을 체크한 뒤 눌러 주세요"
        elif robot is None or robot.fault or robot.estop or not robot.connected:
            response.code = int(ResultCode.NOT_ALLOWED_NOW)
            response.reason = "로봇이 연결되지 않았거나 오류 상태입니다"
        else:
            response.code = int(ResultCode.OK)
            self._go(Event.SCAN_REQUESTED)  # 전이 6
            self._start_scan(list(request.slot_ids))
        return response

    def _next_order_id(self) -> str:
        """주문 번호를 발급한다. 예: "ORD-0007" (D10 3.1, 제안).

        마지막 번호를 파일에 적어 두어, 노드를 다시 켜도 번호가 겹치지 않게 한다.
        """
        path = self.cfg.task.state_file
        last = 0
        try:
            with open(path, encoding="utf-8") as f:
                last = int(json.load(f).get("last_order_no", 0))
        except (OSError, ValueError):
            pass  # 파일이 없거나 깨졌으면 1번부터 다시 센다
        number = last + 1
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"last_order_no": number}, f)
        return f"ORD-{number:04d}"

    # ==================== tick ====================
    def _on_robot_status(self, msg: RobotStatus) -> None:
        """[호출] /robot/status 를 받을 때마다 (B가 10 Hz). 값만 보관하고 판단은 tick 이 한다."""
        self.robot = msg
        self._robot_seen_at = self.now()
        if not msg.soft_estop:
            self._await_unlock = False  # 잠금이 풀린 것을 B가 알려 왔다

    def _on_tick(self) -> None:
        """[호출] tick 타이머 (기본 10 Hz).

        [순서] 1) 로봇 상태 감시 → 2) 시작 조건 → 3) RESET 응답 → 4) 버튼
               (→ GetGripState 로 든 상태 확인) → 5) 트리 tick
        """
        now = self.now()
        # 1) 매 tick 로봇 상태를 본다. 문제가 있으면 호출 결과를 기다리지 않고 정지한다.
        #    (로봇 오류만은 진행 중 액션의 결과를 한 tick 까지 기다린다: _halt_on_robot_fault)
        if self._watch_robot(now):
            return
        # 2) 전이 1: 모든 노드가 뜨고 로봇이 연결되면 자가 점검을 시작한다
        if self.machine.state == BOOT:
            if self._ready_to_start():
                self._go(Event.STARTUP_READY)
                self._start_self_check()
            return
        # 3) /motion/reset_stop 응답
        if self._reset_future is not None:
            if self._reset_future.done():
                self._on_reset_done()
            elif now - self._reset_asked_at > self.cfg.task.timeouts.vision_s:
                # 응답이 시간 안에 오지 않았다. 창이 닫힌 채 남지 않도록 실패로 보고 RESET 창을
                # 다시 연다 (D10 6.3. 기다리는 시간은 짧은 서비스의 제한을 쓴다, 제안)
                self._reset_future.cancel()
                self._reset_future = None
                self.get_logger().warn("/motion/reset_stop 응답이 없어 정지를 해제하지 못했습니다")
                self._open_halt_prompt(prompt.SIT_SOFT_ESTOP)
        # 4) 콜백이 받아 둔 버튼. 든 블록을 따지는 버튼이면 먼저 GetGripState 를 부른다
        if self._pending_command:
            command, self._pending_command = self._pending_command, ""
            self._begin_command(command, now)
        # 4-1) 그 GetGripState 의 응답이 왔으면 든 상태를 맞춘 뒤 버튼을 처리한다
        if self._grip_future is not None:
            self._finish_grip_check(now)
        # 5) 트리 tick
        if self._tree is not None:
            scanning = self._stage in (STAGE_SCAN_OVERVIEW, STAGE_SCAN_SLOTS)
            if scanning and now - self._scan_started_at > self.cfg.task.timeouts.scan_s:
                self._halt(ResultCode.NODE_TIMEOUT)  # 재고 스캔 전체 시간 제한
                return
            self._tree.tick()
            status = self._tree.root.status
            if status in (Status.SUCCESS, Status.FAILURE):
                self._failed_index = self._first_failed_child(self._tree.root)
                stage, self._tree, self._stage = self._stage, None, STAGE_NONE
                self._on_tree_done(stage, status == Status.SUCCESS)
        if self._state_key() != self._last_state_key:
            self.publish_state()

    def _ready_to_start(self) -> bool:
        """전이 1의 조건: 로봇이 연결되고 A·B(·W)의 서비스와 액션이 모두 떠 있는지."""
        if self.robot is None or not self.robot.connected:
            return False
        clients = [
            self.cl_check_calibration,
            self.cl_detect_block,
            self.cl_estimate_stock,
            self.cl_locate_box,
            self.cl_inspect_box,
            self.cl_check_reach,
            self.cl_get_grip_state,
            self.cl_reset_stop,
        ]
        if self.cfg.task.use_webcam:
            clients.append(self.cl_check_held_block)
        actions = [self.ac_go_pose, self.ac_pick, self.ac_place]
        # all(...): 모두 True 일 때만 True
        return all(c.service_is_ready() for c in clients) and all(
            a.server_is_ready() for a in actions
        )

    def _watch_robot(self, now: float) -> bool:
        """로봇 상태를 보고 필요하면 정지한다.

        [반환] 이번 tick 을 여기서 끝내면 True (정지했거나, 로봇 오류 뒤 액션 결과를 기다리는 중)
        [순서] 1) 연결 끊김 시각을 갱신한다
               2) 로봇이 움직이는 상태(RUNNING, SCANNING_INVENTORY, 주문 완료 뒤 HOME 으로
                  돌아가는 DONE)와 보충 대기(WAITING_RESTOCK): 화면 E-STOP, 로봇 오류, 연결
                  끊김이면 정지한다
               3) 정지 창이 열려 있는 동안(WAITING_OPERATOR) 화면 E-STOP 이 걸리면 창을 정지 해제
                  하나로 바꾼다
               4) 202·207 뒤 로봇 오류가 풀리면 버튼이 있는 창을 다시 연다
        [근거] D10 2.3, D06 전이 7·16, D07 6.3, D06 8절 5번 (연결 끊김 1초는 제안)
        """
        robot = self.robot
        if robot is None:
            return False
        # 메시지가 끊긴 것도 연결 끊김으로 본다
        stale = now - self._robot_seen_at > self.cfg.task.robot_disconnect_timeout_s
        if robot.connected and not stale:
            self._disconnected_since = None
        elif self._disconnected_since is None:
            self._disconnected_since = now

        # DONE 도 본다: 보고서를 낸 뒤 HOME 으로 돌아가는 동안 로봇이 움직인다.
        # WAITING_RESTOCK 도 본다: HOME 으로 물러나는 중이거나, 관리자가 자리를 채우는 동안
        # 화면 E-STOP 을 누를 수 있다 (제안. D07 6.3 "어느 화면에서든")
        if self.machine.state in (S.RUNNING, S.SCANNING_INVENTORY, S.DONE, S.WAITING_RESTOCK):
            if robot.soft_estop:
                self._halt(ResultCode.SOFT_ESTOP)  # 전이 16 (X4)
                return True
            if robot.estop or robot.fault:
                return self._halt_on_robot_fault()  # 전이 7 (X2, 또는 액션이 돌려준 202 등)
            self._fault_waited = False
            lost_for = 0.0 if self._disconnected_since is None else now - self._disconnected_since
            if lost_for > self.cfg.task.robot_disconnect_timeout_s:
                self._halt(ResultCode.NODE_TIMEOUT)  # 전이 7 (X1)
                return True

        current = self.prompts.current
        # 정지 창이 열려 있는 동안 화면 E-STOP 이 걸렸다: 버튼은 정지 해제 하나만 둔다 (D07 6.3).
        # 창이 닫혀 있으면(버튼을 처리하는 중) 여기서 다루지 않는다. 그 버튼으로 RUNNING 이 되면
        # 위의 감시가 다음 tick 에 210으로 정지한다.
        if (
            self.machine.state == S.WAITING_OPERATOR
            and robot.soft_estop
            and not self._await_unlock
            and current is not None
            and current.situation != prompt.SIT_SOFT_ESTOP
        ):
            self._lock_halt_window()
            return False
        # 202·207 뒤 로봇 오류가 풀리면 버튼이 있는 일반 창을 다시 연다 (D10 6.1)
        if (
            current is not None
            and current.situation == prompt.SIT_ROBOT_FAULT
            and not (robot.estop or robot.fault)
        ):
            self._open_halt_prompt(self._normal_situation())
        return False

    def _lock_halt_window(self) -> None:
        """정지 창이 열려 있는 동안 화면 E-STOP 이 걸렸을 때: 그 창을 정지 해제 하나로 바꾼다.

        [호출] _watch_robot — WAITING_OPERATOR 에서 RobotStatus.soft_estop 이 켜졌고, 열린 창이
               정지 해제 창이 아닐 때 (일반 정지 창, 로봇 오류 창, 정지 해제 뒤 다시 연 창)
        [순서] 1) 정지 해제(RESET) 하나인 창을 새 번호로 연다. 앞 창의 버튼은 404로 거부된다
               2) HALT 이벤트를 낸다 (210, X4)
        [근거] D07 6.3 "soft_estop이 true가 되면 … 버튼 창에는 RESET만 둡니다" (11/19 확정),
               D06 3.1 WAITING_OPERATOR "화면 E-STOP 뒤에는 정지 해제(RESET)만"
        [주의] 상태는 이미 WAITING_OPERATOR 라 전이는 없다. 로봇도 멈춰 있어 취소할 액션이 없다.
               처음 정지의 원인과 다시 시작할 단계(_halt_code, _halt_step, _halt_stage,
               _halt_info, _halt_record)는 그대로 둔다. 그래서 정지 해제 뒤의 창은 처음 정지의
               원인을 다시 보이고, 버튼은 처음 정지 기준으로 처리한다. 기록(AttemptRecord)도
               새로 남기지 않는다 (제안. 명세는 해제 뒤 창의 버튼만 정했다).
        """
        code = int(ResultCode.SOFT_ESTOP)
        text = self._open_halt_prompt(prompt.SIT_SOFT_ESTOP)
        self._state_text = text.line
        self.emit(EventLevel.HALT, text.line, code=code, case_id=policy.case_id_for(code))
        self.publish_state()

    def _halt_on_robot_fault(self) -> bool:
        """로봇 오류나 물리 비상정지를 봤을 때 어느 코드로 정지할지 정하고 정지한다.

        [호출] _watch_robot — 주문·재고파악 중 RobotStatus 의 fault 나 estop 이 켜졌을 때
        [반환] 이번 tick 을 여기서 끝내면 True. False 면 _on_tick 이 트리를 tick 한다
        [순서] 1) 진행 중 액션의 결과가 이미 2xx 로 와 있으면 여기서 정지하지 않는다.
                  이번 tick 의 트리가 그 결과를 읽어 그 코드로 정지한다. B가 액션을 202(보호
                  정지)로 끝내며 fault 를 켠 경우이고, 단계에 따라 사례가 P7·I2 로 남는다
               2) 액션이 진행 중인데 결과가 아직 없으면 한 tick 기다린다 (오류 깃발이 결과보다
                  먼저 온 경우). 기다리는 동안 트리는 tick 하지 않아 새 요청이 나가지 않는다
               3) 그 밖에는 207 ROBOT_FAULT 로 정지한다 (액션이 없음, 기다려도 결과가 없음,
                  결과가 성공이나 1xx 임)
        [주의] 207로 정지하면 _halt 가 트리를 멈추며 진행 중 액션에 취소를 요청한다. (제안)
        """
        tip = self._tree.root.tip() if self._tree is not None else None
        action = tip if isinstance(tip, ActionCall) else None  # isinstance: 그 종류의 객체인지 본다
        code = action.arrived_code() if action is not None else None
        # 1) 액션이 이미 2xx 로 끝나 있다
        if code is not None and codes.code_group(code) == 2:
            self._fault_waited = False
            return False
        # 2) 결과를 한 tick 기다린다 (한 번만)
        if action is not None and code is None and not self._fault_waited:
            self._fault_waited = True
            return True
        # 3) 로봇 오류로 정지한다
        self._fault_waited = False
        self._halt(ResultCode.ROBOT_FAULT)
        return True

    # ==================== 트리 시작과 끝 ====================
    def _start(self, stage: str, root: Any) -> None:
        """트리 하나를 새로 돌리기 시작한다. 돌던 트리가 있으면 멈추고 시작한다.

        [인자] stage: 트리의 종류 (STAGE_*), root: 트리의 뿌리
        [주의] B는 한 번에 액션 하나만 받는다 (D09 2.3). 돌던 트리를 그대로 덮어쓰면 앞의
               Goal 은 취소되지 않고 새 Goal 은 거부되어 208이 된다. 그래서 멈추며 취소를
               요청한다 (ActionCall.terminate).
               주문이 끝난 뒤의 HOME 이동은 DONE 안에서 하므로, 그동안에는 새 주문과
               재고파악이 403으로 거부되어 여기로 오지 않는다.
        """
        if self._tree is not None:
            self._tree.root.stop(Status.INVALID)
        self._stage = stage
        self._tree = py_trees.trees.BehaviourTree(root)

    def _start_self_check(self) -> None:
        """00 자가 점검을 시작한다 (전이 1 뒤, 또는 점검 실패 뒤 RETRY)."""
        self._phase = 0
        self._state_text = "자가 점검 중"
        self._start(STAGE_SELF_CHECK, trees.build_self_check_tree(self))

    def _start_scan(self, slot_ids: list[str], full: bool | None = None) -> None:
        """재고파악을 시작한다.

        [인자] slot_ids: 비우면 전체(전체 관찰 → UNKNOWN 자리만 다시 관찰),
               있으면 그 자리만 SLOT_VIEW 로 본다 (화면의 [다시 보기], D11 7.2)
               full: 이 재고파악이 모든 자리를 실제로 재는 것인지. None 이면 slot_ids 가
                     비었을 때만 True 다. 전체 재고파악이 멈췄다가 못 본 자리만 이어 볼 때는
                     부르는 쪽이 True 를 넘긴다
        [주의] full 은 끝날 때 발행하는 InventoryState.full_scan 이 된다.
        """
        self._scan_started_at = self.now()
        self._state_text = "재고파악 중"
        self._scan_full = (not slot_ids) if full is None else (full or not slot_ids)
        if slot_ids:
            tree = trees.build_scan_slots_tree(self, slot_ids, full_scan=self._scan_full)
            self._start(STAGE_SCAN_SLOTS, tree)
        else:
            self._start(STAGE_SCAN_OVERVIEW, trees.build_scan_overview_tree(self))

    def _on_tree_done(self, stage: str, ok: bool) -> None:
        """트리가 끝났을 때 다음에 할 일을 고른다.

        [인자] stage: 끝난 트리의 종류, ok: 성공했는지 (실패 코드는 블랙보드 last_code)
        """
        code = int(self.bb.last_code)
        if stage == STAGE_SELF_CHECK:
            if ok:
                self._go(Event.SELF_CHECK_PASSED)  # 전이 2: 시작 재고파악으로
                self._start_scan([])
            else:
                self._halt(code, stage)  # 전이 3
        elif stage == STAGE_SCAN_OVERVIEW:
            if ok:
                # UNKNOWN 인 자리만 SLOT_VIEW 로 다시 본다 (D10 7.5의 2번)
                unknown = self.inventory.unknown_slots()
                tree = trees.build_scan_slots_tree(self, unknown, full_scan=self._scan_full)
                self._start(STAGE_SCAN_SLOTS, tree)
            else:
                self._halt(code, stage)
        elif stage == STAGE_SCAN_SLOTS:
            if ok:
                for slot_id in self.inventory.unknown_slots():
                    self.emit(EventLevel.WARN, f"자리 {slot_id}는 다시 봐도 개수를 알 수 없습니다")
                self._state_text = ""
                self._go(Event.SCAN_FINISHED)  # 전이 4
            else:
                self._halt(code, stage)
        elif stage == STAGE_PLAN:
            if ok:
                self._start_box_pick()  # phase 5 처음: 상자 꺼내기 (D10 3.3)
            else:
                self._halt(code, stage)  # 208 도달 불가
        elif stage == STAGE_BOX_PICK:
            if ok and self.cfg.task.demo_mode:
                self._record_box_pick(ResultCode.OK, "")
                self.emit_info(f"[시연 모드] {self.bb.order.box_type} 상자를 지그에 놓았습니다")
                self._next_hole()  # 시연 모드: 재고 전체 보기 없이 첫 구멍 (S2→8)
            elif ok:
                self._record_box_pick(ResultCode.OK, "")
                self._start_overview()
            else:
                self._halt(code, stage)  # 204 (K1~K3, T6), 202, 207, 208
        elif stage == STAGE_OVERVIEW:
            if ok:
                self._next_hole()
            else:
                self._halt(code, stage)
        elif stage == STAGE_HOLE:
            self._on_hole_done(ok, code)
        elif stage == STAGE_MANUAL_CHECK:
            self._on_manual_check_done(ok, code)
        elif stage == STAGE_INSPECT:
            self._on_inspect_done(ok, code)
        elif stage == STAGE_CLEAR_EXTRA:
            if ok:
                self.emit_info("포장 위 남는 블록을 NG 트레이로 옮겼습니다")
                self._repair_holes(self._recovery_holes)  # 이어서 구멍을 고치고 다시 검사한다
            else:
                # 06 정지로 다룬다 (_halt 가 단계를 바꾼다)
                self._halt(code, stage, "포장 위 남는 블록을 NG 트레이로 옮기던 중")
        elif stage == STAGE_FINISH:
            if ok:
                self._order_at_home()  # 전이 15: HOME 에 닿았으니 DONE 에서 IDLE 로
            else:
                self._halt(code, stage)  # HOME 이동 실패: 재시도 하나인 창을 연다 (제안)
        elif stage == STAGE_RESUME:
            then, self._then = self._then, None
            if not ok:
                # SAFE_LIFT 가 실패하면 다시 버튼 창을 연다. 관리자가 티칭 펜던트로
                # 로봇을 옮긴 뒤 RETRY 를 누른다 (D10 6.4). 재개 동작 중의 정지임을 알려,
                # 멈춘 단계(_halt_stage)와 처음 정지의 원인을 _halt 가 그대로 두게 한다
                self._halt(code, STAGE_RESUME)
            elif then is not None:
                then()
        elif stage == STAGE_HOME:
            after, self._after_home = self._after_home, None
            if not ok:
                # 보충 대기의 HOME 이동이 실패했다. 로봇이 HOME 이 아닌 곳에 멈춰 있으므로
                # 정지 창을 연다 (제안). 그동안 받아 둔 버튼(after)은 버린다. 어느 창이
                # 열리는지는 지금 상태가 정한다 (_halt): 보충 대기면 재시도·주문 중단,
                # 보충 완료를 받은 뒤(RUNNING)면 구멍 작업의 정지 창, 주문 중단을 받은 뒤
                # (ABORTED)면 주문 중단 하나
                self._halt(code, STAGE_HOME)
            elif after is not None:
                after()  # 보충 대기 중 받은 버튼의 처리를 이어 간다

    # ==================== 05 처음: 상자 꺼내기와 전체 보기 ====================
    def _start_box_pick(self, start_step: str = STEP_BOX_LOCATE) -> None:
        """상자 꺼내기를 시작한다 (phase 5 처음, 주문마다 한 번. D10 3.3 BoxPickTree).

        [호출] 04 순서 계획이 끝났을 때, 상자 꺼내기에서 멈춘 뒤의 RETRY
        [인자] start_step: STEP_BOX_LOCATE 면 처음부터, STEP_BOX_PLACE 면 지그의 상자 확인부터
        [주의] 이 단계 동안 TaskState.current_hole 은 -1 이다 (D07 5.2).
        """
        order = self.bb.order
        order.phase = 5
        self.bb.job = None
        self.bb.data.pop("box_case", None)
        self._state_text = f"{order.box_type} 상자를 꺼내 지그에 놓는 중"
        self._start(STAGE_BOX_PICK, trees.build_box_pick_tree(self, start_step))

    def _start_demo_box_pick(self, start_step: str = STEP_BOX_PICK) -> None:
        """시연 모드의 상자 꺼내기를 시작한다 (12-02 박봉현, 문서 밖 추가).

        [호출] 시연 주문을 받았을 때 (task.yaml demo_box_pick: true), 상자 꺼내기에서 멈춘 뒤의 RETRY
        [인자] start_step: STEP_BOX_PICK 이면 꺼내기부터, STEP_BOX_PLACE 면 지그에 놓기부터
        [주의] 단계 이름은 원래 상자 꺼내기와 같은 STAGE_BOX_PICK 이다 (기록·화면이 같게 보인다).
               정지 창은 SIT_DEMO_BOX_HALT (재시도, 확인 후 계속, 주문 중단) 이다.
        """
        order = self.bb.order
        order.phase = 5
        self.bb.job = None
        self.bb.data.pop("box_case", None)
        self._state_text = f"[시연 모드] {order.box_type} 상자를 꺼내 지그에 놓는 중"
        self._start(STAGE_BOX_PICK, trees.build_demo_box_tree(self, start_step))

    def _start_overview(self) -> None:
        """주문마다 한 번 하는 재고 전체 보기를 시작한다 (D10 3.3 Overview, 7.5).

        [호출] 상자 꺼내기가 끝났을 때, 전체 보기에서 멈춘 뒤의 RETRY
        """
        self.bb.order.phase = 5
        self.bb.job = None
        self._state_text = "재고 전체 보기"
        self._start(STAGE_OVERVIEW, trees.build_order_overview_tree(self))

    def _record_box_pick(self, code: int, case_id: str) -> AttemptRecord:
        """상자 꺼내기의 기록 하나를 남긴다 (D10 8.1, D07 5.2).

        [호출] 상자 꺼내기가 끝났을 때(code 0), 상자 꺼내기에서 정지했을 때(그 코드)
        [반환] 남긴 기록. 정지했을 때 관리자 버튼을 여기에 적는다
        [주의] hole_index 는 -1, stage 는 box_pick, attempt 는 1 이다 (상자 꺼내기는
               재시도하지 않는다). item_code 에는 상자 종류를 적는다 (제안).
        """
        order = self.bb.order
        record = AttemptRecord(
            stamp=self.now(),
            hole_index=-1,
            item_code=order.box_type,
            attempt=1,
            stage=STAGE_BOX_PICK_RECORD,
            code=int(code),
            case_id=case_id,
        )
        order.attempts.append(record)
        return record

    # ==================== 05 구멍 작업 ====================
    def _next_hole(self) -> None:
        """다음 구멍을 시작한다. 남은 구멍이 없으면 06 품질검사로 간다.

        [호출] 05에서 구멍 하나가 끝났을 때, 07 복구에서 구멍 하나를 고쳤을 때
        [순서] 1) 끝나지 않은 구멍을 끼우는 차례(rank)대로 본다. rank 는 크기가 작은 것부터다
                  (12-01 시나리오 변경, planner.plan_order)
               2) 07 복구 대상(repair_code 가 있음)이면 그 코드의 복구 방법으로 시작한다
               3) 아니면 자리 관찰부터 시작한다
        """
        jobs = remaining_jobs(self.bb.order.holes)
        if not jobs:
            if self.cfg.task.demo_mode:
                self._finish_order()  # 시연 모드: 06 품질검사 없이 바로 08 (보고서, HOME)
            else:
                self._start_inspect()
            return
        job = jobs[0]
        rule = policy.repair_rule(job.repair_code) if job.repair_code else None
        job.repair_code = 0  # 고치기 시작했다. 이 뒤의 재시도는 실패 코드가 정한다
        if rule is not None:
            self._start_hole(job, rule.restart_step, rule.pre_actions)  # 07 복구
        else:
            self._start_hole(job, STEP_OBSERVE_SLOT)

    def _start_hole(
        self, job: HoleJob, start_step: str, pre_actions: tuple[str, ...] = (), count: bool = True
    ) -> None:
        """구멍 트리를 start_step 부터 돌린다.

        [인자] count: 시도 수를 1 늘릴지. 세지 않는 경우: 보충 완료 뒤 이어 갈 때 (3xx는
                      세지 않는다), 그리고 RETRY 뒤 확인만 다시 할 때
                      (policy.resume_counts_attempt)
        """
        job.status = HOLE_ACTIVE
        if count:
            job.attempt += 1
        self.bb.job = job
        self.bb.last_verdict = None
        self._pre_count = len(pre_actions)
        product = self.cfg.products[job.item_code]
        self._state_text = f"구멍 {job.hole_index} ({product.label}) · 시도 {job.attempt}"
        self.get_logger().info(
            f"구멍 {job.hole_index} 시작: {job.item_code} ← 자리 {job.slot_id}, "
            f"단계 {start_step}, 시도 {job.attempt}/{policy.attempt_limit(job, self.cfg.task)}"
        )
        if self.cfg.task.demo_mode:
            # 시연 모드: 고정 자세 Pick → Place 만 (비전 단계 없음). 재시도 단계는 그대로 넘긴다
            tree = trees.build_demo_hole_tree(self, job, start_step, pre_actions)
        else:
            tree = trees.build_hole_tree(self, job, start_step, pre_actions)
        self._start(STAGE_HOLE, tree)

    def _record_attempt(self, job: HoleJob, step: str, code: int, case_id: str) -> AttemptRecord:
        """시도 하나가 끝날 때 기록을 더한다 (D10 8.1).

        [반환] 더한 기록. 이 시도로 정지했다면 관리자 버튼을 여기에 적는다
        """
        record = AttemptRecord(
            stamp=self.now(),
            hole_index=job.hole_index,
            item_code=job.item_code,
            attempt=job.attempt,
            stage=stage_for(step) if step else "",
            code=int(code),
            case_id=case_id,
        )
        self.bb.order.attempts.append(record)
        return record

    def _on_hole_done(self, ok: bool, code: int) -> None:
        """구멍 트리가 끝났을 때: 성공이면 다음 구멍, 실패면 policy 에 물어본다."""
        job, step = self.bb.job, self.bb.step
        if ok:
            self._record_attempt(job, step, ResultCode.OK, "")
            job.status = HOLE_DONE
            self.emit_info(f"구멍 {job.hole_index} 완료")
            self._next_hole()
            return

        case_id = policy.case_id_for(code, step, self.bb.last_verdict)
        record = self._record_attempt(job, step, code, case_id)
        # 재시도 전 동작 안에서 생긴 실패는 다시 재시도하지 않고 정지한다 (D10 5.3, 제안)
        failed_in_pre = 0 <= self._failed_index < self._pre_count
        decision = policy.decide(code, job, self.cfg.task, step)
        if failed_in_pre or decision.kind == policy.KIND_HALT:
            self._halt(code, STAGE_HOLE, record=record)
        elif decision.kind == policy.KIND_RESTOCK:
            self._wait_restock(job, code, case_id, record)
        else:  # KIND_RETRY
            self.emit(
                EventLevel.WARN,
                f"구멍 {job.hole_index}: {ResultCode(code).name}({case_id}), "
                f"재시도 {job.attempt + 1}/{policy.attempt_limit(job, self.cfg.task)}",
                code=code,
                case_id=case_id,
            )
            self._start_hole(job, decision.restart_step, decision.pre_actions)

    def _start_manual_check(self, job: HoleJob) -> None:
        """'확인 후 계속' 뒤 손으로 끼운 구멍을 로봇이 확인하기 시작한다 (D06 전이 10).

        [호출] MANUAL_DONE 을 받고 SAFE_LIFT(와 든 블록을 NG 트레이에 놓기)를 마친 뒤
        [주의] 확인이 끝날 때까지 구멍 상태는 ACTIVE 로 둔다. 합격해야 MANUAL 이 된다.
               단계 이름 manual_check 는 제안이다 (TaskState.step 에 나간다).
        """
        self.bb.job = job
        self.bb.last_verdict = None
        self._pre_count = 0
        self._state_text = f"구멍 {job.hole_index}: 손으로 끼운 블록 확인 중"
        self._start(STAGE_MANUAL_CHECK, trees.build_manual_check_tree(self, job))

    def _on_manual_check_done(self, ok: bool, code: int) -> None:
        """'확인 후 계속' 뒤 확인이 끝났을 때.

        [순서] 합격: 기록을 남기고 그 구멍을 MANUAL 로 둔 뒤 다음 구멍으로 간다.
               불합격: 기록을 남기고 버튼 창을 다시 연다 (자동 재시도 없음).
        """
        job, step = self.bb.job, self.bb.step
        if ok:
            self._record_attempt(job, step, ResultCode.OK, "")
            job.status = HOLE_MANUAL
            self.emit_info(f"구멍 {job.hole_index}: 손으로 끼운 블록 확인됨")
            self._next_hole()
            return
        case_id = policy.case_id_for(code, step, self.bb.last_verdict)
        record = self._record_attempt(job, step, code, case_id)
        self._halt(code, STAGE_HOLE, record=record)

    # @staticmethod: self 를 쓰지 않는 함수. 객체 없이도 부를 수 있다.
    @staticmethod
    def _first_failed_child(root: Any) -> int:
        """끝난 트리에서 몇 번째 자식이 실패했는지 찾는다. 없으면 -1.

        [호출] _on_tick 이 트리를 비우기 직전에 (재시도 전 동작의 실패를 가리는 데 쓴다)
        """
        for index, child in enumerate(root.children):
            if child.status == Status.FAILURE:
                return index
        return -1

    # ==================== 06 품질검사, 08 기록 ====================
    def _start_inspect(self) -> None:
        """06 품질검사를 시작한다. 검사 횟수를 1 늘린다 (D10 5.4).

        [주의] 앞선 검사의 결과를 지우고 시작한다. 이번 검사를 하지 못하고 멈췄을 때
               옛 결과로 복구를 정하지 않기 위해서다.
        """
        order = self.bb.order
        order.phase = 6
        order.kit_inspections += 1
        self.bb.job = None
        for key in ("inspect_codes", "extra_block_poses", "extra_block_flags"):
            self.bb.data.pop(key, None)
        self._state_text = f"품질검사 {order.kit_inspections}회"
        self._start(STAGE_INSPECT, trees.build_inspect_tree(self))

    def _recovery_plan(self) -> policy.RecoveryPlan:
        """마지막 06 검사 결과로 합격·07 복구·정지를 가른다 (policy.plan_recovery).

        [주의] 검사 한도는 task.yaml kit_inspections 에 관리자 RETRY 로 더 준 횟수를 더한 값이다.
        """
        order = self.bb.order
        return policy.plan_recovery(
            hole_codes=self.bb.data.get("inspect_codes", {}),
            extra_graspable=self.bb.data.get("extra_block_flags", ()),
            inspections_done=order.kit_inspections,
            inspection_limit=self.cfg.task.kit_inspections + order.extra_kit_inspections,
            recovery_attempts=self.cfg.task.recovery_attempts,
        )

    def _on_inspect_done(self, ok: bool, code: int) -> None:
        """06 품질검사 트리가 끝났을 때.

        [인자] ok: 검사를 마쳤는지 (불합격 구멍이 있어도 True), code: 못 마쳤을 때의 코드
        [순서] 1) 검사를 하지 못했으면 고치지 않고 정지
               2) 검사한 구멍마다 기록을 남기고 결과 이벤트를 낸다
               3) '확인 후 계속' 뒤의 검사면 합격·불합격에 관계없이 주문을 끝낸다
               4) 합격이면 주문을 끝내고, 아니면 07 복구 또는 정지 (policy.plan_recovery)
        """
        order = self.bb.order
        # 1) BOX_VIEW 이동 실패, 204 상자 문제(Q6) 등: 아무것도 고치지 않고 정지한다
        if not ok:
            self._halt(code, STAGE_INSPECT)
            return
        inspect_codes: dict[int, int] = self.bb.data.get("inspect_codes", {})
        # 2) 검사한 구멍마다 기록 하나 (stage inspect, attempt 는 검사 횟수) (D10 8.1)
        records: dict[int, AttemptRecord] = {}
        for hole_index, hole_code in sorted(inspect_codes.items()):
            job = order.job(hole_index)
            records[hole_index] = AttemptRecord(
                stamp=self.now(),
                hole_index=hole_index,
                item_code=job.item_code,
                attempt=order.kit_inspections,
                stage="inspect",
                code=hole_code,
                case_id=policy.case_id_for(hole_code, STEP_INSPECT, job.verdict),
            )
            order.attempts.append(records[hole_index])
        passed = sum(1 for c in inspect_codes.values() if c == ResultCode.OK)
        # 검사 영상은 BOX_VIEW 에 멈춘 동안 찍힌 것이어야 하므로, 결과 이벤트를 낸 뒤
        # 다음 이동을 시작한다 (D10 8.4).
        self.emit_info(
            f"06 검사 {order.kit_inspections}회: {len(inspect_codes)}개 중 {passed}개 합격"
        )
        plan = self._recovery_plan()
        # 3) '확인 후 계속' 뒤의 검사: 손으로 고친 구멍을 MANUAL 또는 FAILED 로 두고 끝낸다
        if self._manual_inspect:
            self._finish_after_manual(plan.passed, inspect_codes)
        # 4) 합격 / 07 복구 / 정지
        elif plan.passed:
            self._finish_order()
        elif plan.halt_code:
            self.bb.last_code = plan.halt_code
            # 창에 어느 구멍이 불합격인지 함께 보인다.
            # 사례 번호는 정지 코드를 낸 구멍의 판정으로 정한다 (108이면 Q1·Q2).
            failed = {h: c for h, c in sorted(inspect_codes.items()) if c != ResultCode.OK}
            # 정지를 일으킨 구멍의 검사 기록. 관리자 버튼을 여기에 적는다. 남는 블록(205)처럼
            # 구멍과 관계없이 멈췄으면 None 이다
            halt_record: AttemptRecord | None = None
            for hole_index, hole_code in failed.items():
                if hole_code == plan.halt_code:
                    self.bb.last_verdict = order.job(hole_index).verdict
                    halt_record = records[hole_index]
                    break
            notes = [f"구멍 {h}({c})" for h, c in failed.items()]
            extra_count = len(self.bb.data.get("extra_block_flags", ()))
            if extra_count:
                notes.append(f"포장 위 남는 블록 {extra_count}개")
            detail = "불합격: " + ", ".join(notes) + "." if notes else ""
            self._halt(plan.halt_code, STAGE_INSPECT, detail, record=halt_record)
        else:
            self._start_recovery(plan)

    def _start_recovery(self, plan: policy.RecoveryPlan) -> None:
        """07 복구를 시작한다: 남는 블록을 치우고, 불합격 구멍을 고친 뒤 다시 검사한다.

        [호출] 06 검사가 불합격이고 policy.plan_recovery 가 할 일을 돌려줬을 때
        [인자] plan: 치울 남는 블록(extras)과 고칠 구멍(holes)
        [순서] 1) 남는 블록(Q5)이 있으면 먼저 NG 트레이로 치운다 (STAGE_CLEAR_EXTRA)
               2) 불합격 구멍을 끼우는 차례(rank)대로 하나씩 고친다 (_repair_holes)
               3) 남은 구멍이 없으면 다시 검사한다 (_next_hole)
        """
        order = self.bb.order
        order.phase = 7
        todo: list[str] = []
        if plan.extras:
            todo.append(f"포장 위 남는 블록 {len(plan.extras)}개 치우기")
        if plan.holes:
            todo.append("구멍 " + ", ".join(str(h) for h in plan.holes) + " 고치기")
        self.emit(
            EventLevel.WARN,
            f"07 복구 {order.kit_inspections}회: {', '.join(todo)}. 끝나면 다시 검사합니다",
        )
        if plan.extras:
            poses = [self.bb.data["extra_block_poses"][i] for i in plan.extras]
            self._recovery_holes = plan.holes
            self._state_text = f"07 복구: 포장 위 남는 블록 {len(poses)}개를 치우는 중"
            self._start(STAGE_CLEAR_EXTRA, trees.build_clear_extra_tree(self, poses))
        else:
            self._repair_holes(plan.holes)

    def _repair_holes(self, holes: tuple[int, ...]) -> None:
        """07 복구에서 고칠 구멍을 표시하고 첫 구멍부터 고치기 시작한다.

        [인자] holes: 고칠 구멍 번호 (hole_index 순서). 비어 있으면 바로 다시 검사한다
        [순서] 1) 고칠 구멍을 PENDING 으로 되돌리고 고칠 이유(repair_code)를 적는다 (제안)
               2) 그 구멍의 시도 한도를 '지금 attempt + recovery_attempts'로 바꾼다
                  (attempt 는 0으로 되돌리지 않는다, 11/23 확정)
               3) _next_hole 이 그 구멍들을 차례로 고치고, 남은 구멍이 없으면 다시 검사한다
        [주의] 고치는 동안 실패해 시도를 다 쓰면 구멍 작업의 버튼 창이 열린다.
               버튼을 처리한 뒤에는 남은 구멍을 이어서 고친다.
        """
        order = self.bb.order
        inspect_codes: dict[int, int] = self.bb.data.get("inspect_codes", {})
        for hole_index in holes:
            job = order.job(hole_index)
            job.status = HOLE_PENDING
            job.repair_code = int(inspect_codes[hole_index])
            job.recovery_base = job.attempt
            job.retry_limit = None  # 05에서 받은 RETRY 의 한도는 07로 넘기지 않는다
        if holes:
            self.bb.last_code = max(inspect_codes[h] for h in holes)
        self._next_hole()

    def _retry_inspect(self) -> None:
        """06 정지 창에서 RETRY 를 받은 뒤: 고칠 수 있으면 07 복구부터, 아니면 검사부터 다시 한다.

        [호출] SAFE_LIFT 를 마친 뒤. 검사 한도는 RETRY 로 이미 1 늘어나 있다
        [주의] (제안) 마지막 검사 결과가 남아 있고 고칠 구멍이 있을 때만 복구부터 한다
               (검사 한도를 다 써서 멈춘 경우). 검사를 하지 못하고 멈췄거나 2xx로 멈춘
               경우, 남는 블록을 치우다 멈춘 경우에는 관리자가 손댄 뒤이므로 검사부터 다시 한다.
        """
        plan = self._recovery_plan()
        if plan.holes or plan.extras:
            self._start_recovery(plan)
        else:
            self._start_inspect()

    def _finish_after_manual(self, passed: bool, inspect_codes: dict[int, int]) -> None:
        """06에서 '확인 후 계속' 뒤의 검사 결과로 주문을 끝낸다.

        [인자] passed: 이번 검사가 합격인지, inspect_codes: {구멍 번호: 결과 코드}
        [순서] (제안)
               1) 손으로 고친 구멍(누를 때 불합격이던 구멍)이 합격이면 MANUAL 로 둔다
               2) 아직 불합격인 구멍은 FAILED 로 둔다
               3) 합격이 아니면 보고서 결과를 FAILED 로 한다
        """
        order = self.bb.order
        for hole_index, hole_code in inspect_codes.items():
            job = order.job(hole_index)
            if hole_code != ResultCode.OK:
                job.status = HOLE_FAILED
            elif hole_index in self._manual_pending:
                job.status = HOLE_MANUAL
        if not passed:
            order.failed_after_manual = True
        self._finish_order()

    def _finish_order(self) -> None:
        """08 기록: DONE 으로 가서 보고서를 내고 HOME 으로 돌아가기 시작한다 (D06 4.1 phase 8).

        [호출] 06 검사가 합격했을 때, 06의 '확인 후 계속' 뒤 검사가 끝났을 때
        [순서] 1) phase 8 로 바꾸고 DONE 으로 간다 (전이 14 "모든 구멍 처리와 최종 검사 끝")
               2) 보고서를 발행한다 (D06 3.1 DONE "보고서 발행 뒤 자동으로 IDLE")
               3) GoPose(HOME) 을 시작한다. 상태는 DONE 그대로다
               4) 도착하면 _order_at_home 이 IDLE 로 보낸다 (전이 15, D10 3.4).
                  실패하면 정지해 재시도 하나인 창을 연다 (제안)
        [주의] DONE 을 HOME 으로 돌아가는 동안 유지한다. 도착한 뒤에야 DONE 으로 바꾸면
               곧바로 IDLE 이 되어, /task/state (depth 1)를 보는 화면이 '완료'를 놓친다.
               IDLE 은 '주문 대기. 로봇은 HOME' 이다 (D06 3.1). 그래서 HOME 에 닿기 전에는
               IDLE 로 가지 않고, 그동안 새 주문과 재고파악은 403으로 거부된다.
        """
        order = self.bb.order
        order.phase = 8
        self.bb.job = None
        self.bb.step = ""
        self._state_text = "주문을 끝냈습니다. 보고서를 내고 HOME 으로 돌아가는 중"
        # 상태를 먼저 바꾼다. _go 가 phase 8, 완료 문장과 함께 /task/state 를 발행한다
        if not self._go(Event.ORDER_FINISHED):  # 전이 14
            return
        self._publish_report()
        self._start(STAGE_FINISH, trees.build_home_tree(self))

    def _order_at_home(self) -> None:
        """보고서를 낸 주문의 로봇이 HOME 에 닿았을 때: DONE 에서 IDLE 로 간다 (전이 15).

        [호출] 08 기록의 HOME 이동이 끝났을 때, 또는 그 이동이 실패한 뒤 RETRY 로 다시 가서
               닿았을 때. 두 경우 모두 상태는 DONE 이다
        """
        self._close_order()

    def _close_order(self) -> None:
        """주문을 비우고 IDLE 로 돌아간다 (전이 15).

        [호출] 로봇이 HOME 에 있고 보고서를 낸 뒤에만 부른다: 정상 종료(_order_at_home)와
               주문 중단(_abort_done, HOME 에 간 뒤 보고서를 낸다)
        """
        self.bb.order = None
        self.bb.job = None
        self.bb.step = ""
        self._state_text = ""
        self._manual_inspect = False
        self._manual_pending = []
        self._halt_record = None
        self._go(Event.REPORT_PUBLISHED)

    # ==================== 정지와 보충 대기 ====================
    def _normal_situation(self) -> str:
        """멈춘 단계에 맞는 버튼 구성을 고른다 (D10 6.1 표).

        [주의] 주문 중단을 이미 받은 주문이 그 뒤 동작(SAFE_LIFT, NG 트레이, HOME)에서 멈췄으면
               주문 중단 버튼만 보인다. 누르면 그 동작을 다시 한다 (제안).
        """
        order = self.bb.order
        if order is not None and order.aborted:
            return prompt.SIT_ABORT_FAILED
        if self.cfg.task.demo_mode and self._halt_stage == STAGE_BOX_PICK:
            return prompt.SIT_DEMO_BOX_HALT  # 시연 모드 상자 꺼내기 (12-02 박봉현)
        return {
            STAGE_SELF_CHECK: prompt.SIT_SELF_CHECK_FAILED,
            STAGE_SCAN_OVERVIEW: prompt.SIT_SCAN_HALT,
            STAGE_SCAN_SLOTS: prompt.SIT_SCAN_HALT,
            STAGE_PLAN: prompt.SIT_PLAN_HALT,
            STAGE_BOX_PICK: prompt.SIT_BOX_HALT,
            STAGE_OVERVIEW: prompt.SIT_OVERVIEW_HALT,
            STAGE_INSPECT: prompt.SIT_INSPECT_FAILED,
            STAGE_FINISH: prompt.SIT_FINISH_HALT,
            STAGE_RESTOCK: prompt.SIT_RESTOCK_HALT,
        }.get(self._halt_stage, prompt.SIT_HOLE_HALT)

    def _open_prompt(
        self,
        situation: str,
        code: int,
        case_id: str,
        text: str,
        allowed: tuple[str, ...] | None = None,
    ) -> None:
        """버튼 창을 열고 /task/prompt 로 발행한다.

        [인자] allowed: 보일 버튼. None 이면 그 상황의 버튼(prompt.ALLOWED) 전부
        """
        order = self.bb.order
        if order is not None:
            order.prompt_count += 1
        spec = self.prompts.open(
            situation=situation,
            code=code,
            case_id=case_id,
            text=text,
            order_id=order.order_id if order else "",
            order_prompt_no=order.prompt_count if order else 0,
            allowed=allowed,
        )
        self._publish_prompt(spec)

    def _halt(
        self,
        code: int,
        stage: str | None = None,
        detail: str = "",
        record: AttemptRecord | None = None,
    ) -> None:
        """즉시 정지: 트리를 멈추고 WAITING_OPERATOR 로 가서 버튼 창을 연다.

        [인자] code: 정지를 일으킨 결과 코드
               stage: 무엇을 하다 멈췄는지. None 이면 지금 돌리던 트리의 종류
               detail: 버튼 창의 원인 줄 뒤에 덧붙일 말. 예: 불합격 구멍 목록
               record: 정지를 일으킨 시도의 기록 (부르는 쪽이 이미 남긴 경우). None 이면
                       구멍 작업 중일 때 여기서 하나 남긴다 (화면 E-STOP, 로봇 오류 등)
        [순서] 1) 진행 중인 액션 취소 2) 상태 전이 3) 버튼 창 4) HALT 이벤트
        [주의] 재개 동작(STAGE_RESUME) 중의 정지는 멈춘 단계(_halt_stage)를 바꾸지 않는다.
               그 첫 동작 SAFE_LIFT 에서 멈췄으면 정지 코드와 단계(_halt_code, _halt_step)도
               처음 정지의 값 그대로 둔다 (_stopped_at_safe_lift).
        [!] 2xx 뒤 로봇은 그 자리에 멈춘다. 자동으로 안전 자세로 옮기지 않는다 (FR-506).
        """
        if stage is None:
            stage = self._stage
        if self.machine.state == S.WAITING_RESTOCK:
            # 보충 대기 중의 정지다. HOME 으로 가던 중이든 HOME 에서 기다리던 중이든 같은
            # 단계로 적어, 재시도·주문 중단 창을 열게 한다 (제안)
            stage = STAGE_RESTOCK
        # 재개의 첫 동작(SAFE_LIFT)을 마치지 못하고 다시 멈춘 것인지 본다.
        # 트리를 멈추면 자식의 상태가 지워지므로 멈추기 전에 본다
        keep_cause = stage == STAGE_RESUME and self._stopped_at_safe_lift()
        if stage == STAGE_CLEAR_EXTRA:
            # 남는 블록을 치우다 멈췄다. 06 정지로 다루고(버튼: RETRY, MANUAL_DONE, ABORT),
            # 블록 위치가 달라졌을 수 있으니 앞선 검사 결과는 버린다 (RETRY 는 검사부터 다시 한다).
            # (제안)
            stage = STAGE_INSPECT
            for key in ("inspect_codes", "extra_block_poses", "extra_block_flags"):
                self.bb.data.pop(key, None)
        # 1) 돌던 트리를 멈춘다. ActionCall.terminate 가 B에게 취소를 요청한다.
        if self._tree is not None:
            self._tree.root.stop(Status.INVALID)
            self._tree = None
        self._stage = STAGE_NONE
        self._fault_waited = False
        self._after_home = None  # HOME 도착을 기다리던 일은 버린다
        # GetGripState 응답을 기다리던 버튼도 버린다 (이 정지가 새 창을 연다)
        self._grip_future, self._grip_command = None, ""
        # 재개 동작(RESUME)이나 HOME 이동 중의 정지는 그 앞 정지의 단계를 그대로 둔다
        if stage not in (STAGE_RESUME, STAGE_HOME):
            self._halt_stage = stage
        # RETRY 뒤 다시 시작할 곳을 정하는 재료(정지 코드, 멈춘 단계)를 적어 둔다.
        # SAFE_LIFT 에서 다시 멈춘 경우에는 적지 않는다. 블록과 구멍의 상태가 처음 정지 때와
        # 같으므로 처음 정지의 코드로 다시 시작해야 한다. 새 코드는 창과 이벤트에만 쓴다 (제안)
        if not keep_cause:
            self._halt_code = int(code)
            self._halt_step = self.bb.step
        # 도중에 끝난 Pick·Place 가 블록을 손에 남겼는지 정한다 (제안)
        self._halt_tree = stage
        order = self.bb.order
        if order is not None:
            self._settle_holding(order, at_halt=True)

        # 2) 상태 전이. 이미 WAITING_OPERATOR 면(재개 동작이 실패한 경우) 그대로 둔다.
        if self.machine.state != S.WAITING_OPERATOR:
            if code == ResultCode.SOFT_ESTOP:
                event = Event.SOFT_ESTOP  # 전이 16
            elif self._halt_stage == STAGE_SELF_CHECK:
                event = Event.SELF_CHECK_FAILED  # 전이 3
            else:
                event = Event.HALT  # 전이 7
            if not self._go(event):
                return

        # 3) 버튼 창
        robot = self.robot
        if code == ResultCode.SOFT_ESTOP:
            situation = prompt.SIT_SOFT_ESTOP  # RESET 하나만
        elif robot is not None and (robot.fault or robot.estop):
            situation = prompt.SIT_ROBOT_FAULT  # 오류가 풀릴 때까지 버튼 없음
        else:
            situation = self._normal_situation()
        # 상자 꺼내기 중의 204는 트리가 적어 둔 사례(K1~K3, T6)로 남긴다
        case_id = policy.case_id_for(
            code, self.bb.step, self.bb.last_verdict, self.bb.data.get("box_case", "")
        )
        self._halt_record = record or self._new_halt_record(code, case_id, stage)
        self._remember_halt(code, case_id, detail)
        text = self._open_halt_prompt(situation)

        # 4) HALT 이벤트
        self._state_text = text.line
        self.emit(EventLevel.HALT, text.line, code=code, case_id=case_id)
        self.publish_state()

    def _settle_holding(self, order: OrderContext, *, at_halt: bool) -> None:
        """도중에 끝난 Pick·Place 가 블록을 손에 남겼는지 정한다 (제안).

        [호출] _halt — 정지 코드와 멈춘 단계를 적은 직후 (at_halt 가 True)
               _begin_command — 주문 중 정지 창의 버튼을 처리하기 직전 (at_halt 가 False).
               정지한 뒤에 늦게 도착한 피드백을 반영하려고 한 번 더 본다
        [순서] 1) 마지막 액션이 도중에 끝났고 그 피드백 단계로 알 수 있으면 그 값을 쓴다
                  (policy.holding_by_progress, D07 7절의 단계 이름)
               2) 정지할 때, 알 수 없고 자리에서 집는 동작이 도중에 끝난 정지면 들고 있다고
                  본다 (policy.pick_outcome_unknown)
               3) 정지할 때, 자리에서 집다 멈췄고 들고 있다고 보면 집은 직후의 간격을 '모름'으로
                  적어 둔다. RETRY 뒤의 재관찰 판정이 이 값을 읽는다
               4) 구멍에 놓는 동작이 그리퍼를 연 뒤에 멈췄으면, 다시 시작할 곳을 정하는 단계를
                  끼운 직후 확인으로 적는다. 블록이 이미 구멍에 있어, 자리 관찰부터 다시 하면
                  한 구멍에 블록을 둘 넣게 된다
        [주의] 여기서 정한 값은 버튼을 처리하기 전의 GetGripState 가 믿을 수 있는 값을 주면
               그 값으로 바뀐다 (_match_holding, D10 6.3).
               2)와 3)은 정지할 때만 한다. 버튼 때 다시 하면, 그 사이의 GetGripState 가
               '빈손'으로 바로잡은 값을 '들고 있음'으로 되돌리게 된다.
        """
        progress = self.bb.action
        known = policy.holding_by_progress(progress.kind, progress.stage, progress.code)
        in_hole_tree = self._halt_tree == STAGE_HOLE
        if known is not None:
            order.holding = known
        if at_halt:
            pick_unknown = in_hole_tree and policy.pick_outcome_unknown(
                self._halt_code, self._halt_step
            )
            if known is None and pick_unknown:
                order.holding = True
            if pick_unknown and order.holding:
                self.bb.data["grip"] = GripState(state=int(GripStateValue.UNKNOWN), verified=False)
        released = policy.place_released(progress.kind, progress.stage, progress.code)
        if in_hole_tree and self._halt_step == STEP_PLACE and released:
            self._halt_step = STEP_POST_INSERT_CHECK

    def _stopped_at_safe_lift(self) -> bool:
        """재개 동작 묶음이 첫 동작(SAFE_LIFT)에서 멈췄는지 본다.

        묶음의 순서는 SAFE_LIFT → NG 트레이 놓기 → 상자 다시 재기 → HOME 이다.

        [호출] _halt — 재개 동작 중에 다시 정지할 때, 트리를 멈추기 전에
        [반환] SAFE_LIFT 를 마치지 못했으면 True. 이때는 그리퍼가 든 것과 구멍·자리의 상태가
               처음 정지 때와 같다. SAFE_LIFT 를 마치고 그 뒤 동작에서 멈췄으면 False
               (NG 트레이에 놓다 멈췄으면 든 블록의 상태가 달라졌을 수 있다)
        [순서] 1) 트리가 돌던 중이면 (화면 E-STOP, 로봇 오류): 첫 자식이 아직 끝나지 않았는지
               2) 트리가 실패로 끝난 뒤면: 실패한 자식이 첫 번째인지 (_failed_index)
        """
        if self._tree is not None:
            children = self._tree.root.children
            return bool(children) and children[0].status != Status.SUCCESS
        return self._failed_index == 0

    def _new_halt_record(self, code: int, case_id: str, stage: str) -> AttemptRecord | None:
        """부르는 쪽이 기록을 남기지 않은 정지에 기록 하나를 남긴다.

        [호출] _halt — 호출 결과를 기다리지 않고 멈춘 경우 (화면 E-STOP, 로봇 오류, 연결 끊김)와
               재개 동작(SAFE_LIFT 등)이 실패한 경우
        [반환] 남긴 기록. 구멍 작업 중이 아니면 남기지 않고 None 을 돌려준다
        [주의] AttemptRecord 는 구멍 번호와 단계(detect, pick, transit_check, place, inspect)를
               가져야 한다 (D07 5.2). 그래서 구멍을 아는 정지에만 남긴다. 04 순서 계획이나
               06 검사 중의 정지에서 누른 버튼은 기록에 적히지 않고 이벤트로만 남는다 (제안).
        """
        order, job, step = self.bb.order, self.bb.job, self.bb.step
        if order is not None and self._halt_stage == STAGE_BOX_PICK and not order.aborted:
            # 상자 꺼내기 중의 정지: 구멍 번호 -1 인 기록 하나 (D10 8.1)
            return self._record_box_pick(code, case_id)
        if order is None or job is None or step not in STEP_TO_STAGE:
            return None
        if stage not in (STAGE_HOLE, STAGE_MANUAL_CHECK, STAGE_RESUME, STAGE_HOME, STAGE_RESTOCK):
            return None
        return self._record_attempt(job, step, code, case_id)

    def _remember_halt(self, code: int, case_id: str, detail: str = "") -> None:
        """정지 창의 문장 재료를 적어 둔다 (어디서·원인). 창을 다시 열 때도 이 값을 쓴다.

        [인자] detail: 원인 뒤에 덧붙일 말. 비우면 208의 '닿지 않는 목표' 목록을 넣는다
        """
        job = self.bb.job
        if not detail and code == ResultCode.MOTION_FAILED and self._halt_stage == STAGE_PLAN:
            # CheckReach 가 알려 준, 닿지 않는 목표와 사유 (D09 7.2)
            unreachable = self.bb.data.get("unreachable", [])
            detail = "닿지 않는 목표: " + "; ".join(unreachable) + "." if unreachable else ""
        self._halt_info = {
            "code": int(code),
            "case_id": case_id,
            "step": self.bb.step or self._halt_stage,
            "hole_index": job.hole_index if job else None,
            # 품목은 상품 이름과 품목 이름을 함께 적는다. 예: "저염 햄 1x2 보라" (D11 6.3)
            "item_name": self.cfg.products[job.item_code].label if job else "",
            "slot_id": job.slot_id if job else "",
            "inspections": self.bb.order.kit_inspections if self.bb.order else 0,
            "box_type": self.bb.order.box_type if self._halt_stage == STAGE_BOX_PICK else "",
            "attempt": job.attempt if job else 0,
            "attempt_limit": policy.attempt_limit(job, self.cfg.task) if job else 0,
            "detail": detail,
        }
        order = self.bb.order
        if self._halt_stage == STAGE_BOX_PICK and order is not None and order.holding_box:
            # 상자를 든 채 멈췄을 수 있다. 관리자가 내려놓아야 한다 (11/25 임현진 님 답)
            note = "로봇이 상자를 물고 있을 수 있습니다"
            self._halt_info["detail"] = f"{detail} {note}." if detail else f"{note}."

    def _open_halt_prompt(self, situation: str) -> prompt.PromptText:
        """적어 둔 재료로 문장 세 줄을 만들어 버튼 창을 연다 (D11 6.3).

        [인자] situation: prompt.SIT_* (버튼 구성과 셋째 줄 '할 일'을 정한다)
        [반환] 만든 문장. 부르는 쪽이 한 줄 꼴(line)을 상태와 이벤트에 쓴다
        """
        info = self._halt_info
        self._prompt_situation = situation
        allowed: tuple[str, ...] | None = None
        text_situation = situation
        if situation == prompt.SIT_SOFT_ESTOP and info["code"] != ResultCode.SOFT_ESTOP:
            # 다른 원인으로 멈춰 있다가 화면 E-STOP 이 걸린 경우: 정지 해제 창은 210(X4)으로
            # 보인다 (D06 전이 16, D07 6.5). 적어 둔 처음 원인(_halt_info)은 바꾸지 않는다
            code = int(ResultCode.SOFT_ESTOP)
            info = {**info, "code": code, "case_id": policy.case_id_for(code), "detail": ""}
        if situation == prompt.SIT_AFTER_RESET:
            # 정지 해제 뒤의 창: 멈춘 단계가 처리할 수 있는 버튼만 보인다 (D07 6.5).
            # 버튼의 설명은 그 단계의 일반 창과 같게 쓴다
            text_situation = self._normal_situation()
            allowed = prompt.after_reset_allowed(text_situation)
        text = prompt.build_text(situation=text_situation, allowed=allowed, **info)
        self._open_prompt(situation, info["code"], info["case_id"], text.window, allowed)
        return text

    def _wait_restock(
        self, job: HoleJob, code: int, case_id: str, record: AttemptRecord | None = None
    ) -> None:
        """보충 대기: WAITING_RESTOCK 으로 가서 '보충 완료' 창을 연다 (전이 12, FR-204).

        [인자] record: 자리가 비었다는 그 시도의 기록. 주문 중단을 누르면 여기에 적는다
        """
        # 보충 대기 중에 멈췄다가 돌아올 때 같은 창을 다시 열 수 있게 재료를 적어 둔다
        self._restock = (job, int(code), case_id, record)
        if not self._go(Event.OUT_OF_STOCK):
            return
        self._open_restock_window()
        # 보충은 로봇이 HOME 에 멈춰 있을 때 한다 (D06 8절 7번, HOME 이동은 제안)
        self._start(STAGE_HOME, trees.build_home_tree(self))

    def _open_restock_window(self) -> None:
        """보충 창(보충 완료, 주문 중단)을 연다. 재료는 _wait_restock 이 적어 둔 것이다.

        [호출] _wait_restock (자리가 비었을 때), _back_to_restock (보충 대기 중 정지 뒤 재시도)
        """
        job, code, case_id, record = self._restock
        self.bb.job = job
        self._halt_stage = STAGE_HOLE
        self._halt_code = code
        self._halt_record = record
        # 창에는 품목과 빈 자리 번호, 채울 수 없을 때 주문을 끝내는 방법([주문 중단])을 함께 보인다
        self._remember_halt(code, case_id)  # 원인 문장이 품목과 빈 자리 번호를 적는다
        text = self._open_halt_prompt(prompt.SIT_RESTOCK)
        self._state_text = text.line
        self.emit(EventLevel.HALT, text.line, code=code, case_id=case_id)

    def _back_to_restock(self) -> None:
        """보충 대기 중 정지 창의 RETRY: 보충 대기로 돌아가 HOME 으로 다시 물러난다 (제안).

        [호출] _handle_command — 상태는 이미 WAITING_RESTOCK 으로 돌아와 있다
        [순서] 1) 보충 창을 다시 연다 (처음 자리가 비었을 때와 같은 문장)
               2) SAFE_LIFT → HOME 을 한다. 정지 뒤 첫 동작이라 SAFE_LIFT 가 먼저다 (FR-507)
        [주의] 이 이동도 보충 대기의 HOME 이동으로 돌린다 (STAGE_HOME). 그동안 누른 보충 완료·
               주문 중단은 도착한 뒤에 처리되고(_when_home), 다시 실패하면 정지 창이 다시 열린다.
        """
        self._open_restock_window()
        self._start(STAGE_HOME, trees.build_resume_tree(self, go_home=True))

    # ==================== 버튼 처리 (D10 6.3) ====================
    def _resume_then(
        self,
        then: Callable[[], None],
        *,
        to_ng_tray: bool = False,
        go_home: bool = False,
        relocate_box: bool = False,
        open_gripper: bool = False,
    ) -> None:
        """SAFE_LIFT(와 뒤 동작)를 먼저 하고, 성공하면 then 을 부른다.

        [인자] to_ng_tray, go_home, relocate_box: SAFE_LIFT 뒤에 이어 할 동작
               (trees.build_resume_tree). relocate_box 는 상자 위치를 다시 재는 것이다
        """
        self._then = then
        tree = trees.build_resume_tree(
            self,
            to_ng_tray=to_ng_tray,
            go_home=go_home,
            relocate_box=relocate_box,
            open_gripper=open_gripper,
        )
        self._start(STAGE_RESUME, tree)

    def _when_home(self, then: Callable[[], None]) -> None:
        """보충 대기에 들어가며 시작한 HOME 이동이 끝난 뒤 then 을 부른다.

        [호출] 보충 창의 버튼(보충 완료, 주문 중단)을 처리할 때
        [순서] HOME 이동이 아직 돌고 있으면 끝날 때까지 미루고(_on_tree_done 이 부른다),
               이미 끝났으면 바로 부른다.
        [주의] B는 한 번에 액션 하나만 받는다 (D09 2.3). HOME 이동 중에 다음 Goal 을
               보내면 거부되므로 도착을 기다린다 (제안).
        """
        if self._tree is not None and self._stage == STAGE_HOME:
            self._after_home = then
        else:
            then()

    def _needs_grip_check(self, command: str) -> bool:
        """이 버튼을 처리하기 전에 GetGripState 로 든 상태를 확인할지 정한다 (D10 6.3).

        [반환] 주문 중 정지 창(WAITING_OPERATOR)의 RETRY, NEXT, MANUAL_DONE, ABORT 면 True.
               이 버튼들은 '블록을 들고 있는지'에 따라 NG 트레이에 놓을지와 다시 시작할
               단계가 달라진다 (_handle_command)
        [주의] 아래 경우는 확인하지 않는다 (제안):
               RESET, RESTOCK_DONE     로봇이 움직이지 않거나 HOME 에서 기다리는 중이다
               주문이 없는 정지         자가 점검, 재고 스캔. 블록을 집지 않는다
               상자 꺼내기에서 멈춤     그리퍼가 문 것이 상자일 수 있다. GetGripState 는 그것을
                                       HOLDING 으로 답하므로 블록을 든 것으로 잘못 보게 된다
        """
        order = self.bb.order
        if order is None or command not in RECORDED_COMMANDS:
            return False
        if self.machine.state != S.WAITING_OPERATOR:
            return False
        return self._halt_stage != STAGE_BOX_PICK and not order.holding_box

    def _begin_command(self, command: str, now: float) -> None:
        """받아 둔 버튼의 처리를 시작한다. 필요하면 먼저 GetGripState 를 부른다 (D10 6.3).

        [호출] _on_tick (콜백이 버튼을 적어 둔 다음 tick)
        [순서] 0) 주문 중 정지 창의 버튼이면, 멈춘 액션의 마지막 피드백 단계로 든 상태를
                  먼저 맞춘다 (_settle_holding)
               1) 든 상태를 확인할 버튼이면 GetGripState 를 보내고 응답을 기다린다.
                  응답은 _finish_grip_check 가 받아 버튼을 처리한다
               2) 확인하지 않는 버튼이거나 서버가 떠 있지 않으면 바로 처리한다
        [주의] 응답을 기다리며 멈추지 않는다 (call_async). 그동안 창은 닫혀 있어 다른 버튼은
               들어오지 않는다.
        """
        order = self.bb.order
        if order is not None and self.machine.state == S.WAITING_OPERATOR:
            # 정지한 뒤에 도착한 피드백이 있으면 든 상태를 한 번 더 맞춘다 (제안)
            self._settle_holding(order, at_halt=False)
        if self._needs_grip_check(command) and self.cl_get_grip_state.service_is_ready():
            self._grip_future = self.cl_get_grip_state.call_async(GetGripState.Request())
            self._grip_command = command
            self._grip_asked_at = now
            return
        self._apply_command(command)

    def _finish_grip_check(self, now: float) -> None:
        """버튼 처리 전에 부른 GetGripState 의 응답을 받아 든 상태를 맞추고 버튼을 처리한다.

        [호출] _on_tick — 응답을 기다리는 동안 tick 마다
        [순서] 1) 응답이 왔으면 _match_holding 으로 OrderContext.holding 을 맞춘다
               2) 시간 제한(task.yaml timeouts_s.vision)을 넘으면 holding 을 그대로 둔다 (제안)
               3) 어느 쪽이든 기다리던 버튼을 처리한다
        """
        future = self._grip_future
        if future.done():
            self._match_holding(future.result())
        elif now - self._grip_asked_at > self.cfg.task.timeouts.vision_s:
            future.cancel()
            self.get_logger().warn(
                "GetGripState 응답이 없어 든 상태를 확인하지 못했습니다. 그대로 버튼을 처리합니다"
            )
        else:
            return  # 아직 기다린다
        command, self._grip_command = self._grip_command, ""
        self._grip_future = None
        self._apply_command(command)

    def _match_holding(self, response: Any) -> None:
        """GetGripState 응답과 OrderContext.holding 이 다르면 응답을 따른다 (D10 6.3).

        [인자] response: GetGripState 응답. 받지 못했으면 None
        [순서] 1) 응답이 없거나 코드가 OK 가 아니면 holding 을 그대로 둔다 (제안)
               2) 받은 간격을 블랙보드 data["grip"] 에 둔다. RETRY 가 재관찰부터 다시 할 때
                  그 판정이 '지금 손이 비었는지'를 이 값으로 본다 (제안)
               3) 간격을 믿을 수 없으면(verified 가 false) holding 을 그대로 둔다.
                  집다가 멈춘 경우에는 정지할 때 이미 '들고 있음'으로 해 두었다 (_halt)
               4) HOLDING·ABNORMAL 은 '들고 있음', EMPTY 는 '빈손'으로 보고, holding 과
                  다르면 고친다. ABNORMAL 도 무언가 들고 있다는 뜻이다 (Pick 결과와 같은 기준)
        [주의] 액션 도중에 멈추면(화면 E-STOP, 로봇 오류) Pick·Place 의 결과를 읽지 못해
               holding 이 실제와 달라질 수 있다. 예: 집어 올리는 중에 멈추면 블록은 손에 있는데
               holding 은 false 다. 이 확인이 그 차이를 바로잡는다.
        """
        order = self.bb.order
        if order is None:
            return
        if response is None or response.code != ResultCode.OK:
            self.get_logger().warn("GetGripState 가 실패해 든 상태를 확인하지 못했습니다")
            return
        grip = response.grip
        self.bb.data["grip"] = grip
        if not grip.verified:
            return
        if grip.state in (GripStateValue.HOLDING, GripStateValue.ABNORMAL):
            actual = True
        elif grip.state == GripStateValue.EMPTY:
            actual = False
        else:
            return  # 모르는 값이면 바꾸지 않는다
        if actual != order.holding:
            order.holding = actual
            self.emit_info(
                "그리퍼 간격으로 확인: 블록을 들고 있습니다"
                if actual
                else "그리퍼 간격으로 확인: 블록을 들고 있지 않습니다"
            )

    def _apply_command(self, command: str) -> None:
        """받아 둔 버튼을 처리한다. 멈춘 단계가 처리하지 못하는 버튼이면 창을 다시 연다.

        [호출] _begin_command (바로 처리할 때), _finish_grip_check (든 상태를 확인한 뒤)
        [주의] 창의 버튼은 멈춘 단계가 처리할 수 있는 것만 보이게 되어 있다
               (prompt.ALLOWED, prompt.after_reset_allowed). 그래도 처리하지 못하는 버튼이
               들어오면 창이 닫힌 채 WAITING_OPERATOR 에 남지 않도록 같은 창을 다시 연다.
        """
        if self._handle_command(command):
            return
        self.get_logger().warn(
            f"버튼 {command} 는 멈춘 단계({self._halt_stage})에서 처리할 수 없어 창을 다시 엽니다"
        )
        if self.machine.state in (S.WAITING_OPERATOR, S.WAITING_RESTOCK) and self._prompt_situation:
            self._open_halt_prompt(self._prompt_situation)

    def _handle_command(self, command: str) -> bool:
        """버튼 하나를 멈춘 단계에 맞게 처리한다.

        [반환] 처리했으면 True. 그 단계에서 뜻이 없는 버튼이거나 전이가 거부되면 False
        [순서] 1) RESET 2) 보충 완료 3) 주문이 없는 정지 (자가 점검, 재고 스캔)
               4) 08 기록의 HOME 복귀 4-1) 보충 대기 중 정지 5) 주문 중단
               6) 04 순서 계획, 05 상자 꺼내기와 전체 보기 7) 06 품질검사
               8) '확인 후 계속' 뒤 확인 중 9) 05 구멍 작업
        [주의] 블록을 들고 있는지는 OrderContext.holding 으로 본다. 이 값은 버튼을 처리하기
               직전에 GetGripState 로 한 번 맞춘 것이다 (_begin_command, D10 6.3).
        """
        order, job, stage = self.bb.order, self.bb.job, self._halt_stage
        holding = bool(order and order.holding)
        # 204(상자가 어긋남)로 멈췄으면 SAFE_LIFT 뒤 구멍 위치를 다시 구한다. 구멍 작업의
        # RETRY 는 D10 6.4의 2번이고, 아래에서 이 값을 쓰는 다른 버튼은 제안이다
        relocate = policy.needs_box_relocate(self._halt_code)

        # --- 1) 화면 E-STOP 해제: 로봇은 움직이지 않는다 (전이 17) ---
        if command == codes.CMD_RESET:
            if not self.cl_reset_stop.service_is_ready():
                # 해제 서비스가 떠 있지 않다. 해제에 실패한 것으로 보고 RESET 창을 그대로 둔다
                # (D10 6.3 "실패하면 RESET 창을 그대로 둠". 서버 없음을 실패로 보는 것은 제안)
                self.get_logger().warn("/motion/reset_stop 서버가 없어 정지를 해제하지 못했습니다")
                self._open_halt_prompt(prompt.SIT_SOFT_ESTOP)
                return True
            self._reset_future = self.cl_reset_stop.call_async(Trigger.Request())
            self._reset_asked_at = self.now()
            return True

        # --- 2) 보충 완료: 그 자리만 다시 보고 멈춘 구멍을 이어 간다 (전이 13) ---
        if command == codes.CMD_RESTOCK_DONE:
            if not self._go(Event.OP_RESTOCK_DONE):
                return False
            # 3xx는 시도에 세지 않는다 (count=False)
            self._when_home(lambda: self._start_hole(job, STEP_OBSERVE_SLOT, count=False))
            return True

        # --- 3) 주문이 없는 정지 (자가 점검, 재고 스캔) ---
        if stage == STAGE_SELF_CHECK:
            if command != codes.CMD_RETRY or not self._go(Event.OP_RETRY):
                return False
            self._resume_then(self._start_self_check)  # 전이 8: SelfCheckTree 를 처음부터
            return True
        if stage in (STAGE_SCAN_OVERVIEW, STAGE_SCAN_SLOTS):
            if command == codes.CMD_RETRY and self._go(Event.SCAN_RETRY):
                # 아직 보지 못한 자리만 다시 본다. 전체 재고파악이었는지는 그대로 이어 간다
                unknown, full = self.inventory.unknown_slots(), self._scan_full
                self._resume_then(lambda: self._start_scan(unknown, full=full))
                return True
            if command == codes.CMD_ABORT:
                # 못 본 자리는 UNKNOWN 으로 두고 IDLE 로
                self._resume_then(lambda: self._go(Event.SCAN_ABORT), go_home=True)
                return True
            return False

        # --- 4) 08 기록: 보고서를 낸 뒤 HOME 복귀 중 정지 (버튼은 재시도 하나, 제안) ---
        if stage == STAGE_FINISH:
            # 주문은 이미 끝났으므로 RUNNING 이 아니라 DONE 으로 돌아간다 (제안)
            if command != codes.CMD_RETRY or not self._go(Event.FINISH_RETRY):
                return False
            # SAFE_LIFT → HOME 을 다시 하고, 닿으면 IDLE. 보고서는 다시 내지 않는다
            self._resume_then(self._order_at_home, go_home=True)
            return True

        # --- 4-1) 보충 대기 중 정지 (제안): 재시도는 보충 대기로 돌아가 HOME 으로 다시 물러난다.
        #          주문 중단은 아래 5)가 다른 정지와 같이 처리한다 (SAFE_LIFT → HOME → 보고서) ---
        if stage == STAGE_RESTOCK and command != codes.CMD_ABORT:
            if command != codes.CMD_RETRY or not self._go(Event.RESTOCK_RETRY):
                return False
            self._back_to_restock()
            return True

        # --- 5) 주문 중단: 끝내지 못한 구멍은 FAILED, 보고서는 HOME 에서 낸다 ---
        if command == codes.CMD_ABORT:
            from_restock = self.machine.state == S.WAITING_RESTOCK
            if self.machine.can_go(Event.OP_ABORT):
                # 전이할 때 나가는 /task/state 에 FAILED 가 실리도록 먼저 바꿔 둔다
                order.aborted = True
                order.fail_unfinished()
                if stage == STAGE_INSPECT:
                    # 06에서 멈춘 주문: 마지막 검사에서 불합격인 구멍도 끝내지 못한 구멍이다 (제안)
                    for hole_index, c in self.bb.data.get("inspect_codes", {}).items():
                        if c != ResultCode.OK:
                            order.job(hole_index).status = HOLE_FAILED
            if not self._go(Event.OP_ABORT):
                return False
            if self.cfg.task.demo_mode:
                # 시연 모드 (12-02 박봉현): 로봇을 더 움직이지 않고 그 자리에서 주문을 끝낸다.
                # SAFE_LIFT·NG 트레이·HOME 이동이 없다. 든 블록과 로봇 위치는 관리자가 정리한다
                self.emit(EventLevel.WARN, "[시연 모드] 주문 중단: 로봇은 그 자리에 멈춰 있습니다")
                self._abort_done()
                return True
            if from_restock:
                # 전이 18: 보충 대기 중에는 로봇이 이미 HOME 에 있거나 가는 중이다.
                # SAFE_LIFT 없이 HOME 도착 뒤 보고서를 낸다 (제안)
                self._when_home(self._abort_done)
            else:
                # 전이 11: 정지 뒤이므로 SAFE_LIFT → (든 블록은 NG 트레이) → HOME.
                # 이 동작이 실패하면 주문 중단 버튼만 있는 창을 다시 연다 (_normal_situation)
                self._resume_then(self._abort_done, to_ng_tray=holding, go_home=True)
            return True

        # --- 6) 04 순서 계획 중 정지 ---
        if stage == STAGE_PLAN:
            if command != codes.CMD_RETRY or not self._go(Event.OP_RETRY):
                return False
            # PlanOrder 부터 다시 (D10 6.3)
            self._resume_then(lambda: self._start(STAGE_PLAN, trees.build_plan_tree(self)))
            return True

        # --- 6-0) 시연 모드의 상자 꺼내기 중 정지 (12-02 박봉현, 문서 밖 추가) ---
        if stage == STAGE_BOX_PICK and self.cfg.task.demo_mode:
            return self._handle_demo_box_command(command)

        # --- 6-1) 05 상자 꺼내기 중 정지: 관리자가 상자를 제자리에 놓은 뒤 누른다 (D10 6.3) ---
        if stage == STAGE_BOX_PICK:
            if command != codes.CMD_RETRY or not self._go(Event.OP_RETRY):
                return False
            # box_locate·box_pick 에서 멈췄으면 box_locate 부터, box_place 에서 멈췄으면
            # GoPose(BOX_VIEW) 와 LocateBox 부터 다시 한다. 그리퍼는 C가 열지 않는다
            start_step = policy.box_resume_step(self._halt_step)
            order.holding_box = False  # 관리자가 상자를 내려놓았다고 본다
            self._resume_then(lambda: self._start_box_pick(start_step))
            return True

        # --- 6-2) 05 처음의 전체 보기 중 정지 (제안) ---
        if stage == STAGE_OVERVIEW:
            if command != codes.CMD_RETRY or not self._go(Event.OP_RETRY):
                return False
            self._resume_then(self._start_overview)
            return True

        # --- 7) 06 품질검사 정지 ---
        if stage == STAGE_INSPECT:
            # 검사가 204(Q6)로 멈췄으면 관리자가 상자를 바로 놓은 뒤 누른다. 다시 하는 검사가
            # 같은 204를 내지 않게 구멍 위치를 먼저 다시 구한다 (제안, relocate)
            if command == codes.CMD_RETRY and self._go(Event.OP_RETRY):
                order.extra_kit_inspections += 1  # 복구와 검사를 한 번 더 허용
                self._resume_then(self._retry_inspect, to_ng_tray=holding, relocate_box=relocate)
                return True
            if command == codes.CMD_MANUAL_DONE and self._go(Event.OP_MANUAL_DONE):
                # 관리자가 손으로 고쳤다. 검사를 한 번 더 해서 합격한 구멍만 MANUAL 로 둔다
                inspect_codes = self.bb.data.get("inspect_codes", {})
                self._manual_pending = [h for h, c in inspect_codes.items() if c != ResultCode.OK]
                self._manual_inspect = True
                self._resume_then(self._start_inspect, to_ng_tray=holding, relocate_box=relocate)
                return True
            return False

        # --- 구멍 작업 중이 아니면(구멍을 모르면) 아래 버튼은 뜻이 없다 ---
        if job is None:
            return False

        # --- 8) '확인 후 계속' 뒤 확인을 하다가 멈춘 경우 (화면 E-STOP, 로봇 오류 등) ---
        # 확인 결과가 불합격이라 멈춘 것(STAGE_HOLE 정지)이 아니라 확인을 마치지 못한 것이다.
        # RETRY 는 블록을 다시 집지 않고 그 확인을 다시 한다 (제안).
        if stage == STAGE_MANUAL_CHECK and command == codes.CMD_RETRY:
            if not self._go(Event.OP_RETRY):
                return False
            self._resume_then(
                lambda: self._start_manual_check(job), to_ng_tray=holding, relocate_box=relocate
            )
            return True

        # --- 9-0) 시연 모드의 구멍 작업 정지 (12-02 박봉현, 문서 밖 추가) ---
        if self.cfg.task.demo_mode:
            return self._handle_demo_hole_command(command, job, holding)

        # --- 9) 05 구멍 작업 중 정지 ---
        if command == codes.CMD_RETRY and self._go(Event.OP_RETRY):  # 전이 8
            # 다시 시작할 단계는 처음 정지의 코드와 단계, 든 블록으로 정한다 (D10 6.4)
            step, pre = policy.resume_point(self._halt_code, self._halt_step, holding)
            # 확인만 다시 하는 경우(109 시도 소진, 끼운 뒤 확인을 마치지 못함)는 시도 수에
            # 세지 않는다. RETRY 가 주는 한 번은 확인 뒤 고치는 동작에 쓴다 (제안)
            count = policy.resume_counts_attempt(self._halt_code, self._halt_step, holding)
            # 204로 멈췄으면 구멍 위치를 다시 구한 뒤 이어 간다 (D10 6.4의 2번, relocate)
            self._resume_then(
                lambda: self._retry_hole(job, step, pre, count), relocate_box=relocate
            )
            return True
        if command == codes.CMD_NEXT and self._go(Event.OP_NEXT):  # 전이 9
            job.status = HOLE_SKIPPED
            # 204로 멈췄으면 다음 구멍도 같은 상자에 끼우므로 구멍 위치를 다시 구한다 (제안)
            self._resume_then(self._next_hole, to_ng_tray=holding, relocate_box=relocate)
            return True
        if command == codes.CMD_MANUAL_DONE and self._go(Event.OP_MANUAL_DONE):  # 전이 10
            # SAFE_LIFT → (든 블록은 NG 트레이) → BOX_VIEW 에서 그 구멍을 확인한다.
            # 합격이면 MANUAL 로 두고 다음 구멍, 불합격이면 버튼 창을 다시 연다.
            # 204로 멈췄으면 그 확인 전에 구멍 위치를 다시 구한다 (제안)
            self._resume_then(
                lambda: self._start_manual_check(job), to_ng_tray=holding, relocate_box=relocate
            )
            return True
        return False

    def _handle_demo_box_command(self, command: str) -> bool:
        """시연 모드에서 상자 꺼내기가 멈췄을 때의 버튼 (12-02 박봉현, 문서 밖 추가).

        모든 버튼은 SAFE_LIFT(지금 위치에서 안전 높이로 수직 상승) 뒤에 이어 간다.
          재시도      상자를 들고 있으면 지그에 놓기부터, 아니면 꺼내기부터 다시 한다.
                      (상자를 놓쳤으면 사람이 상자 대기 자리에 다시 둔 뒤 누른다)
          확인 후 계속 사람이 상자를 지그에 놓았다고 보고 블록 단계(첫 구멍)로 간다.
                      상자를 들고 있으면 그리퍼를 연다 (사람이 상자를 받친 뒤 누른다).
          주문 중단    위 5)에서 처리한다 (그 자리에서 끝냄).
          건너뛰기     없다 (SIT_DEMO_BOX_HALT). 상자 없이 블록을 끼울 수 없다.
        [반환] 처리했으면 True
        """
        order = self.bb.order
        holding_box = bool(order.holding_box)
        if command == codes.CMD_RETRY and self._go(Event.OP_RETRY):
            start_step = STEP_BOX_PLACE if holding_box else STEP_BOX_PICK
            self._resume_then(lambda: self._start_demo_box_pick(start_step))
            return True
        if command == codes.CMD_MANUAL_DONE and self._go(Event.OP_MANUAL_DONE):
            order.holding_box = False  # 그리퍼를 열고 사람이 상자를 지그에 둔다
            self.emit_info("[시연 모드] 상자는 사람이 지그에 놓았습니다. 블록 단계로 갑니다")
            self._resume_then(self._next_hole, open_gripper=holding_box)
            return True
        return False

    def _handle_demo_hole_command(self, command: str, job: HoleJob, holding: bool) -> bool:
        """시연 모드에서 구멍 작업이 멈췄을 때의 버튼 (12-02 박봉현, 문서 밖 추가).

        모든 버튼은 SAFE_LIFT(지금 위치에서 안전 높이로 수직 상승) 뒤에 이어 간다.
          재시도          블록을 들고 있으면 놓기부터, 아니면 집기부터 그 구멍을 다시 한다.
                          (자리에 되돌려 놓기 같은 카메라 동작은 없다. 사람이 블록을 제자리에 둔 뒤 누른다)
          다음으로 건너뛰기  그 구멍은 비운다(SKIPPED). 블록을 들고 있으면 그리퍼만 연다
                          (NG 트레이 대신 사람이 받는다). 그리고 다음 구멍으로 간다.
          확인 후 계속     사람이 손으로 끼웠다고 보고 카메라 확인 없이 MANUAL 로 둔 뒤 다음 구멍.
                          블록을 들고 있으면 그리퍼를 연다.
          주문 중단        위 5)에서 처리한다 (그 자리에서 끝냄).
        """
        if command == codes.CMD_RETRY and self._go(Event.OP_RETRY):  # 전이 8
            step = STEP_PLACE if holding else STEP_PICK
            self._resume_then(lambda: self._retry_hole(job, step, (), True))
            return True
        if command == codes.CMD_NEXT and self._go(Event.OP_NEXT):  # 전이 9
            job.status = HOLE_SKIPPED
            self.bb.order.holding = False  # 그리퍼를 열고 사람이 블록을 받는다
            self._resume_then(self._next_hole, open_gripper=holding)
            return True
        if command == codes.CMD_MANUAL_DONE and self._go(Event.OP_MANUAL_DONE):  # 전이 10
            job.status = HOLE_MANUAL
            self.bb.order.holding = False
            self.emit_info(f"[시연 모드] 구멍 {job.hole_index}: 손으로 끼운 것으로 보고 계속합니다")
            self._resume_then(self._next_hole, open_gripper=holding)
            return True
        return False

    def _retry_hole(
        self, job: HoleJob, step: str, pre_actions: tuple[str, ...], count: bool
    ) -> None:
        """구멍 작업 정지 창의 RETRY: SAFE_LIFT 를 마친 뒤 멈춘 구멍을 다시 시작한다.

        [호출] _handle_command 가 건 재개 동작(SAFE_LIFT)이 성공했을 때
        [인자] step, pre_actions: 다시 시작할 단계와 그 전 동작 (policy.resume_point)
               count: 이 작업을 시도 수에 셀지 (policy.resume_counts_attempt)
        [순서] 1) RETRY 가 주는 한 번: 시도 한도를 '지금 attempt + 1'로 둔다. 시도 수는
                  초기화하지 않는다. 그 한 번이 실패하면 남은 시도와 관계없이 바로 버튼
                  창으로 돌아간다 (D06 5.1). SAFE_LIFT 를 마친 뒤에 둔다 (D10 6.3)
               2) 다시 시작할 단계가 '확인 후 계속' 뒤 확인이면 그 확인 트리를,
                  아니면 구멍 트리를 그 단계부터 돌린다
        [주의] 확인만 다시 하는 경우(count 가 False)에는 attempt 가 늘지 않으므로, 그 확인이
               불합격일 때 고치는 동작이 이 한 번을 쓴다.
        """
        job.retry_limit = job.attempt + 1
        if step == STEP_MANUAL_CHECK:
            # 손으로 끼운 구멍의 확인을 마치지 못하고 멈췄던 경우: 블록을 집지 않고 확인만 다시
            self._start_manual_check(job)
        else:
            self._start_hole(job, step, pre_actions, count=count)

    def _abort_done(self) -> None:
        """ABORT 의 로봇 동작이 끝난 뒤: 보고서를 내고 IDLE 로 (전이 11·18 → 15).

        [주의] 정지 뒤 중단은 SAFE_LIFT → HOME 을 마친 뒤에, 보충 대기 중 중단은 보충 대기의
               HOME 이동이 끝난 뒤에 부른다. 그래서 IDLE 로 갈 때 로봇은 HOME 에 있다.
               그 HOME 이동이 실패하면 여기로 오지 않고 정지 창이 열린다 (_on_tree_done).
        """
        self._publish_report()
        self._close_order()

    def _on_reset_done(self) -> None:
        """/motion/reset_stop 응답을 처리한다 (전이 17, 11/19 확정)."""
        result, self._reset_future = self._reset_future.result(), None
        if result is not None and result.success and self._go(Event.OP_RESET):
            # 성공: 새 창 번호로 일반 버튼 창(재시도, 다음으로 건너뛰기, 주문 중단)을 연다.
            # 잠금이 풀렸다는 /robot/status 가 오기 전의 soft_estop 은 새 E-STOP 으로 보지 않는다
            self._await_unlock = True
            text = self._open_halt_prompt(prompt.SIT_AFTER_RESET)
            self._state_text = text.line  # 다른 원인으로 멈춰 있었으면 그 원인으로 되돌린다
            self.publish_state()
        else:
            # 실패(로봇 오류·물리 비상정지가 남음): RESET 창을 다시 연다
            self._open_halt_prompt(prompt.SIT_SOFT_ESTOP)


def main(args: list[str] | None = None) -> None:
    """노드를 단일 스레드 실행기로 돌린다 (D10 2.3)."""
    rclpy.init(args=args)
    node = KittingTaskManager()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass  # Ctrl+C 는 정상 종료로 본다
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
