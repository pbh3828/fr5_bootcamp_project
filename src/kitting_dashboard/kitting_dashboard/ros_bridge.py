"""별도 스레드에서 ROS 토픽을 구독하고 서비스를 부른다. FastAPI 이벤트 루프를 막지 않는다.

[구독]  /joint_states (화면 로봇 모델), /webcam/image_raw (영상 수신 상태),
        D435 color/camera_info (손목 카메라 수신 상태. 영상 자체는 web_video_server 가 보낸다)
        /task/state, /task/prompt, /task/event, /inventory/state (C 작업관리자, D07 5.2)
[호출]  /order/submit, /operator/command (C 작업관리자, D07 6.4)
        /motion/emergency_stop (B 모션, std_srvs/Trigger. 화면 E-stop 버튼, 12-03 박봉현)
[!] 로봇을 직접 움직이는 서비스·액션은 부르지 않는다. 작업은 C 를 통해서만 시킨다 (D06, D11 2절).
    예외는 정지 하나다: 화면 E-stop 은 D 가 B 를 직접 부른다 (11/19 확정, C node.py 주석).
    정지 해제(/motion/reset_stop)는 C 만 부른다 ([정지 해제] 버튼 → /operator/command RESET).
kitting_interfaces 를 불러올 수 없으면 작업 연동만 끄고 관절·영상 표시는 그대로 한다.
"""
import logging
import threading

from .task_link import (event_to_dict, inventory_to_dict, prompt_to_dict,
                        task_state_to_dict)

SERVICE_TIMEOUT_S = 5.0  # D11 4.3: 5초 안에 응답이 없으면 '응답 없음'


