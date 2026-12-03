"""
==============================================================================
tree/trees.py
behaviours.py 의 행동을 이어 붙여 트리를 만든다. 호출 순서는 D06 4절을 따른다.

    build_self_check_tree   00 자가 점검
    build_scan_*_tree       재고파악 (전체 관찰 → UNKNOWN 자리만 다시 관찰)
    build_plan_tree         04 순서 계획 (상자를 보지 않는다)
    build_box_pick_tree     05 처음: 상자 대기 자리의 상자를 꺼내 지그에 놓기
    build_order_overview_tree  05 처음: 높은 곳에서 재고 전체 보기 (주문마다 한 번)
    build_hole_tree         05 구멍 하나 (자리 관찰 ~ 끼운 직후 확인)
    build_manual_check_tree '확인 후 계속' 뒤 손으로 끼운 구멍 확인
    build_inspect_tree      06 품질검사
    build_clear_extra_tree  07 복구: 포장 위 남는 블록(Q5)을 NG 트레이로 치우기
    build_resume_tree       정지 뒤 다시 움직일 때 (SAFE_LIFT 먼저)
    build_home_tree         HOME 복귀

[연결] 여기서 만드는 요청은 모두 node.py 의 클라이언트로 나간다.
       A: /vision/check_calibration, detect_block, estimate_stock, locate_box, inspect_box
       B: /motion/go_pose, pick, place (액션), /motion/get_grip_state, check_reach
       W: /webcam/check_held_block (task.yaml use_webcam 이 true 일 때만)
[설정] task.yaml: timeouts_s, post_insert_check, use_webcam
       products.yaml: grip_width_mm (Pick·Place Goal 의 expected_width_mm)
[근거] D10 3.3 (트리 다섯 개), D06 4.1~4.3, D07 6~7절
[설계서와의 차이]
    1) D10 3.3의 OrderTree 를 Plan·Hole·Inspect 토막으로 나누고 node.py 가 차례로
       돌린다. 재시도와 버튼 뒤 재개 지점(restart_step)을 '그 단계부터 새 트리를
       만든다'로 단순하게 하려는 것이다 (제안).
    2) 자가 점검에서 CheckCalibration 앞에 GoPose(BOX_VIEW) 를 넣었다. 기준 마커가
       BOX_VIEW 화면 안에 있어야 하기 때문이다 (D08 5.1).
    3) 07 복구에는 트리를 따로 두지 않는다. node.py 가 고칠 구멍마다 구멍 트리를
       '재시도 전 동작 + 다시 시작할 단계'로 돌린다 (D06 4.3).
    4) Pick(SOURCE_POSE) 의 Goal: 끼운 뒤 떨어진 블록을 다시 집을 때는 item_code 에 그 구멍의
       품목을 넣고, 06의 남는 블록(Q5)을 치울 때는 품목을 몰라 item_code 를 비운다.
       두 경우 모두 top_pose 만 채우고 grasp_yaw 는 0으로 둔다 (제안, B 확인 필요).
       품목을 모르는 블록의 expected_width_mm 은 25로 둔다 (미정. 명세에 정한 곳이 없다).
    5) CheckReach 목표(D10 4.2의 3번): 상자 대기 자리, 지그, 구멍에 더해, 주문이 쓰는 보관
       자리마다 '자리 중심의 블록 윗면' 한 점과 NG 트레이 바닥 중심을 넣는다. cell.yaml 값이
       null 인 곳은 넣지 않고 경고를 남긴다 (제안). D10이 적은 '자리 안 네 귀퉁이'와 '관찰
       자세'는 넣지 못했다 (planner.py 머리말).
    6) 04 순서 계획이 구멍 목표를 계산할 때 cell.yaml box_jig·box_stage 와 boxes.yaml 의
       가이드 벽 높이가 null 이면 0으로 본다 (제안, 임시. config.BoxPlace.xyz_or_zero).
    7) 상자 꺼내기의 Goal: Pick(SOURCE_BOX) 은 top_pose = 대기 자리 LocateBox 의 box_pose,
       item_code = 상자 종류, slot_id "", hole_index -1, grasp_yaw 0. Place(TARGET_JIG) 은
       target_pose 를 비운다 (D07 7절). expected_width_mm 은 boxes.yaml 의 벽 두께이고
       null 이면 0이다 (제안).
    8) 상자 대기 자리에서 LocateBox 가 OK 인데 box_type 이 주문과 다르면 204(K2)로 본다 (제안).
    9) 주문마다 하는 전체 보기는 UNKNOWN 자리를 다시 보러 가지 않는다 (D10 7.5).
   10) 204로 멈춘 뒤 구멍 위치를 다시 구할 때(D10 6.4의 2번)는 '주문한 구멍이 차 있으면
       204' 검사를 하지 않는다. 이미 채운 구멍이 있기 때문이다 (제안, _jig_check).
       다시 재는 동안의 단계 이름(TaskState.step)은 멈춘 단계 그대로 둔다 (제안).
   11) [이력] 12-02 문강호: CheckReach 목표 중 상자 대기 자리(box_stage)가 null 이면 넣지 않고
       경고만 남긴다. 전에는 (0, 0, 0)을 보내 IK 실패 208 로 주문이 계획 단계에서 멈췄다.
       상자 꺼내기는 B의 교시 좌표 방식(cell.yaml BOX_ABOVE_<종류>·BOX_PICK_<종류>)으로 한다.
==============================================================================
"""

from __future__ import annotations

from typing import Any, Callable, Sequence

import py_trees

from kitting_interfaces.action import GoPose, Pick, Place
from kitting_interfaces.msg import HoleTarget, OrderItem
from kitting_interfaces.srv import (
    CheckCalibration,
    CheckHeldBlock,
    CheckReach,
    DetectBlock,
    EstimateStock,
    GetGripState,
    InspectBox,
    LocateBox,
)
from kitting_task_manager import policy
from kitting_task_manager.codes import (
    ACTION_PICK,
    ACTION_PLACE,
    POSE_BOX_STAGE_VIEW,
    POSE_BOX_VIEW,
    POSE_GRIP_OPEN,
    POSE_HOME,
    POSE_SAFE_LIFT,
    POSE_SHELF_VIEW_ALL,
    POSE_TRANSIT,
    POSE_WEBCAM_CHECK,
    PickSource,
    PlaceTarget,
    ResultCode,
    slot_view_pose,
)
from kitting_task_manager.config import m_to_mm
from kitting_task_manager.order import (
    HOLE_SKIPPED,
    HOLE_STEPS,
    STEP_BOX_LOCATE,
    STEP_BOX_PICK,
    STEP_BOX_PLACE,
    STEP_INSPECT,
    STEP_MANUAL_CHECK,
    STEP_OBSERVE_SLOT,
    STEP_OVERVIEW,
    STEP_PICK,
    STEP_PLACE,
    STEP_POST_INSERT_CHECK,
    STEP_REINSERT,
    STEP_REOBSERVE,
    STEP_TRANSIT_CHECK,
    HoleJob,
)
from kitting_task_manager.planner import (
    hole_position,
    ng_tray_reach_point,
    order_text,
    plan_order,
    slot_reach_point,
)
from kitting_task_manager.tree.behaviours import ActionCall, Check, ServiceCall

OK = ResultCode.OK

#: 품목을 모르는 블록(06에서 치우는 포장 위 남는 블록, Q5)을 집고 놓을 때의 예상 폭 (mm).
#: 품목을 모를 때 어느 값을 쓸지는 명세에 없다 (미정). 세 크기 모두 25 mm 폭으로 잡는다는
#: D07 2절·7절의 값을 그대로 둔다. 품목을 알 때는 이 값을 쓰지 않는다 (_expected_width_mm)
UNKNOWN_ITEM_WIDTH_MM = 25.0


