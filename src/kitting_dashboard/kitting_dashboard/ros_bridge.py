"""별도 스레드에서 JointState를 구독한다. FastAPI 이벤트 루프를 막지 않는다."""
import threading
import logging


class RosBridge:
    def __init__(self, store, topic, webcam=None, webcam_topic=None):
        self.store, self.topic = store, topic
        self.webcam, self.webcam_topic = webcam, webcam_topic
        self.stop_event = threading.Event()
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        context = node = executor = None
        try:
            import rclpy
            from rclpy.context import Context
            from rclpy.executors import SingleThreadedExecutor
            from rclpy.qos import qos_profile_sensor_data
            from sensor_msgs.msg import JointState, Image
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
            self.store.set_ros_status('SUBSCRIBED')
            node.get_logger().info(f'화면 표시용 관절 토픽을 구독한다: {self.topic}')
            while not self.stop_event.is_set() and context.ok():
                executor.spin_once(timeout_sec=0.1)
        except Exception as exc:
            self.store.set_ros_status('UNAVAILABLE', str(exc))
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

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=5)
