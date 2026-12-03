import numpy as np
import pytest

from kitting_motion import rt13
from kitting_motion.euler_check import _rot, euler_to_matrix, fk_dh, ORDERS
from kitting_motion.rt13 import PoseRow

JOINTS = [
    (2.317, -81.401, 98.007, -108.66, -88.322, 6.512),
    (-88.746, -63.065, 106.082, -136.951, -87.657, 0.937),
    (-50.0, -55.0, 120.0, -150.0, -85.0, 30.0),
    (-40.0, -70.0, 100.0, -120.0, -80.0, 45.0),
    (20.0, -90.0, 85.0, -100.0, -70.0, -30.0),
]


def euler_zyx_from_matrix(R):
    ry = -np.arcsin(R[2, 0])
    return (np.degrees(np.arctan2(R[2, 1], R[2, 2])), np.degrees(ry), np.degrees(np.arctan2(R[1, 0], R[0, 0])))


def make_rows(model=fk_dh, order_truth="zyx"):
    rows = []
    for i, j in enumerate(JOINTS, 1):
        T = model(j)
        assert order_truth == "zyx"
        rows.append(PoseRow(f"P{i}", tuple(j), tuple(T[:3, 3]) + euler_zyx_from_matrix(T[:3, :3])))
    return rows


def test_write_read_roundtrip(tmp_path):
    rows = make_rows()
    p = tmp_path / "sub" / "poses.txt"
    rt13.write_poses(p, rows)
    back = rt13.read_poses(p)
    assert [r.name for r in back] == [r.name for r in rows]
    assert back[0].cart == pytest.approx(rows[0].cart, abs=1e-5)
    assert back[2].joints_deg == pytest.approx(rows[2].joints_deg, abs=1e-5)


def test_read_rejects_bad_files(tmp_path):
    with pytest.raises(ValueError, match="읽을 수 없습니다"):
        rt13.read_poses(tmp_path / "none.txt")
    p = tmp_path / "bad.txt"
    p.write_text("name,j1\nP1,abc\n", encoding="utf-8")
    with pytest.raises(ValueError, match="형식 오류"):
        rt13.read_poses(p)
    p.write_text(",".join(rt13.HEADER) + "\nP1," + ",".join(["nan"] * 12) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="숫자가 아닌"):
        rt13.read_poses(p)


def test_compare_passes_with_matching_model_and_picks_zyx():
    res = rt13.compare(make_rows(), fk_dh)
    ok, msg = rt13.verdict(res)
    assert ok and msg.startswith("PASS: zyx")
    assert res["max_direct"]["zyx"] < 1e-6
    others = [res["max_direct"][o] for o in ORDERS if o != "zyx"]
    assert min(others) > 0.5


def test_position_error_over_1mm_fails():
    rows = make_rows()
    shifted = lambda j: fk_dh(j) + np.array([[0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 1.5], [0, 0, 0, 0]])
    ok, msg = rt13.verdict(rt13.compare(rows, shifted))
    assert not ok and "위치 최대" in msg and "회전" not in msg.split("FAIL:")[1].split(";")[0]


def test_constant_frame_offset_is_diagnosed():
    rows = make_rows()
    off = _rot("z", 90.0)

    def rotated(j):
        T = fk_dh(j).copy()
        T[:3, :3] = T[:3, :3] @ off
        return T
    res = rt13.compare(rows, rotated)
    ok, msg = rt13.verdict(res)
    assert not ok and "고정 회전 오프셋" in msg
    assert res["spread"]["zyx"] < 1e-6


def test_wrong_convention_data_fails_all_orders():
    rows = [PoseRow(r.name, r.joints_deg, r.cart[:3] + (r.cart[3] + 7.0, r.cart[4] - 5.0, r.cart[5] + 11.0))
            for r in make_rows()]
    ok, msg = rt13.verdict(rt13.compare(rows, fk_dh))
    assert not ok and "어느 순서도" in msg


def test_too_few_poses_is_not_a_pass():
    rows = make_rows()[:3]
    ok, msg = rt13.verdict(rt13.compare(rows, fk_dh))
    assert not ok and "3개뿐" in msg