def _seq(name: str, children: Sequence[Any]) -> py_trees.composites.Sequence:
    """자식을 차례로 실행하고 하나라도 실패하면 멈추는 묶음을 만든다.

    memory=True: RUNNING 인 자식부터 이어서 tick 한다 (끝난 자식을 다시 하지 않는다).
    """
    return py_trees.composites.Sequence(name=name, memory=True, children=list(children))


# ---------------- 공통 행동 ----------------
def go_pose(node: Any, pose_name: str, step: str = "") -> ActionCall:
    """GoPose(이름 붙은 자세) 행동을 만든다. 자세 값은 B가 cell.yaml에서 읽는다."""

    def make_goal() -> Any:
        goal = GoPose.Goal()
        goal.pose_name = pose_name
        return goal

    timeout = node.cfg.task.timeouts.go_pose_s
    return ActionCall(
        f"GoPose({pose_name})", node, node.bb, node.ac_go_pose, timeout, make_goal, step=step
    )


def _get_grip_state(node: Any) -> ServiceCall:
    """GetGripState 를 불러 GripState 를 블랙보드 data["grip"] 에 둔다."""

    def on_response(res: Any) -> int:
        node.bb.data["grip"] = res.grip
        return res.code

    timeout = node.cfg.task.timeouts.vision_s  # 짧은 서비스라 비전과 같은 제한을 쓴다
    return ServiceCall(
        "GetGripState", node, node.bb, node.cl_get_grip_state, timeout,
        GetGripState.Request, on_response,
    )  # fmt: skip


def _expected_width_mm(node: Any) -> float:
    """Pick·Place Goal 의 expected_width_mm 에 넣을 값을 돌려준다.

    [반환] 지금 구멍의 품목을 잡는 폭 (mm): products.yaml grip_width_mm (D06 6절, NFR-08).
           구멍 작업 중이 아니어서 품목을 모르면 UNKNOWN_ITEM_WIDTH_MM (미정)
    [주의] Goal 을 만드는 때(행동이 시작될 때)에 부른다. 그때의 블랙보드 job 을 본다.
    """
    job = node.bb.job
    if job is None:
        return UNKNOWN_ITEM_WIDTH_MM
    return m_to_mm(node.cfg.products[job.item_code].grip_width_m)


def _place(node: Any, name: str, fill: Any, step: str = "") -> ActionCall:
    """Place 행동을 만든다. fill(goal) 이 목표 종류와 위치를 채운다."""
    bb = node.bb

    def make_goal() -> Any:
        goal = Place.Goal()
        goal.hole_index = -1
        goal.expected_width_mm = _expected_width_mm(node)  # 값은 모두 25 (D07 2절)
        fill(goal)
        return goal

    def on_result(res: Any) -> int:
        bb.data["grip_above"] = res.grip_above_target  # 검사 지점 ③의 간격 (기록용)
        if res.code in (OK, ResultCode.DROPPED_UNKNOWN) and bb.order is not None:
            bb.order.holding = False  # 놓았거나, 구멍 위에서 이미 손에 없었음 (T5)
        return res.code

    timeout = node.cfg.task.timeouts.place_s
    # 종류를 줘서, 도중에 끝났을 때 마지막 피드백 단계로 블록이 손을 떠났는지 가리게 한다
    return ActionCall(
        name, node, bb, node.ac_place, timeout, make_goal, on_result, step, ACTION_PLACE
    )


def _pick(node: Any, name: str, fill: Any, step: str = "") -> ActionCall:
    """Pick 행동을 만든다. fill(goal) 이 집을 곳을 채운다."""
    bb = node.bb

    def make_goal() -> Any:
        goal = Pick.Goal()
        goal.hole_index = -1
        goal.expected_width_mm = _expected_width_mm(node)
        fill(goal)
        return goal

    def on_result(res: Any) -> int:
        bb.data["grip"] = res.grip  # 검사 지점 ①: 들어 올린 직후 간격
        if bb.order is not None:
            # 폭 이상(104)도 '무언가 들고 있음'이다. 자리에 되돌려 놓아야 하기 때문이다 (P6).
            bb.order.holding = res.code in (OK, ResultCode.GRASP_WIDTH_ABNORMAL)
        return res.code

    timeout = node.cfg.task.timeouts.pick_s
    # 종류를 줘서, 도중에 끝났을 때 마지막 피드백 단계로 블록을 잡았는지 가리게 한다
    return ActionCall(
        name, node, bb, node.ac_pick, timeout, make_goal, on_result, step, ACTION_PICK
    )


# ---------------- 00 자가 점검 (D10 3.3 SelfCheckTree, FR-701) ----------------
def build_self_check_tree(node: Any) -> py_trees.composites.Sequence:
    """RobotStatusOk → GetGripState → GoPose(BOX_VIEW) → CheckCalibration.

    [주의] 통과 뒤의 시작 재고파악은 node.py 가 전이 2 뒤에 따로 시작한다.
           CheckCalibration 의 실패 코드는 211 CALIBRATION_ERROR 다 (11/23 확정).
    """
    bb = node.bb

    def robot_ok() -> int:
        robot = node.robot
        if robot is None or not robot.connected:
            return ResultCode.NODE_TIMEOUT
        if robot.estop or robot.fault:
            return ResultCode.ROBOT_FAULT
        return OK

    def on_calibration(res: Any) -> int:
        node.get_logger().info(
            f"Hand-Eye 오차: {res.position_error_mm:.1f} mm, {res.angle_error_deg:.1f} deg "
            f"(코드 {res.code})"
        )
        return res.code

    timeout = node.cfg.task.timeouts.vision_s
    return _seq(
        "SelfCheckTree",
        [
            Check("RobotStatusOk", bb, robot_ok),
            _get_grip_state(node),
            go_pose(node, POSE_BOX_VIEW),
            ServiceCall(
                "CheckCalibration",
                node,
                bb,
                node.cl_check_calibration,
                timeout,
                CheckCalibration.Request,
                on_calibration,
            ),  # fmt: skip
        ],
    )


# ---------------- 재고파악 (D10 3.3 ScanTree, 7.5, FR-205) ----------------
def _estimate_stock(
    node: Any, view_name: str, slot_ids: Sequence[str], step: str = ""
) -> ServiceCall:
    """EstimateStock 한 번. 결과는 node.apply_scan 이 재고 표에 합친다.

    [인자] step: 이 호출이 시작될 때 적을 단계 이름 (주문 중 전체 보기면 "overview")
    """

    def make_request() -> Any:
        req = EstimateStock.Request()
        req.view_name = view_name
        req.slot_ids = list(slot_ids)  # 비우면 그 자세의 모든 자리
        return req

    def on_response(res: Any) -> int:
        if res.code == OK:
            node.apply_scan(res.slots, res.stray_blocks)
        return res.code

    timeout = node.cfg.task.timeouts.vision_s
    return ServiceCall(
        f"EstimateStock({view_name})", node, node.bb, node.cl_estimate_stock, timeout,
        make_request, on_response, step=step,
    )  # fmt: skip


def build_scan_overview_tree(node: Any) -> py_trees.composites.Sequence:
    """1단계: GoPose(HOME) → GoPose(SHELF_VIEW_ALL) → EstimateStock(전체)."""
    return _seq(
        "ScanTree.overview",
        [
            go_pose(node, POSE_HOME),
            go_pose(node, POSE_SHELF_VIEW_ALL),
            _estimate_stock(node, POSE_SHELF_VIEW_ALL, []),
        ],
    )


