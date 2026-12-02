"""robot_io.py - Command Server 호출 전담.

- build_*  : 명령 문자열 생성 (순수 함수)
- parse_*  : 응답 해석 (순수 함수)
- RobotIO  : /fairino_remote_command_service 를 부르는 유일한 통로 (한 번에 하나)
- PointBank: 서버의 점 저장소(JNTPoint/CARTPoint)를 이름으로 관리

실기 확인된 사실 (FR5, 컨트롤러 V3.9.7, ros2_cmd_server):
- 응답은 '<결과코드>,<값...>' 형식이고 성공 코드는 '0'.
- GetActualTCPPose(0)      -> '0,x,y,z,rx,ry,rz'   (mm, deg)
- GetActualJointPosDegree(0)-> '0,j1,...,j6'        (deg)
- GetRobotMotionDone(0)    -> '0,0' 이동 중, '0,1' 이동 완료
- MoveJ 서비스 응답은 이동이 끝나기 전에 온다 -> 반드시 wait_motion_done() 으로 기다릴 것.
- 점 번호는 1부터 연속이어야 하고(비워 둘 수 없음), 같은 번호는 덮어쓴다.
  서버를 다시 켜면 저장된 점이 사라진다.

변경 이력
- 읽기 전용 조회(get_tcp_pose, get_joints_deg, motion_done)는 로그를 남기지 않는다.
  상태 브리지와 wait_motion_done 이 초당 수십 번 부르기 때문이다. 이동/설정 명령은 그대로 로그를 남긴다.
- 응답 시간 초과 시 대기 중인 요청을 정리해 요청이 쌓이지 않게 했다.
"""
import re
import threading
import time
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from .pose_conv import PoseMM

SERVICE_NAME = "/fairino_remote_command_service"
_VALID = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\([A-Za-z0-9,.\-]*\)$")
_NUM = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


class CommandError(RuntimeError):
    pass


def fmt_num(v) -> str:
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, int):
        return str(v)
    s = f"{float(v):.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def build(name: str, *args) -> str:
    cmd = f"{name}({','.join(a if isinstance(a, str) else fmt_num(a) for a in args)})"
    if not _VALID.match(cmd):
        raise CommandError(f"허용되지 않는 명령 형식: {cmd!r}")
    return cmd


def build_act_gripper(index: int, act: int = 1) -> str:
    return build("ActGripper", int(index), int(act))


def build_move_gripper(index: int, percent: int) -> str:
    return build("MoveGripper", int(index), int(round(max(0, min(100, percent)))))


def build_cart_point(point_id: int, p: PoseMM) -> str:
    return build("CARTPoint", int(point_id), *p.as_tuple())


def build_jnt_point(point_id: int, joints_deg: Sequence[float]) -> str:
    if len(joints_deg) != 6:
        raise CommandError("관절값은 6개여야 합니다")
    return build("JNTPoint", int(point_id), *joints_deg)


def build_movej_point(point_name: str, vel: float, tool: int, user: int) -> str:
    return build("MoveJ", point_name, vel, int(tool), int(user))


def build_movel_point(point_name: str, vel: float, tool: int, user: int) -> str:
    # [12-01 실기] fairino_hardware_v3_9_7 command_server.cpp 의 MoveL 은 speed 다음 tool, user 를
    # 끝 검사 없이 읽는다. MoveL(CART1,20) 처럼 두 개만 보내면 서버가 Segmentation fault 로 죽는다.
    return build("MoveL", point_name, vel, int(tool), int(user))


def build_stop() -> str:
    return build("StopMotion")


def build_get_tcp_pose() -> str:
    return build("GetActualTCPPose", 0)


def build_get_joint_deg() -> str:
    return build("GetActualJointPosDegree", 0)


def build_get_motion_done() -> str:
    return build("GetRobotMotionDone", 0)


def build_get_gripper_done() -> str:
    return build("GetGripperMotionDone", 0)


def build_get_gripper_position() -> str:
    """현재 그리퍼 위치(0~100 %)를 읽는 명령을 만든다."""
    return build("GetGripperCurPosition", 0)


def split_status(raw: str) -> Tuple[str, List[str]]:
    parts = [p.strip() for p in (raw or "").split(",")]
    return parts[0], parts[1:]


def _values(raw: str, count: int, ok_codes) -> List[str]:
    code, rest = split_status(raw)
    if code not in ok_codes:
        raise CommandError(f"응답 오류코드 {code!r}: {raw!r}")
    rest = [r for r in rest if r != ""]
    if len(rest) != count:
        raise CommandError(f"값 {count}개를 기대했지만 {len(rest)}개: {raw!r}")
    return rest


def _floats(raw: str, count: int, ok_codes) -> List[float]:
    try:
        return [float(v) for v in _values(raw, count, ok_codes)]
    except ValueError:
        raise CommandError(f"숫자로 읽을 수 없는 응답: {raw!r}")


def parse_pose(raw: str, ok_codes=("0",)) -> PoseMM:
    return PoseMM(*_floats(raw, 6, ok_codes))


def parse_joints(raw: str, ok_codes=("0",)) -> List[float]:
    return _floats(raw, 6, ok_codes)


def parse_motion_done(raw: str, ok_codes=("0",)) -> bool:
    return _values(raw, 1, ok_codes)[0] == "1"


