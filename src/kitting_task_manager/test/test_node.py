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

import pytest
import yaml

from kitting_task_manager.codes import TaskStateValue as S

try:
    import py_trees  # noqa: F401  (노드를 만들 수 있는지 확인만 한다)
    import rclpy
    from py_trees.common import Status
    from ros_fakes import Deferred, NodeRig

    from kitting_interfaces import action, msg, srv
    from kitting_task_manager.tree.behaviours import ActionCall, Blackboard

    MISSING = ""
except ImportError as exc:  # ROS 없이 돌릴 때
    MISSING = str(exc)

# pytestmark: 이 파일의 모든 시험에 붙는 표시. 조건이 참이면 시험을 건너뛴다.
pytestmark = pytest.mark.skipif(bool(MISSING), reason=f"ROS·py_trees 가 필요하다: {MISSING}")

#: 이 시험만 쓰는 ROS 도메인 번호 (실제 셀과 섞이지 않게 한다)
TEST_DOMAIN_ID = "231"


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
    assert pick.expected_width_mm == 0.0  # 벽 두께가 null 인 동안 0 (제안)
    assert place.target_type == action.Place.Goal.TARGET_JIG
    assert (place.target_pose.position.x, place.expected_width_mm) == (0.0, 0.0)  # 비운다
    # 구멍 목표는 지그에서 잰 값으로 바뀌었다 (가짜 셀은 x = 0.4 + 구멍 x 를 돌려준다)
    hole_places = [g for name, g, _ in rig.cell.goals if name == "place"]
    assert hole_places[0].target_pose.position.x == pytest.approx(0.4 - 0.095)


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
    assert len(rig.cell.reach_requests[-1].targets) == 2 + 9
    rig.cell.unreachable = {}
    rig.press("RETRY")
    assert rig.wait_report().result == msg.OrderReport.COMPLETE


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
        {"server_is_ready": lambda self: True, "send_goal_async": lambda s, g: pending},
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
        {"server_is_ready": lambda self: True, "send_goal_async": lambda s, g: _done(handle)},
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
    # 구멍 2(1x2_orange, 자리 S8)를 끼우고 구멍 3으로 넘어간 뒤에 블록이 빠진다
    assert rig.run_until(lambda: rig.node.bb.job is not None and rig.node.bb.job.hole_index == 3)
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
    assert rig.run_until(lambda: rig.node.bb.job is not None and rig.node.bb.job.hole_index == 3)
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
    assert _actions(report) == [(0, stage, 202, "RETRY")]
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
    rig.cell.drops_after_place = 3  # 구멍 0: 끼울 때마다 세 번 연속으로 빠진다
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
    assert max(a.attempt for a in report.attempts if a.hole_index == 0) == 4  # 3 + RETRY 1번


def test_reinsert_step_is_published_while_picking_the_dropped_block(rig):
    """떨어진 블록을 다시 집는 동안 /task/state 의 step 은 reinsert 다 (D10 3.3, D11 5.2).

    그 정지 없이 끝난 주문에서도 기록의 stage 는 pick, place, inspect 뿐이다 (D10 8.1).
    """
    rig.cell.drops_after_place = 1  # 구멍 0: 처음 끼운 블록이 한 번 빠진다
    rig.submit()
    report = rig.wait_report()

    assert report.result == msg.OrderReport.COMPLETE and len(_pose_picks(rig)) == 1
    seen = [m for m in rig.states.messages if m.step == "reinsert"]
    assert seen and {(m.phase, m.current_hole) for m in seen} == {(5, 0)}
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
    assert _actions(report) == [(0, "pick", 208, "RETRY")]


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
