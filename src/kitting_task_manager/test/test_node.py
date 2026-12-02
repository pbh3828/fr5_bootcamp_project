"""
==============================================================================
test_node.py
node.py 의 흐름(주문 → 정지 → 버튼 → 보고서)을 가짜 셀에 물려 돌려 보는 시험이다.

판단 함수는 test_policy.py 가, 트리 배선은 test_trees.py 가 맡는다. 여기서는 그 둘을
잇는 node.py 가 상태 전이, 버튼 처리, 기록을 제대로 하는지 본다.

[사용] ROS 환경에서만 돌아간다 (kitting_interfaces 를 빌드하고 source 한 뒤, py_trees 필요):
         colcon test --packages-select kitting_task_manager
       ROS나 py_trees 가 없으면 이 파일의 시험은 건너뛴다(skip).
[주의] 진짜 노드를 하나 만들지만 다른 노드는 띄우지 않는다. 통신은 ros_fakes.py 의 가짜로
       바꿔 끼우고 tick 을 직접 부른다. 실제 셀과 섞이지 않게 ROS_DOMAIN_ID 를 따로 쓰고
       이 PC 안에서만 통신하게 한다 (ROS_LOCALHOST_ONLY).
[!] 건너뛸 때 pytest.importorskip 을 쓰지 않는다 (test_trees.py 머리말 참고).
[근거] D06 3.2 (전이), 4절 (호출 순서), D07 5.2 (AttemptRecord), 6.5 (버튼 창)
==============================================================================
"""

import os
import shutil
from dataclasses import replace
from types import SimpleNamespace

import pytest
import yaml

from kitting_task_manager.codes import TaskStateValue as S

try:
    import py_trees  # noqa: F401  (노드를 만들 수 있는지 확인만 한다)
    import rclpy
    from py_trees.common import Status
    from ros_fakes import BASIC_ITEMS, Deferred, NodeRig

    from kitting_interfaces import action, msg, srv
    from kitting_task_manager.tree.behaviours import ActionCall, Blackboard

    MISSING = ""
except ImportError as exc:  # ROS 없이 돌릴 때
    MISSING = str(exc)

# pytestmark: 이 파일의 모든 시험에 붙는 표시. 조건이 참이면 시험을 건너뛴다.
pytestmark = pytest.mark.skipif(bool(MISSING), reason=f"ROS·py_trees 가 필요하다: {MISSING}")

#: 이 시험만 쓰는 ROS 도메인 번호 (실제 셀과 섞이지 않게 한다)
TEST_DOMAIN_ID = "231"

#: BASIC_ITEMS 주문에서 가장 먼저 끼우는 구멍. 크기가 작은 것부터 끼우므로 1x1 가운데
#: 번호가 가장 작은 구멍 3이다 (planner.plan_order, 12-01 시나리오 변경)
FIRST_HOLE = 3
#: 주문을 끝까지 했을 때 그 구멍의 자리(S1)에서 정상으로 집는 횟수. 구멍 3과 구멍 6이
#: 같은 품목(1x1_yellow)이라 다시 집지 않아도 두 번이다
FIRST_SLOT_PICKS = 2


# scope="module": 이 파일의 시험 전체에서 한 번만 준비한다.
@pytest.fixture(scope="module")
def ros(tmp_path_factory, config_dir):
    """rclpy 를 켜고, 저장소 설정의 사본을 노드의 config_dir 파라미터로 넘긴다."""
    # 1) 설정 사본: 주문 번호 파일(state_file)을 임시 폴더에 두어 홈 폴더를 건드리지 않는다
    folder = tmp_path_factory.mktemp("config")
    for name in os.listdir(config_dir):
        shutil.copy(os.path.join(config_dir, name), folder / name)
    with open(folder / "task.yaml", encoding="utf-8") as f:
        task = yaml.safe_load(f)
    task["state_file"] = str(folder / "state.json")
    # 시연 모드(task.yaml demo_mode)는 끄고 원래 흐름을 시험한다. 시연 모드는 아래 시험이 켠다
    task["demo_mode"] = False
    task["demo_box_pick"] = False  # 시연 모드 상자 꺼내기도 아래 시험이 켠다
    with open(folder / "task.yaml", "w", encoding="utf-8") as f:
        yaml.safe_dump(task, f, allow_unicode=True)
    # 2) 다른 ROS 프로그램과 섞이지 않게 한 뒤 rclpy 를 켠다
    saved = {key: os.environ.get(key) for key in ("ROS_DOMAIN_ID", "ROS_LOCALHOST_ONLY")}
    os.environ.update(ROS_DOMAIN_ID=TEST_DOMAIN_ID, ROS_LOCALHOST_ONLY="1")
    rclpy.init(args=["--ros-args", "-p", f"config_dir:={folder}"])
    yield
    rclpy.shutdown()
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


@pytest.fixture
def rig(ros):
    """IDLE 까지 올라온 노드 + 가짜 셀."""
    rig = NodeRig()
    rig.boot()
    yield rig
    rig.node.destroy_node()


def _actions(report):
    """보고서에서 관리자 버튼이 적힌 기록만 (구멍, 단계, 코드, 버튼) 으로 뽑는다."""
    return [
        (a.hole_index, a.stage, a.code, a.operator_action)
        for a in report.attempts
        if a.operator_action
    ]


def _estop_when(rig, condition):
    """condition() 이 참이 되는 순간 화면 E-STOP 을 누르고, RESET 창이 열릴 때까지 돌린다."""
    assert rig.run_until(condition)
    rig.cell.soft_estop()
    assert rig.wait_prompt().allowed == ("RESET",)


# ---------------- 도구 확인 ----------------
def test_normal_order_completes(rig):
    """정상 주문: 구멍 9개를 끼우고 06 검사를 지나 COMPLETE 보고서를 낸 뒤 IDLE 로 돌아온다."""
    assert rig.submit().code == 0
    report = rig.wait_report()
    rig.settle()

    assert report.result == msg.OrderReport.COMPLETE
    assert rig.state == S.IDLE
    assert len(rig.cell.holes) == 9
    assert all(accepted for _, _, accepted in rig.cell.goals)  # 거부된 Goal 이 없다


# ---------------- 05 처음: 상자 꺼내기와 전체 보기 (D10 3.3, PT-8) ----------------
def test_order_flow_is_plan_box_pick_overview_holes(rig):
    """주문 흐름: 순서 계획 → 상자 꺼내기 → 전체 보기 → 구멍들. 04에서는 상자를 보지 않는다."""
    before = len(rig.cell.goals)  # 시작 점검과 재고파악의 동작은 뺀다
    rig.submit()
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    names = rig.cell.goal_names()[before:]
    # 첫 동작이 상자 대기 자리 관찰이다 (04 순서 계획은 로봇을 움직이지 않는다)
    assert names[:5] == [
        "go_pose:BOX_STAGE_VIEW",
        "box_pick",
        "box_place",
        "go_pose:BOX_VIEW",
        "go_pose:SHELF_VIEW_ALL",
    ]
    assert names[5].startswith("go_pose:SLOT_VIEW_")
    # 상자를 집고 놓는 Goal 의 내용 (D07 7절)
    pick = next(goal for name, goal, _ in rig.cell.goals if name == "box_pick")
    place = next(goal for name, goal, _ in rig.cell.goals if name == "box_place")
    assert (pick.source_type, pick.item_code) == (action.Pick.Goal.SOURCE_BOX, "BASIC")
    assert (pick.slot_id, pick.hole_index, pick.grasp_yaw) == ("", -1, 0.0)
    assert pick.top_pose.position.x == pytest.approx(0.2)  # 대기 자리 LocateBox 의 box_pose
    assert pick.expected_width_mm == pytest.approx(3.0)  # boxes.yaml 의 벽 두께 (11/26 실측)
    assert place.target_type == action.Place.Goal.TARGET_JIG
    assert place.target_pose.position.x == 0.0  # 놓을 곳은 비운다 (B가 box_jig 를 쓴다)
    assert place.expected_width_mm == pytest.approx(3.0)  # 벽 두께
    # 구멍 목표는 지그에서 잰 값으로 바뀌었다 (가짜 셀은 x = 0.4 + 구멍 x 를 돌려준다).
    # 처음 끼우는 구멍은 구멍 3 이고 boxes.yaml 의 x 는 34 mm 다
    hole_places = [g for name, g, _ in rig.cell.goals if name == "place"]
    assert hole_places[0].target_pose.position.x == pytest.approx(0.4 + 0.034)


def test_box_steps_are_published_with_phase_5_and_hole_minus_one(rig):
    """상자 꺼내기와 전체 보기 동안 phase 는 5, current_hole 은 -1 이다 (D07 5.2)."""
    rig.submit()
    rig.wait_report()

    seen = {}
    for m in rig.states.messages:
        if m.step in ("box_locate", "box_pick", "box_place", "overview"):
            seen.setdefault(m.step, (m.phase, m.current_hole, m.current_item))
    assert seen == {
        "box_locate": (5, -1, ""),
        "box_pick": (5, -1, ""),
        "box_place": (5, -1, ""),
        "overview": (5, -1, ""),
    }


def test_normal_order_report_has_one_box_pick_record(rig):
    """정상 주문의 기록: 상자 꺼내기 하나(구멍 -1), 구멍마다 시도 하나와 검사 하나 (D10 8.1)."""
    rig.submit()
    report = rig.wait_report()

    box = [a for a in report.attempts if a.stage == "box_pick"]
    assert [(a.hole_index, a.item_code, a.attempt, a.code) for a in box] == [(-1, "BASIC", 1, 0)]
    assert report.attempts[0].stage == "box_pick"  # 가장 먼저 남는다
    assert len(report.attempts) == 9 + 9 + 1


@pytest.mark.parametrize(
    "setup, case_id",
    [
        (lambda cell: setattr(cell, "box_at", ""), "K1"),  # 대기 자리에 상자가 없다
        (lambda cell: setattr(cell, "box_type", "PREMIUM"), "K2"),  # 다른 종류가 놓여 있다
        (lambda cell: cell.fail.update(box_pick=[103]), "K3"),  # 상자를 집지 못했다 (빈손)
        (lambda cell: cell.fail.update(box_pick=[104]), "K3"),
        (lambda cell: cell.fail.update(box_place=[203]), "K3"),  # 놓다가 놓쳤다
        (lambda cell: cell.fail.update(locate_box=[204]), "T6"),  # 지그에서 확인이 틀렸다
    ],
)
def test_box_pick_failure_halts_with_204_and_case(rig, setup, case_id):
    """상자 꺼내기 실패는 재시도 없이 204로 멈추고, 사례가 K1·K2·K3·T6 으로 남는다 (D10 3.3)."""
    setup(rig.cell)
    rig.submit()
    prompt = rig.wait_prompt()

    assert (prompt.code, prompt.case_id, prompt.allowed) == (204, case_id, ("RETRY", "ABORT"))
    assert prompt.text.startswith("BASIC 상자 · ")
    if case_id == "T6":
        assert "상자를 지그에 바르게 놓은 뒤 [재시도]를 누르세요." in prompt.text
    else:
        assert "티칭 펜던트로 그리퍼를 열어" in prompt.text
    assert rig.state == S.WAITING_OPERATOR
    picks = [name for name, _, _ in rig.cell.goals if name == "box_pick"]
    assert len(picks) <= 1  # 다시 시도하지 않았다


@pytest.mark.parametrize("code", [202, 207, 208])
def test_box_move_keeps_2xx_codes_other_than_dropped(rig, code):
    """상자를 옮기는 중의 202·207·208은 204로 바꾸지 않고 그 코드로 멈춘다 (D07 3절)."""
    rig.cell.fault_codes = ()  # 로봇 오류 깃발 없이 코드만 본다
    rig.cell.fail["box_pick"] = [code]
    rig.submit()
    assert rig.wait_prompt().code == code


def test_box_locate_halt_retry_starts_again_from_the_stage(rig):
    """box_locate 에서 멈춘 뒤 RETRY: SAFE_LIFT 뒤 상자 대기 자리에서 다시 찾고 주문을 끝낸다."""
    rig.cell.box_at = ""  # 대기 자리에 상자가 없다 (K1)
    rig.submit()
    rig.wait_prompt()
    before = len(rig.cell.goals)
    rig.cell.box_at = "stage"  # 관리자가 빈 상자를 놓았다
    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert rig.cell.goal_names()[before : before + 2] == [
        "go_pose:SAFE_LIFT",
        "go_pose:BOX_STAGE_VIEW",
    ]
    # 기록: 정지한 상자 꺼내기 하나(204, K1, RETRY)와 성공한 하나
    box = [(a.hole_index, a.code, a.case_id, a.operator_action) for a in report.attempts[:2]]
    assert box == [(-1, 204, "K1", "RETRY"), (-1, 0, "", "")]


def test_box_place_halt_retry_checks_the_jig_without_picking_again(rig):
    """box_place 에서 멈춘 뒤 RETRY: 상자를 다시 집지 않고 지그의 상자 확인부터 한다 (D10 6.3)."""
    rig.cell.fail["box_place"] = [203]  # 지그에 놓다가 놓쳤다 (K3)
    rig.submit()
    rig.wait_prompt()
    before = len(rig.cell.goals)
    rig.cell.box_at = "jig"  # 관리자가 상자를 지그에 바르게 놓았다
    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    after = rig.cell.goal_names()[before:]
    assert after[:3] == ["go_pose:SAFE_LIFT", "go_pose:BOX_VIEW", "go_pose:SHELF_VIEW_ALL"]
    assert sum(1 for name, _, _ in rig.cell.goals if name == "box_pick") == 1


