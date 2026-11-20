# makingrobot_main_project_03
MakingRobot팀의 Fairino FR5 매니퓰레이터 프로젝트 진행에 사용되는 저장소입니다.

## 프로젝트: FR5 선물 세트 키팅 로봇

운영자가 화면에서 선물 세트를 고르면 FR5가 손목 D435로 보관 테이블의 블록을 찾아 집고, 트레이형 상자의 맞는 구멍에 끼운 뒤 검사·복구·기록한다.

- 기간: 2026-11-18 ~ 2026-12-03 (기능 동결 12-02)
- 팀: MakingRobot 4명

## 팀

| 파트 | 담당 | 역할 |
|---|---|---|
| A | 문강호 | 비전 |
| B | 임현진 | 모션 |
| C | 박준영 | 작업 흐름·복구 |
| D | 박봉현 | 화면·데이터, 고정 웹캠 |

## 기술

- Ubuntu 22.04, ROS 2 Humble, Python 3.10
- FAIRINO FR5 + Command Server (`ros2_cmd_server`)
- RealSense D435 (손목 카메라)
- MoveIt 2: 시뮬레이션과 도달·충돌 확인에만 쓴다

## 시스템 구조

🟢 확정 · 🟡 제안 · 🔴 미정

```mermaid
flowchart TB
    classDef pa fill:#E0F2EF,stroke:#0F766E,color:#1F2937
    classDef pb fill:#FDEBDD,stroke:#C2410C,color:#1F2937
    classDef pc fill:#E3EBFD,stroke:#1D4ED8,color:#1F2937
    classDef pd fill:#F1E5FB,stroke:#7E22CE,color:#1F2937
    classDef pw fill:#ECEDEF,stroke:#4B5563,color:#1F2937
    classDef px fill:#F5F7FA,stroke:#6B7280,color:#1F2937
    classDef stop fill:#FBEBEB,stroke:#C62828,color:#7F1D1D

    subgraph UI["화면 · 브라우저"]
        estop["E-STOP 버튼 🟢<br/>모든 화면 같은 자리"]
        browser["주문 · 작업 현황 · 재고<br/>기록 탭 · 버튼 창<br/>재고 위험 팝업"]
    end

    subgraph PD["D · kitting_dashboard"]
        dash["kitting_dashboard<br/>FastAPI + rclpy 🟡"]
        vid["web_video_server<br/>D435 · 웹캠 영상"]
    end

    subgraph PC["C · kitting_task_manager"]
        tm["kitting_task_manager<br/>주문 검사 · 순서 계획<br/>행동 트리 · 재시도 판단<br/>재고 표 · 보고서"]
    end

    subgraph PA["A · kitting_vision"]
        vis["kitting_vision<br/>서비스 5종<br/>Hand-Eye 정적 TF"]
    end

    subgraph PB["B · kitting_motion"]
        mot["kitting_motion<br/>액션 3 · 서비스 4<br/>로봇 명령은 여기서만"]
    end

    subgraph PW["W · 담당 D"]
        web["kitting_webcam<br/>웹캠 영상 발행<br/>이송 중 확인은 🔴 미정"]
    end

    subgraph PR["D · 기록"]
        rec["kitting_recorder<br/>기록은 이 노드만"]
        db[("kitting.db<br/>보고서 JSON · CSV")]
    end

    subgraph EXT["공식 패키지 · 장치"]
        rs["realsense2_camera<br/>D435 손목 카메라"]
        cmd["ros2_cmd_server<br/>FR5 + PGEA-100-40"]
        mg["move_group<br/>IK · 충돌 확인만"]
        usb["USB 웹캠 C920 🟢"]
    end

    subgraph COM["공통 패키지"]
        itf["kitting_interfaces<br/>msg 14 · srv 11 · action 3"]
        bring["kitting_bringup<br/>mode:=real · fake<br/>config YAML 7개"]
        fake["kitting_fake<br/>가짜 노드 · 오류 주입"]
    end

    browser <-->|"HTTP · WebSocket :8000"| dash
    estop ==>|"화면 E-STOP"| dash
    browser <-.->|"MJPEG :8080"| vid
    dash <-->|"srv 주문 · 버튼 · 재고파악<br/>topic 상태 · 안내 · 보고서"| tm
    tm <-->|"srv 5종"| vis
    tm <-->|"action 3 · srv 3<br/>/robot/status 10 Hz"| mot
    dash ==>|"/motion/emergency_stop<br/>C를 거치지 않음"| mot
    tm -->|"보고서 · 이벤트 · 재고"| rec
    rec -->|"쓰기"| db
    dash -.->|"읽기 전용"| db
    tm -.->|"check_held_block"| web
    vis ---|"컬러 · 깊이 구독"| rs
    mot <-->|"명령 · 상태"| cmd
    mot -->|"/joint_states"| mg
    web --- usb
    rs ~~~ itf
    cmd ~~~ bring
    mg ~~~ fake

    class browser,dash,rec,db,vid pd
    class estop stop
    class tm pc
    class vis pa
    class mot pb
    class web,usb pw
    class rs,cmd,mg,itf,bring,fake px
    style UI fill:transparent,stroke:#7E22CE
    style PD fill:transparent,stroke:#7E22CE
    style PR fill:transparent,stroke:#7E22CE
    style PC fill:transparent,stroke:#1D4ED8
    style PA fill:transparent,stroke:#0F766E
    style PB fill:transparent,stroke:#C2410C
    style PW fill:transparent,stroke:#4B5563
    style EXT fill:transparent,stroke:#9CA3AF
    style COM fill:transparent,stroke:#9CA3AF
    linkStyle 1,6 stroke:#C62828,stroke-width:3px
```