def test_report_text_has_scipy_hint():
    text = rt13.format_report(rt13.compare(make_rows(), fk_dh))
    assert "PASS" in text and "소문자 'xyz'" in text and "P1" in text


def test_compare_empty_rejected():
    with pytest.raises(ValueError):
        rt13.compare([], fk_dh)


def test_joint_separation():
    rows = make_rows()
    assert rt13.joint_separation([], JOINTS[0]) == float("inf")
    assert rt13.joint_separation(rows, JOINTS[0]) == 0.0
    far = [v + 30 for v in JOINTS[0]]
    assert rt13.joint_separation(rows[:1], far) == pytest.approx(30.0)


class FakePose:
    def __init__(self, v):
        self.v = v

    def as_tuple(self):
        return self.v


class FakeIO:
    """스크립트된 자세 목록. 각 항목: (이동 중?, 관절, pose, 0.5초 뒤 관절)"""

    def __init__(self, script):
        self.script = list(script)
        self.cur = None
        self.reads = 0

    def motion_done(self):
        self.cur = self.script.pop(0)
        self.reads = 0
        return not self.cur["moving"]

    def get_joints_deg(self):
        self.reads += 1
        return list(self.cur["j"] if self.reads == 1 else self.cur.get("j2", self.cur["j"]))

    def get_tcp_pose(self):
        return FakePose(tuple(self.cur["p"]))


def entry(j, moving=False, j2=None):
    T = fk_dh(j)
    e = {"moving": moving, "j": list(j), "p": tuple(T[:3, 3]) + euler_zyx_from_matrix(T[:3, :3])}
    if j2:
        e["j2"] = list(j2)
    return e


def test_capture_retries_when_moving_or_drifting_and_records_five():
    script = [entry(JOINTS[0], moving=True), entry(JOINTS[0]),
              entry(JOINTS[1], j2=[v + 0.5 for v in JOINTS[1]]), entry(JOINTS[1]),
              entry(JOINTS[2]), entry(JOINTS[3]), entry(JOINTS[4])]
    logs = []
    rows = rt13.capture_poses(FakeIO(script), 5, [], ask=lambda s: "", sleep=lambda s: None, log=logs.append)
    assert [r.name for r in rows] == ["P1", "P2", "P3", "P4", "P5"]
    assert any("이동 중" in m for m in logs) and any("변했습니다" in m for m in logs)


def test_capture_asks_about_close_pose_and_can_reject():
    close = [v + 5 for v in JOINTS[0]]
    script = [entry(JOINTS[0]), entry(close), entry(JOINTS[1])]
    answers = iter(["", "", "n", "", ""])
    rows = rt13.capture_poses(FakeIO(script), 2, [], ask=lambda s: next(answers), sleep=lambda s: None, log=lambda m: None)
    assert [r.joints_deg[0] for r in rows] == pytest.approx([JOINTS[0][0], JOINTS[1][0]])


def test_capture_keeps_close_pose_when_user_says_yes():
    close = [v + 5 for v in JOINTS[0]]
    script = [entry(JOINTS[0]), entry(close)]
    answers = iter(["", "", "y"])
    rows = rt13.capture_poses(FakeIO(script), 2, [], ask=lambda s: next(answers), sleep=lambda s: None, log=lambda m: None)
    assert len(rows) == 2


def test_cli_compare_dh_exit_codes(tmp_path, capsys):
    p = tmp_path / "poses.txt"
    rt13.write_poses(p, make_rows())
    out = tmp_path / "r" / "result.txt"
    assert rt13.main(["compare", "--poses", str(p), "--model", "dh", "--out", str(out)]) == 0
    assert "PASS" in out.read_text(encoding="utf-8")
    rt13.write_poses(p, make_rows()[:2])
    assert rt13.main(["compare", "--poses", str(p), "--model", "dh"]) == 3
    assert rt13.main(["compare", "--poses", str(tmp_path / "none.txt"), "--model", "dh"]) == 2