def test_box_pick_halt_abort_goes_home_without_ng_tray(rig):
    """상자를 든 채 멈춘 뒤 주문 중단: NG 트레이로 가지 않고 SAFE_LIFT → HOME 뒤 보고서를 낸다."""
    rig.cell.fail["box_place"] = [208]  # 상자를 든 채 이동이 실패했다
    rig.submit()
    prompt = rig.wait_prompt()
    assert "로봇이 상자를 물고 있을 수 있습니다" in prompt.text
    before = len(rig.cell.goals)
    rig.press("ABORT")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.ABORTED
    assert rig.cell.goal_names()[before:] == ["go_pose:SAFE_LIFT", "go_pose:HOME"]
    assert _ng_tray_places(rig) == 0
    assert _actions(report) == [(-1, "box_pick", 208, "ABORT")]
    assert all(
        status == msg.TaskState.HOLE_FAILED for status in rig.states.messages[-2].hole_status
    )


def test_overview_failure_halts_with_retry_and_abort(rig):
    """05 처음의 전체 보기가 실패하면 재시도·주문 중단 창을 열고, 재시도는 다시 본다 (제안)."""
    rig.cell.fail_pose["SHELF_VIEW_ALL"] = [208]  # 주문의 전체 보기로 가는 이동이 실패한다
    rig.submit()
    prompt = rig.wait_prompt()

    assert (prompt.code, prompt.allowed) == (208, ("RETRY", "ABORT"))
    assert "재고 전체 보기" in prompt.text
    rig.press("RETRY")
    assert rig.wait_report().result == msg.OrderReport.COMPLETE


def test_overview_does_not_revisit_unknown_slots(rig):
    """주문마다 하는 전체 보기는 UNKNOWN 자리를 다시 보러 가지 않는다 (D10 7.5)."""
    before = len(rig.cell.goals)
    rig.submit()
    rig.wait_report()

    names = rig.cell.goal_names()[before:]
    at = names.index("go_pose:SHELF_VIEW_ALL")
    assert names[at + 1].startswith("go_pose:SLOT_VIEW_")  # 바로 첫 구멍의 자리로 간다
    assert "go_pose:HOME" not in names[: at + 1]  # HOME 을 거치지 않는다


# ---------------- 버그 1·2: 정지 해제 뒤 창의 버튼 ----------------
def test_after_reset_in_inspect_offers_only_retry_and_abort(rig):
    """06 검사 중 화면 E-STOP → 정지 해제: 그 단계가 처리할 수 있는 RETRY, ABORT 만 보인다."""
    rig.submit()
    _estop_when(rig, lambda: rig.node._stage == "inspect" and rig.cell.busy is not None)

    assert rig.press("RESET") == 0
    assert rig.wait_prompt().allowed == ("RETRY", "ABORT")
    # NEXT 는 06 정지에서 뜻이 없다. 받지 않고 창을 그대로 둔다 (갇히지 않는다)
    assert rig.press("NEXT") == 404
    assert rig.prompt is not None and rig.state == S.WAITING_OPERATOR
    # RETRY 로 이어 가면 주문이 끝난다
    assert rig.press("RETRY") == 0
    assert rig.wait_report().result == msg.OrderReport.COMPLETE


def test_after_reset_in_box_pick_offers_only_retry_and_abort(rig):
    """05 상자 꺼내기 중 화면 E-STOP → 정지 해제: RETRY, ABORT 만 보인다 (건너뛸 구멍이 없다)."""
    rig.submit()
    _estop_when(rig, lambda: rig.node._stage == "box_pick" and rig.cell.busy is not None)

    rig.press("RESET")
    assert rig.wait_prompt().allowed == ("RETRY", "ABORT")
    rig.press("RETRY")
    assert rig.wait_report().result == msg.OrderReport.COMPLETE


def test_plan_halt_when_a_target_is_unreachable(rig):
    """04 순서 계획: CheckReach 가 닿지 않는 목표를 알리면 로봇을 움직이지 않고 208로 멈춘다."""
    rig.cell.unreachable = {1: "IK_FAIL"}  # 목표 1번은 지그다 (0번 상자 대기 자리, 2번부터 구멍)
    before = len(rig.cell.goals)
    rig.submit()
    prompt = rig.wait_prompt()

    assert (prompt.code, prompt.case_id, prompt.allowed) == (208, "X3", ("RETRY", "ABORT"))
    assert "지그: IK_FAIL" in prompt.text
    assert len(rig.cell.goals) == before  # 로봇은 움직이지 않았다
    # CheckReach 에 넘긴 목표: 상자 대기 자리, 지그, 구멍 9개 (D10 4.2)
    # 보관 자리와 NG 트레이는 cell.yaml 값이 null 이라 넣지 않았다
    assert len(rig.cell.reach_requests[-1].targets) == 2 + 9
    rig.cell.unreachable = {}
    rig.press("RETRY")
    assert rig.wait_report().result == msg.OrderReport.COMPLETE


def test_plan_checks_reach_of_used_slots_and_ng_tray_when_measured(rig):
    """cell.yaml 에 자리와 NG 트레이 값이 있으면 CheckReach 목표에 넣는다 (D10 4.2의 3번).

    주문이 쓰는 자리마다 한 점(자리 중심의 블록 윗면)이고, 같은 자리는 한 번만 넣는다.
    """
    cfg = rig.node.cfg
    for number, slot_id in enumerate(sorted(cfg.slots)):
        cfg.slots[slot_id] = replace(
            cfg.slots[slot_id], center_xy_m=(0.3, 0.05 * number), floor_z_m=0.02, yaw_rad=0.0
        )
    # frozen dataclass 라 object.__setattr__ 로 바꾼다 (시험에서만)
    tray = replace(cfg.ng_tray, center_xy_m=(0.5, -0.2), floor_z_m=0.01)
    object.__setattr__(cfg, "ng_tray", tray)
    used = list(dict.fromkeys(cfg.products[item].slot_id for _, item in BASIC_ITEMS))
    rig.cell.unreachable = {2 + 9: "COLLISION"}  # 구멍 다음의 첫 목표 = 첫 자리

    rig.submit()
    prompt = rig.wait_prompt()

    request = rig.cell.reach_requests[-1]
    assert len(request.targets) == 2 + 9 + len(used) + 1
    assert rig.node.bb.data["reach_labels"][-(len(used) + 1) :] == [
        *(f"자리 {slot_id}" for slot_id in used),
        "NG 트레이",
    ]
    assert prompt.code == 208 and f"자리 {used[0]}: COLLISION" in prompt.text
    # 자리의 목표 높이는 바닥 + 그 품목의 블록 높이다
    first = cfg.products[BASIC_ITEMS[0][1]]
    assert request.targets[2 + 9].position.z == pytest.approx(0.02 + first.stack_height_m)


def test_after_reset_in_hole_offers_retry_next_abort(rig):
    """05 구멍 작업 중 화면 E-STOP → 정지 해제: RETRY, NEXT, ABORT (D07 6.5)."""
    rig.submit()
    _estop_when(rig, lambda: rig.node._stage == "hole" and rig.cell.busy is not None)

    rig.press("RESET")
    assert rig.wait_prompt().allowed == ("RETRY", "NEXT", "ABORT")


def test_after_reset_in_self_check_offers_only_retry(ros):
    """00 자가 점검 중 화면 E-STOP → 정지 해제: RETRY 하나만 보인다."""
    rig = NodeRig()
    try:
        _estop_when(rig, lambda: rig.node._stage == "self_check" and rig.cell.busy is not None)
        rig.press("RESET")
        assert rig.wait_prompt().allowed == ("RETRY",)
        rig.press("RETRY")
        assert rig.run_until(lambda: rig.state == S.IDLE)
    finally:
        rig.node.destroy_node()


def test_unhandled_button_reopens_prompt(rig):
    """멈춘 단계가 처리하지 못하는 버튼이 들어와도 창을 다시 열어 갇히지 않는다."""
    rig.submit()
    _estop_when(rig, lambda: rig.node._stage == "inspect" and rig.cell.busy is not None)
    rig.press("RESET")
    rig.wait_prompt()
    # 창 검사를 건너뛰고 버튼 처리에 NEXT 를 직접 넣는다 (창은 닫힌 상태)
    rig.node._publish_prompt(rig.node.prompts.close())
    rig.node._apply_command("NEXT")

    assert rig.prompt is not None and rig.prompt.allowed
    assert rig.state == S.WAITING_OPERATOR


# ---------------- 08 기록: 보고서 뒤 HOME 복귀와 IDLE (D06 전이 14·15) ----------------
def _scan_request(rig):
    """/inventory/request_scan 을 부른다. [반환] 응답 코드"""
    request = srv.RequestInventoryScan.Request(area_clear_confirmed=True)
    return rig.node._on_request_scan(request, srv.RequestInventoryScan.Response()).code


def test_done_before_report_and_idle_only_after_home_arrival(rig):
    """검사가 끝나면 DONE → 보고서 → HOME 이동 순서이고, HOME 에 닿아야 IDLE 이 된다.

    D06 전이 14(모든 구멍 처리와 최종 검사 끝 → DONE), 15(보고서 발행 뒤 → IDLE),
    D10 3.4 (HOME 에 도착한 뒤 IDLE). IDLE 은 '주문 대기. 로봇은 HOME' 이다 (D06 3.1).
    """
    rig.cell.action_ticks = 4  # HOME 이동이 한참 걸리게 한다
    rig.submit()
    rig.wait_report()

    # 1) 보고서가 나간 때에는 이미 DONE 이다 (전이 14가 보고서보다 먼저다)
    assert rig.state == S.DONE
    assert rig.states.messages[-1].state == S.DONE and rig.states.messages[-1].phase == 8
    rig.tick()  # 보고서를 낸 다음 tick 에 HOME 이동이 시작된다

    # 2) HOME 으로 가는 동안: DONE, phase 8. 새 주문과 재고파악은 받지 않는다 (403)
    assert rig.state == S.DONE and rig.cell.busy["goal"].pose_name == "HOME"
    assert rig.states.messages[-1].phase == 8
    assert rig.submit().code == 403
    assert _scan_request(rig) == 403
    # 3) HOME 에 닿으면 IDLE. DONE 은 HOME 이동이 걸리는 동안 유지된다
    done_ticks = 0
    while rig.state == S.DONE and done_ticks < 100:
        rig.tick()
        done_ticks += 1
    assert rig.state == S.IDLE and done_ticks >= rig.cell.action_ticks
    assert rig.cell.busy is None and rig.node._tree is None  # 더 움직이지 않는다
    states = [m.state for m in rig.states.messages]
    assert states[-2:] == [S.DONE, S.IDLE]
    # DONE 이 된 뒤에는 RUNNING 으로 돌아가지 않는다
    assert S.RUNNING not in states[states.index(S.DONE) :]
    assert rig.cell.goal_names()[-1] == "go_pose:HOME"
    assert len(rig.reports.messages) == 1


def test_next_order_right_after_idle_is_not_rejected_by_robot(rig):
    """IDLE 이 되자마자 넣은 다음 주문도 Goal 이 거부되지 않고 끝난다 (HOME 이동이 이미 끝났다)."""
    rig.cell.action_ticks = 4
    rig.submit()
    rig.wait_report()
    assert rig.run_until(lambda: rig.state == S.IDLE)
    rig.cell.swap_box()  # 관리자가 완성 상자를 꺼내고 빈 상자를 대기 자리에 놓았다

    assert rig.submit().code == 0
    second = rig.wait_report()

    assert second.result == msg.OrderReport.COMPLETE
    assert all(accepted for _, _, accepted in rig.cell.goals)  # 거부(→ 208)가 없다
    assert rig.cell.cancels == 0


def test_home_failure_after_report_opens_retry_prompt(rig):
    """보고서 뒤 HOME 이동이 실패하면 DONE 에서 정지해 RETRY 하나인 창이 열린다 (제안).

    누르면 DONE 으로 돌아가 SAFE_LIFT 뒤 HOME 으로 다시 가서 IDLE 이 된다.
    """
    rig.submit()
    rig.wait_report()
    rig.cell.fail["go_pose"] = [208]  # 이어지는 HOME 이동이 실패한다
    prompt = rig.wait_prompt(max_ticks=200)

    assert (prompt.code, prompt.case_id, prompt.allowed) == (208, "X3", ("RETRY",))
    assert rig.state == S.WAITING_OPERATOR  # IDLE 로 넘어가지 않았다
    assert rig.press("ABORT") == 404  # 보고서가 이미 나간 주문은 중단할 수 없다
    rig.press("RETRY")
    assert rig.state == S.DONE  # 끝난 주문이라 RUNNING 이 아니라 DONE 으로 돌아간다
    assert rig.run_until(lambda: rig.state == S.IDLE)

    assert rig.cell.goal_names()[-2:] == ["go_pose:SAFE_LIFT", "go_pose:HOME"]
    assert len(rig.reports.messages) == 1  # 보고서를 다시 내지 않는다
    states = [m.state for m in rig.states.messages]
    after_done = states[states.index(S.DONE) :]
    assert S.RUNNING not in after_done and after_done[-2:] == [S.DONE, S.IDLE]