def build_scan_slots_tree(
    node: Any, slot_ids: Sequence[str], full_scan: bool = False
) -> py_trees.composites.Sequence:
    """2단계: 지정한 자리만 SLOT_VIEW 로 다시 보고, 전체 재고를 발행한 뒤 HOME.

    [인자] slot_ids: 1단계 뒤에도 UNKNOWN 인 자리, 또는 관리자가 고른 자리. 비어도 된다
           full_scan: 이번 재고파악에서 모든 자리를 실제로 쟀는지. 전체 관찰(1단계)에
                      이어 도는 경우만 True 다. 관리자가 고른 자리만 보는 경우는 False
    """
    children: list[Any] = []
    for slot_id in slot_ids:
        view = slot_view_pose(slot_id)
        children += [go_pose(node, view), _estimate_stock(node, view, [slot_id])]
    children += [
        # 끝나면 재고를 한 번 발행한다. 모든 자리를 실제로 잰 재고파악일 때만 full_scan=true 다
        # (11/18 확정, D10 7.5의 5번, InventoryState.msg)
        Check("PublishInventory", node.bb, lambda: node.publish_inventory(full_scan=full_scan)),
        go_pose(node, POSE_HOME),
    ]
    return _seq("ScanTree.slots", children)


# ---------------- 04 순서 계획 (D10 4.2, FR-307·308) ----------------
def _pose_at(xyz_m: tuple[float, float, float]) -> Any:
    """위치만 채운 Pose 를 만든다 (방향은 기본값). CheckReach 와 HoleTarget 에 쓴다."""
    from geometry_msgs.msg import Pose  # ROS 메시지. 이 함수에서만 쓴다

    pose = Pose()
    pose.position.x, pose.position.y, pose.position.z = xyz_m
    return pose


def build_plan_tree(node: Any) -> py_trees.composites.Sequence:
    """PlanOrder → CheckReach. 상자를 보지 않는다 (11/24 확정, D10 4.2, D06 4.1).

    [순서] 1) 구멍마다 HoleJob.target 을 지그의 기준 자세(cell.yaml box_jig)와 boxes.yaml
              구멍 표로 계산하고 순서(rank)를 정한다
           2) CheckReach 로 상자 대기 자리, 지그, 구멍 위치, 주문이 쓰는 보관 자리,
              NG 트레이를 한 번에 확인한다 (D10 4.2의 3번)
    [주의] 상자는 phase 5 처음의 상자 꺼내기에서 꺼내고, 지그에서 잰 LocateBox 결과로
           HoleJob.target 을 바꾼다 (build_box_pick_tree).
    """
    bb = node.bb
    cfg = node.cfg

    def plan() -> int:
        jig_xyz, jig_yaw = cfg.box_jig.xyz_or_zero, cfg.box_jig.yaw_or_zero
        # 구멍 높이의 기준은 가이드 벽 윗면이다 (D07 5.1 HoleTarget.pose). 실측 전에는 0 (제안)
        wall = cfg.box_structure.guide_wall_m or 0.0
        specs = {hole.hole_index: hole for hole in cfg.boxes[bb.order.box_type].holes}
        for job in bb.order.holes:
            spec = specs[job.hole_index]
            target = HoleTarget()
            target.hole_index = job.hole_index
            target.hole_size = spec.hole_size
            target.pose = _pose_at(hole_position(jig_xyz, jig_yaw, spec.xy_m, wall))
            target.yaw = float(jig_yaw + spec.yaw_rad)
            job.target = target
        plan_order(bb.order.holes)
        node.emit_info(order_text(bb.order.holes))  # 정한 순서를 INFO 이벤트로 남긴다
        return OK

    def make_reach() -> Any:
        # 목표: 상자 대기 자리의 상자를 잡는 자세, 지그에 놓는 자세, 구멍 위치, 주문이 쓰는
        # 보관 자리, NG 트레이 (D10 4.2의 3번). 넘기는 값은 중심 위치와 긴 축 방향이다 (D09 7.2).
        stage = cfg.box_stage.get(bb.order.box_type)
        req = CheckReach.Request()
        labels: list[str] = []
        # 아직 재지 않은(null) 목표의 이름. 아래 보관 자리·NG 트레이와 같이 경고로 남긴다
        # [이력] 12-02 문강호 아래 보관 자리 반복문 앞에서 이곳으로 옮겼다 (상자 대기 자리도 쓰려고)
        unmeasured: list[str] = []
        if stage is not None and stage.measured:
            req.targets.append(_pose_at(stage.xyz_or_zero))
            req.yaws.append(float(stage.yaw_or_zero))
            labels.append("상자 대기 자리")
        elif stage is not None:
            # [이력] 12-02 문강호 box_stage 가 null 이면 (0, 0, 0)(로봇 바닥 원점)을 보내
            #        IK 실패 208 로 주문이 멈췄다. 보관 자리·NG 트레이처럼 건너뛰고 경고만 남긴다.
            #        상자 꺼내기는 교시 좌표(cell.yaml BOX_ABOVE_<종류>·BOX_PICK_<종류>)로 간다
            unmeasured.append("상자 대기 자리")
        req.targets.append(_pose_at(cfg.box_jig.xyz_or_zero))
        req.yaws.append(float(cfg.box_jig.yaw_or_zero))
        labels.append("지그")
        for job in bb.order.holes:
            req.targets.append(job.target.pose)
            req.yaws.append(float(job.target.yaw))
            labels.append(f"구멍 {job.hole_index}")
        # 주문이 쓰는 보관 자리마다 한 점: 자리 중심에 놓인 블록의 윗면 (제안).
        # 아직 재지 않은(null) 자리는 넣지 못하므로 이름을 모아 경고로 남긴다.
        # [팀원과 상의가 필요] (B) D10 4.2의 3번은 '자리 안 네 귀퉁이의 블록 위치'와 '관찰
        # 자세(SLOT_VIEW_Sn)'를 적었다. cell.yaml 에 자리의 크기가 없어 귀퉁이를 계산할 수
        # 없고, 관찰 자세는 관절 자세라 targets(위치, D09 7.2)로 넘길 방법이 없다
        # dict.fromkeys: 같은 자리를 여러 구멍이 써도 한 번만, 처음 나온 순서대로 남긴다
        for slot_id in dict.fromkeys(job.slot_id for job in bb.order.holes):
            slot = cfg.slots[slot_id]
            product = next(p for p in cfg.products.values() if p.slot_id == slot_id)
            point = slot_reach_point(slot.center_xy_m, slot.floor_z_m, product.stack_height_m)
            if point is None:
                unmeasured.append(f"자리 {slot_id}")
                continue
            req.targets.append(_pose_at(point))
            req.yaws.append(float(slot.yaw_rad or 0.0))
            labels.append(f"자리 {slot_id}")
        # NG 트레이: 놓는 점은 바닥 중심 한 곳이다. 방향 제약이 없어 yaw 는 0 으로 둔다
        tray = ng_tray_reach_point(cfg.ng_tray.center_xy_m, cfg.ng_tray.floor_z_m)
        if tray is None:
            unmeasured.append("NG 트레이")
        else:
            req.targets.append(_pose_at(tray))
            req.yaws.append(0.0)
            labels.append("NG 트레이")
        if unmeasured:
            node.get_logger().warn(
                "cell.yaml 값이 null 이라 CheckReach 로 확인하지 못한 목표: "
                + ", ".join(unmeasured)
            )
        bb.data["reach_labels"] = labels  # 닿지 않는 목표를 창에 이름으로 보이려고 적어 둔다
        return req

    def on_reach(res: Any) -> int:
        if res.code != OK:
            return res.code
        labels = bb.data.get("reach_labels", [])
        # reasons 와 이름이 reachable 보다 짧게 와도 죽지 않게 순번으로 꺼낸다.
        bad = [
            f"{labels[i] if i < len(labels) else i}: "
            f"{res.reasons[i] if i < len(res.reasons) else ''}"
            for i, ok in enumerate(res.reachable)
            if not ok
        ]
        if bad:
            bb.data["unreachable"] = bad  # 버튼 창에 보여 줄 목표와 사유 (D09 7.2)
            return ResultCode.MOTION_FAILED  # 로봇을 움직이지 않고 208로 정지
        return OK

    timeout = node.cfg.task.timeouts.vision_s
    return _seq(
        "OrderTree.Plan",
        [
            Check("PlanOrder", bb, plan),
            ServiceCall("CheckReach", node, bb, node.cl_check_reach, timeout, make_reach, on_reach),
        ],
    )