def parse_gripper_done(raw: str, ok_codes=("0",)) -> Tuple[int, int]:
    fault, status = _values(raw, 2, ok_codes)
    return int(fault), int(status)


def parse_gripper_position(raw: str, ok_codes=("0",)) -> Tuple[int, float]:
    """GetGripperCurPosition의 ``res,fault,position`` 응답을 해석한다."""
    fault, position = _values(raw, 2, ok_codes)
    try:
        fault_value = int(fault)
        position_value = float(position)
    except ValueError as exc:
        raise CommandError(f"그리퍼 위치 응답을 숫자로 읽을 수 없음: {raw!r}") from exc
    if not 0.0 <= position_value <= 100.0:
        raise CommandError(f"그리퍼 위치가 0~100 범위를 벗어남: {position_value}")
    return fault_value, position_value


@dataclass(frozen=True)
class CmdResult:
    cmd: str
    raw: str
    ok: bool
    elapsed_s: float


class RobotIO:
    """서비스 호출을 한 번에 하나씩 직렬화한다. MultiThreadedExecutor 와 함께 쓴다."""

    def __init__(self, node, service_name: str = SERVICE_NAME,
                 ok_codes=("0",), timeout_s: float = 10.0, callback_group=None):
        from fairino_msgs.srv import RemoteCmdInterface
        self._req_type = RemoteCmdInterface.Request
        self._node = node
        self._ok = tuple(ok_codes)
        self._timeout = float(timeout_s)
        self._lock = threading.Lock()
        self._cli = node.create_client(
            RemoteCmdInterface, service_name, callback_group=callback_group)

    def wait_ready(self, timeout_s: float = 5.0) -> bool:
        return self._cli.wait_for_service(timeout_sec=timeout_s)

    def call(self, cmd: str, timeout_s: Optional[float] = None, log: bool = True) -> CmdResult:
        if not _VALID.match(cmd):
            raise CommandError(f"허용되지 않는 명령 형식: {cmd!r}")
        if not self.wait_ready(3.0):
            raise CommandError("command server 서비스가 없습니다")
        limit = self._timeout if timeout_s is None else float(timeout_s)
        with self._lock:
            t0 = time.time()
            fut = self._cli.call_async(self._req_type(cmd_str=cmd))
            while not fut.done():
                if time.time() - t0 > limit:
                    self._drop_pending(fut)
                    raise CommandError(f"응답 시간 초과: {cmd}")
                time.sleep(0.005)
            raw = fut.result().cmd_res
        res = CmdResult(cmd, raw, raw.split(",")[0].strip() in self._ok, time.time() - t0)
        if log:
            self._node.get_logger().info(f"{cmd} -> {raw}")
        return res

    def _drop_pending(self, fut) -> None:
        try:
            self._cli.remove_pending_request(fut)
        except Exception:
            pass

    def call_ok(self, cmd: str, timeout_s: Optional[float] = None, log: bool = True) -> CmdResult:
        res = self.call(cmd, timeout_s, log)
        if not res.ok:
            raise CommandError(f"{cmd} 실패: 응답 {res.raw!r}")
        return res

    def get_tcp_pose(self) -> PoseMM:
        return parse_pose(self.call(build_get_tcp_pose(), log=False).raw, self._ok)

    def get_joints_deg(self) -> List[float]:
        return parse_joints(self.call(build_get_joint_deg(), log=False).raw, self._ok)

    def motion_done(self) -> bool:
        return parse_motion_done(self.call(build_get_motion_done(), log=False).raw, self._ok)

    def wait_motion_done(self, timeout_s: float = 30.0, poll_s: float = 0.1,
                         grace_s: float = 0.3, stable: int = 2) -> None:
        """MoveJ/MoveL 응답은 이동 완료 전에 온다. 이동 명령 직후 호출해 완료까지 기다린다.

        grace_s 동안 기다린 뒤 완료 플래그가 stable 번 연속 1 이어야 완료로 본다.
        """
        t0 = time.time()
        time.sleep(grace_s)
        streak = 0
        while True:
            streak = streak + 1 if self.motion_done() else 0
            if streak >= stable:
                return
            if time.time() - t0 > timeout_s:
                raise CommandError(f"이동 완료 대기 시간 초과 ({timeout_s}s)")
            time.sleep(poll_s)


class PointBank:
    """이름 -> 서버 점 번호. 서버 규칙(1부터 연속, 덮어쓰기 가능)을 지킨다."""

    def __init__(self, io: RobotIO):
        self._io = io
        self._jnt = {}
        self._cart = {}

    def store_joint(self, name: str, joints_deg: Sequence[float]) -> str:
        pid = self._jnt.get(name, len(self._jnt) + 1)
        self._io.call_ok(build_jnt_point(pid, joints_deg))
        self._jnt[name] = pid
        return f"JNT{pid}"

    def store_cart(self, name: str, pose: PoseMM) -> str:
        pid = self._cart.get(name, len(self._cart) + 1)
        self._io.call_ok(build_cart_point(pid, pose))
        self._cart[name] = pid
        return f"CART{pid}"

    def joint_ref(self, name: str) -> str:
        return f"JNT{self._jnt[name]}"

    def cart_ref(self, name: str) -> str:
        return f"CART{self._cart[name]}"
