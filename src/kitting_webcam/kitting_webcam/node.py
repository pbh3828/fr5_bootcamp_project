"""C922 고정 웹캠 영상을 ROS 2 토픽으로 전달하는 노드이다.

[프로젝트 전체에서의 역할]
이 파일은 W 파트(kitting_webcam)의 핵심 실행 코드이다. USB로 연결된 C922에서
영상을 읽고 ``sensor_msgs/msg/Image`` 메시지로 바꿔 ``/webcam/image_raw``에
계속 발행한다.

    C922 USB 웹캠
        → OpenCV로 영상 캡처
        → 크기 조정 및 ROS Image 변환
        → /webcam/image_raw 발행
        → web_video_server가 MJPEG로 변환
        → kitting_dashboard의 CAMERA 화면에서 표시

이 노드는 영상을 공급하기만 한다. 대시보드 화면을 직접 만들거나, 로봇을 움직이거나,
DB에 기록하지 않는다. 블록의 색·크기를 판별하는 CheckHeldBlock 서비스 역시 M3까지
구현하거나 호출하지 않는다(D06). 따라서 현재 책임은 '안정적인 고정 웹캠 영상 발행'이다.

[입력]
``kitting_bringup/config/webcam.yaml``에서 장치 경로, 해상도, FPS, 토픽 이름 등의
파라미터를 받는다.

[출력]
기본적으로 ``/webcam/image_raw`` 토픽에 BGR8 형식의 영상을 발행한다.

[장애 복구]
USB 분리나 프레임 읽기 실패가 발생하면 현재 프레임을 폐기하고, 설정된 간격만큼
기다린 후 장치를 다시 탐색한다.
"""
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
# from .capture은 현재패키지를 의미한다고함 fit_frame() 하고 resolve_device() 바로 같은폴더 옆에 capture.py있음

