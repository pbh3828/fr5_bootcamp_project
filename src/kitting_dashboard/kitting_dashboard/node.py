"""
==============================================================================
node.py
대시보드 서버 노드 kitting_dashboard 의 ROS 부분이다 (파트 D).

한 프로세스 안에서 두 가지가 함께 돈다 (D11 2.2 안 2, 제안).
  - rclpy 노드 (보조 스레드): 토픽을 구독해 hub 에 넘기고, 서비스를 대신 부른다
  - 웹 서버 (주 스레드, FastAPI + uvicorn): 화면 파일, REST, WebSocket (web.py)
판단과 계산은 순수 모듈에 있고, 이 파일은 ROS 와 웹 서버를 잇는 일만 한다.

[연결]
  구독 (C → D)
    /task/state         TaskState       reliable, transient local, depth 1
    /task/event         TaskEvent       reliable, depth 50
    /task/prompt        OperatorPrompt  reliable, transient local, depth 1
    /task/order_report  OrderReport     reliable, transient local, depth 10
    /inventory/state    InventoryState  reliable, transient local, depth 1
  구독 (B → D)
    /robot/status       RobotStatus     10 Hz. 브라우저에는 초당 2번까지만 보낸다
  서비스 클라이언트 (C가 제공, 화면이 부를 수 있는 세 가지)
    /order/submit            SubmitOrder
    /operator/command        OperatorCommand
    /inventory/request_scan  RequestInventoryScan
  서비스 클라이언트 (B가 제공, 화면 E-STOP 만)
    /motion/emergency_stop   std_srvs/Trigger   C를 거치지 않는 유일한 호출 (11/19 확정)
  HTTP·WebSocket (브라우저): web.py 머리말 참고. 기본 주소 http://<운영 PC>:8000
  영상: 이 노드는 영상 토픽을 구독하지 않는다. 브라우저가 web_video_server(:8080)에서
        MJPEG 를 바로 받는다. 이 노드는 토픽 이름만 GET /api/config 로 알려 준다.
[설정] 파라미터 (괄호 안은 기본값)
    config_dir ("")            kitting_bringup/config 폴더. 비우면 설치된 패키지에서 찾는다
                               그 안의 products.yaml, boxes.yaml (task.yaml 은 한 키만)
    host ("0.0.0.0")           웹 서버가 듣는 주소. 같은 네트워크의 노트북도 붙게 한다
    port (8000)                웹 서버 포트 (D11 2.3)
    data_dir ("~/kitting_data") 기록 폴더. kitting.db, reports/, images/ 를 읽는다
    web_dir ("")               화면 파일 폴더. 비우면 설치된 static 폴더
    service_timeout_s (5.0)    서비스 응답 제한 (s, D11 9.2)
    robot_send_hz (2.0)        /robot/status 를 브라우저에 보내는 최대 빈도 (Hz, D11 9.2)
    video_port (8080)          web_video_server 포트 (D11 2.3)
    video_width (640), video_height (360), video_quality (50)  받는 영상 크기와 JPEG 품질
    video_alive_timeout_s (2.0) 이 시간 안에 영상이 안 오면 연결 점이 빨강 (s, D11 3.2)
    d435_color_topic ("/camera/camera/color/image_raw")  미정 (D11 11절 5번)
    debug_image_topic ("/vision/debug_image")            제안 (D07 4절)
    webcam_topic ("/webcam/image_raw")                   11/18 확정
[사용] ros2 run kitting_dashboard dashboard
       보통은 ros2 launch kitting_bringup kitting.launch.py mode:=fake
       그 뒤 브라우저에서 http://localhost:8000
[근거] D11 2절·9절, D05 4절, D07 2절(호출 경로)·4절·6.3·6.4, FR-603, FR-703
[!] 이 노드는 C의 서비스 세 가지와 B의 /motion/emergency_stop 만 부른다. A·B·W의 다른
    서비스나 액션을 부르는 코드를 더하지 않는다 (11/18·11/19 확정, D11 9.1).
[!] SQLite 에 쓰지 않는다. 쓰기는 kitting_recorder 만 한다 (11/18 확정, D06 7절).
[설계서와의 차이]
    1) 서버 구성은 미정이다 (D11 11절 1번). 제안인 안 2를 구현했다.
    2) 숫자 설정을 YAML 이 아니라 ROS 파라미터로 둔다. D06 6절의 설정 파일 목록에
       대시보드용 파일이 없기 때문이다. 기본값은 모두 D11의 값이다.
    3) 서비스가 아직 뜨지 않았으면 5초를 기다리지 않고 곧바로 '응답 없음'을 돌려준다.
       E-STOP 이 닿지 않는다는 것을 관리자가 바로 알아야 하기 때문이다.
==============================================================================
"""

