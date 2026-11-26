"""
==============================================================================
test_trees.py
tree/trees.py 가 만든 트리를 가짜 서비스·액션으로 돌려 보는 시험이다.

판단은 policy.py 의 시험(test_policy.py)이 맡고, 여기서는 '응답을 읽어 다음 요청을
제대로 만드는지'를 본다. 예: 끼운 직후 확인에서 받은 남는 블록 자세가 Pick(SOURCE_POSE)
의 top_pose 로 넘어가는지.

[사용] ROS 환경에서만 돌아간다 (kitting_interfaces 를 빌드하고 source 한 뒤, py_trees 필요):
         colcon test --packages-select kitting_task_manager
       ROS나 py_trees 가 없으면 이 파일의 시험은 건너뛴다(skip).
[주의] 노드와 통신은 띄우지 않는다. 아래 가짜 클라이언트가 요청을 적어 두고 정해 둔
       응답을 바로 돌려준다.
[!] 건너뛸 때 pytest.importorskip 을 쓰지 않는다. ROS 환경의 launch_testing 플러그인은
    수집할 때 시험 파일을 먼저 import 하는데, 그때 skip 이 나면 같은 폴더의 다른 시험까지
    수집되지 않는다. 그래서 import 는 try 로 감싸고 시험마다 skipif 표시로 건너뛴다.
[근거] D06 4.2·4.3, D07 6.1 (InspectBox)·7절 (Pick, Place), FR-310
==============================================================================
"""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from kitting_task_manager import policy
from kitting_task_manager.codes import PickSource, PlaceTarget, Verdict
from kitting_task_manager.order import (
    STEP_MANUAL_CHECK,
    STEP_PLACE,
    STEP_POST_INSERT_CHECK,
    HoleJob,
    OrderContext,
)

# ROS, py_trees, 빌드된 kitting_interfaces 가 모두 있어야 트리를 만들 수 있다.
try:
    import py_trees
    from geometry_msgs.msg import Pose
    from py_trees.common import Status

    from kitting_interfaces import action, msg, srv
    from kitting_task_manager.tree import trees
    from kitting_task_manager.tree.behaviours import Blackboard

    MISSING = ""
except ImportError as exc:  # ROS 없이 돌릴 때
    MISSING = str(exc)

# pytestmark: 이 파일의 모든 시험에 붙는 표시. 조건이 참이면 시험을 건너뛴다.
pytestmark = pytest.mark.skipif(bool(MISSING), reason=f"ROS·py_trees 가 필요하다: {MISSING}")


# ---------------- 가짜 통신 ----------------
class _Future:
    """이미 끝난 호출을 흉내 낸다. done() 은 항상 True 다."""

    def __init__(self, value):
        self._value = value

    def done(self):
        return True

    def result(self):
        return self._value

    def cancel(self):
        pass


class _Service:
    """서비스 클라이언트 흉내: 받은 요청을 적어 두고 responder(요청) 의 답을 돌려준다."""

    def __init__(self, responder):
        self._responder = responder
        #: 지금까지 받은 요청 (순서대로)
        self.requests = []

    def service_is_ready(self):
        return True

    def call_async(self, request):
        self.requests.append(request)
        return _Future(self._responder(request))


class _Action:
    """액션 클라이언트 흉내: 받은 goal 을 적어 두고 responder(goal) 의 결과를 돌려준다."""

    def __init__(self, responder):
        self._responder = responder
        #: 지금까지 받은 goal (순서대로)
        self.goals = []

    def server_is_ready(self):
        return True

    def send_goal_async(self, goal, feedback_callback=None):
        self.goals.append(goal)
        result = self._responder(goal)
        handle = SimpleNamespace(
            accepted=True,
            get_result_async=lambda: _Future(SimpleNamespace(result=result)),
            cancel_goal_async=lambda: None,
        )
        return _Future(handle)


