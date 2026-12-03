# FR5 대시보드

현재 기능은 기존 HTML 화면 제공, FR5 URDF/메시 표시, `/joint_states` 읽기 전용 구독과 WebSocket 전달이다. 주문 전송·재고 수신·E-stop은 아직 연결하지 않았다. 관절 토픽을 받는다는 사실만으로 실제 로봇의 통신 상태를 판단하지 않는다. 시뮬레이터가 같은 토픽을 발행할 수도 있다.

## 간편 실행

저장소 루트에서 `bash src/kitting_dashboard/run_dashboard.sh`를 실행한다. 처음에는 `.venv-dashboard` 생성과 pip 의존성 설치가 필요하므로 인터넷을 사용한다. 이후에는 내려받은 로컬 코드로 실행한다. 포트/바인딩은 `--port`, `--host`로 지정할 수 있다.

## Ubuntu 22.04 / ROS 2 Humble에서 실행

저장소 루트에서 실행한다. Python 가상환경은 ROS Python 모듈을 읽을 수 있도록 system-site-packages로 만든다.

```bash
source /opt/ros/humble/setup.bash
python3 -m venv --system-site-packages .venv-dashboard
source .venv-dashboard/bin/activate
python -m pip install -r src/kitting_dashboard/requirements.txt
PYTHONPATH="$PWD/src/kitting_dashboard:$PYTHONPATH" python -m kitting_dashboard.server
```

브라우저에서 `http://127.0.0.1:8000/camera.html`을 연다. `file://`로 열면 모델/서버 연결이 작동하지 않는다. Ctrl+C로 종료한다. 기본 bind는 로컬 127.0.0.1이다. 다른 PC에서 접속할 때만 `--host 0.0.0.0`을 지정한다.

## ROS 패키지 설치

웹 Python 의존성이 설치된 환경에서 저장소 루트의 `colcon build --packages-select kitting_dashboard`를 실행한다. 빌드 및 실행 시 같은 Python 환경을 사용한다.

```bash
source install/setup.bash
ros2 run kitting_dashboard dashboard
# 또는
ros2 launch kitting_dashboard dashboard.launch.py
```

공용 원본 설정은 `src/kitting_bringup/config/dashboard.yaml`이다. 현재 bringup 패키지 자체는 아직 없으므로 colcon 설치 시 dashboard share/config로 복사한다. 설치 후 변경했다면 다시 빌드하거나 `--config /절대경로/dashboard.yaml`을 지정한다. 토픽 이름, 예상 관절 이름, 데이터 만료 시간(s), 송신 빈도(Hz), 모델 경로를 여기서 조절한다.

## 실제 로봇 연결

로봇 IP는 B 담당 모션 노드에서 설정한다. 이 서버는 Command Server에 연결하지 않는다. 모션 노드와 같은 ROS_DOMAIN_ID 및 통신 가능한 ROS 네트워크에서 실행한다. `/joint_states`의 `name`은 URDF의 j1~j6와 일치해야 하며 `position`은 rad이다. 다른 관절 이름이면 실제 모션 노드/모델과 합의하여 설정을 변경한다. 단위는 서버에서 추측하지 않는다.

UI의 ‘관절 데이터 수신 중’은 토픽 수신을 의미한다. 실제 하드웨어 상태 표시는 추후 `/robot/status` 연결이 필요하다. 관절 데이터가 만료되면 마지막 자세를 유지하고 수신 끊김을 표시한다. ROS가 없어도 HTTP와 모델 표시는 유지된다. 리얼센스·웹캠 표시와 명령 기능은 이 변경 범위 밖이다.

## record 페이지 (작업 기록, 12-03 추가)

`http://127.0.0.1:8000/record.html`은 kitting_recorder가 쌓은 SQLite 기록(`kitting.db`)을 읽어 보여 준다. 서버는 읽기만 하고 DB에 쓰지 않는다.

- 위: 주문 수, 성공률(완료 주문 비율), 평균 소요 시간(사이클 시간), 자동 복구율(1xx 재시도가 있던 구멍 중 관리자 버튼 없이 완료한 비율)
- 왼쪽: 주문 목록 (최근 주문부터, 5초마다 다시 읽음)과 모든 주문의 최근 경고·정지 20건
- 오른쪽: 고른 주문의 보고서 내려받기(JSON, CSV), 구멍별 결과, 저장한 영상(실패·06 검사·구멍 완료 순간), 시도 기록, 경고·정지 이벤트

| 주소 | 내용 |
|---|---|
| `GET /api/records?limit=100` | 주문 목록과 요약 |
| `GET /api/records/{order_id}` | 주문 하나의 상세 |
| `GET /api/record-images/{path}` | 저장한 영상 파일 (기록 폴더의 `images/` 안 `.jpg`만) |
| `GET /api/record-reports/{path}` | 주문 보고서 내려받기 (기록 폴더의 `reports/` 안 `.json`, `.csv`만) |

기록 폴더는 환경 변수 `KITTING_RECORD_DIR` → `dashboard.yaml`의 `record_data_dir` → `~/kitting_data` 순서로 정한다. `kitting.launch.py`로 띄우면 `recorder_data_dir` 값이 `dashboard.launch.py`의 `record_data_dir`을 거쳐 `KITTING_RECORD_DIR`로 들어오므로 recorder와 같은 폴더를 읽는다. DB가 아직 없으면 표에 그 이유를 보여 준다.

## 로봇 없이 수신 확인

아래는 실제 로봇을 제어하지 않는 시험 토픽이다. 실제 시스템이 가동 중인 도메인에 함께 발행하지 말고 별도 ROS_DOMAIN_ID에서 서버와 함께 실행한다.

```bash
ROS_DOMAIN_ID=77 PYTHONPATH="$PWD/src/kitting_dashboard:$PYTHONPATH" python -m kitting_dashboard.server
# 별도 터미널에서 ROS 환경을 불러온 뒤 실행한다.
ROS_DOMAIN_ID=77 ros2 topic pub -r 10 /joint_states sensor_msgs/msg/JointState \
  '{name: [j1, j2, j3, j4, j5, j6], position: [0.3, -0.4, 0.6, 0.0, 0.2, 0.0]}'
```

발행을 종료하면 설정된 2초 후 수신 끊김으로 바뀌어야 한다. 재발행하면 자동 복구한다.

## 프런트엔드 재빌드 및 검증

브라우저 런타임은 로컬 번들만 읽는다. npm은 수정 후 재빌드할 때만 필요하다.

```bash
cd src/kitting_dashboard
npm ci
npm run build
python -m pytest test -q
```

pytest 실행 시 `PYTHONPATH`에 이 패키지 폴더가 필요하고 검증용 `pytest`, `httpx`가 필요하다. 공급된 모델은 수업 폴더에서 복사한 자료다. 원본 로봇 자산의 배포 조건은 별도로 확인해야 한다. Three.js와 URDFLoader 라이선스는 `static/vendor/`에 포함한다.

WebGL 생성이 실패하면 SVG 호환 모드로 같은 모델을 표시한다. 호환 모드는 CPU 렌더링으로 최대 약 10fps를 목표로 하며 고속 표시에는 WebGL 가능한 브라우저를 권장한다.