## 패키지 구성
![패키지 구성도](/docs/visuals/MakingRobot_261119_3_structure.png)
![주문 흐름도](/docs/visuals/MakingRobot_261119_3_flowchart.png)

저장소 루트가 곧 colcon 워크스페이스이고, 패키지는 `src/` 아래에 둔다.

| 패키지 | 내용 | 담당 | 지금 상태 |
|---|---|---|---|
| `kitting_interfaces` | msg 14 · srv 11 · action 3 (D07) | C 작성, 전원 검토 | 정의 완료 |
| `kitting_bringup` | `launch/kitting.launch.py`, `config/*.yaml` 8개 | 공동 (yaml은 파일별 관리 파트) | 키와 기본값 있음, 실측값은 `null` |
| `kitting_vision` | 비전 노드, Hand-Eye TF (D08) | A | 명세대로 구현, 실물 확인 전 |
| `kitting_motion` | 모션 노드, 로봇 상태 (D09) | B | 명세대로 구현, 실물 확인 전 |
| `kitting_webcam` | 고정 웹캠 노드 | W (D 담당) | 명세대로 구현, 실물 확인 전 |
| `kitting_dashboard` | 대시보드 서버와 화면, recorder (D11, D10 8절) | D | 명세대로 구현, 실물 확인 전 |
| `kitting_task_manager` | 작업 흐름 노드와 행동 트리 (D10) | C | 명세대로 구현, 가짜 모드 실행 확인 전 |
| `kitting_fake` | 가짜 노드 4개, 시나리오와 오류 주입 | C | 명세대로 구현, 가짜 모드 실행 확인 전 |

- "명세대로 구현"은 실물에서 재거나 확인해야 하는 부분만 남겼다는 뜻이다. 남긴 곳은
  yaml의 `null`과 `[실측 필요]`, 코드의 `TODO(담당)`으로 찾는다:
  `grep -rn "실측 필요\|TODO(" src/`
- `colcon build`와 `colcon test`(판단 로직 단위 시험)는 통과했다.
- 가짜 모드(`mode:=fake`)에서 확인한 것: 시작 절차, 정상 주문 한 건, 자동 재시도(P5),
  낙하(T3)로 정지하고 버튼 창이 열리는 것.
- **아직 확인하지 않은 것**: 버튼을 누른 뒤의 동작, 보충 대기, 화면 E-STOP, 대시보드 화면 조작,
  실물 노드(vision, motion, webcam) 실행.
- 각 파트는 develop에서 작업 브랜치를 만들어 자기 패키지와 자기 yaml을 고친다.
  공용 파일(인터페이스, launch, 다른 파트의 yaml)을 고칠 때는 4명에게 알린다.
- 판단 로직 단위 시험은 ROS 없이 돌아간다: `cd src/<패키지> && python3 -m pytest -q`

## 빠른 시작

Ubuntu 22.04 + ROS 2 Humble 기준이다. 저장소 루트에서 실행한다.

```bash
# 한 번만: 의존성 설치 (cv_bridge, fastapi 등 package.xml에 적힌 것)
rosdep install --from-paths src --ignore-src -r -y

source /opt/ros/humble/setup.bash
colcon build --symlink-install
source install/setup.bash
ros2 launch kitting_bringup kitting.launch.py mode:=fake
```

다른 터미널에서 상태를 보고 주문을 넣는다 (BASIC 예).

```bash
ros2 topic echo /task/state
ros2 service call /order/submit kitting_interfaces/srv/SubmitOrder "{box_type: BASIC, items: [
  {hole_index: 0, item_code: 2x2_blue},   {hole_index: 1, item_code: 1x1_yellow},
  {hole_index: 2, item_code: 1x1_purple}, {hole_index: 3, item_code: 1x2_yellow},
  {hole_index: 4, item_code: 1x1_orange}, {hole_index: 5, item_code: 1x1_yellow},
  {hole_index: 6, item_code: 1x2_orange}, {hole_index: 7, item_code: 1x1_purple},
  {hole_index: 8, item_code: 1x1_orange}]}"
```

오류 주입과 실행 조합은 [kitting.launch.py](src/kitting_bringup/launch/kitting.launch.py) 머리말에 있다.

인터페이스 확인: `ros2 interface list | grep kitting_interfaces`

## 처음 clone한 뒤

Git 훅을 켜기 위해 한 번만 실행한다.

```bash
bash scripts/setup-git-hooks.sh
```

## 문서와 규칙

- 팀 공식 문서: [docs/](docs/) 폴더
- 브랜치 · PR 규칙: [COMMIT_RULES.md](COMMIT_RULES.md)
- 명명 · 코드 규칙: [CONVENTIONS.md](CONVENTIONS.md)
