# feature/bong/ui 변경 기록 (develop 대비)

작성: 박봉현 (D) · 2026-12-01
범위: `feature/bong/ui` 브랜치에서 develop 과 달라진 것. AI(Claude)와 함께 작업한 내용 포함.
기준: develop `07e711c` (Merge feature/hj/motion-package). README 는 develop 과 같음(변경 없음).

> 확인 필요: 일부는 아직 커밋하지 않은 작업이다. 커밋 전에 `git status` 로 파일 목록을 맞춰 본다.

---

## 1. 한눈에 보기

| 패키지 | 무엇이 바뀌었나 |
|---|---|
| kitting_motion | Pick·Place 구현(좌표 방식 + 고정 자세 방식), MoveL 명령 버그 수정, 실행 명령 `pick_place` 추가 |
| kitting_bringup (config) | cell.yaml 실측값·고정 자세 추가, gripper.yaml 키 1개 추가, dashboard.yaml RealSense 키 추가 |
| kitting_dashboard | 주문 → task manager 연동, D435 화면, 로그 패널 디자인, 수동 운전 패널(디자인만), Basic 세트 선택 막기 |

실기 확인: 고정 자세 위 자세(GoPose `SLOT_ABOVE_S1`, `HOLE_ABOVE_0`) 이동과 S→T 회전 경로 확인 완료.
Pick·Place 전체 동작은 MoveL 버그 수정 뒤 재시험 중.

---

## 2. kitting_motion

### 2.1 Pick·Place 구현 (D09 5.3·5.4)
- **motions.py**
  - `MotionLimits` 에 직선 이동 도착 기준(`arrive_tol_mm`, `arrive_tol_rot_deg`) 추가
  - 첫 실제 이동 전에 `SetSpeed(speed_scale_percent)` 한 번 전송 (`_ensure_speed_scale`)
  - `current_tcp()`, `move_linear()` (CARTPoint + MoveL + 도착 확인 + 정지 처리) 추가
  - 좌표 방식 Pick·Place 계산: `load_pick_place_config`, `plan_pick`, `plan_place`, `pick_result_code` 등
    (처음엔 `pick_place.py` 로 만들었다가 D09 2.2 모듈 구성에 맞춰 motions.py 로 옮기고 파일 삭제)
- **pose_conv.py**: `wrap_deg`, `choose_yaw`, `down_pose` 추가 (yaw 선택은 D09 2.2 대로 pose_conv 에 둠)
- **node.py**
  - boxes.yaml 읽기, Pick·Place 설정 누락 경고
  - `/motion/pick`, `/motion/place` 실행부 구현 (`_execute_pick`, `_execute_place`)
  - 공통: 그리퍼 첫 활성화(`ActGripper`), 단계별 피드백, 예외 → 결과 코드(208·206·207·209·210) 변환
  - 안전: top_pose / target_pose 가 비어 있으면 (0, 0, 0) 으로 가지 않고 208 로 거부

### 2.2 고정 자세 Pick·Place (카메라 없이 시연용, 문서 밖 추가)
팀원 측정표(pick_and_place.xlsx, Tool 0)의 위 자세 관절값 + 집기·놓기 점을 쓴다.
- 부르는 법은 D07 인터페이스 그대로: `Pick(SOURCE_SLOT, slot_id)`, `Place(TARGET_HOLE, hole_index)` 를
  **pose 를 비워서** 보내면 고정 자세로 간다. pose 를 주면 기존 좌표 방식 (비전 연동 시 그대로 사용).
- 순서
  - Pick: 그리퍼 열기 → MoveJ `SLOT_ABOVE_<id>` → MoveL 하강(20 % → 끝 15 mm 5 %) → 닫기 → 수직 상승 → 간격 판정(0 / 103 / 104)
  - Place: MoveJ `HOLE_ABOVE_<n>` → 구멍 위 간격 확인(빈손이면 203, 내려가지 않음) → 수직 하강 → **그리퍼 75 % 로 조금 열기** → 수직 상승 → **위 자세에서 완전히 열기**
- 위 자세와 점의 x, y 가 5 mm 넘게 다르거나 점이 더 높으면 거부 (`plan_vertical`)
- 시작 로그에 고정 자세 가능 자리·구멍 목록 출력
- 추가 함수(motions.py): `normalize_slot_id`, `slot_taught_names`, `hole_taught_names`, `load_taught_points`,
  `require_taught_speeds`, `plan_vertical`