from __future__ import annotations

import asyncio
import importlib.metadata
import importlib.util
import os
import threading
from typing import Any

import rclpy
import uvicorn
from ament_index_python.packages import get_package_share_directory
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rclpy.signals import SignalHandlerOptions
from std_srvs.srv import Trigger

from kitting_dashboard import convert, hub, web, webfiles
from kitting_dashboard import ws_messages as wsm
from kitting_dashboard.config import ConfigError, load_ui_config
from kitting_interfaces.msg import (
    InventoryState,
    OperatorPrompt,
    OrderItem,
    OrderReport,
    RobotStatus,
    TaskEvent,
    TaskState,
)
from kitting_interfaces.srv import OperatorCommand, RequestInventoryScan, SubmitOrder


def _latched(depth: int) -> QoSProfile:
    """늦게 켠 구독자도 마지막 값을 받는 QoS (reliable + transient local, D07 2절).

    [주의] 발행하는 C(kitting_task_manager)와 같아야 한다. 구독 쪽만 volatile 이면
           연결은 되지만 마지막 값을 받지 못한다.
    """
    return QoSProfile(
        depth=depth,
        reliability=ReliabilityPolicy.RELIABLE,
        durability=DurabilityPolicy.TRANSIENT_LOCAL,
    )


class KittingDashboard(Node):
    """대시보드 서버 노드. 노드 이름은 kitting_dashboard (11/18 확정)."""

    def __init__(self) -> None:
        super().__init__("kitting_dashboard")

        # ---------------- 1) 파라미터 ----------------
        #: 설정 폴더. 비우면 설치된 kitting_bringup 의 config 를 쓴다 (default: "")
        self.declare_parameter("config_dir", "")
        #: 웹 서버가 듣는 주소 (default: "0.0.0.0" = 모든 네트워크 카드)
        self.declare_parameter("host", "0.0.0.0")
        #: 웹 서버 포트. 범위 1024 ~ 65535 (default: 8000, D11 2.3)
        self.declare_parameter("port", 8000)
        #: 기록 폴더. recorder 의 data_dir 과 같아야 한다 (default: "~/kitting_data", D06 7.1)
        self.declare_parameter("data_dir", "~/kitting_data")
        #: 화면 파일 폴더. 비우면 설치된 static 폴더 (default: "")
        self.declare_parameter("web_dir", "")
        #: 서비스 응답 제한 (s). 범위 1 ~ 30 (default: 5.0, D11 9.2)
        self.declare_parameter("service_timeout_s", 5.0)
        #: /robot/status 를 브라우저에 보내는 최대 빈도 (Hz). 범위 0.5 ~ 10 (default: 2.0)
        self.declare_parameter("robot_send_hz", 2.0)
        #: web_video_server 포트 (default: 8080, D11 2.3)
        self.declare_parameter("video_port", 8080)
        #: 받는 영상 크기 (픽셀). 640×360 이하로 받아 운영 PC 부담을 줄인다 (D11 2.3)
        self.declare_parameter("video_width", 640)
        self.declare_parameter("video_height", 360)
        #: MJPEG 의 JPEG 품질. 범위 1 ~ 100 (default: 50, 제안)
        self.declare_parameter("video_quality", 50)
        #: 이 시간 안에 영상이 들어오지 않으면 연결 점을 빨강으로 (s, default: 2.0, D11 3.2)
        self.declare_parameter("video_alive_timeout_s", 2.0)
        # TODO(D): D435 컬러 토픽 이름은 미정이다 (D11 11절 5번, D07 9절 5번).
        #          A가 실물에서 확인한 이름을 launch 의 파라미터로 넘긴다.
        #: D435 컬러 영상 토픽 (default: realsense2_camera 의 기본 이름)
        self.declare_parameter("d435_color_topic", "/camera/camera/color/image_raw")
        #: A가 검출 결과를 그린 영상 토픽. [검출 표시 켜기] 를 누르면 이것으로 바꾼다
        self.declare_parameter("debug_image_topic", "/vision/debug_image")
        #: 고정 웹캠 영상 토픽 (11/18 확정, D07 4절)
        self.declare_parameter("webcam_topic", "/webcam/image_raw")

        config_dir = self._str("config_dir")
        if not config_dir:
            config_dir = os.path.join(get_package_share_directory("kitting_bringup"), "config")
        #: 웹 서버 주소와 포트 (main 이 uvicorn 에 넘긴다)
        self.host: str = self._str("host")
        self.port: int = int(self.get_parameter("port").value)
        #: 서비스 응답 제한 (s)
        self._timeout_s: float = float(self.get_parameter("service_timeout_s").value)

        # ---------------- 2) 설정과 화면 파일 ----------------
        try:
            #: products.yaml, boxes.yaml 을 읽은 화면용 설정
            self.ui = load_ui_config(config_dir)
            static_dir = webfiles.find_static_dir(self._str("web_dir"))
        except (ConfigError, FileNotFoundError) as e:
            # 설정이나 화면 파일이 없으면 시작하지 않는다. 이유는 fatal 로그로 남긴다.
            self.get_logger().fatal(str(e))
            raise

        # ---------------- 3) 브라우저로 나눠 주는 곳 ----------------
        send_hz = max(0.1, float(self.get_parameter("robot_send_hz").value))
        #: 토픽 값을 브라우저들에 나눠 주고 마지막 값을 기억한다 (hub.py)
        self.hub = hub.Hub(robot_min_interval_s=1.0 / send_hz)

        # ---------------- 4) 구독 6개 (D11 9.1) ----------------
        # 콜백은 메시지를 dict 로 바꿔 hub 에 넘기기만 한다. [호출] 메시지가 올 때마다
        self.create_subscription(TaskState, "/task/state", self._on_state, _latched(1))
        self.create_subscription(
            TaskEvent,
            "/task/event",
            self._on_event,
            QoSProfile(depth=50, reliability=ReliabilityPolicy.RELIABLE),
        )
        self.create_subscription(OperatorPrompt, "/task/prompt", self._on_prompt, _latched(1))
        self.create_subscription(OrderReport, "/task/order_report", self._on_report, _latched(10))
        self.create_subscription(
            InventoryState, "/inventory/state", self._on_inventory, _latched(1)
        )
        self.create_subscription(RobotStatus, "/robot/status", self._on_robot, 10)

        # ---------------- 5) 서비스 클라이언트 4개 (D11 9.1) ----------------
        self._cl_submit = self.create_client(SubmitOrder, "/order/submit")
        self._cl_command = self.create_client(OperatorCommand, "/operator/command")
        self._cl_scan = self.create_client(RequestInventoryScan, "/inventory/request_scan")
        #: 화면 E-STOP. B를 바로 부른다. 잠금 해제(/motion/reset_stop)는 C만 부르므로
        #: 여기에 만들지 않는다 (11/19 확정, D07 6.3)
        self._cl_estop = self.create_client(Trigger, "/motion/emergency_stop")

        # ---------------- 6) 웹 서버 앱 ----------------
        #: FastAPI 앱 (main 이 uvicorn 으로 돌린다)
        self.app = web.create_app(
            hub=self.hub,
            ui=self.ui,
            backend=self,
            data_dir=self._str("data_dir"),
            static_dir=static_dir,
            video=self._video_config(),
            service_timeout_s=self._timeout_s,
            log_info=self.get_logger().info,
            log_warn=self.get_logger().warn,
        )
        self.get_logger().info(
            f"kitting_dashboard 시작 (설정: {config_dir}, 화면: {static_dir}, "
            f"주소: http://{self.host}:{self.port})"
        )

    # ==================== 도우미 ====================
    def _str(self, name: str) -> str:
        """문자열 파라미터 하나를 읽는다."""
        return self.get_parameter(name).get_parameter_value().string_value

    def _video_config(self) -> dict[str, Any]:
        """화면에 내려줄 영상 설정을 만든다 (GET /api/config 의 "video").

        [주의] 주소의 호스트는 내려주지 않는다. 브라우저가 대시보드를 연 호스트 이름에
               video_port 를 붙여 쓴다 (노트북에서 열어도 운영 PC 를 가리키게).
        """
        return {
            "port": int(self.get_parameter("video_port").value),
            "width": int(self.get_parameter("video_width").value),
            "height": int(self.get_parameter("video_height").value),
            "quality": int(self.get_parameter("video_quality").value),
            "alive_timeout_s": float(self.get_parameter("video_alive_timeout_s").value),
            "d435_topic": self._str("d435_color_topic"),
            "debug_topic": self._str("debug_image_topic"),
            "webcam_topic": self._str("webcam_topic"),
        }

    # ==================== 토픽 콜백 (ROS 스레드) ====================
    def _on_state(self, msg: TaskState) -> None:
        """[호출] /task/state 가 올 때마다 (상태가 바뀔 때와 1초마다)."""
        self.hub.publish_threadsafe(hub.TYPE_STATE, convert.task_state_to_dict(msg))

    def _on_event(self, msg: TaskEvent) -> None:
        """[호출] /task/event 가 올 때마다. 메시지 목록과 재고 팝업으로 간다."""
        self.hub.publish_threadsafe(hub.TYPE_EVENT, convert.task_event_to_dict(msg))

    def _on_prompt(self, msg: OperatorPrompt) -> None:
        """[호출] /task/prompt 가 올 때마다. 버튼 창을 열거나 닫는다."""
        data = convert.prompt_to_dict(msg)
        self.get_logger().info(
            f"버튼 창 {'열림' if data['active'] else '닫힘'}: {data['prompt_id']} "
            f"({data['case_id']} {data['code']}, 버튼 {data['allowed']})"
        )
        self.hub.publish_threadsafe(hub.TYPE_PROMPT, data)

    def _on_report(self, msg: OrderReport) -> None:
        """[호출] /task/order_report 가 올 때마다 (주문이 끝날 때 1건).

        [주의] 화면에는 order_id 와 result 만 보낸다 (D11 9.1). 상세는 recorder 가 저장한
               SQLite 에서 읽는다.
        """
        data = convert.order_report_to_dict(msg)
        self.hub.publish_threadsafe(
            hub.TYPE_REPORT,
            {
                "order_id": data["order_id"],
                "result": data["result"],
                "result_name": data["result_name"],
            },
        )

    def _on_inventory(self, msg: InventoryState) -> None:
        """[호출] /inventory/state 가 올 때마다 (재고파악과 집기 때마다)."""
        self.hub.publish_threadsafe(hub.TYPE_INVENTORY, convert.inventory_to_dict(msg))

    def _on_robot(self, msg: RobotStatus) -> None:
        """[호출] /robot/status 가 올 때마다 (10 Hz). hub 가 초당 2번으로 줄여 보낸다."""
        self.hub.publish_threadsafe(hub.TYPE_ROBOT, convert.robot_status_to_dict(msg))

    # ==================== 서비스 호출 대행 (웹 서버 스레드) ====================
    def _build(self, kind: str, fields: dict[str, Any]) -> tuple[Any, Any]:
        """요청 종류에 맞는 (클라이언트, 요청 메시지)를 만든다.

        [인자] fields: ws_messages.normalize() 가 다듬은 요청 필드 (D07 6.4 와 같은 이름)
        """
        if kind == wsm.REQ_ESTOP:
            return self._cl_estop, Trigger.Request()
        if kind == wsm.REQ_SUBMIT_ORDER:
            request = SubmitOrder.Request()
            request.box_type = fields["box_type"]
            request.items = [
                OrderItem(hole_index=i["hole_index"], item_code=i["item_code"])
                for i in fields["items"]
            ]
            return self._cl_submit, request
        if kind == wsm.REQ_OPERATOR_COMMAND:
            request = OperatorCommand.Request()
            request.prompt_id = fields["prompt_id"]
            request.command = fields["command"]
            request.area_clear_confirmed = fields["area_clear_confirmed"]
            return self._cl_command, request
        request = RequestInventoryScan.Request()
        request.slot_ids = fields["slot_ids"]
        request.area_clear_confirmed = fields["area_clear_confirmed"]
        return self._cl_scan, request

    async def _call(self, client: Any, request: Any) -> Any:
        """서비스 하나를 부르고 응답을 기다린다. 제한 시간을 넘으면 None 을 돌려준다.

        [주의] rclpy 의 future 는 ROS 스레드에서 끝난다. 웹 서버의 asyncio 루프가 기다릴 수
               있게 asyncio future 로 옮겨 준다 (call_soon_threadsafe).
        """
        loop = asyncio.get_running_loop()
        done: asyncio.Future[Any] = loop.create_future()

        def deliver(ros_future: Any) -> None:
            """웹 서버 루프 안에서 결과를 옮긴다. 이미 시간 초과로 끝났으면 버린다."""
            if not done.done():
                done.set_result(ros_future.result())

        ros_future = client.call_async(request)
        # lambda: 이름 없는 짧은 함수. 'ROS 스레드에서 끝나면 웹 서버 루프에 넘겨라'는 뜻이다.
        ros_future.add_done_callback(lambda f: loop.call_soon_threadsafe(deliver, f))
        try:
            return await asyncio.wait_for(done, timeout=self._timeout_s)
        except asyncio.TimeoutError:
            client.remove_pending_request(ros_future)  # 늦게 온 응답을 기다리지 않게 치운다
            return None

    # [!] 이름을 handle 로 짓지 않는다. rclpy Node 의 속성 handle 을 가려 노드가 시작하지 못한다.
    async def handle_request(
        self, kind: str, req_id: Any, fields: dict[str, Any]
    ) -> dict[str, Any]:
        """브라우저의 요청 하나를 서비스로 부르고 reply 메시지를 돌려준다.

        [호출] web.py 의 /ws 가 요청을 받을 때마다 (요청마다 따로 도는 asyncio 작업)
        [인자] kind: ws_messages.REQUEST_TYPES 가운데 하나
               req_id: 브라우저가 붙인 번호. reply 에 그대로 돌려준다
        [반환] {"type": "reply", "req_id", "code", "reason", "data"} (D11 9.2)
               5초 안에 응답이 없으면 206 '응답 없음' (ws_messages 머리말)
        """
        client, request = self._build(kind, fields)
        is_estop = kind == wsm.REQ_ESTOP
        if is_estop:
            # 누가 언제 눌렀는지 남긴다. 화면 E-STOP 은 확인 창 없이 바로 나간다 (FR-703).
            self.get_logger().warn("화면 E-STOP: /motion/emergency_stop 호출")
        if not client.service_is_ready():
            self.get_logger().error(f"요청 {kind}: 서비스 {client.srv_name} 가 없습니다 (206)")
            if is_estop:
                return wsm.trigger_reply(req_id, False, f"{client.srv_name} 가 응답하지 않습니다.")
            return wsm.timeout_reply(req_id)

        response = await self._call(client, request)
        if response is None:
            self.get_logger().error(
                f"요청 {kind}: {self._timeout_s:.0f}초 안에 응답 없음 ({client.srv_name}, 206)"
            )
            if is_estop:
                return wsm.trigger_reply(req_id, False, f"{client.srv_name} 가 응답하지 않습니다.")
            return wsm.timeout_reply(req_id)

        if is_estop:
            self.get_logger().warn(f"화면 E-STOP 응답: success={response.success}")
            return wsm.trigger_reply(req_id, response.success, response.message)
        data = {"order_id": response.order_id} if kind == wsm.REQ_SUBMIT_ORDER else {}
        self.get_logger().info(f"요청 {kind} → 결과 코드 {response.code} {response.reason}")
        return wsm.make_reply(req_id, response.code, response.reason, data)