class _Node:
    """trees.py 가 쓰는 노드의 일부만 가진 가짜 노드."""

    def __init__(self, cfg, order, inspect_responses):
        """
        [인자] inspect_responses: InspectBox 가 부를 때마다 차례로 돌려줄 응답 목록
        """
        self.cfg = cfg
        self.bb = Blackboard(cfg=cfg, order=order)
        self.robot = None
        #: 트리가 낸 INFO 이벤트 문장
        self.infos = []
        #: 트리가 남긴 경고 로그 문장
        self.warnings = []
        responses = list(inspect_responses)
        self.cl_inspect_box = _Service(lambda req: responses.pop(0))
        # 아래 셋은 트리를 만들 때만 필요하다 (이 파일의 시험은 그 단계까지 돌리지 않는다)
        self.cl_detect_block = _Service(lambda req: srv.DetectBlock.Response())
        self.cl_get_grip_state = _Service(lambda req: srv.GetGripState.Response())
        self.cl_check_held_block = _Service(lambda req: srv.CheckHeldBlock.Response())
        self.ac_go_pose = _Action(lambda goal: action.GoPose.Result(code=0))
        self.ac_pick = _Action(lambda goal: action.Pick.Result(code=0))
        self.ac_place = _Action(lambda goal: action.Place.Result(code=0))

    def get_clock(self):
        return SimpleNamespace(now=lambda: SimpleNamespace(nanoseconds=0))

    def get_logger(self):
        quiet = lambda text: None  # noqa: E731  (info·error 로그는 버린다)
        return SimpleNamespace(info=quiet, warn=self.warnings.append, error=quiet)

    def emit_info(self, text):
        self.infos.append(text)


# ---------------- 준비물 ----------------
def _pose(x, y, z):
    pose = Pose()
    pose.position.x, pose.position.y, pose.position.z = x, y, z
    return pose


def _inspect(verdicts, extra=()):
    """InspectBox 응답을 만든다.

    [인자] verdicts: {구멍 번호: Verdict}
           extra: 남는 블록의 (자세, 집을 수 있는지) 목록
    """
    res = srv.InspectBox.Response()
    for hole_index, verdict in verdicts.items():
        res.holes.append(msg.HoleInspection(hole_index=hole_index, verdict=int(verdict)))
    for pose, graspable in extra:
        res.extra_block_poses.append(pose)
        res.extra_block_graspable.append(graspable)
    return res


def _order(count=3):
    """구멍 count 개짜리 주문을 만든다. 구멍마다 LocateBox 가 준 위치(target)를 채워 둔다."""
    holes = []
    for i in range(count):
        target = msg.HoleTarget(hole_index=i, pose=_pose(0.4 + 0.05 * i, 0.0, 0.05), yaw=0.0)
        holes.append(HoleJob(i, "1x1", "1x1_yellow", "S1", target=target, attempt=1))
    order = OrderContext(order_id="ORD-0001", box_type="BASIC", holes=holes, started_at=0.0)
    order.phase = 5
    return order


def _run(root):
    """트리를 끝날 때까지 tick 한다. [반환] 마지막 상태 (SUCCESS 또는 FAILURE)"""
    tree = py_trees.trees.BehaviourTree(root)
    for _ in range(200):
        tree.tick()
        if root.status != Status.RUNNING:
            break
    return root.status


# ---------------- 끼운 뒤 구멍이 비었을 때 (D07 6.1, FR-310) ----------------
def test_post_insert_empty_hole_keeps_pose_of_graspable_block(cfg):
    """끼운 직후 확인: 구멍이 비고 집을 수 있는 블록이 있으면 109로 끝나고 그 자세를 적어 둔다."""
    order = _order()
    job = order.holes[1]
    lying, standing = _pose(0.41, 0.02, 0.07), _pose(0.43, -0.03, 0.06)
    node = _Node(
        cfg, order, [_inspect({1: Verdict.EMPTY}, extra=[(lying, False), (standing, True)])]
    )
    node.bb.job = job

    status = _run(trees.build_hole_tree(node, job, STEP_POST_INSERT_CHECK))

    assert status == Status.FAILURE
    assert node.bb.last_code == 109
    assert node.bb.data["extra_block_pose"] == standing  # 집을 수 있는 쪽을 고른다
    # 검사는 그 구멍 하나만 요청한다
    request = node.cl_inspect_box.requests[0]
    assert [item.hole_index for item in request.expected] == [1]