def test_estop_during_home_return_offers_reset_then_retry(rig):
    """HOME 복귀 중 화면 E-STOP: RESET 창 → 해제 뒤 RETRY 하나 → HOME 에 닿아 IDLE."""
    rig.cell.action_ticks = 4
    rig.submit()
    rig.wait_report()
    rig.tick()
    rig.cell.soft_estop()
    assert rig.wait_prompt().allowed == ("RESET",)

    rig.press("RESET")
    assert rig.wait_prompt().allowed == ("RETRY",)
    rig.press("RETRY")
    assert rig.state == S.DONE
    assert rig.run_until(lambda: rig.state == S.IDLE)
    assert rig.cell.busy is None


def test_robot_fault_during_home_return_halts_in_done(rig):
    """DONE 에서 HOME 으로 돌아가는 동안에도 로봇 상태를 본다: 오류가 켜지면 207로 정지한다."""
    rig.cell.action_ticks = 50  # HOME 이동이 끝나기 전에 오류가 난다
    rig.submit()
    rig.wait_report()
    assert rig.run_until(lambda: rig.cell.busy is not None)
    assert rig.state == S.DONE and rig.cell.busy["goal"].pose_name == "HOME"
    rig.cell.status.fault = True
    prompt = _wait_fault_prompt(rig)

    assert (prompt.code, prompt.case_id) == (207, "X2")
    assert rig.state == S.WAITING_OPERATOR and rig.cell.busy is None
    rig.cell.clear_fault()
    assert rig.wait_prompt().allowed == ("RETRY",)  # 오류가 풀리면 재시도 하나인 창
    rig.press("RETRY")
    assert rig.run_until(lambda: rig.state == S.IDLE)
    assert len(rig.reports.messages) == 1


def test_abort_goes_home_once_and_reports_there(rig):
    """주문 중단은 SAFE_LIFT → HOME 뒤에 보고서를 내고 IDLE 로 간다. HOME 으로 또 가지 않는다."""
    rig.cell.fail["pick"] = [208]
    rig.submit()
    rig.wait_prompt()
    before = len(rig.cell.goals)
    rig.press("ABORT")
    report = rig.wait_report()
    rig.settle()

    assert report.result == msg.OrderReport.ABORTED and rig.state == S.IDLE
    assert rig.cell.goal_names()[before:] == ["go_pose:SAFE_LIFT", "go_pose:HOME"]


# ---------------- 버그 4: 블록을 든 채 하는 자리 재관찰 ----------------
def test_reobserve_ignores_code_about_next_block(rig):
    """재관찰에서 '다음 블록이 기울었다'(102)가 와도 실패로 보지 않고 이어 간다.

    블록을 든 채 자리 관찰부터 다시 하지 않는다 (다시 하면 든 블록을 떨어뜨린다).
    """
    rig.cell.fail["detect_block"] = [0, 102]  # 구멍 0: 자리 관찰은 정상, 재관찰은 102
    rig.submit()
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    picks = [goal for name, goal, _ in rig.cell.goals if name == "pick"]
    assert len(picks) == 9  # 구멍마다 한 번씩만 집었다
    blue = rig.cell._product("S5")  # 구멍 0의 품목 2x2_blue 의 자리
    assert rig.cell.counts["S5"] == blue.capacity - 1
    assert rig.node.inventory.record("S5").count == blue.capacity - 1  # 재고도 한 개만 줄었다


def test_dropped_back_in_slot_is_retried_without_a_prompt(rig):
    """들다가 놓쳐 블록이 집은 자리에 그대로면(개수 그대로) 105로 보고 자동으로 다시 집는다 (T1)."""
    rig.cell.drop_back["S5"] = 1  # 구멍 0(2x2_blue, 자리 S5)의 첫 집기를 놓친다
    rig.submit()
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert rig.prompts.messages == []  # 버튼 창 없이 이어 갔다
    hole0 = [a for a in report.attempts if a.hole_index == 0]
    first = [(a.attempt, a.stage, a.code, a.case_id) for a in hole0][0]
    assert first == (1, "pick", 105, "T1")  # 재관찰 단계의 기록은 pick 으로 남는다
    blue = rig.cell._product("S5")
    assert rig.node.inventory.record("S5").count == blue.capacity - 1  # 재고는 한 개만 줄었다


def test_last_block_leaves_the_slot_empty_and_passes_reobserve(rig):
    """마지막 블록을 집어 재관찰이 301(자리 비었음)이면 개수 0으로 보고 통과한다 (D10 5.2)."""
    rig.cell.counts["S5"] = 1  # 구멍 0의 품목이 한 개만 남았다
    rig.submit()
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    record = rig.node.inventory.record("S5")
    assert (record.count, record.level) == (0, msg.SlotStock.LEVEL_EMPTY)


def test_reobserve_without_height_halts_and_retry_reobserves_again(rig):
    """재관찰에서 높이를 얻지 못하면(101) 재시도 없이 정지한다. RETRY 는 재관찰부터 다시 한다."""
    rig.cell.fail["detect_block"] = [0, 101]  # 구멍 0의 재관찰이 '블록을 못 찾음'
    rig.submit()
    prompt = rig.wait_prompt()

    assert (prompt.code, prompt.allowed) == (101, ("RETRY", "NEXT", "MANUAL_DONE", "ABORT"))
    assert rig.node.bb.order.holding  # 블록은 손에 있다
    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    picks = [goal for name, goal, _ in rig.cell.goals if name == "pick"]
    assert len(picks) == 9  # 다시 집지 않았다


# ---------------- 재관찰에서 위치 모를 낙하(203, T2)로 멈췄을 때 손에 든 블록 ----------------
def _ng_tray_places(rig):
    """지금까지 보낸 Place(TARGET_NG_TRAY) Goal 수."""
    return sum(
        1
        for name, goal, _ in rig.cell.goals
        if name == "place" and goal.target_type == action.Place.Goal.TARGET_NG_TRAY
    )


def _halt_with_two_blocks_gone(rig):
    """구멍 1(1x2_yellow, 자리 S6)을 집을 때 자리 높이가 두 개만큼 줄게 해 203으로 멈춘다."""
    rig.cell.lose_extra["S6"] = 1
    rig.submit()
    prompt = rig.wait_prompt()
    assert (prompt.code, prompt.case_id) == (203, "T2")
    assert rig.node.bb.job.hole_index == 1 and rig.cell.held == "1x2_yellow"
    return prompt


def test_unknown_drop_at_reobserve_keeps_holding_and_next_puts_block_in_ng_tray(rig):
    """재관찰이 203이어도 그리퍼가 블록을 잡고 있으면 든 것으로 보고, NEXT 는 NG 트레이에 놓는다.

    손이 비었다고 보면 다음 집기가 그리퍼를 열어 든 블록을 더미에 떨어뜨린다.
    """
    _halt_with_two_blocks_gone(rig)
    assert rig.node.bb.order.holding  # GripState 가 HOLDING 이다

    rig.press("NEXT")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.PARTIAL and list(report.skipped_holes) == [1]
    assert _ng_tray_places(rig) == 1  # 든 블록을 NG 트레이에 놓고 다음 구멍으로 갔다
    names = rig.cell.goal_names()
    lift = names.index("go_pose:SAFE_LIFT")
    assert names[lift + 1] == "place"  # SAFE_LIFT 바로 다음이 NG 트레이 놓기다


def test_unknown_drop_at_reobserve_retry_puts_block_in_ng_tray_then_observes_slot(rig):
    """그때의 RETRY 는 든 블록을 NG 트레이에 놓고 자리 관찰부터 다시 한다.

    재관찰을 되풀이하지 않는다 (높이가 그대로라 같은 203이 다시 나온다).
    """
    _halt_with_two_blocks_gone(rig)

    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert _ng_tray_places(rig) == 1
    assert rig.cell.held == "" and len(rig.cell.holes) == 9


def test_unknown_drop_at_reobserve_with_unverified_grip_assumes_holding(rig):
    """그리퍼 간격을 믿을 수 없으면 들고 있다고 본다 (빈손으로 NG 트레이에 가는 쪽이 안전하다)."""
    rig.cell.grip_verified = False
    _halt_with_two_blocks_gone(rig)

    assert rig.node.bb.order.holding
    rig.press("NEXT")
    rig.wait_report()
    assert _ng_tray_places(rig) == 1


# ---------------- 버그 5: 일부 자리만 본 재고파악 ----------------
def test_partial_scan_does_not_publish_full_scan(rig):
    """자리 하나만 다시 본 재고파악은 full_scan 을 true 로 발행하지 않는다."""
    full_before = sum(1 for m in rig.inventories.messages if m.full_scan)
    assert full_before == 1  # 시작 재고파악(전체)에서 한 번
    request = srv.RequestInventoryScan.Request(slot_ids=["S1"], area_clear_confirmed=True)
    response = rig.node._on_request_scan(request, srv.RequestInventoryScan.Response())
    assert response.code == 0
    assert rig.run_until(lambda: rig.state == S.IDLE and rig.node._tree is None)

    assert sum(1 for m in rig.inventories.messages if m.full_scan) == full_before


def test_full_scan_request_publishes_full_scan_once(rig):
    """자리를 고르지 않은 재고파악(전체)은 끝날 때 full_scan 을 true 로 한 번 발행한다."""
    request = srv.RequestInventoryScan.Request(area_clear_confirmed=True)
    rig.node._on_request_scan(request, srv.RequestInventoryScan.Response())
    assert rig.run_until(lambda: rig.state == S.IDLE and rig.node._tree is None)

    assert sum(1 for m in rig.inventories.messages if m.full_scan) == 2


# ---------------- 버그 6: Goal 수락 전에 멈춘 액션 ----------------
def test_action_stopped_before_goal_accepted_is_cancelled_on_accept(ros):
    """Goal 수락을 기다리는 중에 멈춘 액션은, 수락되는 대로 취소를 요청한다."""
    cancels = []
    pending = Deferred()  # 아직 수락 응답이 오지 않은 Goal
    client = type(
        "Client",
        (),
        {"server_is_ready": lambda self: True, "send_goal_async": lambda s, g, **kw: pending},
    )()
    clock = type("Clock", (), {"now": lambda self: type("T", (), {"nanoseconds": 0})()})()
    node = type("N", (), {"get_clock": lambda self: clock})()
    call = ActionCall("GoPose(HOME)", node, Blackboard(cfg=None), client, 60.0, lambda: object())

    call.tick_once()
    assert call.status == Status.RUNNING
    call.stop(Status.INVALID)  # 정지: 아직 goal 손잡이가 없다
    handle = type(
        "Handle", (), {"accepted": True, "cancel_goal_async": lambda self: cancels.append(1)}
    )()
    pending.set(handle)  # 뒤늦게 수락됨

    assert cancels == [1]


def test_action_already_finished_is_not_cancelled_when_tree_stops(ros):
    """이미 끝난 액션은 트리를 멈출 때 취소를 요청하지 않는다.

    py_trees 는 트리를 멈출 때 끝난 행동에도 terminate(INVALID) 를 부른다.
    """
    cancels = []
    handle = type(
        "Handle",
        (),
        {
            "accepted": True,
            "cancel_goal_async": lambda self: cancels.append(1),
            "get_result_async": lambda self: _done(type("W", (), {"result": _result(0)})()),
        },
    )()
    client = type(
        "Client",
        (),
        {"server_is_ready": lambda self: True, "send_goal_async": lambda s, g, **kw: _done(handle)},
    )()
    clock = type("Clock", (), {"now": lambda self: type("T", (), {"nanoseconds": 0})()})()
    node = type("N", (), {"get_clock": lambda self: clock})()
    call = ActionCall("GoPose(HOME)", node, Blackboard(cfg=None), client, 60.0, lambda: object())

    call.tick_once()  # goal 수락
    call.tick_once()  # 결과 도착
    assert call.status == Status.SUCCESS
    call.stop(Status.INVALID)  # 트리 전체를 멈출 때처럼

    assert cancels == []


def _done(value):
    """이미 끝난 future 를 만든다."""
    future = Deferred()
    future.set(value)
    return future


def _result(code):
    """code 만 가진 액션 결과를 만든다."""
    return type("Result", (), {"code": code})()


# ---------------- 버그 7: 관리자 버튼 기록 ----------------
def test_button_after_estop_is_recorded_on_the_halted_hole(rig):
    """화면 E-STOP 뒤의 RETRY 는 멈춘 구멍의 기록에 적힌다 (직전 구멍의 성공 기록이 아니다)."""
    rig.submit()
    _estop_when(
        rig,
        lambda: (
            rig.node.bb.job is not None
            and rig.node.bb.job.hole_index == 1
            and rig.node.bb.step == "pick"
            and rig.cell.busy is not None
        ),
    )
    rig.press("RESET")
    rig.wait_prompt()
    rig.press("RETRY")
    report = rig.wait_report()

    assert _actions(report) == [(1, "pick", 210, "RETRY")]  # RESET 은 적지 않는다


def test_restock_done_is_not_recorded_as_operator_action(rig):
    """보충 완료는 기록의 operator_action 에 적지 않는다 (D07 5.2).

    적는 버튼은 RETRY, NEXT, ABORT, MANUAL_DONE 넷이다.
    """
    rig.cell.counts["S1"] = 0  # 구멍 3의 품목 1x1_yellow 자리가 비어 있다
    rig.submit()
    assert rig.wait_prompt().allowed == ("RESTOCK_DONE", "ABORT")
    rig.cell.counts["S1"] = 4  # 관리자가 채웠다
    rig.press("RESTOCK_DONE")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert _actions(report) == []