### 2.3 실행 명령 `pick_place` (새 파일 `pick_place_cli.py`, setup.py 등록)
```bash
ros2 run kitting_motion pick_place --slot S1 --hole T7   # 집어서 놓기
ros2 run kitting_motion pick_place --slot S1             # 집기만
ros2 run kitting_motion pick_place --hole 8              # 놓기만 (hole_index 8 = T7)
```
- 로봇을 직접 움직이지 않고 motion_node 에 액션 요청만 보낸다 (D06 10.1 명령은 한 곳에서만)
- `--hole` 은 hole_index(0부터) 또는 팀원 번호 T1~T9 (T 번호는 `TEAM_T_TO_HOLE` 로 hole_index 로 바꿈. T7 → 8), `--item` 생략 시 products.yaml 에서 찾음
- Pick 결과가 0 이 아니면 Place 를 보내지 않음, Ctrl+C 는 취소

### 2.4 버그 수정: MoveL 에서 cmd 서버가 죽던 문제
- 증상: MoveL 직후 cmd 서버 `Segmentation fault`, motion_node 는 "응답 시간 초과"
- 원인: `fairino_hardware_v3_9_7/src/command_server.cpp` 의 MoveL 은 speed 다음 **tool, user 를 끝 검사 없이 읽는다**.
  `MoveL(CART1,20)` (FAIRINO 온라인 문서 형식) 로 보내면 서버가 죽는다.
- 수정: **robot_io.py** `build_movel_point` 가 `MoveL(CART1,20,0,0)` 처럼 tool, user 를 같이 보냄 (MoveJ 와 같은 형식)

### 2.5 그 밖
- **reach.py**: IK 실패 시 원인 로그(error_code, 목표 좌표, seed) 추가
- **tests**
  - `test_pick_place.py`: 좌표 방식 계산 시험
  - `test_taught_pick_place.py` (새 파일): 수직 하강 순서, 손목 방향 유지, 어긋남 거부, 실제 cell.yaml 짝 검사, CLI 인자
- **rt13.py**: develop 에는 있고 이 브랜치에는 없음. merge 때 develop 쪽을 살린다
  (단, `euler_check.py` 가 저장소에 없어 `test_rt13` 은 실패 — 담당자 확인 필요)

---

## 3. kitting_bringup/config

### cell.yaml
| 키 | 변경 | 비고 |
|---|---|---|
| `robot.joint_limits_deg` | 바깥 대괄호 누락 수정 | YAML 파싱 오류로 task_manager 가 죽던 원인 |
| `robot.tool_num` | 1 → 0 | 강사님 확인. 고정 좌표는 Tool 0 으로 잰 값과 일치 |
| `robot.cmd_timeout_s` | 2.0 (2.0 → 20.0 → 2.0) | 시간 초과 원인이 MoveL 버그였으므로 원래 값으로 |
| `heights.safe_height_m` | "24 ~ 30" → 0.25 | 위 자세 최저 264 mm 아래, 놓는 자세 최고 174 mm 위 (Tool 0) |
| `poses_deg` | `SLOT_ABOVE_S1~S9`, `HOLE_ABOVE_0~8` 추가 | 이름은 `SLOT_VIEW_<slot_id>` 규칙, hole_index 0부터 (D07) |
| `taught_points_mm` (새 칸) | `SLOT_PICK_S1~S9`, `HOLE_PLACE_0~8` [x, y, z] mm | 문서에 없는 칸(시연용). HOLE_PLACE_3(T4) x 오타 -184.741 → -187.742 수정 (순기구학으로 확인) |
| `slots.S1~S9.center_xy_m` | null → 측정표 x, y | floor_z_m, yaw_deg, camera_side 는 아직 null |

모든 변경 줄 위에 `[이력]` 주석을 남김.

### gripper.yaml (B 담당 파일, 새 키 → 팀 공지 필요)
- `release_partial_percent: 75` 추가: 고정 자세 Place 에서 놓는 점에서 조금만 열 위치(약 31.6 mm).
  null 이면 예전처럼 바로 다 연다.

### dashboard.yaml
- `realsense_color_topic`, `realsense_info_topic`, `realsense_debug_topic`, `realsense_timeout_s`, `realsense_jpeg_quality` 추가

