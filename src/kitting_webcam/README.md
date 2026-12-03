# kitting_webcam (C922)

C922를 OpenCV/V4L2로 읽어 `/webcam/image_raw` (`sensor_msgs/msg/Image`, bgr8, sensor-data BEST_EFFORT QoS)로 발행한다. 기본 출력은 640×360, 최대 10fps다. 입력 협상 결과가 다르면 비율을 유지하며 여백을 넣는다. USB를 분리하거나 읽기에 실패하면 기다린 뒤 다시 연결한다. 장치 번호 대신 `/dev/v4l/by-id/usb-*C922*video-index0`을 사용한다. 두 대가 있으면 `device`에 명시적 경로가 필요하다.

블록 색/크기 판별과 `/webcam/check_held_block` 서비스는 M3까지 비활성이라는 구성도에 따라 구현하지 않는다.

## 소스 실행

Cheese와 Windows 카메라 앱을 종료하고 VirtualBox 장치 → USB에서 C922를 체크한다. 먼저 `sudo apt install ros-humble-web-video-server python3-opencv python3-numpy`로 런타임을 설치한다.

저장소 루트에서:

```bash
bash src/kitting_webcam/run_webcam.sh
```

이 명령은 웹캠 노드와 web_video_server(:8080)를 함께 실행한다. 영상 서버가 이미 있다면 `--no-video-server`를 붙인다. 종료는 Ctrl+C다. 기존 카메라 발행 노드를 중복 실행하지 않는다.

다른 터미널에서 대시보드도 실행한다:

```bash
bash src/kitting_dashboard/run_dashboard.sh
```

기존 대시보드 서버를 먼저 Ctrl+C로 종료하고 다시 실행해야 새 `/api/webcam-config`와 영상 수신 확인 코드가 적용된다. 주소: `http://127.0.0.1:8000/camera.html`. 다른 PC에서는 Ubuntu IP와 같은 포트로 접속한다. 영상은 브라우저가 같은 호스트의 8080번 포트에서 직접 받으므로, 외부 PC는 8000·8080 두 포트 모두 연결 가능해야 한다. HTTPS 구성 시 MJPEG도 HTTPS 프록시가 필요하다.

## ROS 패키지 실행

```bash
source /opt/ros/humble/setup.bash
colcon build --packages-select kitting_webcam kitting_dashboard
source install/setup.bash
ros2 launch kitting_webcam webcam.launch.py
```

공용 원본 설정은 `src/kitting_bringup/config/webcam.yaml`이다. 설치 후 설정을 바꾸면 다시 빌드하거나 launch의 `config:=/절대경로/webcam.yaml` 또는 소스 스크립트 `--config /절대경로/webcam.yaml`을 지정한다. 원본 값 변경 시 키 위에 이력 주석을 남긴다. 모든 노드/영상 서버/대시보드는 같은 ROS_DOMAIN_ID를 사용한다.

## 확인 및 복구

- `v4l2-ctl --list-devices`와 `ls -l /dev/v4l/by-id/`로 C922의 영상 index0을 확인한다.
- `ros2 topic hz /webcam/image_raw`로 발행률을 확인한다.
- `http://127.0.0.1:8080/stream?topic=/webcam/image_raw&type=mjpeg&qos_profile=sensor_data`로 영상 서버를 직접 확인한다.
- ROS 영상이 끊기면 GUI는 마지막 영상을 감추고 대기/끊김을 표시한다. 스트림 서버가 멈춰도 주기적인 snapshot 확인 실패로 영상 연결을 다시 시도한다.
- 대시보드의 cctv 배지는 main/record에서는 ROS 영상 토픽 수신을, camera에서는 토픽 수신과 실제 영상 서버 응답을 함께 확인한다.
- 현재 패키지는 자동 노출·초점/화이트밸런스를 강제하지 않는다. 어두운 조명이나 VirtualBox USB 전달 성능 때문에 실제 FPS가 낮을 수 있다.

단위 검증: `PYTHONPATH=src/kitting_webcam python3 -m pytest src/kitting_webcam/test -q`.

검증 기록 (2026-11-25, Codex): C922 MJPG 협상 640×360·10fps, ROS Image/JPEG 크기 640×360 확인. GUI에서 MJPEG 영상과 수신 배지를 확인했다. VirtualBox 환경의 짧은 ROS 구독 측정은 약 2fps였으며, 설정된 10fps는 실제 달성률 보장이 아닌 상한이다.