@pytest.mark.parametrize(
    "graspable, expected_code",
    [
        ([], 203),  # 떨어진 블록을 찾지 못함
        ([False], 205),  # 찾았지만 집을 수 없음
    ],
)
def test_post_insert_empty_hole_halts_when_block_cannot_be_picked(cfg, graspable, expected_code):
    """끼운 직후 확인: 구멍이 비었는데 집을 블록이 없으면 203 또는 205로 끝난다."""
    order = _order()
    job = order.holes[0]
    extra = [(_pose(0.41, 0.02 * i, 0.07), flag) for i, flag in enumerate(graspable)]
    node = _Node(cfg, order, [_inspect({0: Verdict.EMPTY}, extra=extra)])
    node.bb.job = job

    assert _run(trees.build_hole_tree(node, job, STEP_POST_INSERT_CHECK)) == Status.FAILURE
    assert node.bb.last_code == expected_code
    assert "extra_block_pose" not in node.bb.data


def test_reinsert_picks_dropped_block_by_pose_and_places_in_same_hole(cfg):
    """다시 끼우기: Pick(SOURCE_POSE, 그 자세) → Place(같은 구멍) → 끼운 직후 확인.

    NG 트레이를 거치지 않는다 (FR-310).
    """
    order = _order()
    job = order.holes[2]
    dropped = _pose(0.43, -0.03, 0.06)
    node = _Node(cfg, order, [_inspect({2: Verdict.OK})])
    node.bb.job = job
    node.bb.data["extra_block_pose"] = dropped  # 앞선 끼운 직후 확인이 적어 둔 값
    rule = policy.retry_rule(109, STEP_POST_INSERT_CHECK)

    status = _run(trees.build_hole_tree(node, job, rule.restart_step, rule.pre_actions))

    assert status == Status.SUCCESS
    # 집기: 구멍·자리 밖의 블록을 자세로 집는다
    (pick,) = node.ac_pick.goals
    assert pick.source_type == PickSource.POSE
    assert pick.top_pose == dropped
    assert pick.item_code == job.item_code
    assert (pick.slot_id, pick.hole_index) == ("", -1)
    # 놓기: 같은 구멍 하나뿐이고 NG 트레이로는 가지 않는다
    (place,) = node.ac_place.goals
    assert place.target_type == PlaceTarget.HOLE
    assert place.hole_index == 2
    assert place.target_pose == job.target.pose
    assert rule.restart_step == STEP_PLACE


# ---------------- '확인 후 계속' 뒤 확인 (D06 전이 10) ----------------
@pytest.mark.parametrize(
    "verdict, expected_status, expected_code",
    [
        (Verdict.OK, "SUCCESS", 0),
        (Verdict.NOT_SEATED, "FAILURE", 107),
        (Verdict.WRONG_COLOR, "FAILURE", 108),
        (Verdict.EMPTY, "FAILURE", 109),
    ],
)
def test_manual_check_inspects_only_that_hole(cfg, verdict, expected_status, expected_code):
    """'확인 후 계속' 뒤: BOX_VIEW 로 가서 그 구멍 하나만 검사하고 합격·불합격을 가른다."""
    order = _order()
    job = order.holes[1]
    # 남는 블록이 보여도 이 확인에서는 집으러 가지 않는다
    node = _Node(cfg, order, [_inspect({1: verdict}, extra=[(_pose(0.4, 0.0, 0.06), True)])])
    node.bb.job = job

    status = _run(trees.build_manual_check_tree(node, job))

    assert status.name == expected_status
    assert node.bb.last_code == expected_code
    assert node.bb.step == STEP_MANUAL_CHECK
    assert [goal.pose_name for goal in node.ac_go_pose.goals] == ["BOX_VIEW"]
    (request,) = node.cl_inspect_box.requests
    assert [(item.hole_index, item.item_code) for item in request.expected] == [(1, job.item_code)]
    assert not node.ac_pick.goals and not node.ac_place.goals
    assert "extra_block_pose" not in node.bb.data