### kitting.launch.py
- 수정했다가 요청으로 **원래대로 되돌림** (변경 없음). real 모드에 cmd_server·motion_node·move_group·robot_state_publisher 는 아직 없음 (TODO(B))

---

## 4. kitting_dashboard

| 파일 | 변경 |
|---|---|
| `kitting_dashboard/task_link.py` (새 파일) | 주문 → OrderItem 변환, TaskStore, task manager 메시지 → dict |
| `ros_bridge.py` | task manager 토픽 구독(QoS), `/order/submit`·`/operator/command` 클라이언트, D435 CameraInfo 구독 |
| `server.py` | `/api/orders`, `/api/operator-command`, `/api/task`, `/api/order-config`, `/api/realsense-config`, health.realsense, same-origin 검사 |
| `webcam_state.py` | `CameraInfoState` 추가 (D435 연결 판단) |
| `launch/dashboard.launch.py` | run_dashboard.sh 실행, `use_venv` 인자 |
| `run_dashboard.sh` | `install/setup.bash` source, 의존성 import 검사 |
| `static/index.html`, `js/order.js` | "선택 완료" → `/api/orders` 로 주문 전송. **Basic 세트 선택 막음** (모양 그대로, 선택만 안 됨) |
| `static/camera.html`, `js/realsense.js` (새 파일) | D435 컬러·디버그 영상 패널 (web_video_server MJPEG) |
| `js/task_status.js`, `js/task_log.js` (새 파일) | 작업 상태·로그 표시, main·camera 화면 로그 패널 통일 디자인 |
| `static/css/style.css` | 로그 패널, 수동 운전 패널(디자인만, 동작 없음), 막힌 세트 스타일 |
| `test/test_task_link.py` (새 파일) | 주문 변환 시험 (fastapi 필요) |

원칙(D06/D11): 대시보드는 로봇을 직접 움직이지 않고 task manager 에만 요청한다. E-STOP 만 `/motion/emergency_stop` 직접 호출.

---

## 5. 실행 순서 (실물)

모든 터미널에서 먼저:
```bash
source /opt/ros/humble/setup.bash
source ~/fairino_course/ros2_ws/install/setup.bash      # fairino_msgs, cmd 서버
source ~/robot_ws/makingrobot_main_project_03/install/setup.bash
cd ~/robot_ws/makingrobot_main_project_03
```
1. `ros2 run fairino_hardware_v3_9_7 ros2_cmd_server`
2. `ros2 run kitting_motion motion_node --ros-args -p dry_run:=false` (처음엔 `true` 로 로그 확인)
3. `bash ./src/kitting_dashboard/run_dashboard.sh` → http://127.0.0.1:8000
4. `ros2 run web_video_server web_video_server --ros-args --params-file src/kitting_bringup/config/webcam.yaml`
5. `ros2 launch kitting_webcam webcam.launch.py config:=$PWD/src/kitting_bringup/config/webcam.yaml start_video_server:=false`
6. `ros2 launch realsense2_camera rs_launch.py rgb_camera.color_profile:=640x480x15`
7. `ros2 run kitting_motion pick_place --slot S1 --hole T7`

S → T 대응: 2x2(S4·S9) → T1·T2 / 1x2(S5·S6·S7·S8) → T3~T6 / 1x1(S1·S2·S3) → T7~T9 (프리미엄 구성, 12-02). T 번호와 hole_index 는 다르다: T1→1, T2→0, T3→3, T4→2, T5→5, T6→4, T7→8, T8→7, T9→6

---

## 6. 알아둘 점 · 남은 일

- MoveL 실행 중에는 cmd 서버가 다른 명령을 늦게 받을 수 있다. 이동 중 정지는 펜던트·물리 E-Stop 을 우선 쓴다.
- 고정 자세 값은 Tool 0 기준. Tool 1 로 바꾸면 safe_height_m 과 점들을 다시 잰다.
- RT-13 결과: 회전 순서 Rz·Ry·Rx 확인, 위치는 URDF 와 약 99 mm 고정 오차 → MoveIt·비전 좌표 연동 전에 해결 필요.
- 팀원 시험 파일(`test_motions`, `test_rt13`, `test_cell_config`, `test_demo_origin_places`)이 저장소에 없는 모듈을 불러 실패 (이번 변경과 무관).
- task manager 연동(주문 → 고정 자세 Pick·Place 호출), 비전용 slots 나머지 값·관찰 자세 측정은 다음 단계.