# ---------------- 05 처음: 상자 꺼내기 (D10 3.3 BoxPickTree, D06 4.2) ----------------
def _locate_request(bb: Any) -> Any:
    req = LocateBox.Request()
    req.expected_box_type = bb.order.box_type
    return req


def _jig_check(node: Any, *, check_occupied: bool = True, step: str = STEP_BOX_PLACE) -> list[Any]:
    """지그 위 상자를 다시 잰다: GoPose(BOX_VIEW) → LocateBox → HoleJob.target 을 잰 값으로 바꾼다.

    [호출] box_place 의 뒷부분 (상자를 지그에 놓은 직후), 그리고 구멍 작업이나 06 품질검사가
           204로 멈춘 뒤의 버튼 (build_resume_tree 의 relocate_box, D10 6.4의 2번)
    [인자] check_occupied: 주문한 구멍이 이미 차 있으면 204로 볼지. 빈 상자를 막 놓았을 때는
                           True, 구멍을 채우던 중에 다시 잴 때는 False (채운 구멍이 있다)
           step: 이 묶음이 도는 동안의 단계 이름. ""이면 지금 단계 이름을 그대로 둔다
    [주의] 종류가 주문과 다르거나, 주문한 구멍이 응답에 없거나 (check_occupied 일 때) 이미
           차 있으면 204(T6)다 (D10 3.3 "지그에서 잰 LocateBox 결과가 틀리면 T6(204)").
           A는 이 LocateBox 때의 상자 위치를 기억해 InspectBox 에서 상자가 움직였는지 견준다
           (D08 5.4). 그래서 상자를 바로 놓은 뒤에는 이 묶음을 다시 돌려야 204가 풀린다.
    """
    bb = node.bb

    def on_locate(res: Any) -> int:
        code = int(res.code)
        if code == OK:
            targets = {hole.hole_index: hole for hole in res.holes}
            found = [targets.get(job.hole_index) for job in bb.order.holes]
            # 응답에 없는 구멍이 있거나, 빈 상자여야 하는데 차 있는 구멍이 있는지
            bad_hole = any(t is None or (check_occupied and t.occupied) for t in found)
            if res.box_type != bb.order.box_type or bad_hole:
                code = int(ResultCode.BOX_PROBLEM)
            else:
                for job, target in zip(bb.order.holes, found, strict=True):
                    job.target = target  # 계산한 값을 잰 값으로 바꾼다
        if code == ResultCode.BOX_PROBLEM:
            bb.data["box_case"] = "T6"
        return code

    timeout = node.cfg.task.timeouts.vision_s
    return [
        go_pose(node, POSE_BOX_VIEW, step=step),
        ServiceCall(
            "LocateBox(지그)",
            node,
            bb,
            node.cl_locate_box,
            timeout,
            lambda: _locate_request(bb),
            on_locate,
            step=step,
        ),
    ]


def build_box_pick_tree(
    node: Any, start_step: str = STEP_BOX_LOCATE
) -> py_trees.composites.Sequence:
    """상자 대기 자리에서 주문한 상자를 꺼내 지그에 놓는다 (phase 5 처음, 주문마다 한 번).

    [인자] start_step: STEP_BOX_LOCATE 면 처음부터. STEP_BOX_PLACE 면 지그의 상자 확인
           (GoPose(BOX_VIEW) → LocateBox)부터 — box_place 에서 멈춘 뒤의 RETRY (D10 6.3)
    [순서] box_locate : GoPose(BOX_STAGE_VIEW) → LocateBox(주문한 종류)
           box_pick   : Pick(SOURCE_BOX)
           box_place  : Place(TARGET_JIG) → GoPose(BOX_VIEW) → LocateBox → HoleJob.target
    [주의] 실패하면 재시도하지 않고 끝난다 (node.py 가 정지한다). Pick·Place 의 103·104·203은
           204로 바꾼다 (K3). 사례 번호는 블랙보드 data["box_case"] 에 적어 둔다:
           K1·K2 (대기 자리 LocateBox), K3 (옮기기), T6 (지그 확인).
    """
    bb = node.bb
    if start_step == STEP_BOX_PLACE:
        return _seq("BoxPickTree.jig_check", _jig_check(node))

    def on_stage_locate(res: Any) -> int:
        code = int(res.code)
        if code == OK and res.box_type != bb.order.box_type:
            code = int(ResultCode.BOX_PROBLEM)  # 다른 종류를 찾았다 (제안)
        if code == ResultCode.BOX_PROBLEM:
            # 응답의 box_type 이 비어 있으면 K1, 채워져 있으면 K2 (11/25 문강호 님 확인)
            bb.data["box_case"] = policy.box_locate_case(res.box_type)
        elif code == OK:
            bb.data["box_pose"] = res.box_pose  # Pick(SOURCE_BOX) 의 top_pose 로 넘긴다
        return code

    def make_pick() -> Any:
        goal = Pick.Goal()
        goal.source_type = int(PickSource.BOX)
        goal.slot_id = ""
        goal.hole_index = -1
        goal.item_code = bb.order.box_type
        goal.top_pose = bb.data["box_pose"]
        goal.grasp_yaw = 0.0
        # 상자 긴 벽 두께. 실측 전(null)이면 0이다 (제안, config.BoxStructure.grip_width_mm)
        goal.expected_width_mm = float(node.cfg.box_structure.grip_width_mm)
        return goal

    def on_pick(res: Any) -> int:
        bb.data["grip"] = res.grip
        # 빈손(103)이나 놓침(203)이 아니면 상자를 물고 있을 수 있다
        gone = (ResultCode.EMPTY_GRASP, ResultCode.DROPPED_UNKNOWN)
        bb.order.holding_box = res.code not in gone
        code = policy.box_move_code(res.code)
        if code == ResultCode.BOX_PROBLEM:
            bb.data["box_case"] = "K3"
        return code

    def make_place() -> Any:
        goal = Place.Goal()
        goal.target_type = int(PlaceTarget.JIG)
        goal.hole_index = -1
        goal.slot_id = ""
        # target_pose 는 비운다. B가 cell.yaml 의 box_jig 자세를 쓴다 (D07 7절)
        goal.yaw = 0.0
        goal.expected_width_mm = float(node.cfg.box_structure.grip_width_mm)
        return goal

    def on_place(res: Any) -> int:
        bb.data["grip_above"] = res.grip_above_target
        if res.code in (OK, ResultCode.DROPPED_UNKNOWN):
            bb.order.holding_box = False  # 놓았거나, 지그 위에서 이미 손에 없었다
        code = policy.box_move_code(res.code)
        if code == ResultCode.BOX_PROBLEM:
            bb.data["box_case"] = "K3"
        return code

    cfg = node.cfg.task
    return _seq(
        "BoxPickTree",
        [
            go_pose(node, POSE_BOX_STAGE_VIEW, step=STEP_BOX_LOCATE),
            ServiceCall(
                "LocateBox(상자 대기 자리)",
                node,
                bb,
                node.cl_locate_box,
                cfg.timeouts.vision_s,
                lambda: _locate_request(bb),
                on_stage_locate,
                step=STEP_BOX_LOCATE,
            ),
            ActionCall(
                "Pick(SOURCE_BOX)",
                node,
                bb,
                node.ac_pick,
                cfg.timeouts.pick_s,
                make_pick,
                on_pick,
                STEP_BOX_PICK,
            ),  # fmt: skip
            ActionCall(
                "Place(TARGET_JIG)",
                node,
                bb,
                node.ac_place,
                cfg.timeouts.place_s,
                make_place,
                on_place,
                STEP_BOX_PLACE,
            ),  # fmt: skip
            *_jig_check(node),
        ],
    )