# ---------------- 06 품질검사 (D06 4.3) ----------------
def test_inspect_tree_stores_codes_and_succeeds_even_if_holes_fail(cfg):
    """06 검사 트리는 검사를 마치면 SUCCESS 이고, 구멍별 코드와 남는 블록을 적어 둔다."""
    from kitting_task_manager.order import HOLE_DONE, HOLE_MANUAL, HOLE_SKIPPED

    order = _order(4)
    statuses = [HOLE_DONE, HOLE_SKIPPED, HOLE_MANUAL, HOLE_DONE]
    for job, status in zip(order.holes, statuses, strict=True):
        job.status = status
    verdicts = {0: Verdict.WRONG_COLOR, 2: Verdict.EMPTY, 3: Verdict.OK}
    node = _Node(cfg, order, [_inspect(verdicts, extra=[(_pose(0.4, 0.0, 0.06), False)])])

    status = _run(trees.build_inspect_tree(node))

    assert status == Status.SUCCESS
    # 건너뛴 구멍(1)은 검사 요청에서 빼고 skipped_holes 로 알린다
    (request,) = node.cl_inspect_box.requests
    assert [item.hole_index for item in request.expected] == [0, 2, 3]
    assert list(request.skipped_holes) == [1]
    # 손으로 끼운 구멍(2)이 비면 109, 로봇이 끼운 구멍의 다른 색은 108
    assert node.bb.data["inspect_codes"] == {0: 108, 2: 109, 3: 0}
    assert node.bb.data["extra_block_flags"] == (False,)
    assert len(node.bb.data["extra_block_poses"]) == 1


def test_inspect_tree_empty_robot_hole_is_109_only_with_enough_extra_blocks(cfg):
    """06 검사 트리: 로봇이 끼운 구멍이 비면, 남는 블록이 그 수만큼 있을 때만 109다."""
    from kitting_task_manager.order import HOLE_DONE

    block = (_pose(0.4, 0.0, 0.06), True)
    verdicts = {0: Verdict.EMPTY, 1: Verdict.EMPTY, 2: Verdict.OK}

    def codes(extra):
        node = _Node(cfg, _order(3), [_inspect(verdicts, extra=extra)])
        for job in node.bb.order.holes:
            job.status = HOLE_DONE
        assert _run(trees.build_inspect_tree(node)) == Status.SUCCESS
        return node.bb.data["inspect_codes"]

    assert codes([block, block]) == {0: 109, 1: 109, 2: 0}  # 빈 구멍 2, 남는 블록 2
    assert codes([block]) == {0: 203, 1: 203, 2: 0}  # 빈 구멍이 남는 블록보다 많다
    assert codes([]) == {0: 203, 1: 203, 2: 0}  # 상자 위에 블록이 없다


def test_inspect_tree_skips_hole_number_not_in_order(cfg):
    """06 검사 트리(버그 8): 응답에 주문에 없는 구멍 번호가 있어도 죽지 않고 그 구멍만 건너뛴다."""
    order = _order(2)
    node = _Node(cfg, order, [_inspect({0: Verdict.OK, 99: Verdict.EMPTY, 1: Verdict.NOT_SEATED})])

    assert _run(trees.build_inspect_tree(node)) == Status.SUCCESS
    assert node.bb.data["inspect_codes"] == {0: 0, 1: 107}
    assert any("99" in text for text in node.warnings)  # 경고로 남긴다


def test_inspect_tree_fails_when_inspection_itself_fails(cfg):
    """06 검사 트리: InspectBox 가 204를 돌려주면 FAILURE 이고 구멍별 코드는 남기지 않는다."""
    order = _order(2)
    node = _Node(cfg, order, [srv.InspectBox.Response(code=204)])

    assert _run(trees.build_inspect_tree(node)) == Status.FAILURE
    assert node.bb.last_code == 204
    assert "inspect_codes" not in node.bb.data


