"""
==============================================================================
robot_io.py
Command Server(ros2_cmd_server)에 보내는 명령 문자열을 만들고 응답을 해석한다.

[!] 명령 문자열을 만들고 응답 문자열을 읽는 코드는 이 파일 한 곳에만 둔다
    (D06 10.1, D09 2.2). 다른 모듈은 여기 함수가 돌려준 문자열을 그대로 넘기기만 한다.
[!] 이 파일은 mm·도 값을 '받아서 문자열로 적기만' 한다. m·rad → mm·도 변환은
    pose_conv.py 가 한다 (CONVENTIONS 3절).
[연결] 사용 (B만 쓴다. D07 4절, 11/18 확정)
  srv /fairino_remote_command_service   fairino_msgs/srv/RemoteCmdInterface
        요청 cmd_str → 응답 cmd_res. 상대: Command Server (/fr_command_server)
        가짜 모드에서는 kitting_fake 의 fake_cmd_server 가 같은 이름으로 답한다.
[순서] 이동 한 번: JNTPoint(1, …) → MoveJ(JNT1, …) 또는 CARTPoint(1, …) → MoveL(CART1, …)
       목표를 매번 1번 자리에 등록한 뒤 바로 이동해 번호가 엉키지 않게 한다 (D09 3.2, 제안)
[사용] cmd = movej_cmd(30, tool=1, user=0)          # "MoveJ(JNT1,30,1,0)"
       res = parse_response("0,0,100")              # res.ok, res.data == ("0", "100")
       client = CommandClient(node, srv_type, group, timeout_s=2.0); client.send(cmd)
[근거] D09 3절 (3.2 쓰는 명령, 3.3 응답 해석), 6.1 (그리퍼), 8.3 (206·208), 시험 RT-2
[설계서와의 차이]
    1) fairino_msgs 를 파일 맨 위가 아니라 load_fairino_types() 안에서 import 한다.
       명령 문자열과 응답 해석을 fairino_msgs 가 없는 PC에서도 pytest 로 시험하려는
       것이다 (RT-2). 이 파일은 rclpy 도 import 하지 않는다.
    2) 인자 사이에 빈칸을 넣지 않는다 ("MoveJ(JNT1,30,1,0)"). D09 3.2 표는 빈칸을 넣어
       적었지만 형식 자체가 미정이다 (아래 TODO).
[미정] 실물에서 확인할 것. 확인 전에는 D09 3.2의 표기를 그대로 따른다.
    TODO(B): [실물 확인] CARTPoint 와 MoveL(CART) 의 인자 형식 (D09 11절 1번, RT-16)
    TODO(B): [실물 확인] 정지 명령 이름 (D09 11절 3번). 가짜 서버는 StopMotion
    TODO(B): [실물 확인] 숫자 자릿수, 빈칸 허용 여부, 거부 응답의 실제 값
==============================================================================
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Sequence

#: 명령 문자열 서비스 이름 (D07 4절)
COMMAND_SERVICE = "/fairino_remote_command_service"
#: 로봇 상태 토픽 이름 (D07 4절). 실물은 약 100 Hz
STATE_TOPIC = "/nonrt_state_data"
#: 목표를 등록하는 자리 번호. 항상 1번만 쓴다 (D09 3.2, 제안)
POINT_INDEX = 1
#: 명령에 적는 좌표·각도의 소수 자릿수 (mm, 도). 0.001 mm·0.001° 까지 적는다
#: TODO(B): [실물 확인] 서버가 받는 자릿수
NUMBER_DIGITS = 3


class CommandTimeout(Exception):
    """명령 응답이 제한 시간 안에 오지 않았다. 부르는 쪽이 206 NODE_TIMEOUT 으로 바꾼다."""


class ResponseError(Exception):
    """성공 응답인데 데이터 형식이 기대와 다르다 (예: 그리퍼 위치가 숫자가 아님)."""


class FairinoMsgsMissing(ImportError):
    """fairino_msgs 를 찾을 수 없다. FAIRINO 공식 패키지를 빌드하고 source 해야 한다."""


# ---------------- 응답 해석 (D09 3.3, RT-2) ----------------
@dataclass(frozen=True)
class CmdResponse:
    """cmd_res 문자열 하나를 해석한 결과."""

    #: 성공인가. cmd_res 가 "0"이거나 "0,"으로 시작할 때만 True
    ok: bool
    #: 쉼표 뒤의 데이터 (문자열 그대로). 없으면 빈 튜플
    data: tuple[str, ...]
    #: 받은 문자열 그대로 (로그용)
    raw: str


def parse_response(cmd_res: Any) -> CmdResponse:
    """Command Server 응답을 해석한다.

    [규칙] "0" 또는 "0,"으로 시작하면 성공이고 쉼표 뒤는 데이터다 (11/18 확정).
           그 외("-1", 빈 문자열, 숫자가 아닌 값, None)는 모두 명령 거부다.
    [반환] CmdResponse. 거부면 부르는 쪽이 208 MOTION_FAILED 로 처리한다 (D09 8.3)
    [주의] 이동 명령의 성공은 '명령을 받았다'는 뜻이다. 도착은 따로 확인한다 (D09 3.4).
    """
    raw = "" if cmd_res is None else str(cmd_res)
    text = raw.strip()
    if text == "0":
        return CmdResponse(True, (), raw)
    if text.startswith("0,"):
        return CmdResponse(True, tuple(part.strip() for part in text[2:].split(",")), raw)
    return CmdResponse(False, (), raw)


def parse_gripper_position(response: CmdResponse) -> tuple[int, float]:
    """GetGripperCurPosition() 응답 "res,fault,position" 에서 오류 값과 위치 %를 꺼낸다.

    [인자] response: parse_response() 결과. ok 여야 한다
    [반환] (fault, position). fault 가 0이 아니면 그리퍼 오류다 (D09 6.1 → 206)
    [예외] 데이터가 두 개가 아니거나 숫자가 아니면 ResponseError
    """
    if not response.ok or len(response.data) < 2:
        raise ResponseError(f"그리퍼 위치 응답 형식이 다릅니다: {response.raw!r}")
    try:
        return int(float(response.data[0])), float(response.data[1])
    except ValueError as exc:
        raise ResponseError(f"그리퍼 위치 응답이 숫자가 아닙니다: {response.raw!r}") from exc


# ---------------- 명령 문자열 만들기 (D09 3.2) ----------------
def _num(value: float) -> str:
    """숫자를 명령에 적을 문자열로 바꾼다. 정수는 정수로, 나머지는 소수 NUMBER_DIGITS 자리."""
    rounded = round(float(value), NUMBER_DIGITS)
    if rounded == int(rounded):
        return str(int(rounded))
    return f"{rounded:.{NUMBER_DIGITS}f}"


def _call(name: str, *args: Any) -> str:
    """이름과 인자로 "이름(a,b,c)" 꼴의 명령을 만든다."""
    # *args: 인자를 몇 개든 받아 튜플로 묶는 문법
    return f"{name}({','.join(str(a) for a in args)})"


def get_version_cmd() -> str:
    """컨트롤러 버전 요청. 시작할 때 응답 확인에 쓴다 (11/18 확정, RT-12)."""
    return _call("GetRobotVersion")


def robot_enable_cmd(enable: int = 1) -> str:
    """로봇 활성화. 첫 동작 명령 직전과 오류 해제 뒤에 보낸다 (D09 3.2, 8.4의 5번)."""
    return _call("RobotEnable", int(enable))


def mode_cmd(mode: int = 0) -> str:
    """동작 모드. 0 = 자동 (D09 3.2)."""
    return _call("Mode", int(mode))


def set_speed_cmd(percent: int) -> str:
    """전체 속도 비율 (%). cell.yaml robot.speed_scale_percent (D09 3.2, D06 8절 1번)."""
    return _call("SetSpeed", int(percent))


def jnt_point_cmd(joints_deg: Sequence[float]) -> str:
    """관절 목표를 1번 자리에 등록한다: JNTPoint(1,j1,…,j6) (형식 11/18 확정).

    [인자] joints_deg: 관절값 6개 (도). pose_conv.joints_to_cmd() 결과
    [예외] 값이 6개가 아니면 ValueError
    """
    if len(joints_deg) != 6:
        raise ValueError("관절값은 6개여야 합니다")
    return _call("JNTPoint", POINT_INDEX, *(_num(v) for v in joints_deg))


def movej_cmd(speed_percent: int, tool: int, user: int) -> str:
    """1번 자리의 관절 목표로 이동한다: MoveJ(JNT1,v,tool,user) (형식 11/18 확정)."""
    return _call("MoveJ", f"JNT{POINT_INDEX}", int(speed_percent), int(tool), int(user))


def cart_point_cmd(pose_cmd: Sequence[float]) -> str:
    """직교 목표를 1번 자리에 등록한다: CARTPoint(1,x,y,z,rx,ry,rz).

    [인자] pose_cmd: [x, y, z, rx, ry, rz] (mm, 도). pose_conv.pose_to_cmd() 결과
    [예외] 값이 6개가 아니면 ValueError
    [미정] 인자 형식은 미정이다 (D09 11절 1번). D09 3.2의 표기를 따른다.
           TODO(B): [실물 확인] 수업 예제와 서버 명령 목록으로 확인하고 RT-16으로 시험한다.
    """
    if len(pose_cmd) != 6:
        raise ValueError("직교 목표는 값 6개여야 합니다")
    return _call("CARTPoint", POINT_INDEX, *(_num(v) for v in pose_cmd))


def movel_cmd(speed_percent: int, tool: int, user: int) -> str:
    """1번 자리의 직교 목표로 직선 이동한다: MoveL(CART1,v,tool,user).

    [미정] 인자 형식은 미정이다 (D09 11절 1번). TODO(B): [실물 확인] RT-16
    """
    return _call("MoveL", f"CART{POINT_INDEX}", int(speed_percent), int(tool), int(user))


def act_gripper_cmd(index: int, activate: int = 1) -> str:
    """그리퍼 활성화: ActGripper(번호,1) (D09 6.1). 번호 1은 제안이다."""
    return _call("ActGripper", int(index), int(activate))


def move_gripper_cmd(index: int, position_percent: int) -> str:
    """그리퍼 이동: MoveGripper(번호,위치 %). 100 = 열림, 0 = 닫힘 (D09 6.1).

    [주의] 속도와 힘은 인자가 아니라 서버 파라미터(gripper_vel, gripper_force)다 (D09 9.2).
    """
    return _call("MoveGripper", int(index), int(position_percent))


def get_gripper_position_cmd() -> str:
    """그리퍼 위치 읽기. 응답 "res,fault,position" (11/18 확정)."""
    return _call("GetGripperCurPosition")


def stop_cmd(name: str) -> str:
    """정지 명령을 만든다. 이름은 cell.yaml robot.stop_command 에서 받는다.

    [인자] name: "StopMotion" 처럼 이름만 적거나 "StopMotion()" 처럼 괄호까지 적는다
    [미정] 실물 서버의 정지 명령 이름과 인자는 미정이다 (D09 11절 3번, D07 9절 4번).
           이 함수는 이름을 정하지 않고 설정값을 명령 꼴로만 바꾼다.
           TODO(B): [실물 확인] 실물 ros2_cmd_server 의 명령 목록에서 확인한다.
    [예외] 이름이 비어 있으면 ValueError
    """
    text = (name or "").strip()
    if not text:
        raise ValueError("정지 명령 이름이 비어 있습니다 (cell.yaml robot.stop_command)")
    return text if text.endswith(")") else _call(text)


# ---------------- ROS 연결 (fairino_msgs 는 여기서만 import) ----------------
def load_fairino_types() -> tuple[Any, Any]:
    """fairino_msgs 의 서비스 타입과 상태 메시지 타입을 import 해 돌려준다.

    [호출] node.py 의 main() 이 노드를 만들기 전에 한 번
    [반환] (RemoteCmdInterface, RobotNonrtState)
    [예외] FairinoMsgsMissing: fairino_msgs 가 없을 때. 메시지에 고치는 방법을 적는다
    """
    try:
        from fairino_msgs.msg import RobotNonrtState
        from fairino_msgs.srv import RemoteCmdInterface
    except ImportError as exc:
        raise FairinoMsgsMissing(
            "fairino_msgs 를 찾을 수 없음. FAIRINO 공식 패키지(frcobot_ros2 의 fairino_msgs, "
            "fairino_hardware)를 워크스페이스에 넣어 빌드하고 install/setup.bash 를 "
            "source 한 뒤 다시 실행한다 (D09 3.1)."
        ) from exc
    return RemoteCmdInterface, RobotNonrtState


def call_with_timeout(client: Any, request: Any, timeout_s: float) -> Any:
    """서비스를 부르고 응답을 timeout_s 까지 기다린다. 콜백 안에서도 쓸 수 있다.

    rclpy 의 client.call() 은 응답이 안 오면 끝없이 기다린다. 그래서 call_async 로
    부르고 threading.Event 로 시간을 재며 기다린다.
    [호출] CommandClient.send(), reach.py 의 MoveIt 서비스 호출
    [반환] 서비스 응답. 시간 안에 오지 않으면 None
    [!] 응답은 executor 의 다른 스레드가 받아야 한다. 노드는 MultiThreadedExecutor 와
        ReentrantCallbackGroup 으로 돌려야 한다 (node.py main).
    """
    done = threading.Event()
    future = client.call_async(request)
    # lambda: 이름 없는 한 줄 함수. 응답이 오면 기다리는 쪽을 깨운다.
    future.add_done_callback(lambda _future: done.set())
    if not done.wait(timeout_s):
        future.cancel()
        return None
    return future.result()


class CommandClient:
    """명령 문자열 서비스 클라이언트. 명령을 한 번에 하나씩만 보낸다."""

    def __init__(self, node: Any, srv_type: Any, callback_group: Any, timeout_s: float) -> None:
        """
        [인자] node: rclpy 노드. srv_type: RemoteCmdInterface 클래스
               callback_group: 응답을 받을 콜백 묶음 (ReentrantCallbackGroup)
               timeout_s: 응답을 기다리는 시간 (s). cell.yaml robot.cmd_timeout_s (2.0)
        """
        self._srv_type = srv_type
        self._timeout_s = float(timeout_s)
        self._client = node.create_client(srv_type, COMMAND_SERVICE, callback_group=callback_group)
        #: 액션 스레드와 그리퍼 갱신 타이머가 명령을 섞어 보내지 않게 하는 잠금
        self._lock = threading.Lock()
        #: 마지막으로 보낸 명령 문자열 (오류 로그용, D09 8.4의 2번)
        self.last_cmd = ""

    def ready(self) -> bool:
        """Command Server 의 서비스가 떠 있는가."""
        return bool(self._client.service_is_ready())

    def send(self, cmd_str: str) -> CmdResponse:
        """명령 하나를 보내고 응답을 해석해 돌려준다.

        [호출] motions.py 의 실행기(액션 스레드), node.py 의 그리퍼 갱신·E-STOP 콜백
        [반환] CmdResponse. ok 가 False 면 명령 거부다 (208)
        [예외] CommandTimeout: 서비스가 없거나 timeout_s 안에 응답이 없을 때 (206)
        """
        # with: 블록을 나갈 때 잠금을 자동으로 푼다.
        with self._lock:
            self.last_cmd = cmd_str
            if not self._client.service_is_ready():
                raise CommandTimeout(f"Command Server 서비스가 없음: {cmd_str}")
            request = self._srv_type.Request()
            request.cmd_str = cmd_str
            response = call_with_timeout(self._client, request, self._timeout_s)
        if response is None:
            raise CommandTimeout(f"명령 응답이 {self._timeout_s:.1f} s 안에 없음: {cmd_str}")
        return parse_response(response.cmd_res)