def _pick_ws_backend(node: Node) -> str:
    """uvicorn 이 WebSocket(/ws)에 쓸 라이브러리를 고른다.

    Ubuntu 22.04 의 apt 패키지 python3-websockets(9.1)는 Python 3.10 에서 연결을 받을 때
    "the *loop* parameter was removed from Lock()" 오류로 죽는다. 그래서 websockets 가
    10 보다 낮으면 wsproto 를 쓴다 (sudo apt install python3-wsproto).

    [호출] main 이 웹 서버를 만들 때 한 번
    [반환] uvicorn.Config 의 ws 값: "websockets" | "wsproto" | "auto"
    """
    try:
        major = int(importlib.metadata.version("websockets").split(".")[0])
    except (importlib.metadata.PackageNotFoundError, ValueError):
        major = 0  # 설치되지 않았거나 버전을 읽을 수 없음
    if major >= 10:
        return "websockets"
    if importlib.util.find_spec("wsproto") is not None:
        node.get_logger().info("WebSocket: websockets 가 10 보다 낮아 wsproto 를 쓴다")
        return "wsproto"
    node.get_logger().error(
        "WebSocket 을 받을 수 없습니다: python3-websockets 9.x 는 Python 3.10 과 맞지 않습니다. "
        "'sudo apt install python3-wsproto' 를 실행한 뒤 다시 띄우세요. "
        "그 전까지 화면에는 '서버 연결 끊김'이 표시됩니다."
    )
    return "auto"


