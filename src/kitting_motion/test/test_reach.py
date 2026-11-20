"""
==============================================================================
test_reach.py
도달·충돌 사전 확인(CheckReach)의 확인 순서와 사유 판단을 가짜 IK 로 시험한다.
ROS 와 MoveIt 없이 돌아간다.

[사용] cd src/kitting_motion && python3 -m pytest test/test_reach.py -q
[근거] D09 7.2 (사유), 7.3 (확인 순서), 7.4 (계획 장면), 4.4 (후보 고르기)
       RT-11(가짜 서버 + move_group 통합 시험)의 판단 부분을 여기서 먼저 확인한다.
==============================================================================
"""

import math

import pytest
from conftest import filled_cell, make_cfg

from kitting_motion import pose_conv as pc
from kitting_motion import reach as r
from kitting_motion.codes import (
    REASON_COLLISION,
    REASON_IK_FAIL,
    REASON_J6_RANGE,
    REASON_JOINT_LIMIT,
    REASON_LINE_JUMP,
    REASON_OK,
)

#: 가짜 IK 가 돌려주는 기본 관절 자세 (rad)
BASE = (0.1, -1.0, 1.2, -1.5, -1.57, 0.0)


class FakeSolver:
    """reach.IkSolver 를 흉내 낸다. 높이(z)와 yaw 에 따라 정해진 답을 돌려준다."""

    def __init__(self):
        self.ik_calls = 0
        self.valid_calls = []
        #: 이 높이보다 낮은 점은 IK 해가 없다
        self.no_ik_below = -math.inf
        #: 충돌 회피를 켜면 해가 없는가 (접근 자세가 장면과 충돌)
        self.blocked_when_avoiding = False
        #: 이 높이보다 낮은 점의 해는 장면과 충돌한다
        self.collide_below = -math.inf
        #: 이 높이보다 낮아지면 J1이 이만큼 튄다 (자세 뒤집힘)
        self.jump_below = -math.inf
        #: yaw → J6 를 정하는 함수. 기본은 yaw 그대로
        self.j6_of_yaw = lambda yaw: yaw
        #: J2 에 더할 값 (관절 한계 시험용)
        self.j2_offset = 0.0
        self.unavailable = False

    def ik(self, p_m, q_xyzw, seed_rad, avoid_collisions):
        self.ik_calls += 1
        if self.unavailable:
            raise r.MoveItUnavailable("no move_group")
        if p_m[2] < self.no_ik_below:
            return None
        if avoid_collisions and self.blocked_when_avoiding:
            return None
        rot = pc.quat_to_matrix(q_xyzw)
        yaw = math.atan2(rot[1, 0], rot[0, 0])
        joints = list(BASE)
        joints[0] += 0.001 * (0.3 - p_m[2]) + (1.0 if p_m[2] < self.jump_below else 0.0)
        joints[1] += self.j2_offset
        joints[5] = self.j6_of_yaw(yaw)
        # 해에 높이를 실어 두어 valid() 가 어느 점인지 알게 한다
        joints[2] = p_m[2]
        return tuple(joints)

    def valid(self, joints_rad):
        self.valid_calls.append(joints_rad[2])
        return joints_rad[2] >= self.collide_below


def params(cfg=None):
    """값을 채운 설정에서 만든 확인 기준."""
    return r.params_from_config(cfg or make_cfg())


def candidate(solver, prm=None, approach_z=0.185, target_z=0.125, yaw=0.0):
    """후보 하나를 확인한다 (접근 높이 → 목표 높이, 60 mm)."""
    return r.check_candidate(
        solver,
        (0.4, 0.1, approach_z),
        (0.4, 0.1, target_z),
        pc.top_down_quat(yaw),
        BASE,
        prm or params(),
    )


def target(solver, yaw, camera_side, prm=None, camera_axis="+y"):
    """목표 하나를 후보 두 개로 확인한다."""
    return r.check_target(
        solver, 0.4, 0.1, 0.185, 0.125, yaw, camera_side, camera_axis, BASE, prm or params()
    )


# ---------------- 순수 계산 ----------------
def test_line_points_include_both_ends():
    """D09 7.3의 3번: 직선을 양 끝 포함 5개 점으로 나눈다."""
    points = r.line_points((0.0, 0.0, 0.185), (0.0, 0.0, 0.125), 5)
    assert [p[2] for p in points] == pytest.approx([0.185, 0.170, 0.155, 0.140, 0.125])


