"""C922 고정 영상을 발행한다. CheckHeldBlock은 M3까지 구현/호출하지 않는다 (D06)."""
from array import array
import threading
import time

import cv2
import rclpy
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import Image

from .capture import fit_frame, resolve_device


class WebcamNode(Node):
    def __init__(self):
        super().__init__('kitting_webcam')
        # 모든 운영 값은 bringup/config/webcam.yaml에서 주입한다.
        keys = ['device', 'device_pattern', 'capture_width', 'capture_height', 'capture_fps',
                'fourcc', 'output_width', 'output_height', 'publish_fps', 'reconnect_interval_s',
                'frame_timeout_s', 'frame_id', 'image_topic']
        integer_keys = {'capture_width', 'capture_height', 'output_width', 'output_height'}
        double_keys = {'capture_fps', 'publish_fps', 'reconnect_interval_s', 'frame_timeout_s'}
        self.config = {key: self.declare_parameter(key, Parameter.Type.INTEGER if key in integer_keys else
                       Parameter.Type.DOUBLE if key in double_keys else Parameter.Type.STRING).value for key in keys}
        c = self.config
        if not all(isinstance(c[key], int) and c[key] > 0 for key in ['capture_width', 'capture_height', 'output_width', 'output_height']):
            raise ValueError('영상 해상도는 양의 정수여야 한다.')
        if not (0 < c['publish_fps'] <= 10 and 0 < c['capture_fps']):
            raise ValueError('발행 FPS는 0 초과 10 이하, 캡처 FPS는 양수여야 한다.')
        if not (c['frame_timeout_s'] > 0 and c['reconnect_interval_s'] > 0) or len(c['fourcc']) != 4:
            raise ValueError('복구/만료 시간은 양수, fourcc는 4글자여야 한다.')
        self.publisher = self.create_publisher(Image, c['image_topic'], QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT))
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.latest = None
        self.last_published = 0
        self.sequence = 0
        self.capture_state = None
        self.worker = threading.Thread(target=self.capture_loop, daemon=True)
        self.worker.start()
        self.timer = self.create_timer(1 / c['publish_fps'], self.publish_frame)

    def set_capture_state(self, state, detail):
        if state != self.capture_state:
            self.get_logger().info(f'웹캠 상태: {state} · {detail}')
            self.capture_state = state

    def capture_loop(self):
        c = self.config
        while not self.stop_event.is_set():
            capture = None
            try:
                device = resolve_device(c['device'], c['device_pattern'])
                capture = cv2.VideoCapture(device, cv2.CAP_V4L2)
                if not capture.isOpened():
                    raise RuntimeError('장치를 열 수 없다. Cheese 종료 및 장치 권한을 확인한다.')
                capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*c['fourcc']))
                capture.set(cv2.CAP_PROP_FRAME_WIDTH, c['capture_width'])
                capture.set(cv2.CAP_PROP_FRAME_HEIGHT, c['capture_height'])
                capture.set(cv2.CAP_PROP_FPS, c['capture_fps'])
                capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                self.get_logger().info(f"장치: {device}, 협상 결과: {capture.get(cv2.CAP_PROP_FRAME_WIDTH):.0f}x{capture.get(cv2.CAP_PROP_FRAME_HEIGHT):.0f}, {capture.get(cv2.CAP_PROP_FPS):.1f}fps")
                while not self.stop_event.is_set():
                    started = time.monotonic()
                    ok, frame = capture.read()
                    if not ok or frame is None or frame.size == 0:
                        raise RuntimeError('프레임 읽기 실패: USB 연결 및 장치 점유를 확인한다.')
                    self.set_capture_state('RECEIVING', 'C922 영상 수신 중')
                    with self.lock:
                        self.sequence += 1
                        self.latest = (self.sequence, time.monotonic(), frame)
                    self.stop_event.wait(max(0, 1 / c['capture_fps'] - (time.monotonic() - started)))
            except Exception as exc:
                self.set_capture_state('WAITING', str(exc))
                with self.lock:
                    self.latest = None
            finally:
                if capture is not None:
                    capture.release()
            self.stop_event.wait(c['reconnect_interval_s'])

    def publish_frame(self):
        with self.lock:
            item = self.latest
        if item is None:
            return
        sequence, captured_at, frame = item
        if sequence == self.last_published or time.monotonic() - captured_at > self.config['frame_timeout_s']:
            return
        c = self.config
        frame = fit_frame(frame, c['output_width'], c['output_height'])
        message = Image()
        message.header.stamp = self.get_clock().now().to_msg()
        message.header.frame_id = c['frame_id']
        message.height, message.width = frame.shape[:2]
        message.encoding = 'bgr8'
        message.is_bigendian = False
        message.step = message.width * 3
        # array('B')는 rclpy의 바이트별 검증 반복을 피한다.
        message.data = array('B', frame.tobytes())
        self.publisher.publish(message)
        self.last_published = sequence

    def close_capture(self):
        self.timer.cancel()
        self.stop_event.set()
        self.worker.join(timeout=3)
        # VideoCapture의 해제는 읽기 스레드 안에서만 수행해 동시 접근을 피한다.
        if self.worker.is_alive():
            self.get_logger().warning('캡처 읽기 종료 대기 중이다. USB 드라이버 타임아웃을 확인한다.')


def main(args=None):
    rclpy.init(args=args)
    node = None
    try:
        node = WebcamNode()
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        if node:
            node.close_capture()
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