class WebcamNode(Node):
    """웹캠 캡처와 ROS 영상 발행을 관리하는 ROS 2 노드."""

    def __init__(self):
        super().__init__('kitting_webcam')

        # 1. YAML에서 전달받을 설정 키와 각 키의 ROS 파라미터 타입을 정의한다.
        # 모든 운영 값은 bringup/config/webcam.yaml에서 주입한다.
        # device:웹캠 장치 경로(ex:auto), device_pattern:장치 검색 패턴(ex c9220), capture_width capture_height : 원본영상 가로세로
        # capture_fps영상 캡처 fps(ex 30.0), fourcc: 카메라 영상 형식(ex30.0) output_width, output_height: 발생 영상 가로 세로
        #publish_fps: 토픽 발행 fps reconnect_interval_s:재연결 대시 시간  frame_timeout_s:프레임 유효 시간
        # frame_id: 이미지 좌표 프레임 이름 , image_topic: 토픽 발행 이름 (ex /webcam/image_raw)
        keys = ['device', 'device_pattern', 'capture_width', 'capture_height', 'capture_fps',
                'fourcc', 'output_width', 'output_height', 'publish_fps', 'reconnect_interval_s',
                'frame_timeout_s', 'frame_id', 'image_topic']
        integer_keys = {'capture_width', 'capture_height', 'output_width', 'output_height'}
        double_keys = {'capture_fps', 'publish_fps', 'reconnect_interval_s', 'frame_timeout_s'}
        #ros2 파라미터 분석 여기안에 딕셔너리, 삼항연산(조건문), for 반복문 섞여있음 샤갈
        self.config = {key: self.declare_parameter(key, Parameter.Type.INTEGER if key in integer_keys else
                       Parameter.Type.DOUBLE if key in double_keys else Parameter.Type.STRING).value for key in keys}
        c = self.config

        # 2. 잘못된 설정으로 카메라를 실행하지 않도록 시작 시 한 번 검증한다.
        if not all(isinstance(c[key], int) and c[key] > 0 for key in ['capture_width', 'capture_height', 'output_width', 'output_height']):
            raise ValueError('영상 해상도는 양의 정수여야 한다.')
        if not (0 < c['publish_fps'] <= 10 and 0 < c['capture_fps']):
            raise ValueError('발행 FPS는 0 초과 10 이하, 캡처 FPS는 양수여야 한다.')
        if not (c['frame_timeout_s'] > 0 and c['reconnect_interval_s'] > 0) or len(c['fourcc']) != 4:
            raise ValueError('복구/만료 시간은 양수, fourcc는 4글자여야 한다.')

        # 3. 최신 영상만 필요하므로 depth=1을 사용한다. 영상은 오래된 프레임을
        #    재전송하는 것보다 새 프레임을 빠르게 보여주는 것이 중요해 BEST_EFFORT이다.
        self.publisher = self.create_publisher(
                                                Image,                          #메세지 자료형
                                               c['image_topic'],                # 토픽 이름
                                               QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT) # 토픽 이름qos설정
                                               )

        # 4. 캡처 스레드와 ROS 타이머가 최신 프레임을 함께 사용한다.
        #    capture.read()는 USB 상태에 따라 오래 기다릴 수 있으므로 ROS 콜백과
        #    분리된 작업 스레드에서 실행한다.
        #멀티스레딩 및 상태변수쪽
        self.lock = threading.Lock()                       # 흠.. 캠처 쓰레드와 ros2 타이머 동시에 동일한 데이터 수정 및 읽기 보호
        self.stop_event = threading.Event()             # 스레드 실행 중단 신호 전달 , 초기값은 false
        # latest 구조: (프레임 번호, 캡처한 monotonic 시각, OpenCV BGR 프레임)
        self.latest = None
        self.last_published = 0
        self.sequence = 0
        self.capture_state = None

        # 5. 작업 스레드는 영상을 읽고, ROS 타이머는 publish_fps에 맞춰 발행한다.
        self.worker = threading.Thread(target=self.capture_loop, daemon=True)  # 웹캠 영상을 별도로 가져올때 이 스레드 사용
        self.worker.start()
        # ros타이머 생성하는 코드
        self.timer = self.create_timer(1 / c['publish_fps'],     # 실행 주기
                                        self.publish_frame       # 실행할 함수 
                                        ) 

    # self	현재 객체, state	변경할 웹캠 상태, detail 상태에 관한 상세 메시지
    def set_capture_state(self, state, detail):
        """상태가 달라졌을 때만 로그를 남겨 같은 메시지가 반복되지 않게 한다."""
        if state != self.capture_state:
            self.get_logger().info(f'웹캠 상태: {state} · {detail}')
            self.capture_state = state

    # 실제 카메라와 연결하여 영상을 가져오는 핵심 함수
    def capture_loop(self):
        """C922를 열고 프레임을 계속 읽으며, 실패하면 일정 시간 뒤 재연결한다."""
        c = self.config
        while not self.stop_event.is_set():
            capture = None
            try:
                # 웹캠 장치의 실제 경로 찾는 함수
                # device가 auto이면 device_pattern에 맞는 /dev/v4l/by-id 경로를 찾는다.
                # /dev/video0 같은 번호는 재부팅이나 USB 순서에 따라 바뀔 수 있다.
                device = resolve_device(c['device'], c['device_pattern'])

                # openCV 웹캠 연결
                capture = cv2.VideoCapture(
                                            device,
                                            cv2.CAP_V4L2   #CAP_V4L2는 리눅스의 Video4Linux2 영상 장치 인터페이스를 사용
                                            )
                if not capture.isOpened():
                    raise RuntimeError('장치를 열 수 없다. Cheese 종료 및 장치 권한을 확인한다.')

                # 웹캠에 원하는 압축 형식, 입력 해상도와 FPS를 요청한다.
                # 실제 적용 결과는 장치/USB 환경에 따라 달라질 수 있어 아래에서 로그로 남긴다.
                # 카메라 설정

                # 웹캠의 영상 전송 형식을 설정하는 코드
                capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*c['fourcc']))
                # 웹캠 캡처 가로세로 해상도
                capture.set(cv2.CAP_PROP_FRAME_WIDTH, c['capture_width'])
                capture.set(cv2.CAP_PROP_FRAME_HEIGHT, c['capture_height'])
                # 캡처 속도
                capture.set(cv2.CAP_PROP_FPS, c['capture_fps'])
                # 캡처 버퍼 크기
                capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                self.get_logger().info(f"장치: {device}, 협상 결과: {capture.get(cv2.CAP_PROP_FRAME_WIDTH):.0f}x{capture.get(cv2.CAP_PROP_FRAME_HEIGHT):.0f}, {capture.get(cv2.CAP_PROP_FPS):.1f}fps")
                while not self.stop_event.is_set():
                    started = time.monotonic()
                    ok, frame = capture.read()
                    if not ok or frame is None or frame.size == 0:
                        raise RuntimeError('프레임 읽기 실패: USB 연결 및 장치 점유를 확인한다.')
                    self.set_capture_state('RECEIVING', 'C922 영상 수신 중')

                    # 발행 타이머가 읽는 동안 프레임 정보가 바뀌지 않도록 잠근다.
                    # latest에는 한 장만 보관하므로 영상 지연이 계속 누적되지 않는다.
                    with self.lock:
                        self.sequence += 1
                        self.latest = (self.sequence, time.monotonic(), frame)
                    self.stop_event.wait(max(0, 1 / c['capture_fps'] - (time.monotonic() - started)))
            except Exception as exc:
                # 장치를 찾지 못했거나 프레임 읽기에 실패하면 오래된 영상을 지운다.
                # while 바깥으로 나가지 않고 reconnect_interval_s 후 다시 연결한다.
                self.set_capture_state('WAITING', str(exc))
                with self.lock:
                    self.latest = None
            finally:
                if capture is not None:
                    capture.release()
            self.stop_event.wait(c['reconnect_interval_s'])

    # ROS2 토픽으로 영상 발행사는 함수, capture_loop()가 영상을 가져오는 함수
    def publish_frame(self):
        """가장 최근의 유효한 OpenCV 프레임 한 장을 ROS Image로 변환해 발행한다."""
        # 공유 데이터인 self.latest를 안전하게 가져옴
        with self.lock:
            item = self.latest
        # 만약 영상이 없으면 튜플에 들어있는 세가지값을 각각 변수에 저장 -> 그래서 어쩌라는지모르겠음 ? 
        if item is None:
            return
        sequence, captured_at, frame = item

        # 같은 프레임의 중복 발행과 제한 시간보다 오래된 프레임 발행을 막는다.
        # 전자는 이미 발행한 영상 확인 or 다음에는 너무 많은 시간이 지났는지 확인
        if sequence == self.last_published or time.monotonic() - captured_at > self.config['frame_timeout_s']:
            return
        c = self.config

        # 원본 비율을 유지한 채 출력 크기에 맞추고, 남는 부분은 여백으로 채운다.
        frame = fit_frame(frame, c['output_width'], c['output_height'])

        # OpenCV의 BGR numpy 배열을 sensor_msgs/msg/Image 필드에 맞게 옮긴다.
        # ros2 image 메세지 생성(즉 opencv ->ros2로 변환)
        message = Image()           # 이미지 객체 생성
        message.header.stamp = self.get_clock().now().to_msg()    # 헤더 설정
        message.header.frame_id = c['frame_id']                   # 이미지 관련된 좌표계 이름 설정
        message.height, message.width = frame.shape[:2]           # 이미지 설정
        message.encoding = 'bgr8'                                 # 구성 방식
        message.is_bigendian = False                              # 데이터 바이트 순서 설정 지금은 bgr8 각 1바이트여서 순서 ㄱㅊ
        message.step = message.width * 3
        # array('B')는 rclpy의 바이트별 검증 반복을 피한다.

        # 실제 영상 데이터 변환
        message.data = array('B', frame.tobytes())
        # 최종 토픽 발행, 완성된 ros2 image 메세지 발행 앞에 생성한 퍼블리셔 사용? 앞에 퍼블리셔 만들었나, 초반에 만들었네
        self.publisher.publish(message)
        # 마지막으로 발행한 프레임 번호 기록
        self.last_published = sequence

    # 프로그램 종료할 때 사용중 정리 함수
    def close_capture(self):
        """ROS 종료 시 타이머와 캡처 스레드를 안전한 순서로 정리한다."""
        self.timer.cancel()
        self.stop_event.set()
        self.worker.join(timeout=3)
        # VideoCapture의 해제는 읽기 스레드 안에서만 수행해 동시 접근을 피한다.
        if self.worker.is_alive():
            self.get_logger().warning('캡처 읽기 종료 대기 중이다. USB 드라이버 타임아웃을 확인한다.')


def main(args=None):
    """ROS를 초기화하고 WebcamNode를 Ctrl+C까지 실행한다."""
    rclpy.init(args=args)
    node = None
    try:
        node = WebcamNode()   # 클래스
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