def main(args: list[str] | None = None) -> None:
    """노드는 보조 스레드에서, 웹 서버는 주 스레드에서 돌린다.

    [주의] 종료 신호(Ctrl+C, launch 의 SIGINT)는 uvicorn 이 받는다. 그래서 rclpy 는 신호를
           잡지 않게 켠다 (SignalHandlerOptions.NO). 웹 서버가 멈추면 노드를 정리한다.
    """
    rclpy.init(args=args, signal_handler_options=SignalHandlerOptions.NO)
    node = KittingDashboard()
    # 단일 스레드 실행기: 토픽 콜백이 한 번에 하나씩 차례로 돈다.
    executor = SingleThreadedExecutor()
    executor.add_node(node)
    # daemon=True: 주 스레드가 끝나면 이 스레드도 함께 끝난다.
    spin_thread = threading.Thread(target=executor.spin, daemon=True)
    spin_thread.start()
    try:
        # log_level="warning": 요청마다 찍히는 uvicorn 의 접속 로그를 끈다.
        config = uvicorn.Config(
            node.app,
            host=node.host,
            port=node.port,
            log_level="warning",
            ws=_pick_ws_backend(node),
        )
        uvicorn.Server(config).run()  # Ctrl+C 를 누를 때까지 여기서 머문다
    except KeyboardInterrupt:
        pass  # Ctrl+C 는 정상 종료로 본다
    finally:
        executor.shutdown()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