def test_repair_of_wrong_block_takes_it_out_to_ng_tray_first(cfg):
    """07 복구(108): Pick(SOURCE_HOLE) → Place(NG 트레이) 뒤 그 구멍을 05 순서로 다시 한다."""
    order = _order()
    job = order.holes[1]
    node = _Node(cfg, order, [_inspect({1: Verdict.OK})])
    node.bb.job = job
    rule = policy.repair_rule(108)
    root = trees.build_hole_tree(node, job, rule.restart_step, rule.pre_actions)

    # 재시도 전 동작 두 개가 맨 앞에 온다. 그 뒤는 자리 관찰부터다 (05 순서)
    names = [child.name for child in root.children]
    assert names[:2] == ["Pick(SOURCE_HOLE)", "Place(TARGET_NG_TRAY)"]
    assert names[2] == "GoPose(SLOT_VIEW_S1)"
    assert names[-1] == "InspectBox(구멍)"


# ---------------- 06에서 남는 블록 (Q5) ----------------
def test_clear_extra_blocks_moves_each_block_to_ng_tray(cfg):
    """07 복구(Q5): 남는 블록마다 Pick(SOURCE_POSE, 그 자세) → Place(NG 트레이)를 차례로 한다."""
    order = _order()
    node = _Node(cfg, order, [])
    first, second = _pose(0.40, 0.01, 0.06), _pose(0.45, -0.02, 0.06)

    status = _run(trees.build_clear_extra_tree(node, [first, second]))

    assert status == Status.SUCCESS
    picks, places = node.ac_pick.goals, node.ac_place.goals
    assert [goal.source_type for goal in picks] == [PickSource.POSE, PickSource.POSE]
    assert [goal.top_pose for goal in picks] == [first, second]  # 블록마다 제 자세로 집는다
    assert [goal.item_code for goal in picks] == ["", ""]  # 어떤 품목인지 모른다
    assert [goal.target_type for goal in places] == [PlaceTarget.NG_TRAY, PlaceTarget.NG_TRAY]
    assert not order.holding  # 다 놓았으므로 손은 비어 있다


def test_clear_extra_blocks_stops_at_first_failure(cfg):
    """07 복구(Q5): 집기가 실패하면 놓지 않고 그 코드로 끝난다 (다음 블록도 집지 않는다)."""
    order = _order()
    node = _Node(cfg, order, [])
    node.ac_pick = _Action(lambda goal: action.Pick.Result(code=103))  # 빈손

    status = _run(trees.build_clear_extra_tree(node, [_pose(0.4, 0.0, 0.06)] * 2))

    assert status == Status.FAILURE
    assert node.bb.last_code == 103
    assert len(node.ac_pick.goals) == 1 and not node.ac_place.goals


# ---------------- Goal 의 expected_width_mm (D06 6절: 코드에 숫자를 쓰지 않는다) ----------------
def test_expected_width_comes_from_products_yaml(cfg):
    """구멍 작업 중이면 Pick·Place Goal 의 expected_width_mm 은 그 품목의 grip_width_mm 이다."""
    order = _order()
    node = _Node(cfg, order, [])
    node.bb.job = order.holes[0]  # 1x1_yellow
    # products.yaml 값이 바뀌면 Goal 도 따라 바뀌는지 본다 (품목 하나만 30 mm 로 바꾼 설정)
    wide = replace(cfg.products["1x1_yellow"], grip_width_m=0.030)
    node.cfg = replace(cfg, products={**cfg.products, "1x1_yellow": wide})

    assert _run(trees.build_resume_tree(node, to_ng_tray=True)) == Status.SUCCESS

    assert node.ac_place.goals[0].expected_width_mm == pytest.approx(30.0)


def test_expected_width_for_unknown_item_stays_25(cfg):
    """품목을 모르는 블록(06의 남는 블록)을 집고 놓을 때는 25 mm 로 둔다 (미정)."""
    node = _Node(cfg, _order(), [])
    node.bb.job = None

    assert _run(trees.build_clear_extra_tree(node, [_pose(0.4, 0.0, 0.06)])) == Status.SUCCESS

    assert node.ac_pick.goals[0].expected_width_mm == pytest.approx(25.0)
    assert node.ac_place.goals[0].expected_width_mm == pytest.approx(25.0)