# ---------------- 05 처음: 전체 보기 (D10 3.3 Overview, 7.5) ----------------
def build_order_overview_tree(node: Any) -> py_trees.composites.Sequence:
    """주문마다 한 번: GoPose(SHELF_VIEW_ALL) → EstimateStock(전체) → 재고 갱신.

    [주의] 재고파악 모드와 달리 HOME 을 거치지 않고, UNKNOWN 인 자리를 다시 보러 가지 않는다.
           그 품목을 집으러 갈 때 자리 위(SLOT_VIEW_Sn)에서 본다. full_scan 은 false 다 (D10 7.5).
    """
    return _seq(
        "OrderTree.Overview",
        [
            go_pose(node, POSE_SHELF_VIEW_ALL, step=STEP_OVERVIEW),
            _estimate_stock(node, POSE_SHELF_VIEW_ALL, [], step=STEP_OVERVIEW),
        ],
    )


# ---------------- 05 구멍 하나 (D10 3.3 HoleTree, D06 4.2) ----------------
def _detect_request(job: HoleJob) -> Any:
    req = DetectBlock.Request()
    req.slot_id = job.slot_id
    req.expected_item = job.item_code
    return req


def _observe_slot(node: Any, job: HoleJob) -> list[Any]:
    """1 자리 관찰: GoPose(SLOT_VIEW_Sn) → DetectBlock. 재고도 함께 고친다 (source "pick")."""
    bb = node.bb

    def on_response(res: Any) -> int:
        bb.data["detection"] = res.detection  # 집기와 재관찰이 읽는다
        # 개수는 A가 센 값을 그대로 쓴다 (D10 7.1). 정상일 때만 값이 채워진다 (D08 5.2)
        if res.code == OK:
            det = res.detection
            node.observe_slot(job.slot_id, det.count_estimate, det.top_height)
        elif res.code == ResultCode.OUT_OF_STOCK:
            node.observe_slot(job.slot_id, 0, node.floor_z(job.slot_id))  # 0개로 기록 (P1)
        return res.code

    timeout = node.cfg.task.timeouts.vision_s
    return [
        go_pose(node, slot_view_pose(job.slot_id), step=STEP_OBSERVE_SLOT),
        ServiceCall(
            "DetectBlock",
            node,
            bb,
            node.cl_detect_block,
            timeout,
            lambda: _detect_request(job),
            on_response,
        ),  # fmt: skip
    ]


def _pick_from_slot(node: Any, job: HoleJob) -> list[Any]:
    """2 집기 + 3 검사 지점 ①: Pick(SOURCE_SLOT) → 그리퍼 간격 판정."""
    bb = node.bb

    def fill(goal: Any) -> None:
        detection = bb.data["detection"]
        goal.source_type = int(PickSource.SLOT)
        goal.slot_id = job.slot_id
        goal.item_code = job.item_code
        goal.top_pose = detection.top_pose
        goal.grasp_yaw = detection.grasp_yaw  # 180° 차이 나는 두 방향의 선택은 B가 한다

    def checkpoint() -> int:
        grip = bb.data["grip"]
        code = policy.judge_pick(grip.state, grip.verified)
        if code == ResultCode.EMPTY_GRASP:
            bb.order.holding = False
        return code

    return [
        _pick(node, "Pick(SOURCE_SLOT)", fill, step=STEP_PICK),
        Check("검사 지점 ①", bb, checkpoint),
    ]


def _reobserve(node: Any, job: HoleJob) -> list[Any]:
    """4 자리 재관찰: DetectBlock → 집기 전과 개수·위치를 견줌 → 통과하면 재고 −1 (FR-202).

    [주의] 이 단계에서는 블록을 들고 있다. DetectBlock 의 응답에서는 개수와 고른 블록의
           위치만 쓰고, 그것을 얻지 못하면 그 코드로 끝난다 (node.py 가 재시도 없이 정지한다).
           판정이 203이면 든 상태(OrderContext.holding)를 Pick 결과의 GripState 로 정한다
           (policy.holding_after_reobserve_drop).
    """
    bb = node.bb
    product = node.cfg.products[job.item_code]

    def on_response(res: Any) -> int:
        # 다음 블록에 관한 코드(102, 201)나 자리가 비었다는 답(301)은 이번 집기의 실패가
        # 아니다 (policy.slot_view).
        view = policy.slot_view(res.code, res.detection)
        if view is None:
            # 판정에 쓸 값을 얻지 못했다. 블록을 든 채이므로 그 코드로 정지한다 (자동 재시도 없음)
            return res.code if res.code != OK else ResultCode.NODE_TIMEOUT
        bb.data["after_view"] = view
        return OK

    def judge() -> int:
        detection = bb.data["detection"]
        before = policy.slot_view(OK, detection)  # 집기 전 관찰은 OK 였다
        after = bb.data["after_view"]
        code = policy.judge_reobserve(
            before=before,
            after=after,
            stack_height_m=product.stack_height_m,
            grip_state=bb.data["grip"].state,
            cfg=node.cfg.task,
        )
        if code == OK:
            # 재고의 top_height: 재관찰에서 본 값. 자리가 비었으면 바닥 높이, 값이 비어
            # 왔으면(102·201) 집기 전 값을 그대로 둔다
            if after.top_m is not None:
                top = after.top_m
            elif after.count == 0:
                top = node.floor_z(job.slot_id)
            else:
                top = float(detection.top_height)
            node.minus_one(job.slot_id, after.count, top)
        elif code == ResultCode.DROPPED_UNKNOWN:
            # 203(T2): 자리 상태가 예상과 다르다. 손이 비었는지는 그리퍼 간격으로 정한다.
            # 든 채로 멈췄으면 관리자 버튼 뒤에 그 블록을 NG 트레이에 놓는다 (제안)
            grip = bb.data["grip"]
            bb.order.holding = policy.holding_after_reobserve_drop(grip.state, grip.verified)
        else:
            bb.order.holding = False  # 105(T1): 집은 위치에 블록이 그대로다. 자리로 돌아갔다
        return code

    timeout = node.cfg.task.timeouts.vision_s
    return [
        ServiceCall(
            "DetectBlock(재관찰)",
            node,
            bb,
            node.cl_detect_block,
            timeout,
            lambda: _detect_request(job),
            on_response,
            step=STEP_REOBSERVE,
        ),  # fmt: skip
        Check("재관찰 판정", bb, judge),
    ]


def _transit_check(node: Any, job: HoleJob) -> list[Any]:
    """5 검사 지점 ②: GoPose(TRANSIT|WEBCAM_CHECK) → GetGripState → (CheckHeldBlock)."""
    bb = node.bb
    use_webcam = node.cfg.task.use_webcam
    children: list[Any] = [
        go_pose(node, POSE_WEBCAM_CHECK if use_webcam else POSE_TRANSIT, step=STEP_TRANSIT_CHECK),
        _get_grip_state(node),
    ]
    bb.data["held_code"] = None  # 웹캠을 끄면 None 인 채로 판정에 들어간다
    if use_webcam:  # task.yaml use_webcam 이 false면 이 호출을 건너뛴다 (D06 11절 6번)

        def make_request() -> Any:
            req = CheckHeldBlock.Request()
            req.expected_item = job.item_code
            return req

        def on_response(res: Any) -> int:
            bb.data["held_code"] = res.code  # 판정은 아래 Check 가 한다
            return OK

        timeout = node.cfg.task.timeouts.vision_s
        children.append(
            ServiceCall(
                "CheckHeldBlock",
                node,
                bb,
                node.cl_check_held_block,
                timeout,
                make_request,
                on_response,
            )  # fmt: skip
        )

    def judge() -> int:
        grip = bb.data["grip"]
        code = policy.judge_transit(grip.state, grip.verified, bb.data["held_code"])
        if code == ResultCode.DROPPED_UNKNOWN:
            bb.order.holding = False
        return code

    children.append(Check("검사 지점 ②", bb, judge))
    return children