# ---------------- 보충 대기 중의 정지 (제안, D06 전이표에 없음) ----------------
def _wait_for_restock(rig):
    """구멍 3(1x1_yellow, 자리 S1)의 자리가 비어 보충 창이 뜬 상태로 만든다 (HOME 으로 가는 중)."""
    rig.cell.counts["S1"] = 0
    rig.submit()
    assert rig.wait_prompt().allowed == ("RESTOCK_DONE", "ABORT")
    assert rig.state == S.WAITING_RESTOCK


def test_home_move_failure_in_restock_wait_opens_a_halt_window(rig):
    """보충 대기에 들어가며 한 HOME 이동이 실패하면 재시도·주문 중단 창을 연다.

    재시도는 SAFE_LIFT → HOME 뒤 보충 창으로 돌아간다. 그 뒤 보충 완료로 주문을 이어 간다.
    """
    rig.cell.fail_pose["HOME"] = [208]
    _wait_for_restock(rig)
    assert rig.run_until(lambda: rig.state == S.WAITING_OPERATOR)
    prompt = rig.wait_prompt()

    assert (prompt.code, prompt.allowed) == (208, ("RETRY", "ABORT"))
    assert "HOME 으로 물러나지 못했습니다" in prompt.text
    before = len(rig.cell.goals)

    rig.press("RETRY")
    assert rig.state == S.WAITING_RESTOCK
    assert rig.wait_prompt().allowed == ("RESTOCK_DONE", "ABORT")  # 보충 창이 다시 열렸다
    rig.settle()
    assert rig.cell.goal_names()[before:] == ["go_pose:SAFE_LIFT", "go_pose:HOME"]

    rig.cell.counts["S1"] = 4  # 관리자가 채웠다
    rig.press("RESTOCK_DONE")
    assert rig.wait_report().result == msg.OrderReport.COMPLETE


def test_estop_during_home_move_in_restock_wait_shows_reset_then_retry_abort(rig):
    """보충 대기의 HOME 이동 중 화면 E-STOP: 정지 해제 창 → 해제 뒤 재시도·주문 중단 창.

    주문 중단은 SAFE_LIFT → HOME 을 한 뒤 보고서를 낸다. 로봇이 멈춘 자리에서 끝내지 않는다.
    """
    _wait_for_restock(rig)
    assert rig.run_until(lambda: rig.cell.busy is not None)  # HOME 으로 가는 중이다
    rig.cell.soft_estop()
    assert rig.run_until(lambda: rig.prompt is not None and rig.prompt.allowed == ("RESET",))
    assert rig.state == S.WAITING_OPERATOR

    rig.press("RESET")
    assert rig.wait_prompt().allowed == ("RETRY", "ABORT")
    before = len(rig.cell.goals)

    rig.press("ABORT")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.ABORTED
    assert rig.cell.goal_names()[before:] == ["go_pose:SAFE_LIFT", "go_pose:HOME"]


def test_estop_while_waiting_at_home_for_restock_shows_reset(rig):
    """HOME 에서 보충을 기다리는 동안(로봇은 멈춰 있음)의 화면 E-STOP 도 정지 해제 창을 연다."""
    _wait_for_restock(rig)
    rig.settle()  # HOME 에 닿았다
    assert rig.cell.busy is None and rig.state == S.WAITING_RESTOCK

    rig.cell.soft_estop()
    rig.tick()

    assert rig.state == S.WAITING_OPERATOR and rig.prompt.allowed == ("RESET",)
    rig.press("RESET")
    assert rig.wait_prompt().allowed == ("RETRY", "ABORT")
    rig.press("RETRY")
    assert rig.state == S.WAITING_RESTOCK
    rig.cell.counts["S1"] = 4
    rig.wait_prompt()
    rig.press("RESTOCK_DONE")
    assert rig.wait_report().result == msg.OrderReport.COMPLETE


def test_home_move_failure_after_restock_done_opens_the_hole_halt_window(rig):
    """HOME 으로 가는 중에 [보충 완료]를 눌렀는데 그 이동이 실패하면 구멍 작업의 정지 창이 뜬다."""
    rig.cell.fail_pose["HOME"] = [208]
    rig.cell.action_ticks = 6  # 이동이 끝나기 전에 버튼을 누를 수 있게 늘린다
    _wait_for_restock(rig)
    rig.cell.counts["S1"] = 4
    rig.press("RESTOCK_DONE")
    prompt = rig.wait_prompt()

    assert (prompt.code, prompt.allowed) == (208, ("RETRY", "NEXT", "MANUAL_DONE", "ABORT"))
    rig.press("RETRY")
    assert rig.wait_report().result == msg.OrderReport.COMPLETE


def test_home_move_failure_after_abort_in_restock_wait_opens_abort_only_window(rig):
    """HOME 으로 가는 중에 [주문 중단]을 눌렀는데 그 이동이 실패하면 주문 중단 하나인 창이 뜬다.

    보고서는 로봇이 HOME 에 닿은 뒤에 나간다.
    """
    rig.cell.fail_pose["HOME"] = [208]
    rig.cell.action_ticks = 6
    _wait_for_restock(rig)
    reports = len(rig.reports.messages)
    rig.press("ABORT")
    prompt = rig.wait_prompt()

    assert (prompt.code, prompt.allowed) == (208, ("ABORT",))
    assert len(rig.reports.messages) == reports  # 아직 보고서를 내지 않았다
    before = len(rig.cell.goals)
    rig.press("ABORT")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.ABORTED
    assert rig.cell.goal_names()[before:] == ["go_pose:SAFE_LIFT", "go_pose:HOME"]


def test_scan_uses_vision_count_and_warns_when_block_is_outside_the_slot(rig):
    """재고 합치기 (D10 7.1, 7.5): 개수는 A의 count 를 쓰고, offset_mm 이 크면 WARN 을 낸다."""
    stock = msg.SlotStock(slot_id="S1", count=3, top_height=0.025, item_matches=True)
    stock.offset_mm = 12.0  # task.yaml stock_offset_warn_mm(5) 보다 크다
    before = len(rig.events.messages)
    rig.node.apply_scan([stock], [])

    record = rig.node.inventory.record("S1")
    assert (record.count, record.top_height_m) == (3, pytest.approx(0.025))  # 높이로 세면 1개다
    texts = [e.text for e in rig.events.messages[before:]]
    assert any("S1" in t and "자리 경계" in t and "12 mm" in t for t in texts)


def _drop_block_onto_box(rig, hole_index):
    """끼워 둔 블록이 구멍에서 빠져 상자 위에 놓인 것처럼 가짜 셀을 바꾼다."""
    rig.cell.on_box.append(rig.cell.holes.pop(hole_index))


def test_inspect_refills_hole_whose_block_fell_onto_the_box(rig):
    """06 검사에서 로봇이 끼운 구멍이 비었고 그 블록이 상자 위에 있으면, 멈추지 않고 고친다.

    남는 블록은 NG 트레이로 옮기고, 빈 구멍은 보관 자리의 블록으로 다시 끼운 뒤 다시 검사한다
    (11/25 팀과 정함).
    """
    rig.submit()
    # 구멍 2(1x2_orange, 자리 S8)를 끼우고 다음 차례인 구멍 0으로 넘어간 뒤에 블록이 빠진다
    assert rig.run_until(lambda: rig.node.bb.job is not None and rig.node.bb.job.hole_index == 0)
    _drop_block_onto_box(rig, 2)
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert rig.prompts.messages == []  # 버튼 창이 한 번도 열리지 않았다
    assert _ng_tray_places(rig) == 1 and rig.cell.on_box == []  # 빠진 블록은 NG 트레이로
    assert rig.cell.holes[2] == "1x2_orange"  # 구멍은 새 블록으로 찼다
    orange = rig.cell._product("S8")
    assert rig.cell.counts["S8"] == orange.capacity - 2  # 자리에서 두 번 집었다
    # 첫 검사에서 구멍 2는 109(Q4), 고친 뒤 두 번째 검사에서 합격
    inspects = [(a.attempt, a.code, a.case_id) for a in report.attempts if a.hole_index == 2]
    assert (1, 109, "Q4") in inspects and inspects[-1] == (2, 0, "")


def test_inspect_halts_when_more_holes_are_empty_than_blocks_on_the_box(rig):
    """06 검사에서 빈 구멍이 상자 위의 남는 블록보다 많으면 203으로 멈춘다 (못 찾은 블록이 있다)."""
    rig.submit()
    # 구멍 1, 2 를 끼우고 다음 차례인 구멍 0으로 넘어간 뒤
    assert rig.run_until(lambda: rig.node.bb.job is not None and rig.node.bb.job.hole_index == 0)
    _drop_block_onto_box(rig, 1)  # 구멍 1의 블록은 상자 위에 있다
    del rig.cell.holes[2]  # 구멍 2의 블록은 어디로 갔는지 모른다
    prompt = rig.wait_prompt()

    assert (prompt.code, prompt.case_id) == (203, "Q4")
    assert prompt.allowed == ("RETRY", "MANUAL_DONE", "ABORT")
    assert _ng_tray_places(rig) == 0  # 아무것도 고치지 않고 멈췄다
    assert "구멍 1(203)" in prompt.text and "구멍 2(203)" in prompt.text


def test_button_in_inspect_halt_is_recorded_on_the_failed_hole(rig):
    """06 정지 창의 버튼은 정지를 일으킨 구멍의 검사 기록에 적힌다."""
    ok, empty = msg.HoleInspection.VERDICT_OK, msg.HoleInspection.VERDICT_EMPTY
    rig.cell.verdicts[2] = [ok, empty]  # 구멍 2: 끼운 직후는 합격, 06 검사에서는 비어 있음 (203)
    rig.submit()
    prompt = rig.wait_prompt()
    assert (prompt.code, prompt.allowed) == (203, ("RETRY", "MANUAL_DONE", "ABORT"))
    rig.press("ABORT")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.ABORTED
    assert _actions(report) == [(2, "inspect", 203, "ABORT")]


# ---------------- 로봇 오류와 액션 결과가 함께 올 때의 정지 코드 ----------------
def _wait_fault_prompt(rig):
    """로봇 오류로 버튼 없는 창이 열릴 때까지 돌린다. [반환] 그 창"""
    assert rig.run_until(lambda: rig.prompt is not None)
    assert rig.prompt.allowed == ()  # 오류가 풀릴 때까지 버튼이 없다
    return rig.prompt


# @pytest.mark.parametrize: 같은 시험을 값만 바꿔 여러 번 돌린다.
@pytest.mark.parametrize(
    "action_name, stage, case_id, lead_ticks",
    [
        ("pick", "pick", "P7", 0),  # 집기 중 보호 정지: 결과와 오류 깃발이 같은 tick 에 옴
        ("place", "place", "I2", 0),  # 끼우기 중 보호 정지
        ("pick", "pick", "P7", 1),  # 오류 깃발이 결과보다 한 tick 먼저 옴
    ],
)
def test_protective_stop_is_reported_with_the_action_code(
    rig, action_name, stage, case_id, lead_ticks
):
    """B가 202(보호 정지)를 돌려주며 fault 를 켜도 202와 그 사례(P7, I2)로 정지한다.

    로봇 상태 감시가 액션 결과보다 먼저 207(X2)로 정지를 걸면 안 된다 (D07 3절, D02 7절).
    """
    rig.cell.fail[action_name] = [202]
    rig.cell.fault_lead_ticks = lead_ticks
    rig.submit()
    prompt = _wait_fault_prompt(rig)
    assert (prompt.code, prompt.case_id) == (202, case_id)

    rig.cell.clear_fault()
    prompt = rig.wait_prompt()
    assert (prompt.code, prompt.case_id) == (202, case_id)
    assert prompt.allowed == ("RETRY", "NEXT", "MANUAL_DONE", "ABORT")
    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert _actions(report) == [(FIRST_HOLE, stage, 202, "RETRY")]
    assert [a.case_id for a in report.attempts if a.code == 202] == [case_id]


def test_robot_fault_without_action_result_halts_with_207(rig):
    """액션 결과 없이 로봇 오류만 켜지면 207(X2)로 정지하고 진행 중 액션을 취소한다."""
    rig.cell.action_ticks = 50  # 액션이 끝나기 전에 오류가 난다
    rig.submit()
    assert rig.run_until(lambda: rig.node._stage == "hole" and rig.cell.busy is not None)
    rig.cell.status.fault = True
    prompt = _wait_fault_prompt(rig)

    assert (prompt.code, prompt.case_id) == (207, "X2")
    assert rig.state == S.WAITING_OPERATOR
    assert rig.cell.cancels == 1 and rig.cell.busy is None


def test_robot_fault_code_from_action_keeps_207(rig):
    """B가 207을 돌려주며 fault 를 켜면 그대로 207(X2)이고, 멈춘 구멍의 기록에 남는다."""
    rig.cell.fail_pose["SLOT_VIEW_S5"] = [207]  # 구멍 0(자리 S5)의 첫 이동이 207
    rig.submit()
    prompt = _wait_fault_prompt(rig)
    assert (prompt.code, prompt.case_id) == (207, "X2")

    rig.cell.clear_fault()
    rig.wait_prompt()
    rig.press("ABORT")
    report = rig.wait_report()
    assert _actions(report) == [(0, "detect", 207, "ABORT")]


