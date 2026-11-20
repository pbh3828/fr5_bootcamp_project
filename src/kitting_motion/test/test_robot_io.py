"""
==============================================================================
test_robot_io.py
Command Server 응답 해석(RT-2)과 명령 문자열 만들기의 단위 시험이다. ROS 없이 돌아간다.

[사용] cd src/kitting_motion && python3 -m pytest test/test_robot_io.py -q
[근거] D09 10.1 RT-2 / D09 3.2, 3.3, 6.1
[주의] CARTPoint·MoveL 의 인자 형식과 정지 명령 이름은 미정이다 (D09 11절 1·3번).
       실물에서 확인해 robot_io.py 를 고치면 이 파일의 기대 문자열도 함께 고친다.
==============================================================================
"""

import pytest

from kitting_motion import robot_io as io


# ---------------- RT-2 응답 해석 (D09 3.3) ----------------
def test_rt2_plain_success():
    """RT-2: "0"은 성공이고 데이터가 없다."""
    res = io.parse_response("0")
    assert res.ok and res.data == () and res.raw == "0"


def test_rt2_success_with_data():
    """RT-2: "0,12.5,3"은 성공이고 쉼표 뒤가 데이터다."""
    res = io.parse_response("0,12.5,3")
    assert res.ok and res.data == ("12.5", "3")
    assert io.parse_response(" 0, 1 , 2 \n").data == ("1", "2")  # 앞뒤 빈칸은 버린다


# @pytest.mark.parametrize: 같은 시험을 값만 바꿔 여러 번 돌린다.
@pytest.mark.parametrize("raw", ["-1", "", "abc", "1", "00", "0.5", "10,3", "-1,0", None, "0;1"])
def test_rt2_everything_else_is_rejection(raw):
    """RT-2: "-1", 빈 문자열, 숫자가 아닌 값은 명령 거부다 (208)."""
    res = io.parse_response(raw)
    assert not res.ok and res.data == ()


def test_rt2_gripper_position():
    """RT-2: GetGripperCurPosition 응답 "res,fault,position" 에서 오류 값과 위치를 꺼낸다."""
    assert io.parse_gripper_position(io.parse_response("0,0,62.5")) == (0, 62.5)
    assert io.parse_gripper_position(io.parse_response("0,3,100")) == (3, 100.0)
    for raw in ("0", "0,0", "0,x,50", "0,0,abc", "-1"):
        with pytest.raises(io.ResponseError):
            io.parse_gripper_position(io.parse_response(raw))


# ---------------- 명령 문자열 (D09 3.2) ----------------
def test_simple_commands():
    """인자가 정해진 명령의 문자열."""
    assert io.get_version_cmd() == "GetRobotVersion()"
    assert io.robot_enable_cmd(1) == "RobotEnable(1)"
    assert io.mode_cmd(0) == "Mode(0)"
    assert io.set_speed_cmd(10) == "SetSpeed(10)"
    assert io.act_gripper_cmd(1, 1) == "ActGripper(1,1)"
    assert io.move_gripper_cmd(1, 100) == "MoveGripper(1,100)"
    assert io.get_gripper_position_cmd() == "GetGripperCurPosition()"


def test_joint_move_commands():
    """JNTPoint(1, j1~j6) 뒤 MoveJ(JNT1, v, tool, user) (형식 11/18 확정)."""
    cmd = io.jnt_point_cmd([0.0, -90.0, 90.5, -90.25, 12.3456, 180.0])
    assert cmd == "JNTPoint(1,0,-90,90.500,-90.250,12.346,180)"
    assert io.movej_cmd(30, 1, 0) == "MoveJ(JNT1,30,1,0)"
    with pytest.raises(ValueError):
        io.jnt_point_cmd([0.0] * 5)


def test_cartesian_move_commands():
    """CARTPoint(1, x, y, z, rx, ry, rz) 뒤 MoveL(CART1, v, tool, user) (형식 미정, 제안)."""
    cmd = io.cart_point_cmd([300.0, -100.0, 250.1234, 180.0, 0.0, 30.0])
    assert cmd == "CARTPoint(1,300,-100,250.123,180,0,30)"
    assert io.movel_cmd(5, 1, 0) == "MoveL(CART1,5,1,0)"
    with pytest.raises(ValueError):
        io.cart_point_cmd([0.0] * 7)


def test_stop_command_comes_from_config():
    """정지 명령은 이름을 정하지 않고 설정값을 명령 꼴로만 바꾼다 (D09 11절 3번 미정)."""
    assert io.stop_cmd("StopMotion") == "StopMotion()"
    assert io.stop_cmd(" StopMotion() ") == "StopMotion()"
    assert io.stop_cmd("Stop(1)") == "Stop(1)"
    with pytest.raises(ValueError):
        io.stop_cmd("")


def test_missing_fairino_msgs_gives_clear_error():
    """fairino_msgs 가 없으면 고치는 방법을 적은 예외가 난다 (ROS 환경에서는 건너뛴다)."""
    try:
        # 줄 끝의 'noqa: F401' 표시는 '안 쓰는 import' 검사 경고를 끈다
        import fairino_msgs  # noqa: F401
    except ImportError:
        with pytest.raises(io.FairinoMsgsMissing, match="fairino_msgs"):
            io.load_fairino_types()
    else:
        pytest.skip("fairino_msgs 가 설치된 환경")