def _place_in_hole(node: Any, job: HoleJob) -> list[Any]:
    """6 검사 지점 ③과 끼우기: Place(TARGET_HOLE). 구멍 위 간격 확인은 B가 한다 (T5)."""

    def fill(goal: Any) -> None:
        goal.target_type = int(PlaceTarget.HOLE)
        goal.hole_index = job.hole_index
        goal.target_pose = job.target.pose  # LocateBox 가 준 구멍 윗면 중심
        goal.yaw = job.target.yaw

    return [_place(node, "Place(TARGET_HOLE)", fill, step=STEP_PLACE)]


def _inspect_one_hole(node: Any, job: HoleJob, step: str, judge: Callable[[Any], int]) -> list[Any]:
    """구멍 하나를 검사하는 행동 묶음: GoPose(BOX_VIEW) → InspectBox([그 구멍]).

    [호출] 끼운 직후 확인(_post_insert_check)과 '확인 후 계속' 뒤 확인(build_manual_check_tree)
    [인자] step: 이 묶음이 도는 동안의 단계 이름 (TaskState.step)
           judge: 검사 응답을 받아 결과 코드를 돌려주는 함수. 그 구멍의 verdict 는
                  job.verdict 와 블랙보드 last_verdict 에 먼저 적어 둔 뒤에 부른다
    [반환] 행동 목록
    """
    bb = node.bb

    def make_request() -> Any:
        item = OrderItem()
        item.hole_index = job.hole_index
        item.item_code = job.item_code
        req = InspectBox.Request()
        req.expected = [item]  # 그 구멍 하나만 검사한다
        return req

    def on_response(res: Any) -> int:
        # 1) 검사 자체가 실패했으면 그 코드로 끝낸다
        if res.code != OK:
            return res.code  # 204: 상자가 어긋남 → 정지
        if not res.holes:
            return ResultCode.NODE_TIMEOUT  # 응답이 비어 있으면 판정할 수 없다 ('모르면 멈춤')
        # 2) 그 구멍의 판정을 적어 두고, 결과 코드는 judge 가 정한다
        job.verdict = res.holes[0].verdict
        bb.last_verdict = job.verdict
        return judge(res)

    timeout = node.cfg.task.timeouts.vision_s
    return [
        go_pose(node, POSE_BOX_VIEW, step=step),
        ServiceCall(
            "InspectBox(구멍)", node, bb, node.cl_inspect_box, timeout, make_request, on_response
        ),
    ]


def _post_insert_check(node: Any, job: HoleJob) -> list[Any]:
    """7 끼운 직후 확인: GoPose(BOX_VIEW) → InspectBox([그 구멍]).

    [반환] 행동 목록. 실패 코드는 policy.judge_post_insert 가 정한다:
           107 덜 끼움 / 108 다른 블록 / 구멍이 비었으면 109(떨어진 블록을 집을 수 있음),
           205(집을 수 없음), 203(블록을 찾지 못함)
    """
    bb = node.bb

    def judge(res: Any) -> int:
        # 1) 그 구멍의 판정과, 같은 응답에 실린 '상자 위 남는 블록'으로 결과 코드를 정한다
        flags = policy.extra_block_flags(len(res.extra_block_poses), res.extra_block_graspable)
        code = policy.judge_post_insert(job.verdict, flags)
        # 2) 구멍이 비었고 집을 수 있는 블록이 있으면(109) 그 자세를 적어 둔다.
        #    재시도 전 동작 Pick(SOURCE_POSE) 가 이 자세로 집는다 (FR-310).
        if code == ResultCode.HOLE_EMPTY:
            bb.data["extra_block_pose"] = res.extra_block_poses[policy.first_graspable(flags)]
        return code

    return _inspect_one_hole(node, job, STEP_POST_INSERT_CHECK, judge)


def build_manual_check_tree(node: Any, job: HoleJob) -> py_trees.composites.Sequence:
    """'확인 후 계속' 뒤 확인 트리: GoPose(BOX_VIEW) → InspectBox([그 구멍]).

    [호출] node.py 가 MANUAL_DONE 을 받고 SAFE_LIFT(와 NG 트레이 놓기)를 마친 뒤 (D06 전이 10)
    [반환] 합격이면 SUCCESS. 불합격이면 FAILURE 이고 코드는 policy.judge_manual_check 가 정한다
           (107 덜 끼움 / 108 다른 블록 / 109 비어 있음)
    """
    children = _inspect_one_hole(
        node, job, STEP_MANUAL_CHECK, lambda res: policy.judge_manual_check(job.verdict)
    )
    return _seq(f"ManualCheck({job.hole_index})", children)


def _pre_action(node: Any, job: HoleJob, action: str) -> Any:
    """재시도 전 동작 하나를 행동으로 만든다 (D10 5.3).

    [주의] 이 동작이 실패하면 다시 재시도하지 않고 그 코드로 정지한다 (제안).
           node.py 가 '재시도 전 동작 중'임을 보고 그렇게 처리한다.
    """
    bb = node.bb
    if action == policy.PRE_PLACE_SHELF_SLOT:

        def fill_shelf(goal: Any) -> None:
            detection = bb.data["detection"]
            goal.target_type = int(PlaceTarget.SHELF_SLOT)
            goal.slot_id = job.slot_id
            goal.target_pose = detection.top_pose  # 집기 전에 관찰한, 블록이 원래 있던 위치
            goal.yaw = detection.grasp_yaw

        return _place(node, "Place(TARGET_SHELF_SLOT)", fill_shelf)
    if action == policy.PRE_PLACE_NG_TRAY:
        return place_ng_tray(node)
    if action == policy.PRE_PICK_SOURCE_HOLE:

        def fill_hole(goal: Any) -> None:
            goal.source_type = int(PickSource.HOLE)
            goal.hole_index = job.hole_index
            goal.item_code = job.item_code
            goal.top_pose = job.target.pose
            goal.grasp_yaw = job.target.yaw

        return _pick(node, "Pick(SOURCE_HOLE)", fill_hole)
    if action == policy.PRE_PICK_SOURCE_POSE:

        def fill_pose(goal: Any) -> None:
            # 끼운 직후 확인이 적어 둔, 상자 위에 떨어진 블록의 윗면 중심 자세로 집는다.
            # SOURCE_POSE 는 top_pose 만 쓴다 (Pick.action). 자리·구멍 번호는 채우지 않는다.
            goal.source_type = int(PickSource.POSE)
            goal.item_code = job.item_code
            goal.top_pose = bb.data["extra_block_pose"]

        # 떨어진 블록을 다시 집는 동안의 단계 이름은 reinsert 다 (D10 3.3, D11 5.2)
        return _pick(node, "Pick(SOURCE_POSE)", fill_pose, step=STEP_REINSERT)
    raise ValueError(f"모르는 재시도 전 동작: {action}")


def place_ng_tray(node: Any) -> ActionCall:
    """든 블록을 NG 트레이에 놓는다. 위치는 B가 cell.yaml ng_tray 에서 읽는다."""

    def fill(goal: Any) -> None:
        goal.target_type = int(PlaceTarget.NG_TRAY)
        # target_pose 는 채우지 않는다. NG 트레이는 놓는 지점이 하나다 (D12 7.2).

    return _place(node, "Place(TARGET_NG_TRAY)", fill)