def test_joint_limit_margin():
    """D09 7.2: 어느 관절이 한계에서 5° 안쪽이면 JOINT_LIMIT 다. 한계를 모르면 보지 않는다."""
    limits = [(math.radians(-175), math.radians(175))] * 6
    margin = math.radians(5)
    assert r.joint_limits_ok([math.radians(169.9)] * 6, limits, margin)
    assert not r.joint_limits_ok([0.0] * 5 + [math.radians(170.1)], limits, margin)
    assert not r.joint_limits_ok([math.radians(-171)] + [0.0] * 5, limits, margin)
    assert r.joint_limits_ok([math.radians(179)] * 6, None, margin)


# ---------------- 후보 하나의 확인 순서 (D09 7.3) ----------------
def test_candidate_passes():
    """D09 7.3: 모든 확인을 통과하면 사유가 비고 목표 자세의 J6를 돌려준다."""
    solver = FakeSolver()
    result = candidate(solver, yaw=0.3)
    assert result.reason == REASON_OK and result.j6_rad == pytest.approx(0.3)
    assert solver.ik_calls == 5  # 접근 자세 1번 + 직선의 나머지 4점
    # 접근 자세는 충돌 회피 IK 로 봤고, 목표에서 slow_zone(15 mm) 안의 두 점은 건너뛴다
    assert solver.valid_calls == pytest.approx([0.170, 0.155])


def test_candidate_ik_fail_and_collision_at_approach():
    """D09 7.2: 접근 자세에 해가 없으면 IK_FAIL, 충돌 때문에 없으면 COLLISION 이다."""
    no_ik = FakeSolver()
    no_ik.no_ik_below = 1.0
    assert candidate(no_ik).reason == REASON_IK_FAIL
    blocked = FakeSolver()
    blocked.blocked_when_avoiding = True
    assert candidate(blocked).reason == REASON_COLLISION


def test_candidate_ik_fail_on_the_line():
    """D09 7.2: 목표 자세(테이블 아래 등)에 해가 없으면 IK_FAIL 이다."""
    solver = FakeSolver()
    solver.no_ik_below = 0.13
    assert candidate(solver).reason == REASON_IK_FAIL


def test_candidate_line_jump():
    """D09 7.2: 직선의 이웃 점 사이 관절 변화가 10° 를 넘으면 LINE_JUMP 다."""
    solver = FakeSolver()
    solver.jump_below = 0.15  # 중간에 J1이 1 rad(57°) 튄다
    assert candidate(solver).reason == REASON_LINE_JUMP


def test_candidate_collision_on_the_line_outside_contact_zone():
    """D09 7.4: 충돌은 COLLISION 이지만, 목표에서 slow_zone 안쪽은 접촉을 허용한다."""
    hit = FakeSolver()
    hit.collide_below = 0.16  # 0.155 m 점(목표에서 30 mm)이 충돌
    assert candidate(hit).reason == REASON_COLLISION
    touch = FakeSolver()
    touch.collide_below = 0.145  # 0.140, 0.125 m 점만 충돌 → 허용 구간 안
    assert candidate(touch).reason == REASON_OK


def test_candidate_joint_limit():
    """D09 7.2: 해의 관절이 한계 여유 안에 들면 JOINT_LIMIT 다."""
    solver = FakeSolver()
    solver.j2_offset = math.radians(-175) + 1.0 + math.radians(2)  # J2 가 한계에서 2°
    assert candidate(solver).reason == REASON_JOINT_LIMIT


def test_candidate_j6_range():
    """D09 7.2: 목표 자세 해의 J6가 기준 각도 ±90° 밖이면 J6_RANGE 다."""
    solver = FakeSolver()
    assert candidate(solver, yaw=math.radians(90)).reason == REASON_OK  # 경계는 안
    result = candidate(solver, yaw=math.radians(100))
    assert result.reason == REASON_J6_RANGE and result.j6_rad == pytest.approx(math.radians(100))