# ---------------- 끼운 뒤 빈 구멍: 시도를 다 쓴 뒤의 RETRY ----------------
def _pose_picks(rig):
    """지금까지 보낸 Pick(SOURCE_POSE) Goal 목록."""
    return [
        goal
        for name, goal, _ in rig.cell.goals
        if name == "pick" and goal.source_type == action.Pick.Goal.SOURCE_POSE
    ]


def test_retry_after_reinsert_attempts_used_up_picks_the_dropped_block_again(rig):
    """떨어진 블록 다시 끼우기(109)로 시도를 다 쓴 뒤 RETRY 를 누르면 그 블록을 다시 집어 끼운다.

    RETRY 가 준 한 번을 '끼운 직후 확인 다시 하기'가 써 버려 같은 창만 다시 뜨면 안 된다.
    """
    rig.cell.drops_after_place = 3  # 처음 끼우는 구멍: 끼울 때마다 세 번 연속으로 빠진다
    rig.submit()
    prompt = rig.wait_prompt()
    assert (prompt.code, prompt.allowed) == (109, ("RETRY", "NEXT", "MANUAL_DONE", "ABORT"))
    assert rig.node.bb.job.attempt == 3 and len(_pose_picks(rig)) == 2

    assert rig.press("RETRY") == 0
    before = len(rig.reports.messages)
    assert rig.run_until(lambda: rig.prompt is not None or len(rig.reports.messages) > before)

    assert rig.prompt is None  # 같은 창이 다시 뜨지 않는다
    assert len(_pose_picks(rig)) == 3  # 블록을 한 번 더 집어 끼웠다
    report = rig.reports.messages[-1]
    assert report.result == msg.OrderReport.COMPLETE
    # 3 + RETRY 1번
    assert max(a.attempt for a in report.attempts if a.hole_index == FIRST_HOLE) == 4


def test_reinsert_step_is_published_while_picking_the_dropped_block(rig):
    """떨어진 블록을 다시 집는 동안 /task/state 의 step 은 reinsert 다 (D10 3.3, D11 5.2).

    그 정지 없이 끝난 주문에서도 기록의 stage 는 pick, place, inspect 뿐이다 (D10 8.1).
    """
    rig.cell.drops_after_place = 1  # 처음 끼우는 구멍: 처음 끼운 블록이 한 번 빠진다
    rig.submit()
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE and len(_pose_picks(rig)) == 1
    seen = [m for m in rig.states.messages if m.step == "reinsert"]
    assert seen and {(m.phase, m.current_hole) for m in seen} == {(5, FIRST_HOLE)}
    assert "reinsert" not in {a.stage for a in report.attempts}


def test_retry_after_reinsert_attempts_used_up_stops_again_if_it_still_drops(rig):
    """RETRY 로 받은 한 번도 실패하면(또 빠짐) 다시 정지한다. 더 집으러 가지 않는다."""
    rig.cell.drops_after_place = 4
    rig.submit()
    rig.wait_prompt()
    rig.press("RETRY")
    prompt = rig.wait_prompt()

    assert prompt.code == 109 and rig.node.bb.job.attempt == 4
    assert len(_pose_picks(rig)) == 3


# ---------------- 구멍에 놓은 뒤의 확인을 마치지 못하고 멈췄을 때의 RETRY ----------------
def _slot_picks(rig, slot_id):
    """그 자리에서 블록을 집은 Goal 목록 (Pick SOURCE_SLOT)."""
    return [
        goal
        for name, goal, _ in rig.cell.goals
        if name == "pick"
        and goal.source_type == action.Pick.Goal.SOURCE_SLOT
        and goal.slot_id == slot_id
    ]


def _hole_picks(rig, hole_index):
    """그 구멍에서 블록을 다시 뺀 Goal 목록 (Pick SOURCE_HOLE)."""
    return [
        goal
        for name, goal, _ in rig.cell.goals
        if name == "pick"
        and goal.source_type == action.Pick.Goal.SOURCE_HOLE
        and goal.hole_index == hole_index
    ]


def _hole_places(rig, hole_index):
    """그 구멍에 블록을 놓은 Goal 목록 (Place TARGET_HOLE)."""
    return [
        goal
        for name, goal, _ in rig.cell.goals
        if name == "place"
        and goal.target_type == action.Place.Goal.TARGET_HOLE
        and goal.hole_index == hole_index
    ]


def _at_post_insert_move(rig, hole_index):
    """그 구멍에 블록을 놓고 BOX_VIEW 로 가는 중인지 (끼운 직후 확인의 이동)."""
    job = rig.node.bb.job
    return (
        job is not None
        and job.hole_index == hole_index
        and rig.node.bb.step == "post_insert_check"
        and rig.cell.busy is not None
    )


def test_retry_after_estop_on_the_way_to_post_insert_check_does_not_pick_again(rig):
    """블록을 놓고 확인하러 가다 화면 E-STOP → 정지 해제 → RETRY: 그 구멍의 확인부터 다시 한다.

    손은 비어 있지만 블록은 구멍에 있다. 자리 관찰부터 다시 하면 한 구멍에 블록을 둘 넣는다.
    """
    rig.submit()
    _estop_when(rig, lambda: _at_post_insert_move(rig, 1))
    slot_id = rig.node.bb.job.slot_id
    assert not rig.node.bb.order.holding  # 놓은 뒤라 손은 비어 있다
    stock_at_stop = rig.cell.counts[slot_id]

    rig.press("RESET")
    rig.wait_prompt()
    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert len(_slot_picks(rig, slot_id)) == 1  # 자리에서 한 번만 집었다
    assert len(_hole_places(rig, 1)) == 1  # 구멍에도 한 번만 놓았다
    assert rig.cell.counts[slot_id] == stock_at_stop  # 블록이 더 줄지 않았다
    # 다시 한 확인은 시도 수에 세지 않는다: 구멍 1 의 기록은 모두 시도 1번이다
    assert {a.attempt for a in report.attempts if a.hole_index == 1} == {1}


def test_retry_after_move_failure_at_post_insert_check_rechecks_the_hole(rig):
    """끼운 직후 확인의 BOX_VIEW 이동이 208로 실패 → RETRY: 블록을 또 집지 않고 확인만 다시 한다."""
    rig.submit()
    assert rig.run_until(lambda: rig.node.bb.step == "place" and rig.cell.busy is not None)
    slot_id = rig.node.bb.job.slot_id
    rig.cell.fail_pose["BOX_VIEW"] = [208]  # 놓은 뒤의 BOX_VIEW 이동 한 번이 실패한다
    prompt = rig.wait_prompt()
    assert prompt.code == 208 and rig.node.bb.step == "post_insert_check"

    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert len(_slot_picks(rig, slot_id)) == FIRST_SLOT_PICKS
    assert len(_hole_places(rig, FIRST_HOLE)) == 1


def test_recheck_after_retry_follows_the_rule_of_the_verdict_it_finds(rig):
    """다시 한 확인이 불합격(덜 끼움)이면 그 코드의 규칙대로 고친다: 구멍에서 빼서 다시 끼운다.

    RETRY 가 준 한 번은 확인이 아니라 이 고치는 동작에 쓰인다.
    """
    rig.submit()
    assert rig.run_until(lambda: rig.node.bb.step == "place" and rig.cell.busy is not None)
    slot_id = rig.node.bb.job.slot_id
    rig.cell.fail_pose["BOX_VIEW"] = [208]
    rig.wait_prompt()
    # RETRY 뒤의 확인에서 처음 끼운 구멍이 덜 끼워진 것으로 나온다
    rig.cell.verdicts[FIRST_HOLE] = [msg.HoleInspection.VERDICT_NOT_SEATED]

    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert len(_hole_picks(rig, FIRST_HOLE)) == 1  # 구멍에서 한 번 빼서
    assert len(_hole_places(rig, FIRST_HOLE)) == 2  # 다시 끼웠다
    assert len(_slot_picks(rig, slot_id)) == FIRST_SLOT_PICKS  # 자리에서 새로 집지는 않았다
    assert max(a.attempt for a in report.attempts if a.hole_index == FIRST_HOLE) == 2


def test_retry_after_manual_check_could_not_finish_checks_again_without_picking(rig):
    """'확인 후 계속' 뒤 확인하러 가다 이동이 실패 → RETRY: 손으로 끼운 구멍의 확인을 다시 한다."""
    rig.cell.fail["place"] = [203]  # 처음 끼우는 구멍: 구멍 위에서 블록이 손에 없다 (T5)
    rig.submit()
    assert rig.wait_prompt().code == 203
    slot_id = rig.node.bb.job.slot_id
    # 관리자가 그 구멍을 손으로 끼운 뒤 '확인 후 계속'을 누른다. 확인하러 가는 이동이 실패한다
    rig.cell.holes[FIRST_HOLE] = rig.node.bb.job.item_code
    rig.cell.fail_pose["BOX_VIEW"] = [208]
    rig.press("MANUAL_DONE")
    prompt = rig.wait_prompt()
    assert prompt.code == 208 and rig.node.bb.step == "manual_check"

    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE and list(report.manual_holes) == [FIRST_HOLE]
    assert len(_slot_picks(rig, slot_id)) == FIRST_SLOT_PICKS  # 이 구멍 몫은 처음 한 번뿐이다
    assert len(_hole_places(rig, FIRST_HOLE)) == 1


# ---------------- 구멍 작업 중 204(상자가 어긋남) 뒤의 RETRY (D10 6.4의 2번) ----------------
def _halt_with_box_shifted_after_first_place(rig):
    """구멍 0 에 블록을 놓은 뒤의 확인에서 InspectBox 가 204(상자가 어긋남)를 돌려줘 멈춘다."""
    rig.cell.fail["inspect_box"] = [204]
    rig.submit()
    prompt = rig.wait_prompt()
    assert (prompt.code, prompt.case_id) == (204, "T6")
    assert rig.node.bb.step == "post_insert_check"
    return rig.node.bb.job.slot_id


def test_retry_after_box_problem_locates_the_box_again_then_rechecks(rig):
    """204 뒤 RETRY: SAFE_LIFT → BOX_VIEW 에서 LocateBox 로 구멍 위치를 다시 구한 뒤 확인을 잇는다.

    이때 처음 끼운 구멍은 이미 차 있다. 채우던 중에 다시 잴 때는 찬 구멍을 204로 보지 않는다.
    """
    slot_id = _halt_with_box_shifted_after_first_place(rig)
    located = len(rig.node.cl_locate_box.requests)
    before = len(rig.cell.goals)

    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert len(rig.node.cl_locate_box.requests) == located + 1  # 상자를 한 번 다시 쟀다
    # SAFE_LIFT → BOX_VIEW (상자 다시 재기) → BOX_VIEW (끼운 직후 확인 다시)
    assert rig.cell.goal_names()[before : before + 3] == [
        "go_pose:SAFE_LIFT",
        "go_pose:BOX_VIEW",
        "go_pose:BOX_VIEW",
    ]
    assert len(_slot_picks(rig, slot_id)) == FIRST_SLOT_PICKS
    assert len(_hole_places(rig, FIRST_HOLE)) == 1


def test_retry_after_box_problem_stops_again_if_the_box_is_still_wrong(rig):
    """다시 잰 결과도 204면(상자를 아직 바로 놓지 않음) 다시 멈추고, 다음 RETRY 에서 또 잰다."""
    _halt_with_box_shifted_after_first_place(rig)
    rig.cell.fail["locate_box"] = [204]

    rig.press("RETRY")
    prompt = rig.wait_prompt()
    assert prompt.code == 204 and rig.node._halt_code == 204

    located = len(rig.node.cl_locate_box.requests)
    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert len(rig.node.cl_locate_box.requests) == located + 1


def test_next_after_box_problem_locates_the_box_again(rig):
    """204 뒤 NEXT: 다음 구멍도 같은 상자에 끼우므로 구멍 위치를 다시 구한 뒤 넘어간다."""
    _halt_with_box_shifted_after_first_place(rig)
    located = len(rig.node.cl_locate_box.requests)
    before = len(rig.cell.goals)

    rig.press("NEXT")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.PARTIAL and list(report.skipped_holes) == [FIRST_HOLE]
    assert len(rig.node.cl_locate_box.requests) == located + 1
    assert rig.cell.goal_names()[before : before + 2] == ["go_pose:SAFE_LIFT", "go_pose:BOX_VIEW"]


def test_manual_done_after_box_problem_locates_the_box_again(rig):
    """204 뒤 '확인 후 계속': 그 구멍을 확인하기 전에 구멍 위치를 다시 구한다."""
    _halt_with_box_shifted_after_first_place(rig)
    located = len(rig.node.cl_locate_box.requests)

    rig.press("MANUAL_DONE")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE and list(report.manual_holes) == [FIRST_HOLE]
    assert len(rig.node.cl_locate_box.requests) == located + 1


def test_abort_after_box_problem_does_not_locate_the_box_again(rig):
    """204 뒤 주문 중단은 상자를 더 보지 않으므로 다시 재지 않는다."""
    _halt_with_box_shifted_after_first_place(rig)
    located = len(rig.node.cl_locate_box.requests)

    rig.press("ABORT")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.ABORTED
    assert len(rig.node.cl_locate_box.requests) == located