# ---------------- 시연 모드 구멍 트리 (12-02 박봉현, 문서 밖 추가) ----------------
#: 시연 모드에서 쓸 수 있는 재시도 전 동작. 나머지(자리에 되돌려 놓기, 구멍·상자 위에서
#: 다시 집기)는 카메라가 준 위치가 있어야 해서 시연 모드에서는 하지 않는다.
DEMO_PRE_ACTIONS = (policy.PRE_PLACE_NG_TRAY,)
#: 이 단계부터 다시 하라는 재시도는 '집기부터' 한다 (아직 블록을 들지 않음)
_DEMO_FROM_PICK = (STEP_OBSERVE_SLOT, STEP_PICK)
#: 이 단계부터 다시 하라는 재시도는 '놓기부터' 한다 (이미 블록을 들었음)
_DEMO_FROM_PLACE = (STEP_REOBSERVE, STEP_TRANSIT_CHECK, STEP_PLACE, STEP_REINSERT)


def demo_steps(start_step: str) -> tuple[str, ...]:
    """시연 모드 구멍 트리의 단계: (pick, place) 또는 (place,) 또는 () (끼운 뒤 확인부터면 끝)."""
    if start_step in _DEMO_FROM_PLACE:
        return (STEP_PLACE,)
    if start_step == STEP_POST_INSERT_CHECK:
        return ()
    return (STEP_PICK, STEP_PLACE)


def build_demo_hole_tree(
    node: Any,
    job: HoleJob,
    start_step: str = STEP_PICK,
    pre_actions: Sequence[str] = (),
) -> py_trees.composites.Sequence:
    """시연 모드의 구멍 하나: Pick(SOURCE_SLOT) → 검사 지점 ① → Place(TARGET_HOLE).

    [호출] node.py _start_hole (task.yaml demo_mode: true 일 때)
    [주의] top_pose·target_pose 를 비워(0) 보낸다. kitting_motion 은 pose 가 비어 있고
           cell.yaml 에 SLOT_ABOVE_<slot_id>·SLOT_PICK_<slot_id>, HOLE_ABOVE_<n>·HOLE_PLACE_<n> 가
           있으면 고정 자세로 움직인다 (README 7.2.7). 자리 관찰·재관찰·이송 확인·끼운 뒤 확인은 없다.
           재시도 단계는 policy 가 정한 그대로 받아, 들기 전이면 집기부터, 든 뒤면 놓기부터 한다.
    """
    bb = node.bb
    children: list[Any] = [
        _pre_action(node, job, action) for action in pre_actions if action in DEMO_PRE_ACTIONS
    ]
    steps = demo_steps(start_step)
    if STEP_PICK in steps:

        def fill_pick(goal: Any) -> None:
            goal.source_type = int(PickSource.SLOT)
            goal.slot_id = job.slot_id
            goal.item_code = job.item_code
            # top_pose 는 채우지 않는다 (0). grasp_yaw 도 0: 손목 방향은 SLOT_ABOVE 자세 그대로

        def checkpoint() -> int:
            grip = bb.data["grip"]
            code = policy.judge_pick(grip.state, grip.verified)
            if code == ResultCode.EMPTY_GRASP:
                bb.order.holding = False
            return code

        children += [
            _pick(node, "Pick(SOURCE_SLOT, 고정 자세)", fill_pick, step=STEP_PICK),
            Check("검사 지점 ①", bb, checkpoint),
        ]
    if STEP_PLACE in steps:

        def fill_place(goal: Any) -> None:
            goal.target_type = int(PlaceTarget.HOLE)
            goal.hole_index = job.hole_index
            # target_pose 는 채우지 않는다 (0). yaw 도 0: HOLE_ABOVE 자세 그대로

        children.append(
            _place(node, "Place(TARGET_HOLE, 고정 자세)", fill_place, step=STEP_PLACE)
        )
    return _seq(f"DemoHoleTree({job.hole_index})", children)


def build_demo_box_tree(node: Any, start_step: str = STEP_BOX_PICK) -> py_trees.composites.Sequence:
    """시연 모드의 상자 꺼내기: Pick(SOURCE_BOX) → Place(TARGET_JIG). 둘 다 고정 자세.

    [호출] node.py _start_demo_box_pick (task.yaml demo_mode·demo_box_pick 이 true 일 때 주문마다 한 번,
           그리고 상자 꺼내기에서 멈춘 뒤의 [재시도])
    [인자] start_step: STEP_BOX_PICK 이면 꺼내기부터, STEP_BOX_PLACE 면 지그에 놓기부터
           (상자를 든 채 멈춘 뒤의 재시도)
    [주의] top_pose·target_pose 를 비워(0) 보낸다. kitting_motion 은 Pick(SOURCE_BOX) 를 늘 cell.yaml
           BOX_ABOVE_<종류>·BOX_PICK_<종류> 로, Place(TARGET_JIG) 를 (TRANSIT) → JIG_ABOVE·JIG_PLACE 로
           옮긴다. LocateBox·지그 위 상자 확인(BOX_VIEW)은 하지 않는다 (12-02 박봉현, 문서 밖 추가).
           103·104·203 은 원래 상자 꺼내기처럼 204(K3)로 바꾼다 (policy.box_move_code).
    """
    bb = node.bb
    cfg = node.cfg.task
    width = float(node.cfg.box_structure.grip_width_mm)

    def make_pick() -> Any:
        goal = Pick.Goal()
        goal.source_type = int(PickSource.BOX)
        goal.slot_id = ""
        goal.hole_index = -1
        goal.item_code = bb.order.box_type  # kitting_motion 이 BOX_ABOVE_<item_code> 를 찾는다
        goal.grasp_yaw = 0.0
        goal.expected_width_mm = width
        return goal

    def on_pick(res: Any) -> int:
        bb.data["grip"] = res.grip
        gone = (ResultCode.EMPTY_GRASP, ResultCode.DROPPED_UNKNOWN)
        bb.order.holding_box = res.code not in gone
        code = policy.box_move_code(res.code)
        if code == ResultCode.BOX_PROBLEM:
            bb.data["box_case"] = "K3"
        return code

    def make_place() -> Any:
        goal = Place.Goal()
        goal.target_type = int(PlaceTarget.JIG)
        goal.hole_index = -1
        goal.slot_id = ""
        goal.yaw = 0.0
        goal.expected_width_mm = width
        return goal

    def on_place(res: Any) -> int:
        bb.data["grip_above"] = res.grip_above_target
        if res.code in (OK, ResultCode.DROPPED_UNKNOWN):
            bb.order.holding_box = False
        code = policy.box_move_code(res.code)
        if code == ResultCode.BOX_PROBLEM:
            bb.data["box_case"] = "K3"
        return code

    children: list[Any] = []
    if start_step != STEP_BOX_PLACE:
        children.append(
            ActionCall(
                "Pick(SOURCE_BOX, 고정 자세)",
                node,
                bb,
                node.ac_pick,
                cfg.timeouts.pick_s,
                make_pick,
                on_pick,
                STEP_BOX_PICK,
            )
        )
    children.append(
        ActionCall(
            "Place(TARGET_JIG, 고정 자세)",
            node,
            bb,
            node.ac_place,
            cfg.timeouts.place_s,
            make_place,
            on_place,
            STEP_BOX_PLACE,
        )
    )
    return _seq("DemoBoxTree", children)