class RosBridge:
    def __init__(self, store, topic, webcam=None, webcam_topic=None, tasks=None,
                 realsense=None, realsense_info_topic=None):
        self.store, self.topic = store, topic
        self.webcam, self.webcam_topic = webcam, webcam_topic
        self.realsense, self.realsense_info_topic = realsense, realsense_info_topic
        self.tasks = tasks
        self.stop_event = threading.Event()
        self.thread = None
        self.clients = {}
        self.interfaces = None  # kitting_interfaces 모듈 묶음 (불러왔을 때만)

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _setup_task_link(self, node):
        """C 작업관리자와의 토픽·서비스를 연다. 실패해도 관절 표시는 계속한다."""
        if self.tasks is None:
            return
        try:
            from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
            from kitting_interfaces.msg import (InventoryState, OperatorPrompt, OrderItem,
                                                TaskEvent, TaskState)
            from kitting_interfaces.srv import OperatorCommand, SubmitOrder
        except ImportError as exc:
            self.tasks.set_link('UNAVAILABLE', f'kitting_interfaces 를 불러올 수 없음: {exc}')
            node.get_logger().warning(
                f'작업 연동 비활성: kitting_interfaces 를 불러올 수 없다 ({exc}). '
                '프로젝트 install/setup.bash 를 source 했는지 확인한다.')
            return

        # D07 9절 QoS: 상태 토픽은 reliable + transient local depth 1, 이벤트는 reliable depth 50
        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        events = QoSProfile(depth=50, reliability=ReliabilityPolicy.RELIABLE)
        tasks = self.tasks
        node.create_subscription(TaskState, '/task/state',
                                 lambda msg: tasks.set_state(task_state_to_dict(msg)), latched)
        node.create_subscription(OperatorPrompt, '/task/prompt',
                                 lambda msg: tasks.set_prompt(prompt_to_dict(msg)), latched)
        node.create_subscription(InventoryState, '/inventory/state',
                                 lambda msg: tasks.set_inventory(inventory_to_dict(msg)), latched)
        node.create_subscription(TaskEvent, '/task/event',
                                 lambda msg: tasks.add_event(event_to_dict(msg)), events)
        self.clients['submit_order'] = node.create_client(SubmitOrder, '/order/submit')
        self.clients['operator_command'] = node.create_client(OperatorCommand, '/operator/command')
        self.interfaces = dict(OrderItem=OrderItem)
        tasks.set_link('CONNECTED')
        node.get_logger().info('작업관리자 연동: /task/*, /inventory/state 구독, '
                               '/order/submit, /operator/command 클라이언트')

    def _setup_emergency_stop(self, node):
        """화면 E-stop 용 /motion/emergency_stop 클라이언트를 연다 (12-03 박봉현, 문서 밖 추가).

        kitting_interfaces 가 없어도 쓸 수 있게 std_srvs/Trigger 만 쓴다.
        """
        try:
            from std_srvs.srv import Trigger
        except ImportError as exc:
            node.get_logger().warning(f'화면 E-stop 비활성: std_srvs 를 불러올 수 없다 ({exc}).')
            return
        self.clients['emergency_stop'] = node.create_client(Trigger, '/motion/emergency_stop')
        node.get_logger().info('화면 E-stop: /motion/emergency_stop 클라이언트')

    def _run(self):
        context = node = executor = None
        try:
            import rclpy
            from rclpy.context import Context
            from rclpy.executors import SingleThreadedExecutor
            from rclpy.qos import qos_profile_sensor_data
            from sensor_msgs.msg import CameraInfo, JointState, Image
            context = Context()
            rclpy.init(args=[], context=context)
            node = rclpy.create_node('kitting_dashboard', context=context)
            executor = SingleThreadedExecutor(context=context)
            executor.add_node(node)

            def receive(message):
                if not self.store.update(message.name, message.position):
                    node.get_logger().warning('관절 메시지의 길이·중복 이름·유한값을 확인한다.')

            node.create_subscription(JointState, self.topic, receive, qos_profile_sensor_data)
            if self.webcam is not None:
                node.create_subscription(Image, self.webcam_topic, self.webcam.receive, qos_profile_sensor_data)
                node.get_logger().info(f'영상 수신 상태를 구독한다: {self.webcam_topic}')
            if self.realsense is not None and self.realsense_info_topic:
                node.create_subscription(CameraInfo, self.realsense_info_topic,
                                         self.realsense.receive, qos_profile_sensor_data)
                node.get_logger().info(f'D435 수신 상태를 구독한다: {self.realsense_info_topic}')
            self._setup_task_link(node)
            self._setup_emergency_stop(node)
            self.store.set_ros_status('SUBSCRIBED')
            node.get_logger().info(f'화면 표시용 관절 토픽을 구독한다: {self.topic}')
            while not self.stop_event.is_set() and context.ok():
                executor.spin_once(timeout_sec=0.1)
        except Exception as exc:
            self.store.set_ros_status('UNAVAILABLE', str(exc))
            if self.tasks is not None:
                self.tasks.set_link('UNAVAILABLE', str(exc))
            logging.getLogger(__name__).warning('ROS 구독을 시작/유지할 수 없다: %s', exc)
        finally:
            if executor:
                executor.shutdown(timeout_sec=2)
            if node:
                node.destroy_node()
            if context and context.ok():
                context.shutdown()
            if self.stop_event.is_set():
                self.store.set_ros_status('STOPPED')

    # ---------------- 서비스 호출 (웹 서버 스레드에서 부른다) ----------------
    def _call(self, key, request, timeout_s):
        """요청을 보내고 응답을 기다린다. 반환: (응답 또는 None, 실패 이유)."""
        client = self.clients.get(key)
        if client is None:
            return None, '작업관리자 연동을 사용할 수 없습니다 (kitting_interfaces 확인).'
        if not client.service_is_ready():
            return None, '작업관리자(kitting_task_manager)가 실행 중이 아닙니다.'
        done = threading.Event()
        future = client.call_async(request)
        future.add_done_callback(lambda _: done.set())
        if not done.wait(timeout_s):
            client.remove_pending_request(future)
            return None, 'timeout'
        return future.result(), ''

    def submit_order(self, box_type, items, timeout_s=SERVICE_TIMEOUT_S):
        """/order/submit 호출. items: [{'hole_index', 'item_code'}]."""
        client = self.clients.get('submit_order')
        if client is None or self.interfaces is None:
            return None, '작업관리자 연동을 사용할 수 없습니다 (kitting_interfaces 확인).'
        request = client.srv_type.Request()
        request.box_type = box_type
        order_item = self.interfaces['OrderItem']
        request.items = [order_item(hole_index=item['hole_index'], item_code=item['item_code'])
                         for item in items]
        return self._call('submit_order', request, timeout_s)

    def operator_command(self, prompt_id, command, area_clear_confirmed,
                         timeout_s=SERVICE_TIMEOUT_S):
        """/operator/command 호출 (관리자 버튼)."""
        client = self.clients.get('operator_command')
        if client is None:
            return None, '작업관리자 연동을 사용할 수 없습니다 (kitting_interfaces 확인).'
        request = client.srv_type.Request()
        request.prompt_id = prompt_id
        request.command = command
        request.area_clear_confirmed = bool(area_clear_confirmed)
        return self._call('operator_command', request, timeout_s)

    def emergency_stop(self, timeout_s=2.0):
        """/motion/emergency_stop 호출 (화면 E-stop). 반환: (응답 또는 None, 실패 이유).

        B 가 소프트 잠금을 켜고 cmd 서버에 StopMotion 을 보낸다. 진행 중 동작은 210 으로 끝나고,
        C 가 '화면 E-STOP' 정지 창([정지 해제])을 연다. 기다림을 짧게(2초) 둔 것은 버튼을 누른
        사람이 결과를 빨리 알아야 해서다 (정지 명령은 응답과 상관없이 이미 나갔을 수 있다).
        """
        client = self.clients.get('emergency_stop')
        if client is None:
            return None, '화면 E-stop 을 쓸 수 없습니다 (ROS·std_srvs 확인). 본체 비상정지를 누르세요.'
        if not client.service_is_ready():
            return None, '모션 노드(/motion/emergency_stop)가 실행 중이 아닙니다. 본체 비상정지를 누르세요.'
        return self._call('emergency_stop', client.srv_type.Request(), timeout_s)

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)