def _halt_with_box_shifted_at_final_inspection(rig):
    """구멍을 모두 끼운 뒤 06 품질검사의 InspectBox 가 204(Q6)를 돌려줘 멈춘다."""
    rig.submit()
    assert rig.run_until(lambda: rig.node.bb.step == "inspect" and rig.cell.busy is not None)
    rig.cell.fail["inspect_box"] = [204]
    prompt = rig.wait_prompt()
    assert (prompt.code, prompt.case_id) == (204, "Q6")


def test_retry_after_box_problem_at_final_inspection_locates_the_box_again(rig):
    """06 검사가 204(Q6)로 멈춘 뒤 RETRY: 구멍 위치를 다시 구하고 검사를 다시 한다.

    구멍이 모두 차 있어도 다시 잴 때는 찬 구멍을 204로 보지 않는다.
    """
    _halt_with_box_shifted_at_final_inspection(rig)
    located = len(rig.node.cl_locate_box.requests)
    before = len(rig.cell.goals)

    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert len(rig.node.cl_locate_box.requests) == located + 1
    # SAFE_LIFT → BOX_VIEW (상자 다시 재기) → BOX_VIEW (검사 다시)
    assert rig.cell.goal_names()[before : before + 3] == [
        "go_pose:SAFE_LIFT",
        "go_pose:BOX_VIEW",
        "go_pose:BOX_VIEW",
    ]


def test_manual_done_after_box_problem_at_final_inspection_locates_the_box_again(rig):
    """06 검사가 204(Q6)로 멈춘 뒤 '확인 후 계속'도 다시 검사하기 전에 구멍 위치를 다시 구한다."""
    _halt_with_box_shifted_at_final_inspection(rig)
    located = len(rig.node.cl_locate_box.requests)

    rig.press("MANUAL_DONE")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert len(rig.node.cl_locate_box.requests) == located + 1


def test_retry_after_other_halt_does_not_locate_the_box_again(rig):
    """204가 아닌 정지 뒤의 RETRY 는 상자를 다시 재지 않는다."""
    rig.submit()
    assert rig.run_until(lambda: rig.node.bb.step == "place" and rig.cell.busy is not None)
    rig.cell.fail_pose["BOX_VIEW"] = [208]
    assert rig.wait_prompt().code == 208
    located = len(rig.node.cl_locate_box.requests)

    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert len(rig.node.cl_locate_box.requests) == located


# ---------------- 관리자 RETRY 는 한 번만 더 준다 (D06 5.1) ----------------
def test_operator_retry_gives_one_attempt_even_when_attempts_remain(rig):
    """시도가 남은 채 2xx 로 멈춘 구멍도 RETRY 뒤에는 한 번만 더 한다. 실패하면 바로 버튼 창이다.

    처음 끼우는 구멍이 시도 1에서 이동 실패(208)로 멈춘다. RETRY 뒤의 시도 2가 덜 끼워짐(107)으로
    실패하면, 남은 자동 재시도(시도 3)를 하지 않고 창을 다시 연다.
    """
    rig.cell.fail_pose["TRANSIT"] = [208]
    rig.cell.verdicts[FIRST_HOLE] = [msg.HoleInspection.VERDICT_NOT_SEATED]
    rig.submit()
    assert rig.wait_prompt().code == 208 and rig.node.bb.job.attempt == 1

    rig.press("RETRY")
    prompt = rig.wait_prompt()

    assert prompt.code == 107
    assert rig.node.bb.job.attempt == 2  # 시도 3을 자동으로 하지 않았다
    assert len(_hole_picks(rig, FIRST_HOLE)) == 0  # 구멍에서 빼서 다시 끼우는 재시도도 하지 않았다

    # 한 번 더 누르면 다시 한 번을 받는다: 구멍에서 빼서 다시 끼운다 (시도 3)
    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert len(_hole_picks(rig, FIRST_HOLE)) == 1
    assert max(a.attempt for a in report.attempts if a.hole_index == FIRST_HOLE) == 3


# ---------------- 재개의 첫 동작(SAFE_LIFT)에서 다시 멈췄을 때 ----------------
def _halt_with_not_seated_attempts_used_up(rig):
    """구멍 0 이 세 번 모두 덜 끼워져(107) 시도를 다 쓰고 멈춘 상태로 만든다."""
    rig.cell.verdicts[0] = [msg.HoleInspection.VERDICT_NOT_SEATED] * 3
    rig.submit()
    prompt = rig.wait_prompt()
    assert prompt.code == 107 and rig.node.bb.job.attempt == 3
    return rig.node.bb.job.slot_id


def test_safe_lift_failure_keeps_the_first_cause_for_the_next_retry(rig):
    """RETRY 의 SAFE_LIFT 가 실패해 다시 멈춰도, 다음 RETRY 는 처음 정지(107) 기준으로 한다.

    창에는 새 원인(208)을 보이지만, 다시 시작할 곳은 처음 원인으로 정한다: 구멍에서 빼서
    다시 끼운다. 자리 관찰부터 하면 덜 끼워진 블록이 든 구멍에 블록을 또 넣는다.
    """
    slot_id = _halt_with_not_seated_attempts_used_up(rig)
    picks_before = len(_slot_picks(rig, slot_id))
    rig.cell.fail_pose["SAFE_LIFT"] = [208]

    rig.press("RETRY")
    prompt = rig.wait_prompt()
    assert prompt.code == 208  # 창은 SAFE_LIFT 실패를 보인다
    assert (rig.node._halt_code, rig.node._halt_step) == (107, "post_insert_check")
    assert rig.node.bb.job.retry_limit is None  # SAFE_LIFT 를 마치지 못했으니 아직 주지 않았다

    hole_picks_before = len(_hole_picks(rig, 0))
    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert len(_hole_picks(rig, 0)) == hole_picks_before + 1  # 구멍에서 빼서 다시 끼웠다
    assert len(_slot_picks(rig, slot_id)) == picks_before  # 자리에서 새로 집지 않았다
    # RETRY 를 두 번 눌렀지만 더해진 시도는 한 번이다: 3 + 1
    assert max(a.attempt for a in report.attempts if a.hole_index == 0) == 4


def test_estop_during_safe_lift_keeps_the_first_cause(rig):
    """RETRY 의 SAFE_LIFT 중에 화면 E-STOP 이 걸려도 처음 정지의 원인(107)은 그대로다."""
    slot_id = _halt_with_not_seated_attempts_used_up(rig)
    picks_before = len(_slot_picks(rig, slot_id))

    rig.press("RETRY")
    _estop_when(rig, lambda: rig.node._stage == "resume" and rig.cell.busy is not None)
    assert (rig.node._halt_code, rig.node._halt_step) == (107, "post_insert_check")

    rig.press("RESET")
    rig.wait_prompt()
    hole_picks_before = len(_hole_picks(rig, 0))
    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert len(_hole_picks(rig, 0)) == hole_picks_before + 1
    assert len(_slot_picks(rig, slot_id)) == picks_before


def test_failure_after_safe_lift_uses_the_new_cause(rig):
    """SAFE_LIFT 는 마치고 그 뒤 동작(NG 트레이 놓기)에서 멈추면 새 원인으로 바꾼다.

    든 블록의 상태가 처음 정지 때와 달라졌을 수 있어 처음 원인의 규칙을 그대로 쓸 수 없다.
    """
    _halt_with_two_blocks_gone(rig)  # 203, 블록을 든 채 멈춤
    assert rig.node._halt_code == 203 and rig.node.bb.order.holding
    rig.cell.fail["place"] = [208]  # NEXT 의 NG 트레이 놓기가 실패한다

    rig.press("NEXT")
    prompt = rig.wait_prompt()

    assert prompt.code == 208
    names = rig.cell.goal_names()
    assert names[-2:] == ["go_pose:SAFE_LIFT", "place"]  # SAFE_LIFT 는 끝났고 놓기에서 멈췄다
    assert rig.node._halt_code == 208


# ---------------- 버튼 처리 전의 GetGripState 로 든 상태 맞추기 (D10 6.3) ----------------
def _estop_during_pick(rig, hole_index, *, grasped):
    """그 구멍의 블록을 집는 동작(Pick) 중에 화면 E-STOP 이 걸린 상태로 만든다.

    Pick 은 210으로 끝나 노드는 블록을 집었는지 알 수 없다. 그래서 들고 있다고 본다.
    [인자] grasped: True 면 그리퍼가 이미 닫혀 블록이 손에 있다 (집어 올리는 중에 멈춤).
                    False 면 블록은 자리에 그대로다 (내려가는 중에 멈춤).
                    가짜 셀의 손과 자리 개수를 그렇게 맞춘다
    [반환] 그 블록의 자리 번호
    """
    rig.submit()
    _estop_when(
        rig,
        lambda: (
            rig.node.bb.job is not None
            and rig.node.bb.job.hole_index == hole_index
            and rig.node.bb.step == "pick"
            and rig.cell.busy is not None
        ),
    )
    job = rig.node.bb.job
    if grasped:
        rig.cell.held = job.item_code
        rig.cell.counts[job.slot_id] -= 1
    assert rig.node.bb.order.holding  # 집었는지 몰라 들고 있다고 본다
    return job.slot_id


def _estop_while_lifting_block(rig, hole_index):
    """그 구멍의 블록을 집어 올리는 중에 화면 E-STOP 이 걸린 상태로 만든다 (블록은 손에 있다)."""
    return _estop_during_pick(rig, hole_index, grasped=True)


def test_retry_after_estop_while_lifting_uses_the_block_in_hand(rig):
    """집어 올리다 멈춘 뒤 RETRY: 블록이 손에 있음을 알고, 재관찰로 재고를 줄인 뒤 이어 간다.

    빈손으로 알고 자리 관찰부터 다시 하면, 다음 집기가 그리퍼를 열어 든 블록을 떨어뜨린다.
    """
    slot_id = _estop_while_lifting_block(rig, 1)
    rig.press("RESET")
    rig.wait_prompt()
    detects = len(rig.node.cl_detect_block.requests)
    before = len(rig.cell.goals)

    rig.press("RETRY")
    assert rig.node.bb.order.holding  # 그리퍼 간격도 '들고 있음'이다
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    # SAFE_LIFT 뒤 자리로 다시 가지 않고 그 자리에서 재관찰한 다음 이송으로 넘어갔다
    assert rig.cell.goal_names()[before : before + 2] == ["go_pose:SAFE_LIFT", "go_pose:TRANSIT"]
    assert rig.node.cl_detect_block.requests[detects].slot_id == slot_id
    assert len(_slot_picks(rig, slot_id)) == 1  # 자리에서 다시 집지 않았다
    assert len(_hole_places(rig, 1)) == 1  # 든 블록을 그 구멍에 끼웠다
    assert _ng_tray_places(rig) == 0
    # 멈췄던 시도를 이어 간 것이라 시도 수는 그대로 1이다
    records = [a for a in report.attempts if a.hole_index == 1][:2]
    assert [(a.code, a.attempt) for a in records] == [(210, 1), (0, 1)]
    # 재관찰이 통과해 그 자리 재고가 실제 개수와 같아졌다
    assert rig.node.inventory.record(slot_id).count == rig.cell.counts[slot_id]


def test_next_after_estop_while_lifting_puts_the_block_in_ng_tray(rig):
    """그때의 NEXT 는 든 블록을 NG 트레이에 놓고 다음 구멍으로 간다."""
    _estop_while_lifting_block(rig, 1)
    rig.press("RESET")
    rig.wait_prompt()

    rig.press("NEXT")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.PARTIAL and list(report.skipped_holes) == [1]
    assert _ng_tray_places(rig) == 1


def test_empty_gripper_overrides_holding_before_a_button(rig):
    """노드는 들고 있다고 알지만 그리퍼가 빈손(EMPTY)이면, NG 트레이에 놓으러 가지 않는다."""
    _halt_with_two_blocks_gone(rig)  # 203, 블록을 든 채 멈춤
    assert rig.node.bb.order.holding
    rig.cell.held = ""  # 멈춰 있는 동안 블록이 손에서 빠졌다

    rig.press("NEXT")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.PARTIAL
    assert _ng_tray_places(rig) == 0


def test_unverified_grip_does_not_change_holding_before_a_button(rig):
    """그리퍼 간격을 믿을 수 없으면(verified 가 false) 든 상태를 바꾸지 않는다 (D10 6.3).

    집다가 멈춘 정지는 이미 '들고 있음'으로 되어 있고, UNKNOWN 은 그것을 바꾸지 않는다.
    """
    rig.cell.grip_verified = False
    _estop_while_lifting_block(rig, 1)
    rig.press("RESET")
    rig.wait_prompt()

    rig.press("RETRY")

    assert rig.node.bb.order.holding


def test_unverified_grip_retry_after_estop_while_lifting_keeps_the_block(rig):
    """간격을 믿을 수 없을 때 집어 올리다 멈춘 뒤 RETRY: 재관찰로 집은 것을 알고 이어 간다."""
    rig.cell.grip_verified = False
    slot_id = _estop_while_lifting_block(rig, 1)
    rig.press("RESET")
    rig.wait_prompt()

    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert len(_slot_picks(rig, slot_id)) == 1  # 든 블록을 떨어뜨리고 다시 집지 않았다
    assert len(_hole_places(rig, 1)) == 1
    assert _ng_tray_places(rig) == 0