def test_candidate_skips_unknown_criteria():
    """관절 한계나 J6 기준 각도를 모르면 그 확인만 건너뛴다."""
    cell = filled_cell()
    cell["robot"]["joint_limits_deg"] = None
    cell["robot"]["j6_ref_deg"] = None
    prm = params(make_cfg(cell))
    solver = FakeSolver()
    solver.j2_offset = 5.0
    assert candidate(solver, prm, yaw=math.radians(170)).reason == REASON_OK


# ---------------- 목표 하나: 후보 두 개 (D09 4.4, 7.2) ----------------
def test_target_uses_camera_side_candidate_first():
    """D09 4.4의 1번: 카메라가 바깥을 향하는 후보가 통과하면 그것을 쓴다."""
    solver = FakeSolver()
    result = target(solver, math.radians(60), "+x")  # camera_axis +y: 카메라 = (sin, −cos)
    assert result.reachable and result.reason == REASON_OK
    assert result.yaw_rad == pytest.approx(math.radians(60))
    assert solver.ik_calls == 5  # 우선 후보만 확인했다


def test_target_falls_back_to_other_candidate():
    """D09 4.4의 2번: 우선 후보의 J6가 범위 밖이면 다른 후보를 쓰고 기록을 남긴다."""
    solver = FakeSolver()
    solver.j6_of_yaw = lambda yaw: yaw + math.radians(60)  # 60° → 120° (밖), −120° → −60°
    result = target(solver, math.radians(60), "+x")
    assert result.reachable
    assert result.yaw_rad == pytest.approx(math.radians(-120))
    assert REASON_J6_RANGE in result.note


def test_target_both_fail_reports_preferred_reason():
    """D09 7.2: 두 후보가 모두 실패하면 우선 후보 쪽 사유를 적는다."""
    solver = FakeSolver()
    solver.no_ik_below = 0.13
    result = target(solver, math.radians(60), "+x")
    assert not result.reachable and result.reason == REASON_IK_FAIL and result.yaw_rad is None


def test_target_without_camera_side_picks_j6_nearest_reference():
    """D09 4.4의 3번: camera_side 가 null(상자 구멍)이면 J6가 기준 각도에 가까운 후보를 쓴다."""
    solver = FakeSolver()
    near = target(solver, math.radians(30), None)  # J6 후보: 30°, −150° → 30° 쪽
    assert near.reachable and near.yaw_rad == pytest.approx(math.radians(30))
    far = target(solver, math.radians(150), None)  # J6 후보: 150°(밖), −30° → −30° 쪽
    assert far.reachable and far.yaw_rad == pytest.approx(math.radians(-30))
    solver.j6_of_yaw = lambda yaw: math.radians(120)  # 둘 다 범위 밖
    none = target(solver, 0.0, None)
    assert not none.reachable and none.reason == REASON_J6_RANGE


def test_target_propagates_moveit_unavailable():
    """D09 8.4의 6번: move_group 이 응답하지 않으면 예외로 알린다 (노드가 NO_MOVEIT 으로 답함)."""
    solver = FakeSolver()
    solver.unavailable = True
    with pytest.raises(r.MoveItUnavailable):
        target(solver, 0.0, None)


# ---------------- 계획 장면 (D09 7.4) ----------------
def test_scene_boxes_skip_unmeasured_objects():
    """D09 7.4: 값이 있는 물체만 장면에 넣고, null 인 물체는 이름을 알려 준다."""
    boxes, skipped = r.scene_boxes(make_cfg())
    assert [b.name for b in boxes] == ["worktable", "wrist_camera"]
    assert skipped == ["ng_tray"]
    table, camera = boxes
    assert (table.frame_id, table.attached) == ("base_link", False)
    assert table.size_m == (1.0, 0.6, 0.02) and table.xyz_m == (0.5, 0.0, -0.01)
    # 손목 카메라는 tcp.parent_link 에 붙인다
    assert (camera.frame_id, camera.attached) == ("tool0", True)


def test_scene_boxes_without_wrist_link():
    """손목 끝 링크 이름을 모르면(미정) 손목 카메라는 넣지 않는다."""
    cell = filled_cell()
    cell["tcp"]["parent_link"] = None
    boxes, skipped = r.scene_boxes(make_cfg(cell))
    assert [b.name for b in boxes] == ["worktable"]
    assert skipped == ["ng_tray", "wrist_camera"]