def build_hole_tree(
    node: Any,
    job: HoleJob,
    start_step: str = STEP_OBSERVE_SLOT,
    pre_actions: Sequence[str] = (),
) -> py_trees.composites.Sequence:
    """구멍 하나의 트리를 만든다.

    [인자] start_step: 이 단계부터 시작한다 (재시도·재개 때 policy 가 정한다)
           pre_actions: 시작 전에 먼저 할 동작 (policy.PRE_*)
    [순서] observe_slot → pick → reobserve → transit_check → place → post_insert_check
    """
    builders = {
        STEP_OBSERVE_SLOT: _observe_slot,
        STEP_PICK: _pick_from_slot,
        STEP_REOBSERVE: _reobserve,
        STEP_TRANSIT_CHECK: _transit_check,
        STEP_PLACE: _place_in_hole,
        STEP_POST_INSERT_CHECK: _post_insert_check,
    }
    children: list[Any] = [_pre_action(node, job, action) for action in pre_actions]
    for step in HOLE_STEPS[HOLE_STEPS.index(start_step) :]:
        # 끼운 직후 확인은 task.yaml post_insert_check 가 false면 건너뛴다 (D06 11절 5번)
        if step == STEP_POST_INSERT_CHECK and not node.cfg.task.post_insert_check:
            continue
        children += builders[step](node, job)
    return _seq(f"HoleTree({job.hole_index})", children)


# ---------------- 06 품질검사 (D10 5.4, FR-401) ----------------
def build_inspect_tree(node: Any) -> py_trees.composites.Sequence:
    """06 품질검사 트리: GoPose(BOX_VIEW) → InspectBox(전체).

    [반환] 검사를 마치면 SUCCESS 다 (불합격 구멍이 있어도). 검사를 하지 못하면 FAILURE
           (이동 실패, 204 상자 문제 등).
    [순서] 검사 결과는 블랙보드 data 에 두고, 합격·07 복구·정지는 node.py 가
           policy.plan_recovery 로 가른다:
             "inspect_codes"      {구멍 번호: 결과 코드} (policy.judge_inspection)
             "extra_block_poses"  포장 위 남는 블록의 자세 목록 (Q5)
             "extra_block_flags"  그 블록마다 집을 수 있는지 (자세와 같은 순서)
    """
    bb = node.bb

    def make_request() -> Any:
        req = InspectBox.Request()
        for job in bb.order.holes:
            if job.status == HOLE_SKIPPED:
                continue  # '다음으로 건너뛰기'로 건너뛴 구멍은 검사에서 뺀다
            item = OrderItem()
            item.hole_index = job.hole_index
            item.item_code = job.item_code
            req.expected.append(item)
        req.skipped_holes = bb.order.skipped_holes
        return req

    def on_response(res: Any) -> int:
        if res.code != OK:
            return res.code  # 204 (Q6): 아무것도 고치지 않고 정지
        #: 검사한 구멍마다 (구멍 번호, verdict, 구멍 상태). 주문에 없는 번호는 뺀다
        seen: list[tuple[int, int, int]] = []
        for hole in res.holes:
            try:
                job = bb.order.job(hole.hole_index)
            except KeyError:
                # 주문에 없는 구멍 번호가 응답에 섞여 있다. 그 구멍만 건너뛰고 경고로 남긴다
                node.get_logger().warn(
                    f"InspectBox 응답에 주문에 없는 구멍 {hole.hole_index}이(가) 있어 건너뜁니다"
                )
                continue
            job.verdict = hole.verdict
            seen.append((hole.hole_index, hole.verdict, job.status))
        # 로봇이 끼운 구멍이 비었을 때 109로 고칠지 203으로 멈출지는 상자 위의 남는 블록 수에
        # 달려 있다 (11/25 팀과 정함). 그래서 남는 블록 수를 판정에 함께 넘긴다
        codes = policy.judge_inspection(seen, len(res.extra_block_poses))
        bb.data["inspect_codes"] = codes  # node.py 가 AttemptRecord 와 복구에 쓴다
        bb.data["extra_block_poses"] = list(res.extra_block_poses)
        bb.data["extra_block_flags"] = policy.extra_block_flags(
            len(res.extra_block_poses), res.extra_block_graspable
        )
        return OK  # 검사는 마쳤다. 불합격 처리는 node.py 가 한다

    timeout = node.cfg.task.timeouts.vision_s
    return _seq(
        "OrderTree.Inspect",
        [
            go_pose(node, POSE_BOX_VIEW, step=STEP_INSPECT),
            ServiceCall(
                "InspectBox(전체)",
                node,
                bb,
                node.cl_inspect_box,
                timeout,
                make_request,
                on_response,
            ),
        ],
    )


def build_clear_extra_tree(node: Any, poses: Sequence[Any]) -> py_trees.composites.Sequence:
    """07 복구: 포장 위 남는 블록(Q5)을 하나씩 집어 NG 트레이에 놓는다.

    [호출] node.py 가 06 검사에서 '집을 수 있는 남는 블록'을 받았을 때. 끝나면 불합격
           구멍을 고치고 다시 검사한다.
    [인자] poses: 치울 블록의 윗면 중심 자세 목록 (InspectBox 의 extra_block_poses 에서 고른 것)
    [순서] 블록마다 Pick(SOURCE_POSE, top_pose = 그 자세) → Place(TARGET_NG_TRAY)
    [주의] 어떤 품목인지 모르므로 item_code 는 비워 둔다 (제안, B 확인 필요).
           하나라도 실패하면 그 코드로 끝난다.
    """
    children: list[Any] = []
    # enumerate(..., start=1): 순번을 1부터 매긴다 (행동 이름에만 쓴다)
    for number, pose in enumerate(poses, start=1):

        def fill(goal: Any, pose: Any = pose) -> None:
            # pose=pose: 반복문 안에서 만든 함수가 '그때의' 자세를 기억하게 한다.
            # SOURCE_POSE 는 top_pose 만 쓴다 (Pick.action). 자리·구멍 번호는 채우지 않는다.
            goal.source_type = int(PickSource.POSE)
            goal.top_pose = pose

        children += [_pick(node, f"Pick(SOURCE_POSE #{number})", fill), place_ng_tray(node)]
    return _seq("ClearExtraBlocks", children)


# ---------------- 정지 뒤 재개와 마무리 (D10 6.3, 6.4) ----------------
def build_resume_tree(
    node: Any,
    *,
    to_ng_tray: bool = False,
    go_home: bool = False,
    relocate_box: bool = False,
    open_gripper: bool = False,
) -> py_trees.composites.Sequence:
    """정지 뒤 첫 동작 묶음: SAFE_LIFT → (든 블록을 NG 트레이에) → (상자 다시 재기) → (HOME).

    [!] 정지 뒤 첫 동작은 버튼과 관계없이 항상 SAFE_LIFT 다 (FR-507, 11/18 확정).
    [인자] to_ng_tray: 블록을 들고 있어 NG 트레이에 놓아야 하는지 (NEXT, ABORT, MANUAL_DONE)
           go_home: 끝에 HOME 으로 갈지 (ABORT)
           relocate_box: 204(상자가 어긋남)로 멈춘 뒤 상자를 계속 쓰는 버튼인지
                         (policy.needs_box_relocate). True 면 GoPose(BOX_VIEW) 와 LocateBox 로
                         HoleJob.target 을 다시 구한다 (D10 6.4의 2번). 관리자가 상자를 바로
                         놓은 뒤 누른다
           open_gripper: SAFE_LIFT 뒤 그리퍼만 연다 (시연 모드: NG 트레이 대신 사람이 블록을 받음)
    """
    children: list[Any] = [go_pose(node, POSE_SAFE_LIFT)]
    if open_gripper:
        children.append(go_pose(node, POSE_GRIP_OPEN))
    if to_ng_tray:
        children.append(place_ng_tray(node))
    if relocate_box:
        # 구멍을 채우던 중이라 찬 구멍이 있다. 단계 이름은 멈춘 단계 그대로 둔다
        children += _jig_check(node, check_occupied=False, step="")
    if go_home:
        children.append(go_pose(node, POSE_HOME))
    return _seq("Resume", children)


def build_home_tree(node: Any) -> py_trees.composites.Sequence:
    """HOME 으로 돌아간다 (08 기록 뒤, 보충 대기에 들어갈 때)."""
    return _seq("Home", [go_pose(node, POSE_HOME)])