def test_unverified_grip_retry_after_estop_before_grasp_picks_again(rig):
    """간격을 믿을 수 없을 때 내려가다 멈춘 뒤 RETRY: 재관찰이 '집지 못함'(105)을 알아낸다.

    자리의 블록 수가 그대로이므로 자리 관찰부터 다시 해서 집는다. 빈 그리퍼로 끼우러 가지 않는다.
    """
    rig.cell.grip_verified = False
    slot_id = _estop_during_pick(rig, 1, grasped=False)
    rig.press("RESET")
    rig.wait_prompt()
    before = len(rig.cell.goals)

    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    # SAFE_LIFT 뒤 재관찰(이동 없음) → 105 → 자리 관찰부터 다시
    assert rig.cell.goal_names()[before : before + 3] == [
        "go_pose:SAFE_LIFT",
        f"go_pose:SLOT_VIEW_{slot_id}",
        "pick",
    ]
    assert len(_slot_picks(rig, slot_id)) == 2  # 멈춘 집기와 다시 한 집기
    assert len(_hole_places(rig, 1)) == 1  # 빈손으로 끼우러 가지 않았다
    # 구멍 1 의 기록 처음 셋 (그 뒤는 06 검사의 기록): 멈춘 집기 210, 재관찰 105, 다시 집어 끼움 0
    records = [a for a in report.attempts if a.hole_index == 1][:3]
    assert [a.code for a in records] == [210, 105, 0]
    # 재관찰은 세지 않고, 105 뒤의 다시 집기가 RETRY 의 한 번을 쓴다
    assert [a.attempt for a in records] == [1, 1, 2]


def test_verified_empty_grip_retry_after_estop_before_grasp_observes_the_slot(rig):
    """간격을 믿을 수 있을 때 내려가다 멈춘 뒤 RETRY: 그리퍼가 빈손이라 자리 관찰부터 한다."""
    slot_id = _estop_during_pick(rig, 1, grasped=False)
    rig.press("RESET")
    rig.wait_prompt()
    before = len(rig.cell.goals)

    rig.press("RETRY")
    assert not rig.node.bb.order.holding  # 그리퍼 간격을 따라 '빈손'으로 고쳤다
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert rig.cell.goal_names()[before : before + 2] == [
        "go_pose:SAFE_LIFT",
        f"go_pose:SLOT_VIEW_{slot_id}",
    ]
    assert len(_hole_places(rig, 1)) == 1


def test_pick_ended_with_motion_failure_is_treated_as_maybe_holding(rig):
    """Pick 이 208(이동 실패)로 끝나도 집었는지는 알 수 없다. 들고 있다고 보고 재관찰로 가린다."""
    rig.cell.grip_verified = False
    rig.cell.fail["pick"] = [208]  # 처음 끼우는 구멍의 집기
    rig.submit()
    prompt = rig.wait_prompt()
    assert prompt.code == 208 and rig.node.bb.step == "pick"
    assert rig.node.bb.order.holding
    slot_id = rig.node.bb.job.slot_id

    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert len(_slot_picks(rig, slot_id)) == FIRST_SLOT_PICKS + 1  # 블록은 자리에 그대로였다. 다시 집었다
    assert _ng_tray_places(rig) == 0


# ---------------- 액션 피드백의 단계로 든 상태 정하기 (D07 7절) ----------------
def _estop_at_stage(rig, key, step, stage):
    """그 단계 이름의 액션(key: "pick" | "place")이 도는 중에, B가 피드백으로 stage 를 알린 뒤
    화면 E-STOP 이 걸린 상태로 만든다. RESET 창이 열릴 때까지 돌린다."""
    assert rig.run_until(
        lambda: (
            rig.cell.busy is not None
            and rig.cell.busy["key"] == key
            and rig.node.bb.step == step
            and rig.node.bb.job is not None
            and rig.node.bb.job.hole_index == 1
        )
    )
    rig.cell.send_feedback(stage)
    rig.cell.soft_estop()
    assert rig.wait_prompt().allowed == ("RESET",)


def test_pick_stopped_before_grasp_is_known_empty_from_feedback(rig):
    """집으러 내려가다(descend) 멈췄으면 피드백만으로 빈손임을 안다. 간격을 못 믿어도 된다.

    RETRY 는 재관찰을 거치지 않고 자리 관찰부터 다시 한다.
    """
    rig.cell.grip_verified = False
    rig.submit()
    _estop_at_stage(rig, "pick", "pick", "descend")
    assert not rig.node.bb.order.holding
    slot_id = rig.node.bb.job.slot_id
    rig.press("RESET")
    rig.wait_prompt()
    before = len(rig.cell.goals)

    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert rig.cell.goal_names()[before : before + 3] == [
        "go_pose:SAFE_LIFT",
        f"go_pose:SLOT_VIEW_{slot_id}",
        "pick",
    ]
    assert [a.code for a in report.attempts if a.hole_index == 1][:2] == [210, 0]  # 105 가 없다


def test_pick_stopped_while_lifting_is_known_holding_from_feedback(rig):
    """집어 올리다(lift) 멈췄으면 피드백으로 블록이 손에 있음을 안다."""
    rig.cell.grip_verified = False
    rig.submit()
    _estop_at_stage(rig, "pick", "pick", "lift")
    job = rig.node.bb.job
    rig.cell.held = job.item_code
    rig.cell.counts[job.slot_id] -= 1
    assert rig.node.bb.order.holding
    rig.press("RESET")
    rig.wait_prompt()

    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert len(_slot_picks(rig, job.slot_id)) == 1 and len(_hole_places(rig, 1)) == 1


def test_place_stopped_after_release_rechecks_the_hole_instead_of_picking_again(rig):
    """구멍에 놓고 물러나다(retreat) 멈췄으면 블록은 이미 구멍에 있다.

    RETRY 는 끼운 직후 확인부터 한다. 자리에서 또 집어 같은 구멍에 넣지 않는다.
    """
    rig.cell.grip_verified = False
    rig.submit()
    _estop_at_stage(rig, "place", "place", "retreat")
    job = rig.node.bb.job
    rig.cell.holes[1], rig.cell.held = rig.cell.held, ""  # 블록은 손을 떠나 구멍에 있다
    assert not rig.node.bb.order.holding
    assert rig.node._halt_step == "post_insert_check"
    assert rig.node.bb.step == "place"  # 화면에 나가는 단계 이름은 그대로다
    rig.press("RESET")
    rig.wait_prompt()
    before = len(rig.cell.goals)

    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert rig.cell.goal_names()[before : before + 2] == ["go_pose:SAFE_LIFT", "go_pose:BOX_VIEW"]
    assert len(_slot_picks(rig, job.slot_id)) == 1  # 처음 한 번뿐이다
    assert len(_hole_places(rig, 1)) == 1


def test_feedback_arriving_after_the_halt_is_used_before_the_button(rig):
    """정지한 뒤에 늦게 도착한 피드백도 버튼을 처리하기 전에 반영한다.

    정지할 때는 release(여는 중)까지만 알았다가, 그 뒤 retreat 가 도착한 경우다.
    """
    rig.cell.grip_verified = False
    rig.submit()
    assert rig.run_until(
        lambda: (
            rig.cell.busy is not None
            and rig.cell.busy["key"] == "place"
            and rig.node.bb.job.hole_index == 1
        )
    )
    late_feedback = rig.cell.busy["feedback"]
    rig.cell.send_feedback("release")
    rig.cell.soft_estop()
    assert rig.wait_prompt().allowed == ("RESET",)
    job = rig.node.bb.job
    rig.cell.holes[1], rig.cell.held = rig.cell.held, ""
    assert rig.node.bb.order.holding and rig.node._halt_step == "place"  # 아직 모른다
    late_feedback(SimpleNamespace(feedback=SimpleNamespace(stage="retreat")))
    rig.press("RESET")
    rig.wait_prompt()

    rig.press("RETRY")
    assert not rig.node.bb.order.holding
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert len(_slot_picks(rig, job.slot_id)) == 1 and len(_hole_places(rig, 1)) == 1


def test_place_stopped_before_release_keeps_the_block_and_places_again(rig):
    """구멍으로 내려가다(descend) 멈췄으면 블록은 손에 그대로다. RETRY 는 든 블록을 다시 끼운다."""
    rig.cell.grip_verified = False
    rig.submit()
    _estop_at_stage(rig, "place", "place", "descend")
    job = rig.node.bb.job
    assert rig.node.bb.order.holding and rig.node._halt_step == "place"
    rig.press("RESET")
    rig.wait_prompt()

    rig.press("RETRY")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE
    assert len(_slot_picks(rig, job.slot_id)) == 1
    assert len(_hole_places(rig, 1)) == 2  # 멈춘 놓기와 다시 한 놓기


def test_ng_tray_place_stopped_after_release_is_not_repeated(rig):
    """NEXT 의 NG 트레이 놓기가 그리퍼를 연 뒤 멈췄으면, 다음 NEXT 는 거기에 다시 가지 않는다."""
    rig.cell.grip_verified = False
    _halt_with_two_blocks_gone(rig)  # 203, 블록을 든 채 멈춤
    rig.press("NEXT")
    assert rig.run_until(lambda: rig.cell.busy is not None and rig.cell.busy["key"] == "place")
    rig.cell.send_feedback("retreat")
    rig.cell.held = ""
    rig.cell.soft_estop()
    assert rig.wait_prompt().allowed == ("RESET",)
    assert not rig.node.bb.order.holding
    rig.press("RESET")
    rig.wait_prompt()

    rig.press("NEXT")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.PARTIAL
    assert _ng_tray_places(rig) == 1  # 멈춘 한 번뿐이다


def test_empty_grasp_at_pick_is_not_treated_as_holding(rig):
    """Pick 이 끝까지 가서 빈손(103)으로 판정된 것은 '모름'이 아니다. 시도를 다 써도 빈손이다."""
    rig.cell.fail["pick"] = [103, 103, 103]
    rig.submit()
    prompt = rig.wait_prompt()

    assert prompt.code == 103 and rig.node.bb.step == "pick"
    assert not rig.node.bb.order.holding


def test_failed_grip_check_keeps_holding_and_still_handles_the_button(rig):
    """GetGripState 가 실패해도(206) 버튼은 처리한다. 든 상태는 그대로 둔다."""
    _halt_with_two_blocks_gone(rig)
    rig.cell.fail["get_grip_state"] = [206]

    rig.press("NEXT")
    report = rig.wait_report()

    assert report.result == msg.OrderReport.PARTIAL
    assert _ng_tray_places(rig) == 1  # 들고 있다고 본 그대로 NG 트레이에 놓았다


def test_button_in_box_pick_halt_does_not_ask_the_gripper(rig):
    """상자 꺼내기에서 멈췄을 때는 GetGripState 를 부르지 않는다 (문 것이 상자일 수 있다)."""
    rig.cell.box_at = ""  # 대기 자리에 상자가 없다 (K1)
    rig.submit()
    rig.wait_prompt()
    asked = len(rig.node.cl_get_grip_state.requests)
    rig.cell.box_at = "stage"

    rig.press("RETRY")

    assert len(rig.node.cl_get_grip_state.requests) == asked
    assert rig.wait_report().result == msg.OrderReport.COMPLETE


def test_reset_button_does_not_ask_the_gripper(rig):
    """정지 해제(RESET)는 로봇을 움직이지 않으므로 GetGripState 를 부르지 않는다."""
    rig.submit()
    _estop_when(rig, lambda: rig.node._stage == "hole" and rig.cell.busy is not None)
    asked = len(rig.node.cl_get_grip_state.requests)

    rig.press("RESET")

    assert len(rig.node.cl_get_grip_state.requests) == asked


# ---------------- 정지 해제(RESET)가 답하지 않을 때 (D10 6.3) ----------------
def test_reset_without_server_reopens_the_reset_window(rig):
    """/motion/reset_stop 서버가 없으면 해제 실패로 보고 RESET 창을 다시 연다."""
    rig.submit()
    _estop_when(rig, lambda: rig.node._stage == "hole" and rig.cell.busy is not None)
    first = rig.prompt.prompt_id
    rig.node.cl_reset_stop.service_is_ready = lambda: False

    rig.press("RESET")

    assert rig.prompt is not None and rig.prompt.allowed == ("RESET",)
    assert rig.prompt.prompt_id != first  # 새 창이다
    assert rig.state == S.WAITING_OPERATOR


def test_reset_without_answer_reopens_the_reset_window_after_timeout(rig):
    """/motion/reset_stop 이 시간 안에 답하지 않으면 창이 닫힌 채 남지 않고 다시 열린다."""
    rig.submit()
    _estop_when(rig, lambda: rig.node._stage == "hole" and rig.cell.busy is not None)
    rig.node.cl_reset_stop.call_async = lambda request: Deferred()  # 끝나지 않는 응답

    rig.press("RESET")
    assert rig.prompt is None  # 응답을 기다리는 동안 창은 닫혀 있다
    # 요청한 지 제한 시간이 지난 것으로 만든다
    rig.node._reset_asked_at -= rig.node.cfg.task.timeouts.vision_s + 1.0
    rig.tick()

    assert rig.prompt is not None and rig.prompt.allowed == ("RESET",)
    # 그 뒤 서비스가 돌아오면 해제하고 이어 갈 수 있다
    rig.node.cl_reset_stop.call_async = lambda request: _done(rig.cell.reset_stop(request))
    rig.press("RESET")
    assert rig.wait_prompt().allowed == ("RETRY", "NEXT", "ABORT")


# ---------------- 주문 중단 동작이 실패했을 때 ----------------
def test_abort_motion_failure_reopens_prompt_instead_of_hanging(rig):
    """주문 중단 뒤 SAFE_LIFT 가 실패해도 창이 다시 열리고, 다시 누르면 보고서가 나온다."""
    rig.cell.fail["pick"] = [208]  # 구멍 0의 집기가 이동 실패 → 정지
    rig.submit()
    assert rig.wait_prompt().code == 208
    rig.cell.fail["go_pose"] = [208]  # 주문 중단의 첫 동작(SAFE_LIFT)도 실패한다
    rig.press("ABORT")

    prompt = rig.wait_prompt(max_ticks=200)  # 갇히지 않고 창이 다시 열린다
    assert prompt.allowed == ("ABORT",)
    assert rig.state == S.WAITING_OPERATOR
    rig.press("ABORT")  # 이번에는 SAFE_LIFT 가 된다
    report = rig.wait_report()
    rig.settle()

    assert report.result == msg.OrderReport.ABORTED
    assert rig.state == S.IDLE


# ---------------- 정지 창이 열려 있는 동안 화면 E-STOP (D07 6.3, D06 3.1) ----------------
def _halt_then_estop(rig):
    """구멍 0의 집기를 208로 멈춘 뒤, 정지 창이 열린 채 화면 E-STOP 을 누르고 tick 을 돌린다."""
    rig.cell.fail["pick"] = [208]
    rig.submit()
    assert rig.wait_prompt().allowed == ("RETRY", "NEXT", "MANUAL_DONE", "ABORT")
    rig.cell.soft_estop()
    rig.tick()


def test_estop_while_halt_window_open_leaves_only_reset(rig):
    """정지 창이 열려 있을 때 화면 E-STOP 이 걸리면 버튼은 정지 해제 하나만 남는다."""
    _halt_then_estop(rig)

    assert rig.state == S.WAITING_OPERATOR  # 전이는 없다
    assert rig.prompt.allowed == ("RESET",)
    assert rig.prompt.code == 210 and rig.prompt.case_id == "X4"
    # 앞 창에 있던 버튼은 받지 않는다 (잠긴 채 주문 중단으로 가지 못한다)
    assert rig.press("ABORT") == 404
    assert rig.state == S.WAITING_OPERATOR and rig.prompt.allowed == ("RESET",)


def test_reset_after_estop_in_halt_window_shows_first_cause_again(rig):
    """정지 해제 뒤의 창은 재시도·다음으로 건너뛰기·주문 중단이고, 처음 정지의 원인을 보인다."""
    _halt_then_estop(rig)

    assert rig.press("RESET") == 0
    prompt = rig.wait_prompt()
    assert prompt.allowed == ("RETRY", "NEXT", "ABORT")  # D06 전이 17
    assert prompt.code == 208  # 처음 정지의 원인 (제안)
    # 재시도는 처음 정지 기준으로 이어 가고, 버튼은 처음 정지의 기록에 적힌다
    rig.press("RETRY")
    report = rig.wait_report()
    assert report.result == msg.OrderReport.COMPLETE
    assert _actions(report) == [(FIRST_HOLE, "pick", 208, "RETRY")]


def test_abort_after_estop_in_halt_window_finishes_the_order(rig):
    """정지 창 → 화면 E-STOP → 정지 해제 → 주문 중단: ABORTED 보고서를 내고 IDLE 로 돌아온다."""
    _halt_then_estop(rig)

    rig.press("RESET")
    rig.wait_prompt()
    rig.press("ABORT")
    report = rig.wait_report()
    rig.settle()

    assert report.result == msg.OrderReport.ABORTED
    assert rig.state == S.IDLE
    assert all(accepted for _, _, accepted in rig.cell.goals)  # 잠긴 B에게 보낸 Goal 이 없다


def test_stale_soft_estop_after_reset_does_not_reopen_reset_window(rig):
    """정지 해제 직후에 온 낡은 soft_estop 값으로는 정지 해제 창을 다시 열지 않는다."""
    _halt_then_estop(rig)
    rig.press("RESET")
    assert rig.wait_prompt().allowed == ("RETRY", "NEXT", "ABORT")

    stale = msg.RobotStatus(connected=True, soft_estop=True)  # 해제 전에 B가 보낸 값
    rig.node._on_robot_status(stale)
    rig.node._on_tick()
    assert rig.prompt.allowed == ("RETRY", "NEXT", "ABORT")

    # 잠금이 풀린 상태를 받은 뒤에 다시 누른 E-STOP 은 새 E-STOP 으로 본다
    rig.tick()
    rig.cell.soft_estop()
    rig.tick()
    assert rig.prompt.allowed == ("RESET",)


def test_estop_while_robot_fault_window_open_leaves_only_reset(rig):
    """로봇 오류 창(버튼 없음)이 열려 있을 때 화면 E-STOP 이 걸려도 정지 해제 하나인 창이 된다."""
    rig.cell.fail["pick"] = [207]
    rig.submit()
    assert rig.run_until(lambda: rig.prompt is not None and rig.prompt.allowed == ())
    rig.cell.soft_estop()
    rig.tick()

    assert rig.prompt.allowed == ("RESET",)
    # 로봇 오류가 남아 있으면 정지 해제도 받지 않는다 (D06 3.2)
    assert rig.press("RESET") == 404
    rig.cell.clear_fault()
    rig.tick()
    assert rig.press("RESET") == 0
    assert rig.wait_prompt().allowed == ("RETRY", "NEXT", "ABORT")


# ---------------- 시연 모드 (12-02 박봉현, task.yaml demo_mode) ----------------
def _demo_on(rig, box_pick=False):
    """노드 설정만 시연 모드로 바꾼다 (자가 점검·재고파악은 boot 에서 이미 끝났다).

    [인자] box_pick: task.yaml demo_box_pick (주문 뒤 상자를 고정 자세로 꺼내 지그에 놓기)
    """
    from kitting_task_manager.config import load_config

    repo = load_config(rig.node.get_parameter("config_dir").value)
    rig.node.cfg = replace(rig.node.cfg, task=replace(rig.node.cfg.task, demo_mode=True,
                                                     demo_box_type=repo.task.demo_box_type,
                                                     demo_sequence=repo.task.demo_sequence,
                                                     demo_box_pick=box_pick))
    return rig.node.cfg.task.demo_sequence


def test_demo_mode_ignores_order_and_follows_sequence(rig):
    """시연 모드: 받은 주문과 상관없이 demo_sequence 순서로 Pick(SLOT)·Place(HOLE) 만 하고 끝낸다."""
    sequence = _demo_on(rig)
    assert rig.submit().code == 0  # 내용은 BASIC 주문이지만 그대로 수락한다
    report = rig.wait_report()
    rig.settle()

    goals = [(name, goal) for name, goal, accepted in rig.cell.goals if accepted]
    picks = [g for name, g in goals if name == "pick"]
    places = [g for name, g in goals if name == "place"]
    assert [g.slot_id for g in picks] == [slot for slot, _ in sequence]
    assert [g.hole_index for g in places] == [hole for _, hole in sequence]
    # 좌표를 비워 보낸다 → kitting_motion 이 고정 자세로 간다
    assert all(g.source_type == action.Pick.Goal.SOURCE_SLOT for g in picks)
    assert all(g.top_pose.position.z == 0.0 for g in picks)
    assert all(g.target_type == action.Place.Goal.TARGET_HOLE for g in places)
    assert all(g.target_pose.position.z == 0.0 for g in places)
    # 상자 꺼내기(SOURCE_BOX)와 06 검사 없이 COMPLETE, IDLE
    assert report.result == msg.OrderReport.COMPLETE
    assert rig.state == S.IDLE


def test_demo_mode_rejects_when_busy(rig):
    """시연 모드도 작업 중에는 주문을 받지 않는다 (403)."""
    _demo_on(rig)
    assert rig.submit().code == 0
    assert rig.submit().code == 403


def test_demo_mode_abort_stops_in_place(rig):
    """시연 모드 주문 중단: SAFE_LIFT·HOME 없이 그 자리에서 주문을 끝낸다."""
    _demo_on(rig)
    rig.cell.fail["pick"] = [208]
    rig.submit()
    rig.wait_prompt()
    before = len(rig.cell.goals)
    rig.press("ABORT")
    report = rig.wait_report()
    rig.settle()

    assert report.result == msg.OrderReport.ABORTED
    assert rig.cell.goal_names()[before:] == []  # 로봇에 더 보낸 Goal 이 없다
    assert rig.state == S.IDLE


def test_demo_mode_retry_picks_same_slot_again(rig):
    """시연 모드 재시도: SAFE_LIFT 뒤 같은 자리에서 다시 집는다 (들고 있지 않으므로 집기부터)."""
    sequence = _demo_on(rig)
    rig.cell.fail["pick"] = [208]
    rig.submit()
    rig.wait_prompt()
    before = len(rig.cell.goals)
    rig.press("RETRY")
    rig.wait_report()

    after = rig.cell.goals[before:]
    assert [name if name != "go_pose" else f"go_pose:{g.pose_name}" for name, g, _ in after[:2]] == [
        "go_pose:SAFE_LIFT",
        "pick",
    ]
    assert after[1][1].slot_id == sequence[0][0]


def test_demo_mode_next_opens_gripper_and_skips(rig):
    """시연 모드 건너뛰기: 든 블록은 그리퍼만 열어 내려놓고(GRIP_OPEN) 그 구멍을 비운 채 다음으로 간다."""
    sequence = _demo_on(rig)
    rig.cell.fail["place"] = [208]  # 블록을 든 채 놓기에서 멈췄다
    rig.submit()
    rig.wait_prompt()
    before = len(rig.cell.goals)
    rig.press("NEXT")
    report = rig.wait_report()

    after = rig.cell.goal_names()[before:]
    assert after[:3] == ["go_pose:SAFE_LIFT", "go_pose:GRIP_OPEN", "pick"]
    assert sequence[0][1] not in rig.cell.holes  # 첫 구멍은 비어 있다
    assert report.result != msg.OrderReport.COMPLETE


def test_demo_mode_manual_done_continues_without_camera(rig):
    """시연 모드 확인 후 계속: 카메라 확인 없이 그 구멍을 손으로 끼운 것으로 보고 다음 구멍으로."""
    _demo_on(rig)
    rig.cell.fail["pick"] = [208]
    rig.submit()
    rig.wait_prompt()
    before = len(rig.cell.goals)
    rig.press("MANUAL_DONE")
    rig.wait_report()

    after = rig.cell.goal_names()[before:]
    assert after[:2] == ["go_pose:SAFE_LIFT", "pick"]
    assert "go_pose:BOX_VIEW" not in after  # 끼운 뒤 카메라 확인을 하지 않는다


# ---------------- 시연 모드 상자 꺼내기 (12-02 박봉현, task.yaml demo_box_pick) ----------------
def test_demo_box_pick_before_blocks(rig):
    """demo_box_pick: 주문 → Pick(SOURCE_BOX)·Place(TARGET_JIG) (고정 자세) → S2→8 부터 블록."""
    sequence = _demo_on(rig, box_pick=True)
    before = len(rig.cell.goals)
    assert rig.submit().code == 0
    report = rig.wait_report()
    rig.settle()

    names = rig.cell.goal_names()[before:]
    assert names[:3] == ["box_pick", "box_place", "pick"]
    assert "go_pose:BOX_STAGE_VIEW" not in names  # LocateBox 없이 고정 자세
    goals = rig.cell.goals[before:]
    box_pick = goals[0][1]
    assert box_pick.item_code == "PREMIUM"
    assert box_pick.top_pose.position.z == 0.0
    assert goals[2][1].slot_id == sequence[0][0]
    assert report.result == msg.OrderReport.COMPLETE


def test_demo_box_halt_buttons_and_retry_from_jig(rig):
    """상자를 든 채 지그에 놓다 멈춤 → 창 버튼은 재시도·확인 후 계속·주문 중단, 재시도는 지그에 놓기부터."""
    _demo_on(rig, box_pick=True)
    rig.cell.fail["box_place"] = [208]
    rig.submit()
    assert rig.wait_prompt().allowed == ("RETRY", "MANUAL_DONE", "ABORT")
    before = len(rig.cell.goals)
    rig.press("RETRY")
    rig.wait_report()

    after = rig.cell.goal_names()[before:]
    assert after[:3] == ["go_pose:SAFE_LIFT", "box_place", "pick"]  # 다시 꺼내지 않는다


def test_demo_box_manual_done_goes_to_blocks(rig):
    """상자 꺼내기에서 멈춤 → 확인 후 계속: 사람이 지그에 놓았다고 보고 첫 구멍으로."""
    _demo_on(rig, box_pick=True)
    rig.cell.fail["box_pick"] = [208]
    rig.submit()
    rig.wait_prompt()
    before = len(rig.cell.goals)
    rig.press("MANUAL_DONE")
    report = rig.wait_report()

    after = rig.cell.goal_names()[before:]
    # 꺼내기 중 208 이면 상자를 물고 있을 수 있다고 본다 → SAFE_LIFT 뒤 그리퍼를 열고 첫 구멍
    assert after[:3] == ["go_pose:SAFE_LIFT", "go_pose:GRIP_OPEN", "pick"]
    assert "box_pick" not in after and "box_place" not in after
    assert report.result == msg.OrderReport.COMPLETE
