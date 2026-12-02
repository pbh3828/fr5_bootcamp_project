# makingrobot_main_project_03
MakingRobot팀의 Fairino FR5 매니퓰레이터 프로젝트 진행에 사용되는 저장소입니다.

## 프로젝트: 무인 선물 세트 키팅 로봇

사람이 상주하지 않는 작업 공간에서, 운영자가 화면에서 선물 세트를 고르면 FR5가 주문한 빈 상자를 상자 대기 자리에서 꺼내 지그에 놓고, 손목 D435로 보관 테이블의 블록을 찾아 집어 상자의 맞는 구멍에 떨어뜨려 넣은 뒤 검사·복구·기록한다.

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

## 목차

🟢 확정 · 🟡 제안 · 🔴 미정

1. [일정과 마일스톤](#1-일정과-마일스톤)
2. [시스템 아키텍처](#2-시스템-아키텍처)
3. [주문 1건 처리 흐름](#3-주문-1건-처리-흐름)
4. [셀 상태](#4-셀-상태)
5. [화면 E-STOP과 정지 해제](#5-화면-e-stop과-정지-해제)
6. [공통 규칙](#6-공통-규칙)
7. [설계 문서](#7-설계-문서)
8. [파트 담당에게 넘긴 것](#8-파트-담당에게-넘긴-것)
9. [실행 순서](#9-실행-순서)

## 1. 일정과 마일스톤

착수 11/18, 기능 동결 12/2, 발표·마감 12/3 (🟢 11/18 확정). 마일스톤 날짜는 🟢 확정이며 M1·M2는 11/23에 바꿨습니다 (M1 11/19 → 11/23, M2 11/23 → 11/24). 완료 기준은 M2만 🟢 11/23 확정이고 나머지는 🟡 제안입니다 (D01 6절, D03 8.2, D04).

```mermaid
gantt
    title MakingRobot 일정 (2026)
    dateFormat YYYY-MM-DD
    axisFormat %m/%d
    todayMarker stroke-width:3px,stroke:#C62828
    section 마일스톤
    M0 기반                 :milestone, m0, 2026-11-18, 0d
    M1 Hand-Eye             :milestone, m1, 2026-11-23, 0d
    M2 단일 품목            :milestone, m2, 2026-11-24, 0d
    M3 주문 1건             :milestone, m3, 2026-11-25, 0d
    M4 검사·복구·기록       :milestone, m4, 2026-11-27, 0d
    M5 시연 준비            :milestone, m5, 2026-12-01, 0d
    section 개발
    구현과 시험             :dev, 2026-11-18, 2026-12-02
    기능 동결               :milestone, ff, 2026-12-02, 0d
    section 발표
    발표·마감               :milestone, pr, 2026-12-03, 0d
```

| 마일스톤 | 목표일 | 완료 기준 |
|---|---|---|
| M0 기반 | 11/18 | 🟡 그리퍼 열기·닫기 10회 연속 오판정 없음, % ↔ mm 표 실측, Tool(TCP) 등록 |
| M1 Hand-Eye | 11/23 | 🟡 작업대 마커 위 50 mm로 TCP를 보냈을 때 오차 3 mm 이내 |
| M2 단일 품목 | 11/24 | 🟢 한 자리에서 1개 집어 지그 상자 구멍에 끼우기, 로봇 속도 10%에서 5회 중 5회 (11/23 확정) |
| M3 주문 1건 | 11/25 | 🟡 UI 주문부터 상자 꺼내기와 상자 완성까지 (01~05) |
| M4 검사·복구·기록 | 11/27 | 🟡 06~08, 보충 요청, 틀린 품목 회수 |
| M5 시연 준비 | 12/1 | 🟡 연속 주문, 오류 약 20회 주입해 자동 복구율 측정 |

## 2. 시스템 아키텍처

파트마다 패키지 하나를 맡고, C(kitting_task_manager)가 흐름을 지휘합니다. 화면(D)은 C하고만 주고받으며, **화면 E-STOP 하나만 B를 바로 부릅니다** (🟢 11/19 확정, 빨간 굵은 선). 화면 서버는 FastAPI 안에 rclpy 노드를 둔 안 2입니다 (🟢 11/23).

### 2.1 시스템 설계도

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
        dash["kitting_dashboard<br/>FastAPI + rclpy 🟢"]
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
        web["kitting_webcam<br/>웹캠 영상 발행<br/>이송 확인 M3까지 끔 🟢"]
    end

    subgraph PR["D · 기록"]
        rec["kitting_recorder<br/>기록은 이 노드만"]
        db[("kitting.db<br/>보고서 JSON · CSV")]
    end

    subgraph EXT["공식 패키지 · 장치"]
        rs["realsense2_camera<br/>D435 손목 카메라"]
        cmd["ros2_cmd_server<br/>FR5 + PGEA-100-40"]
        mg["move_group<br/>IK · 충돌 확인만"]
        usb["USB 웹캠 C922 🟢"]
    end

    subgraph COM["공통 패키지"]
        itf["kitting_interfaces<br/>msg 14 · srv 11 · action 3"]
        bring["kitting_bringup<br/>mode:=real · fake<br/>config YAML 8개"]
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

### 2.2 패키지 구조 상세

![패키지 구성도](docs/visuals/MakingRobot_261124_structure.png)

### 2.3 책임자 및 담당 파트

| 파트 | 패키지 · 노드 | 담당 | 하는 일 |
|---|---|---|---|
| A 비전 | `kitting_vision` | 문강호 | 요청이 올 때만, 로봇이 멈춘 뒤 영상으로 블록·상자·재고 판정(전체 보기 → 자리 위 0.3 m 두 단계), 상자 마커와 2x2 구멍 수로 상자 종류 확인, Hand-Eye TF |
| B 모션 | `kitting_motion` | 임현진 | Command Server로 로봇·그리퍼 제어(블록 집기·넣기, 상자 꺼내기 `SOURCE_BOX`·`TARGET_JIG`), `/joint_states`·`/robot/status`, 단위 변환 |
| C 흐름·복구 | `kitting_task_manager`, `kitting_fake` | 박준영 | 주문 검사, 순서 계획, 행동 트리, 결과 코드 처리, 재고 표, 가짜 노드 |
| D 화면·데이터 | `kitting_dashboard`, `kitting_recorder` | 박봉현 | 화면 서버, 기록(SQLite·보고서), 통합, 고정 웹캠 |
| W 웹캠 | `kitting_webcam` | 박봉현 (D) 🟢 11/19 | 고정 웹캠 C922 Pro Stream(🟢 11/24) 영상 발행. 이송 중 든 블록 확인은 🟢 M3까지 끔(11/23 확정, 그동안 C가 건너뜀), 그 뒤 켤지는 V4로 정함. 🔴 위치 미정 |

## 3. 주문 1건 처리 흐름

정상 흐름(3.2)과 예외 처리(3.3)를 나눠 그렸습니다. 주문마다 05의 처음에 로봇이 상자 대기 자리(보관 테이블 위, 로봇 앞과 가까운 쪽, 7.2.1)에서 주문한 빈 상자를 꺼내 지그에 놓고, 상자 안 15 mm 마커(ID 10 BASIC, 11 PREMIUM)와 2x2 구멍 수로 종류를 확인합니다 (🟢 11/24). 완성 상자를 꺼내고 대기 자리에 빈 상자를 채우는 일은 사람이 합니다. 재고는 높은 곳의 전체 보기(`SHELF_VIEW_ALL`)로 먼저 보고, 집을 자리 위 0.3 m에서 다시 봅니다 (🟢 11/24 두 단계 보기). 블록은 자리 안에 펼쳐 두고, 겹친 곳은 깊이로 셉니다. 구멍 하나는 ⑥~⑪ 여섯 단계를 거치고, 구멍은 `hole_index` 순서(2x2 쪽 끝부터)로 채웁니다 (D02, D06 4절, D03 FR-307). 블록은 가이드 벽 윗면과 이웃 블록 윗면 중 높은 쪽보다 1~3 mm 위에서 놓아 떨어뜨립니다 (🟢 11/24). 구멍마다 진행 상태는 `TaskState.hole_status`로 화면에 보냅니다 (🟢 11/23).

### 3.1 전체 흐름

![주문 흐름도](docs/visuals/MakingRobot_261124_flowchart.png)

### 3.2 정상 흐름

```mermaid
flowchart TD
    classDef step fill:#F5F7FA,stroke:#6B7280,color:#1F2937
    classDef ok fill:#E8F5E9,stroke:#2E7D32,color:#1F2937
    classDef retry fill:#FDF3DC,stroke:#C27C0E,color:#1F2937
    classDef reject fill:#EEF1F5,stroke:#475569,color:#1F2937

    start(["시작 · 노드 연결"]) --> s00["00 자가 점검<br/>그리퍼 · 보정 (실패 211)"]
    s00 --> scan["시작 재고파악<br/>전체 보기 자세"]
    scan --> idle(["IDLE · 주문 대기"])
    idle -->|"/order/submit"| s01["01~03 주문 접수<br/>상자 · 구멍 · 품목 · 재고"]
    s01 -->|"걸림"| rej["4xx 요청 거부<br/>로봇은 안 움직임"]
    s01 -->|"통과 · order_id 발급"| s04["04 순서 계획<br/>PlanOrder · CheckReach<br/>순서는 hole_index"]

    subgraph BOX["05 상자 꺼내기"]
        b1["대기 자리 관찰<br/>LocateBox<br/>마커 · 2x2 구멍 수"] --> b2["상자 집기<br/>Pick(SOURCE_BOX)<br/>긴 벽 가운데"]
        b2 --> b3["지그에 놓기<br/>Place(TARGET_JIG)"]
        b3 --> b4["지그에서 확인<br/>LocateBox · 구멍 위치"]
    end

    subgraph HOLE["05 구멍마다 반복"]
        h6["⑥ 자리 관찰<br/>자리 위 0.3 m<br/>DetectBlock"] --> h7["⑦ 집기 (2x2는 손잡이)<br/>파지 확인 ①"]
        h7 --> h8["⑧ 자리 다시 보기<br/>집은 곳 개수 변화"]
        h8 --> h9["⑨ 이송<br/>파지 확인 ②"]
        h9 --> h10["⑩ 떨어뜨려 넣기<br/>벽·이웃 위 1~3 mm<br/>파지 확인 ③"]
        h10 --> h11["⑪ 끼운 직후 확인<br/>InspectBox"]
        h11 -->|"빈 구멍 · 떨어진 블록"| h12["다시 끼우기 🟢<br/>Pick(SOURCE_POSE)<br/>같은 구멍 · 시도 +1<br/>끼운 뒤 다시 확인"]
    end

    s04 --> b1
    b4 --> ov["전체 보기<br/>재고 갱신 · 주문마다"]
    ov --> h6
    h11 -->|"채워짐"| more{"남은 구멍?"}
    h12 --> more
    more -->|"예 · 다음 구멍"| h6
    more -->|"아니오"| s06["06 완성 상자 검사<br/>최대 3번"]
    s06 -->|"고칠 구멍"| s07["07 복구<br/>NG 트레이 · 다시 집어 넣기<br/>구멍마다 1번 🟢"]
    s07 --> s06
    s06 -->|"모두 합격"| s08["08 보고서 · HOME<br/>DONE"]
    s08 --> next(["IDLE · 다음 주문"])
    rej --> back(["IDLE로 돌아감"])

    class start,idle,s00,scan,s01,s04,b1,b2,b3,b4,ov,h6,h7,h8,h9,h10,h11,s06,next,back step
    class h12 retry
    class more step
    class s08 ok
    class s07 retry
    class rej reject
    style HOLE fill:transparent,stroke:#1D4ED8
    style BOX fill:transparent,stroke:#C2410C
```

### 3.3 예외 처리

결과 코드의 백의 자리로 처리가 갈립니다: 🟢 1xx 재시도 · 2xx 즉시 정지 · 3xx 보충 대기 · 4xx 요청 거부 (D06 5절, D07 3절). 관리자 화면에는 그 상황에서 쓸 수 있는 버튼만, 한 창에 최대 4개 나옵니다 (🟢 11/23, D11 6절). 실패 창은 재시도 · 다음으로 건너뛰기 · 확인 후 계속 · 주문 중단, 보충 창은 보충 완료 · 주문 중단입니다. 시스템 오류 사례 번호는 자리 이름 S1~S9와 겹치지 않게 X1~X4로 씁니다 (🟢 11/23). 상자 꺼내기 실패(K1 상자·마커 없음, K2 마커와 2x2 구멍 수 다름, K3 잡기·놓기 실패)는 재시도 없이 204로 멈춥니다 (🟡 제안, D02·D10).

```mermaid
flowchart TD
    classDef step fill:#F5F7FA,stroke:#6B7280,color:#1F2937
    classDef stop fill:#FBEBEB,stroke:#C62828,color:#7F1D1D
    classDef wait fill:#E2F0F8,stroke:#1B78A8,color:#1F2937
    classDef reject fill:#EEF1F5,stroke:#475569,color:#1F2937
    classDef ok fill:#E8F5E9,stroke:#2E7D32,color:#1F2937

    fail["단계 실패<br/>결과 코드 하나로 판단"] --> cls{"백의 자리"}
    cls -->|"1xx"| left{"이 구멍<br/>시도 남음?"}
    cls -->|"2xx · 204 · 211 포함"| op{{"WAITING_OPERATOR<br/>상황에 맞는 버튼만"}}
    estop["화면 E-STOP 🟢<br/>어느 단계에서나"] ==>|"210 SOFT_ESTOP<br/>[정지 해제] 뒤"| op
    cls -->|"3xx"| rs["WAITING_RESTOCK<br/>보충 대기 · 시도로 안 셈"]
    cls -->|"4xx"| rj["요청 거부<br/>IDLE 유지"]

    left -->|"예 · 최대 3번 🟢"| again["같은 구멍<br/>⑥부터 재시도"]
    left -->|"아니오"| op
    rs -->|"보충 완료"| reob["그 자리만 다시 봄<br/>⑥부터 계속"]

    op -->|"재시도 · 다음으로 건너뛰기<br/>확인 후 계속"| lift["SAFE_LIFT 뒤 계속<br/>작업 영역 확인 뒤"]
    op -->|"주문 중단"| ab["ABORTED<br/>08 보고서 · HOME"]

    class fail,cls,left,again,reob,lift step
    class op,estop stop
    class rs wait
    class rj reject
    class ab ok
    rs -->|"주문 중단 🟢"| ab
    linkStyle 3 stroke:#C62828,stroke-width:3px
```

## 4. 셀 상태

상태 7개, 전이 18개 (D06 3절). 7은 연결 끊김도 포함하고, 8·9·10은 [재시도]·[다음으로 건너뛰기]·[확인 후 계속] 버튼입니다. 화면 E-STOP 전이 16·17은 🟢 11/19 확정, 보충 대기 중 주문 중단(18)은 🟢 11/23 확정입니다.

```mermaid
stateDiagram-v2
    [*] --> RUNNING : 1 시작 · phase 0 자가 점검
    RUNNING --> SCANNING_INVENTORY : 2 점검 통과
    RUNNING --> WAITING_OPERATOR : 3 점검 실패
    SCANNING_INVENTORY --> IDLE : 4 스캔 끝
    IDLE --> RUNNING : 5 주문 수락
    IDLE --> SCANNING_INVENTORY : 6 재고파악 요청
    RUNNING --> WAITING_OPERATOR : 7 2xx · 시도 소진
    WAITING_OPERATOR --> RUNNING : 8·9·10 관리자 버튼
    WAITING_OPERATOR --> ABORTED : 11 주문 중단
    RUNNING --> WAITING_RESTOCK : 12 3xx 빈 자리
    WAITING_RESTOCK --> RUNNING : 13 보충 완료
    RUNNING --> DONE : 14 모든 구멍과 검사 끝
    DONE --> IDLE : 15 보고서 발행 뒤
    ABORTED --> IDLE : 15 보고서 발행 뒤
    RUNNING --> WAITING_OPERATOR : 16 화면 E-STOP (210)
    SCANNING_INVENTORY --> WAITING_OPERATOR : 16 화면 E-STOP
    WAITING_OPERATOR --> WAITING_OPERATOR : 17 정지 해제 (RESET)
    WAITING_RESTOCK --> ABORTED : 18 주문 중단
```

## 5. 화면 E-STOP과 정지 해제

팀원 인터페이스 정의서 수정본 기준 (🟢 11/19 확정). 정지 명령은 Command Server의 `StopMotion()`입니다 (🟢 11/24, 실행 중인 MoveL을 멈추는지는 M0에서 확인). 화면 E-STOP은 편의 정지이며, 안전 장치는 제어기의 물리 비상정지 버튼입니다.

```mermaid
sequenceDiagram
    autonumber
    participant D as 관리자 화면 (D)
    participant C as kitting_task_manager (C)
    participant B as kitting_motion (B)
    participant R as Command Server
    D->>B: /motion/emergency_stop (화면 E-STOP 버튼)
    B->>R: StopMotion() (그리퍼는 열지 않음)
    Note over B: RobotStatus.soft_estop = true
    B-->>C: 진행 중 액션 결과 210 SOFT_ESTOP
    C->>D: /task/prompt · allowed = [RESET] · WAITING_OPERATOR
    D->>C: /operator/command RESET
    C->>B: /motion/reset_stop
    B-->>C: success · soft_estop = false (로봇은 그대로)
    C->>D: /task/prompt · allowed = [RETRY, NEXT, ABORT]
    D->>C: 버튼 (예: RETRY) · 작업 영역 사람 없음 확인 뒤
    C->>B: GoPose(SAFE_LIFT) · 다시 움직일 때 첫 동작
```

## 6. 공통 규칙

전체 목록과 근거는 시스템 설계서(D06) 1.4절에 있습니다.

| 구분 | 규칙 | 상태 |
|---|---|---|
| 이름 | 패키지는 `kitting_` 접두. 노드는 `kitting_task_manager`(C), `kitting_vision`(A), `kitting_motion`(B), `kitting_webcam`(W, 담당 D), `kitting_dashboard`·`kitting_recorder`(D) | 🟢 11/18 |
| 식별자 | 품목 코드 `<크기>_<색>` 소문자(예: `1x2_purple`), 자리 `S1~S9`, 구멍 `hole_index` 0부터, 시스템 오류 사례 `X1~X4`, 상자 꺼내기 사례 `K1~K3`. 화면의 상품 이름은 참치(1x1), 햄(1x2), 식용유·참기름(2x2). '칸'은 쓰지 않음 | 🟢 11/18 · 품목 9종과 S1~S9는 11/19 · X는 11/23 · 상품 이름과 K는 11/24 |
| 좌표계 | 모든 Pose는 `base_link` 기준. Hand-Eye는 A가 손목 끝 링크 → `camera_link` 정적 TF로 발행 | 🟢 11/18 · 🔴 링크 이름 |
| 단위 | 인터페이스는 m, rad, 초, 쿼터니언. mm·도 변환은 `kitting_motion` 안의 한 모듈에서만 | 🟢 11/18 |
| 설정 값 단위 | 설정 파일 키 끝에 단위(`_mm`, `_deg`, `_s`)를 붙이고 읽을 때 m, rad, 초로 바꿈. 메시지에서 사람이 읽는 값도 필드 이름 끝에 단위를 붙임 (CONVENTIONS 3절, D07 8절 1번) | 🟢 설정 키 11/19 · 메시지 필드 11/23 |
| 결과 코드 | 숫자 하나로 판단하고 문자열은 비교하지 않음. 백의 자리 = 처리 분류. 화면 E-STOP은 210, 보정 점검 실패는 211, 상자 꺼내기 실패는 204 | 🟢 11/18 · 210은 11/19 · 211은 11/23 · 🟡 204 상자 꺼내기 |
| 시도 횟수 | 구멍마다 따로, 처음 1번 + 재시도 2번 = 최대 3번(task.yaml `attempts`), 3xx는 세지 않음. 07 복구에서는 구멍마다 1번만 더(`recovery_attempts`) | 🟢 3xx 제외 11/18 · 나머지 11/23 |
| 호출 경로 | C가 지휘, D는 C하고만. 예외는 화면 E-STOP(D → B `/motion/emergency_stop`). 정지 해제 `/motion/reset_stop`은 C만 | 🟢 11/18 · E-STOP 11/19 |
| 로봇 이동 | 실물은 Command Server로만 움직임. MoveIt 2는 시뮬레이션과 CheckReach에만. MoveIt 2로 경로만 계획하고 Command Server로 실행하는 방식과 가상 벽은 마일스톤 뒤 검토 | 🟢 11/18 · 검토 시기 11/24 |
| 설정 파일 | 셀마다 달라지는 값은 `kitting_bringup/config`의 YAML 8개에만. 코드에 숫자를 직접 쓰지 않음. 파일은 함께 쓰고 값과 관련된 파트가 고침(머리말의 '주로 고치는 파트(문의처)'). 키를 더하거나 빼거나 이름·단위를 바꾸면 4명에게 알리고, 값만 바꾸면 그 키 바로 위에 `# [이력] 월-일 이름 이전값 → 새값 (이유)` 한 줄 | 🟢 파일 목록 · 알림·[이력] 11/23 · 🟡 나머지 |
| 실행 모드 | `mode:=fake` / `mode:=real` 하나로 바꾸고 C·D는 같은 코드 | 🟡 |
| 안전 | 물리 비상정지가 항상 우선. 정지 뒤 첫 동작은 SAFE_LIFT. 움직이는 버튼은 '작업 영역에 사람 없음' 체크 뒤에만. 화면 E-STOP은 물리 비상정지를 대신하지 않음. 첫 실물 운전은 속도 10% 이하 | 🟢 11/18·11/19 · 🟡 첫 운전 속도 |
| 기록 | `kitting_recorder` 하나가 기록. ROS 시간(UTC)으로 저장, 화면·보고서에서만 한국 시간 | 🟢 recorder · 🟡 저장 규칙 |
| 코드·주석 | Python 3.10, 타입 힌트, ruff, ROS 2 로거, pytest. 모든 파일에 충분한 한국어 주석 | 🟢 주석 원칙 · 🟡 나머지 |
| 저장소 | `COMMIT_RULES.md`를 따름. main·develop에 직접 커밋하지 않고, 작업 브랜치(feature·fix·docs·chore·test)에서 PR로 develop에 셀프 머지. 패키지마다 주 담당(리뷰·문의)이 있지만 필요한 파트가 함께 고침. 마일스톤마다 main ← develop 머지와 태그(setup 11/19, m2 11/24, m3~m5, final 12/3). 새 clone 뒤 `git config core.hooksPath .githooks`. 12/2 기능 동결 뒤에는 버그 수정만 | 🟢 11/19 · 동결일 11/18 · 주 담당·태그 11/23 · 🔴 공개 범위 |

## 7. 설계 문서

### 7.1 문서와 규칙

- 팀 공식 문서: [docs/](docs/) 폴더
- 브랜치 · PR 규칙: [COMMIT_RULES.md](COMMIT_RULES.md)
- 명명 · 코드 규칙: [CONVENTIONS.md](CONVENTIONS.md)

### 7.2 공식 문서

모든 문서는 같은 세트 번호(현재 v0.8)로 함께 배포합니다. 파일 이름은 `MakingRobot_문서유형_버전`입니다. '팀이 정할 것'은 각 문서 끝의 미정 항목 수이며, 같은 항목이 여러 문서에 걸쳐 있을 수 있습니다. 구분은 🧭 공통 기준 문서(팀 전체가 지킴)와 📝 파트 계획 문서(참고용, 담당 자율)입니다.

| 번호 | 문서 | 구분 | 파일 | 주 담당 | 팀이 정할 것 |
|---|---|---|---|---|---|
| D01 | 기획서 | 🧭 | [docs/](docs/temp/MakingRobot_D01_ProjectPlan_v0.8.pdf) | 전체 | 5 |
| D02 | 서비스 시나리오 명세서 | 🧭 | [docs/](docs/temp/MakingRobot_D02_ServiceScenarioSpec_v0.8.pdf) | C | 4 |
| D03 | 요구사항 명세서 (SRS) | 🧭 | [docs/](docs/temp/MakingRobot_D03_SRS_v0.8.pdf) | 전체 | 5 |
| D04 | WBS·일정표 | 🧭 | [docs/](docs/temp/MakingRobot_D04_WBS_v0.8.pdf) | 전체 | - |
| D05 | 시스템 아키텍처 | 🧭 | [docs/](docs/temp/MakingRobot_D05_SystemArchitecture_v0.8.pdf) | 전체 | 5 |
| D06 | 시스템 설계서 | 🧭 | [docs/](docs/temp/MakingRobot_D06_SystemDesignSpec_v0.8.pdf) | C | 6 |
| D07 | 통신 인터페이스 명세서 | 🧭 | [docs/](docs/temp/MakingRobot_D07_InterfaceSpec_v0.8.pdf) | C (전원 검토) | 6 |
| D08 | 상세설계서: 비전 | 📝 | [docs/](docs/temp/MakingRobot_D08_DetailedDesign_Vision_v0.8.pdf) | A | 5 |
| D09 | 상세설계서: 로봇 제어 | 📝 | [docs/](docs/temp/MakingRobot_D09_DetailedDesign_RobotControl_v0.8.pdf) | B | 8 |
| D10 | 상세설계서: planner·데이터 | 📝 | [docs/](docs/temp/MakingRobot_D10_DetailedDesign_PlannerData_v0.8.pdf) | C · D | 1 |
| D11 | GUI 설계서 | 📝 | [docs/](docs/temp/MakingRobot_D11_GUIDesignSpec_v0.8.pdf) | D | 3 |
| D12 | 셀 배치·제작 도면과 부품표 | 🧭 | [docs/](docs/temp/MakingRobot_D12_CellLayoutBOM_v0.8.pdf) | B · D | 11 |
| D13 | 캘리브레이션 절차서 | 📝 | [docs/](docs/temp/MakingRobot_D13_CalibrationProcedure_v0.8.pdf) | B · A | 10 |

D14 이후 문서(위험성 평가서, QA Sheet, 운영·시연 절차서, 결과보고서, 발표자료 등)는 아직 이 세트에 들어 있지 않습니다.

#### 7.2.1 *업데이트*: 셀 배치 평면도 (11/24 수정)

상자 대기 자리는 **보관 테이블 위, 로봇 앞과 가까운 쪽**입니다 (🟢 11/24). 로봇 앞에는 따로 테이블이 없습니다. v0.8 문서의 셀 배치 그림과 '로봇 앞 상자 대기 자리' 문구(D12 2절·2.1·6절·6.4·DWG-09, D05 2절 그림, D01·D02·D03·D06·D09의 같은 문구)는 다음 개정에서 이 그림에 맞춰 고칩니다. 그림에 축척은 없고, 치수와 상자 방향은 설치 사진을 본 뒤 정합니다.

![셀 배치 평면도 (11/24 수정)](docs/visuals/MakingRobot_261124_cell_layout.png)

**주의사항**: 상자 대기 자리가 보관 테이블 위로 오면서 다시 확인할 것입니다.

1. 보관 판(420 × 260 mm)과 자리 간격, D12 11절 6번(SHELF_VIEW_ALL 안에서 판 키우기)
2. 안전 높이와 충돌 물체 (`box_stage`가 `shelf_table` 위에 놓임)
3. D12 3.1·3.3의 `BOX_STAGE_VIEW` (`SHELF_VIEW_ALL` 한 장으로 같이 볼 수 있는지)
4. 손닿음 확인(CheckReach), 사람이 상자를 채우는 쪽

#### 7.2.2 *업데이트*: 그리퍼·손목 카메라 실측 치수 (11/25)

그리퍼와 손목 카메라(D435)의 치수 G1~G6을 실물에서 쟀습니다 (🟢 11/25, 문강호 실측). 카메라는 **손가락이 닫히는 방향과 직각 쪽**으로 나와 있고, 그리퍼 몸체 옆면에 붙은 흰 L 브래킷의 판 아래에 매달려 있습니다. v0.8 문서의 어림값(D12 5.1·6절, D09 충돌 상자, D08 `vision.yaml`, D13 4.3 표)은 다음 개정에서 이 값으로 고칩니다. 그림에 축척은 없습니다.

![그리퍼·손목 카메라 실측 치수 (11/25)](docs/visuals/MakingRobot_261125_gripper_dims.png)

| 기호 | 재는 곳 | 실측 (mm) | v0.8 값 | 고칠 곳 |
|---|---|---|---|---|
| G1 | 손가락 두께 (닫히는 방향) | 약 14 | 약 18 | D12 5.1, `vision.yaml` `finger_thickness_mm` |
| G2 | 손가락 폭 (G1과 직각) | 17 | - | D12 5.4 |
| G3 | TCP 축에서 흰 판 바깥 끝까지 (카메라 쪽) | 80 | 약 75 | D12 5.1 |
| G4 | TCP 축에서 반대쪽 몸체 면까지 | 17 | 약 25 | D12 5.1 |
| G5 | 손가락 끝에서 카메라 아랫면 / 몸체 아랫면까지 | 38 / 25 | 27~30 / 약 60 | D12 5.1·6절 |
| G6 | 브래킷과 카메라를 합친 덩어리 | 흰 판 106 × 64 × 9, 카메라 85 × 22 × 26, 받침 높이 64 | 90 × 25 × 25 (카메라만) | D09 `wrist_camera` 충돌 상자 |
| TCP | 플랜지 면에서 닫은 손가락 끝 (WebApp Tool 1) | [0, 0, 155], 회전 [0, 0, 0]° | 미정 | `cell.yaml` `tcp`, D13 5절 (CT-2 확인 전) |

**주의사항**: 실측값으로 바뀌어 다시 확인할 것입니다.

1. **충돌 상자 (B)**: D09의 `wrist_camera` 90 × 25 × 25 mm는 카메라만 감쌉니다. 흰 판까지 넣으면 약 106 × 64 × 35 mm, 위의 받침까지 넣으면 높이가 약 99 mm입니다. 충돌 확인에 쓰는 크기를 키웁니다.
2. **비울 거리 (A, D12 5.1)**: 카메라 쪽 75 → 80 mm, 몸체 쪽 25 → 17 mm입니다. 판 위 블록을 잡을 때 카메라 아랫면은 판에서 약 51 mm, 몸체 아랫면은 약 38 mm 위입니다. 다시 계산해도 가이드(25 mm 이하)와 이웃 줄 블록에 닿지 않으므로 보관 판 배치는 그대로 둡니다. A가 집을 블록을 고를 때 쓰는 거리는 이 값으로 바꿉니다.
3. **브래킷 고정**: 브래킷은 몸체 옆면의 세로로 긴 나사 구멍으로 고정되어 있습니다. 나사가 풀리면 카메라 높이가 바뀌어 Hand-Eye 보정을 다시 해야 하므로, 보정 전에 나사를 조이고 위치를 표시해 둡니다.
4. **TCP**: 부품 합(어댑터 16 + 그리퍼 몸체 112 + 손가락 25 = 153 mm)과 직접 잰 값(155 mm)이 2 mm 안이라 z = 155 mm로 정했습니다. 그리퍼가 플랜지 가운데라 x = y = 0, 손가락이 닫히는 방향이 플랜지 x축이라 rz = 0°입니다. WebApp Tool 1과 `cell.yaml`의 `tcp`에 같은 값을 넣고, 핀 짚기 시험(CT-2)으로 확인합니다.

#### 7.2.3 *업데이트*: 손목 끝 좌표계와 플랜지 (11/26)

실물 URDF의 손목 끝 링크 `wrist3_link`는 원점이 플랜지 면이 아니라 **플랜지보다 손목 쪽으로 100 mm 안쪽**(손목 마지막 관절 위)에 있습니다 (🟢 11/26, 매뉴얼 2.4 RT-13). 컨트롤러 Tool 0, TCP(Tool 1), Hand-Eye 결과는 모두 플랜지 면 기준이므로, `wrist3_link`에서 z로 100 mm 앞에 **`flange` 좌표계를 하나 더 두고** TCP와 카메라를 그 아래에 붙입니다 (🟢 11/26). 방향은 같고(오일러 순서 'xyz', 차이 0.004° 이하) 위치만 다릅니다. v0.8 문서에서 손목 끝 링크를 플랜지로 보고 TCP와 카메라를 바로 붙인 곳(D06 2.1·2.5, D09 7.4·9.1, D13 5·7·10절 등)은 다음 개정에서 이 그림에 맞춰 고칩니다. 그림에 축척은 없습니다.

![손목 끝 좌표계와 플랜지 (11/26)](docs/visuals/MakingRobot_261126_flange_frame.png)

| 좌표계 | 부모 (11/25 → 11/26) | 값 | 설정 | 담당 |
|---|---|---|---|---|
| `flange` | 없음 → `wrist3_link` (새로 추가) | [0, 0, 100] mm, 회전 [0, 0, 0]° | `cell.yaml` `flange` | B |
| `tcp` | `wrist3_link` → `flange` | [0, 0, 155] mm, 회전 [0, 0, 0]° (그대로) | `cell.yaml` `tcp.parent_link` | B |
| `camera_link` | `wrist3_link` → `flange` | M1 Hand-Eye 결과 | `hand_eye.yaml` `parent_frame` | A |
| 손목 카메라 충돌 상자 | `wrist3_link` → `flange` | 크기·위치 그대로 | `cell.yaml` `wrist_camera` (`attach: tcp.parent_link`) | B |

실측은 다섯 자세 모두 차이가 손목 z 방향 98.9~99.2 mm, 옆 방향 0.5 mm 이하였습니다. 남는 약 1 mm는 컨트롤러가 쓰는 로봇별 공장 보정값과 URDF 공칭값의 차이(11/25 공칭 계산에서도 1.1 mm)라서, URDF와 같은 공칭값 100 mm(FR5 d6)를 씁니다.

**주의사항**: 값은 그대로이고 부모 이름만 바뀝니다. 다만 아래를 지켜야 합니다.

1. **flange TF 발행 (B)**: `flange`는 URDF에 없는 좌표계라 정적 TF로 내보내야 합니다. TCP TF를 내보내는 `kitting_motion`이 `cell.yaml` `flange` 값으로 함께 내보냅니다 (🟡 제안). 이 TF가 없으면 `tcp`와 `camera_link`가 로봇과 끊어집니다. 그 노드가 생기기 전에는 아래 한 줄로 대신합니다.
   ```bash
   ros2 run tf2_ros static_transform_publisher --z 0.1 --frame-id wrist3_link --child-frame-id flange
   ```
2. **MoveIt (B)**: MoveIt은 URDF 링크만 압니다. 카메라 충돌 상자를 붙이는 링크와 IK 끝 링크는 `wrist3_link`로 두고, z 100 mm를 더해 계산합니다 (`wrist3_link`에서 TCP까지 z 255 mm). MoveIt 설정에 `flange` 링크를 직접 더하는 방법도 있으며 B가 정합니다 (🟡 제안).
3. **Hand-Eye (A)**: 촬영할 때 컨트롤러 도구 번호를 **Tool 0**으로 둡니다. 그러면 계산 결과가 그대로 `flange` 기준이라 100 mm를 따로 더하지 않습니다. Tool 1로 찍으면 결과가 TCP 기준이 되어 쓸 수 없습니다.
4. **확인**: TF를 띄운 뒤 `ros2 run tf2_ros tf2_echo base_link flange`의 위치가 WebApp의 Tool 0 위치와, `tf2_echo base_link tcp`가 Tool 1 위치와 1~2 mm 안에서 같으면 맞습니다 (tf2_echo는 m, WebApp은 mm).

#### 7.2.4 *업데이트*: 상자 실물 높이와 BASIC 마커 자리 (11/26, 11/27 수정)

상자 두 개(BASIC, PREMIUM)가 완성되어 높이를 쟀습니다 (🟢 11/26, 문강호 실측). 11/26에는 BASIC만 2x2가 3~4 mm 낮게 앉아, 11/27에 BASIC 2x2 구멍에 4 mm 판을 깔았습니다. 이제 두 상자 모두 2x2 손잡이 윗면이 옆 1x1 윗면과 같습니다 (🟢 11/27). 그래서 받침판 윗면은 설계와 같이 상자 안 바닥에서 25 mm이고, 가이드 벽 11 mm, 바깥 벽 두께 모든 면 3 mm와 함께 두 상자가 같아 `boxes.yaml`의 `structure`는 하나로 둡니다. 상자마다 다른 것은 **바깥 벽 높이**와 **BASIC의 마커 자리**(가운데 띠가 아니라 2x2 옆)입니다. 높이는 모두 받침판 윗면(= 마커 면)을 0으로 잽니다. v0.8 문서의 상자 층 높이(D12 6.1: 모든 블록 윗면 = 벽 윗면, 상자 높이 50 mm)와 키트 그림의 BASIC 마커 자리(D12 6.3, D03 키트 그림)는 다음 개정에서 이 절에 맞춰 고칩니다. 그림의 높이는 축척대로이고 가로는 대략입니다.

![상자 높이 실측 (11/26, 11/27 수정)](docs/visuals/MakingRobot_261126_box_heights.png)

| 높이 (받침판 윗면 = 0) | 실측 (mm) | `boxes.yaml` | v0.8 값 |
|---|---|---|---|
| 상자 안 바닥 (2x2가 놓이는 면) | −25 (BASIC은 11/27 깐 4 mm 판 윗면) | `structure.plate_above_floor_mm: 25.0` | −25 |
| 가이드 벽 윗면 | +11 | `structure.guide_wall_mm: 11.0` | 미정 |
| 가이드 벽 윗면에서 블록이 놓이는 면까지 | 1x1·1x2 11, 2x2 36 | `structure.depth_by_size_mm` | 미정 |
| 끼운 블록 윗면 | 세 크기 모두 +25 (11/27) | `structure.seated_top_by_size_mm` (11/26 키 변경, 크기별 그대로) | +25 (세 크기 같음) |
| 바깥 벽 윗면 (두 긴 벽) | BASIC 24·25, PREMIUM 21·23 | 상자마다 `wall_top_mm` 25.0 / 23.0 (키 추가, 높은 쪽) | +25 |
| 책상 면 (바닥판 4 mm 아랫면) | −29. 바깥 높이 평균 54, 낮은 곳 52 | `cell.yaml` `box_jig` 높이 0.056 m (54 + 여유 2) | 상자 높이 50 |

**주의사항**: 실물 높이로 바뀌어 다시 확인할 것입니다.

1. **2x2 높이 (A, B, 11/27 해결)**: 11/26에는 BASIC 2x2가 3~4 mm 낮게 앉았는데, 2x2 구멍에 4 mm 판을 깔아 세 크기 모두 +25가 되었습니다. 11/26에 크기별로 바꾼 `seated_top_by_size_mm`는 키를 그대로 두고 값만 고쳤습니다 (키 변경 없음). 끼움 확인(A, `VERDICT_NOT_SEATED`)과 다시 집기 높이(B)는 이 값을 씁니다. 상자를 새로 만들면 2x2 손잡이 윗면이 옆 1x1 윗면과 같은지 먼저 봅니다.
2. **2x2 구멍과 끝 벽 (B, V7·V10)**: 2x2는 맨 먼저 넣어 이웃 블록이 없으므로, 놓는 높이 규칙(`cell.yaml` `release_above_plate_mm`)대로면 손가락 끝이 가이드 벽 + 2 mm(받침판 위 13)까지 내려가고 2x2는 약 3 mm 떨어집니다 (11/27 판을 깐 뒤, 11/26에는 7.5 mm). 이때 다 열린 손가락은 닫히는 방향(상자 긴 축)으로 2x2 바탕 가장자리에서 약 9 mm 밖까지 나옵니다 (손가락 두께 14, 열림 40). 2x2 구멍에서 끝 벽 안쪽 면까지가 이보다 가까우면 손가락이 끝 벽(받침판 위 23~25)에 닿으므로, 그 구멍은 벽 윗면(`wall_top_mm`) + 2 mm에서 놓습니다 (2x2가 약 15~17 mm 떨어짐). 다시 집기(손잡이 약 11.5 mm, 손가락 끝 받침판 위 13.5)도 같은 조건입니다. 구멍 실측 좌표가 나오면 함께 확인합니다.
3. **상자 높이와 상자 잡기 (B)**: 실물 상자는 50 mm보다 높습니다. 책상에서 바깥 벽 윗면까지 평균 54 mm, 벽이 바닥판 위에 얹히지 않고 내려앉은 곳은 52 mm, 바닥판 두께 4 mm입니다 (🟢 11/26 실측). `cell.yaml` 충돌 상자 `box_jig` 높이를 0.050에서 0.056 m(54 + 여유 2)로 고쳤고, 아직 비어 있는 `box_stage`도 높이는 같은 값을 씁니다. 상자를 긴 벽 가운데에서 잡을 때 안쪽 손가락 끝이 가이드 벽(+11) 위에 있어야 하므로, 잡는 깊이는 벽 윗면에서 **10 mm 이하**를 공통으로 씁니다 (BASIC은 긴 벽 가운데 안쪽에 1x2 가이드가 있음: 24 − 11 − 여유 3). 벽 두께는 모든 면 3 mm입니다 (`grip.wall_thickness_mm: 3.0`). 벽을 잡으면 손가락 간격이 약 3 mm라 지금 빈손 기준(`gripper.yaml` `empty_below_mm` 5.0)보다 작아서, 그대로면 상자를 잡아도 빈손(103)으로 판정됩니다. 상자 잡기에는 빈손 기준을 따로 둡니다 (다 닫힘 1.09 mm와 3 mm 사이, 예: 2.0 mm. CT-1 오차가 0.31 mm 이하라 구분됩니다. 별도 확인사항).
4. **BASIC 마커 자리와 구멍 좌표 (D, A)**: BASIC 마커(id 10)는 2x2 옆에 있고, 이 자리를 다음 개정의 기준으로 씁니다 (🟢 11/26). 상자 좌표는 마커 중심이므로 `boxes.yaml` BASIC 구멍 xy(가운데 마커 기준 제안값)는 실물과 맞지 않습니다. 박봉현 님의 실측 좌표가 들어오기 전에는 실물 BASIC 주문을 하지 않습니다 (가짜 모드는 그대로 써도 됩니다). 마커에서 가장 먼 1x1 줄까지 약 160 mm라 마커 yaw 0.3°가 약 1 mm 어긋남이 됩니다 (3 mm 안, V9에서 확인). PREMIUM 마커(id 11)는 설계대로 가운데 띠에 있습니다.

#### 7.2.5 *업데이트*: 카메라 설정 실측 (11/26)

손목 카메라(D435)의 토픽 이름, 영상 QoS, 노출·게인·화이트밸런스를 실물에서 정했습니다 (🟢 11/26, 문강호 실측, 매뉴얼 3.0~3.2). 토픽 이름 세 개는 설계 제안 그대로이고, 노출과 화이트밸런스는 자동을 끄고 고정합니다 (D13 6.2). 값은 `vision.yaml`의 `camera.exposure`, `camera.gain`, `camera.white_balance`에 두고, `kitting.launch.py mode:=real`이 드라이버를 켤 때 이 값을 넘깁니다 (11/27). 매뉴얼처럼 `rs_launch.py`로 드라이버를 따로 켰을 때만 아래 명령으로 넣습니다. v0.8 문서의 '미정' 표시(D07 4절 토픽 표·9절 5번, D08 2.1·3.1·10절 3번, D10 `vision.yaml` 줄, D13 6.2)는 다음 개정에서 이 절에 맞춰 고칩니다. 왼쪽 그림은 높이만 대략 축척입니다.

![카메라 설정 실측 (11/26)](docs/visuals/MakingRobot_261126_camera_settings.png)

| 항목 | 실측·결정 (11/26) | 설정 |
|---|---|---|
| 토픽 | 컬러 `/camera/camera/color/image_raw`, 깊이 `/camera/camera/aligned_depth_to_color/image_raw`, `/camera/camera/color/camera_info` | `vision.yaml` `camera.*_topic` (값 그대로) |
| 해상도·속도 | 컬러 1280x720 15 fps, 깊이 848x480 15 fps, `align_depth` 켬 | 드라이버 실행 인자: `kitting.launch.py` `CAMERA_LAUNCH_ARGS` |
| 영상 QoS | RELIABLE (드라이버 기본) | 노드 구독. best effort로 받으면 VM에서 영상이 한 장도 안 옴 |
| 노출 | 83 (100 µs 단위 = 8.3 ms), 자동 끔 | `vision.yaml` `camera.exposure: 83` (런치가 넘김) |
| 게인 | 72 (기본 64, 범위 0~128), 자동 노출을 끄면 같이 고정 | `vision.yaml` `camera.gain: 72` (런치가 넘김, 11/27 키 추가) |
| 화이트밸런스 | 5200.0 K, 자동 끔 | `vision.yaml` `camera.white_balance: 5200.0` (런치가 넘김) |
| 잰 높이 | 플랜지(WebApp Tool 0) Z 604.3 mm에서 보관 판 가운데 깊이 500 mm. 손가락 끝(Tool 1 TCP)으로는 Z 449.3 mm, 판 윗면은 base Z 약 −8.5 mm (어림) | 매뉴얼 3.2 1번 |

`rs_launch.py`로 드라이버를 따로 켰을 때 넣는 명령입니다. 자동을 먼저 끄고, `white_balance`만 소수점을 붙입니다 (`5200`으로 넣으면 `expected [double] got [integer]` 오류).

```bash
ros2 param set /camera/camera rgb_camera.enable_auto_exposure false --no-daemon
ros2 param set /camera/camera rgb_camera.exposure 83 --no-daemon
ros2 param set /camera/camera rgb_camera.gain 72 --no-daemon
ros2 param set /camera/camera rgb_camera.enable_auto_white_balance false --no-daemon
ros2 param set /camera/camera rgb_camera.white_balance 5200.0 --no-daemon
```

**주의사항**: 카메라를 쓰는 사람은 아래를 지킵니다.

1. **값은 드라이버를 켤 때 들어감 (A)**: `kitting.launch.py mode:=real`로 켜면 매번 `vision.yaml` 값이 들어갑니다 (시작 로그 `[A] 손목 카메라 드라이버를 띄웁니다. vision.yaml 에서 넘기는 값: …`). `rs_launch.py`로 따로 켰다면 위 다섯 줄을 넣습니다. 어느 쪽이든 매뉴얼 3.2 4번 스크립트로 흰 판이 R 204, G 189, B 212 근처(±10)인지 봅니다. `vision.yaml` 값을 고치면 다시 빌드하고 런치를 다시 띄웁니다. 카메라 없이 로봇만 볼 때는 `camera:=false`를 붙입니다.
2. **설정을 바꾸면 색 범위를 다시 잼 (A)**: 노출·게인·화이트밸런스나 조명(천장 등, 블라인드, 다른 실습실)이 바뀌면 `vision.yaml` `colors`를 다시 잽니다 (D13 6.3 1번).
3. **분홍기와 비슷한 색 (A)**: 흰 판이 조금 분홍빛입니다 (G만 15~23 낮음). 화이트밸런스는 파랑과 노랑 사이만 움직여서 이것을 고치지 못합니다. G가 낮으면 노랑은 주황 쪽으로, 파랑은 보라 쪽으로 밀리므로, 매뉴얼 3.3에서 여섯 색이 H에서 갈리는지 확인합니다. 겹치면 흰 판을 기준으로 R·G·B에 정해진 배율을 곱하는 소프트웨어 보정을 검토합니다 (🟡 제안).
4. **VM에서 카메라를 쓸 때 (모두)**: Ubuntu VM 안 브라우저에서 WebApp(3D 화면)을 열면 VM CPU를 차지해 영상이 0.6~1 Hz로 떨어집니다. WebApp은 Windows 브라우저에서 열거나, 재는 동안 최소화합니다. VM 네트워크를 와이파이로 바꾸면 DDS가 끊기므로(`ddsi_udp_conn_write` 경고) 유선으로 되돌리고 드라이버를 다시 켭니다. `ros2` 명령에는 `--no-daemon`을 붙입니다 (VM의 ros2 daemon이 멈춤).
5. **`Frames didn't arrive` 경고 (A)**: 가끔 나고 영상이 다시 이어지면 기록만 합니다 (11/26 저녁 약 20분에 다섯 번). 영상이 돌아오지 않으면 드라이버를 다시 켜고, 자주 되풀이되면 컬러를 848x480x15로 낮추는 안이 있습니다. 이때 camera_info의 K가 바뀌므로 Hand-Eye(매뉴얼 4.2) 전에 정합니다.

#### 7.2.6 *업데이트*: 보관 판 실제 배치 (11/29)

보관 판은 실물 판과 가이드 없이 **보관 테이블 위에 420 × 260 mm 테두리를 테이프로 표시**하고(두께 0), 그 안에 자리 아홉 개를 **3 × 3** 으로 둡니다 (🟢 11/29, 문강호 설치). 긴 변 420 이 로봇에서 멀어지는 쪽, 짧은 변 260 이 앞뒤입니다. 열은 색(로봇 쪽부터 주황·빨강 / 노랑·초록 / 보라·파랑), 줄은 크기(뒤부터 2x2 / 1x2 / 1x1, 1x1 이 상자 대기 자리 쪽)입니다. 자리 이름과 품목 짝(S1 = 1x1 노랑 등)은 설계와 같아서 키와 코드는 바뀌지 않습니다. v0.8 문서의 보관 판 그림과 자리 표(D12 5.1·5.5, 두 줄 배치·판·가이드), 부품표의 보관 판·가이드, D03 V1(가이드 높이 시험)은 다음 개정에서 이 절에 맞춰 고칩니다. 그림은 축척대로이고, 상자 위치만 사진으로 본 대략입니다.

![보관 판 실제 배치 (11/29)](docs/visuals/MakingRobot_261129_storage_layout.png)

| 자리 | 품목 | 권장 중심 (mm, 로봇 쪽 선에서, 뒤 선에서) | 11/29 사진 실측 (±5 mm) |
|---|---|---|---|
| S4 · S9 · S5 | 2x2 빨강 · 초록 · 파랑 | 55 · 210 · 365, 55 | 57 · 208 · 363, 56~59 |
| S8 · S6 · S7 | 1x2 주황 · 노랑 · 보라 | 55 · 210 · 365, 140 | 58 · 209 · 359, 134~136 |
| S3 · S1 · S2 | 1x1 주황 · 노랑 · 보라 | 55 · 210 · 365, 208 | 47 · 211 · 375, 213~222 |

- 테두리 바깥 눈금(긴 변 135·285 mm, 짧은 변 95·165 mm)은 **칸 경계**입니다. 블록은 칸 가운데에 둡니다.
- 블록 바깥 모서리는 테두리 선에서 2x2·1x2 는 30 mm, 1x1 은 40 mm 안쪽입니다. 이래야 자리 영역(`vision.yaml` `stock.roi_half_size_mm` 40)이 선 안에 들어옵니다.
- 자리 좌표(`cell.yaml` `slots`)는 표의 숫자가 아니라 빈 자리 중심에 TCP 끝을 맞춰 잰 값을 씁니다 (D13 8.2).
- 렌즈 높이 46.8 cm(판 위), 손목을 돌려 긴 변 420 이 화면 가로로 오게 하면 판 전체가 여백 있게 한 화면에 들어옵니다 (11/29 grab 화면). `SHELF_VIEW_ALL` 자세로 씁니다.

**주의사항**: 배치가 바뀌어 다시 확인할 것입니다.

1. **1x2 방향 (모두)**: 1x2 는 긴 쪽이 420 방향(로봇에서 멀어지는 쪽)입니다. 손가락은 앞뒤(260 방향)로 닫혀 25 mm 폭을 잡습니다. 줄 사이 틈은 43~48 mm 라 열린 손가락 바깥면(블록 면에서 약 21 mm)까지 22~27 mm 여유가 있습니다.
2. **카메라 판 방향 (B, `cell.yaml` `camera_side`)**: 카메라 판은 손목 축에서 80 mm 나와 있고(G3) 420 방향을 봅니다. 열 간격 155 mm 라 이웃 블록에 닿지 않습니다. **양 끝 열은 가운데 열 쪽**을 보게 합니다. 로봇 쪽 열에서 바깥을 보면 카메라가 판 밖, 로봇 거치대 쪽으로 나갑니다. 가운데 열은 어느 쪽이든 됩니다. D12 5.5 의 "안쪽 줄은 로봇 쪽, 바깥 줄은 반대쪽" 규칙과 `cell.yaml` `slots` 의 줄 주석은 쓰지 않습니다.
3. **손닿음 (B)**: 가장 먼 열(보라·파랑, 로봇 쪽 선에서 약 365 mm)이 팔이 닿는 끝 근처일 수 있습니다. 자리 좌표를 TCP 로 잴 때 **S5 · S7 · S2 부터** 10% 속도로 블록 윗면 높이까지 내려가 봅니다. 닿지 않으면 판을 로봇 쪽으로 옮길 여유가 없으므로(로봇 쪽 선이 테이블 끝), 열 간격을 줄이기 전에 A·B 가 함께 정합니다 (열 간격이 140 mm 아래로 내려가면 카메라 판 여유가 없어짐).
4. **판 위에 두지 않을 것 (모두)**: 쇠자 같은 광택 있는 물건은 시험·시연 때 판 위와 테두리에서 치웁니다. 깊이 점이 튀거나 빠질 수 있고, 11/29 사진에서는 로봇 쪽 변에 놓인 쇠자가 S3 자리 영역에 약 6 mm 걸렸습니다. 테이프 색은 판정에 쓰지 않으므로 검정 전기테이프면 됩니다 (색은 깊이로 찾은 블록 윗면에서만 봄). 테이프는 선 **바깥**에 붙입니다.
5. **가이드가 없음 (사람, 관리자)**: 블록이 밀려도 잡아 줄 벽이 없습니다. 채울 때 칸 가운데에 맞춰 반듯하게 쌓습니다 (같은 자리 최대 4개, 높이 100 mm). 바닥 높이(`floor_z_m`)는 모든 자리가 테이블 윗면 하나이고, 안전 높이는 테이블 + 0.20 m 입니다.
6. **색 범위 (A)**: 11/29 grab 화면 값으로는 아홉 개 모두 지금 범위 안이지만, 파랑(H 약 103, 경계 102)과 주황 1x1(일부 화소가 H 179, 빨강 쪽)이 경계에 붙어 있습니다. 매뉴얼 3.3 에서 이 배치로 여러 장 저장해 report 로 확인하고, 필요하면 `vision.yaml` `colors` 경계를 옮깁니다.

#### 7.2.7 *업데이트*: 고정 자세 Pick·Place, MoveL 명령 수정 (12/01)

카메라 없이 시연하려고 **팀원이 WebApp(Tool 0)으로 잰 위 자세와 집기·놓기 점으로 Pick·Place 하는 경로**를 더했습니다 (🟡 12/01, 박봉현. 문서 밖 추가). 인터페이스는 D07 그대로이고, `Pick(SOURCE_SLOT, slot_id)`·`Place(TARGET_HOLE, hole_index)` 를 **pose 를 비워** 보내면 고정 자세로, pose 를 주면 기존 좌표 방식(비전 연동용)으로 갑니다. 위 자세 GoPose 와 S → T 회전 경로는 실물로 확인했습니다.

```bash
# cmd 서버와 motion_node(dry_run:=false)를 켠 뒤
ros2 run kitting_motion pick_place --slot S1 --hole T7   # 집어서 놓기
ros2 run kitting_motion pick_place --slot S1             # 집기만
ros2 run kitting_motion pick_place --hole 8              # 놓기만 (hole_index 8 = T7)
```

| 크기 | 집는 자리 | 놓는 곳 (팀원 T 번호 → hole_index) |
|---|---|---|
| 2x2 | S4 · S9 | T1 → 1, T2 → 0 |
| 1x2 | S5 · S6 · S7 · S8 | T3 → 3, T4 → 2, T5 → 5, T6 → 4 |
| 1x1 | S1 · S2 · S3 | T7 → 8, T8 → 7, T9 → 6 |

T 번호와 hole_index 는 같은 줄 안에서 좌우가 반대입니다 (12-02 문강호 확인, `cell.yaml` `HOLE_ABOVE_*` 줄 끝 `# T` 주석). `--hole T7` 처럼 T 번호로 주면 `pick_place` 가 hole_index 로 바꿉니다. S5 는 12-02부터 `1x2_yellow_2` 입니다 (PREMIUM 9구멍 마일스톤).

- **순서**: Pick 은 `SLOT_ABOVE_<id>` 로 MoveJ → 수직 MoveL 하강(끝 15 mm 느리게) → 닫기 → 상승 → 간격 판정. Place 는 `HOLE_ABOVE_<n>` 으로 MoveJ → 빈손이면 203 → 수직 하강 → **그리퍼 75 % 로 조금 열기** → 상승 → **위 자세에서 완전히 열기**.
- **설정 (`cell.yaml`)**: `poses_deg` 에 `SLOT_ABOVE_S1~S9`, `HOLE_ABOVE_0~8`(이름은 `SLOT_VIEW_<slot_id>` 규칙, hole_index 0부터), 새 칸 `taught_points_mm` 에 `SLOT_PICK_*`, `HOLE_PLACE_*` [x, y, z] mm. `safe_height_m` 0.25, `tool_num` 0(강사님 확인), `slots.*.center_xy_m` 측정표 값.
- **설정 (`gripper.yaml`, B)**: 새 키 `release_partial_percent: 75` (null 이면 놓는 점에서 바로 다 엶).
- **실행 명령**: `kitting_motion/pick_place_cli.py` 는 액션 요청만 보냅니다. 움직임과 안전 검사는 motion_node 가 합니다 (D06 10.1).

**주의사항**:

1. **MoveL 인자 (B, 🟢 실물 확인)**: `fairino_hardware_v3_9_7` cmd 서버의 MoveL 은 speed 다음 tool, user 를 끝 검사 없이 읽습니다. `MoveL(CART1,20)` 으로 보내면 서버가 `Segmentation fault` 로 죽습니다. `robot_io.build_movel_point` 가 `MoveL(CART1,20,0,0)` 처럼 보내도록 고쳤습니다 (D09 11절 1번 인자 형식).
2. **Tool 0 기준 (모두)**: 고정 자세 값과 `safe_height_m` 은 Tool 0(플랜지)으로 잰 값입니다. Tool 1 로 바꾸면 다시 잽니다.
3. **이동 중 정지 (모두)**: 고정 자세 Pick·Place 를 처음 돌릴 때는 속도 10 %에서 펜던트·물리 E-Stop 을 우선 씁니다.
4. **RT-13 (A·B)**: 회전 순서 Rz·Ry·Rx 는 맞고(0.0005°), 위치는 URDF 와 약 99 mm 고정 차이가 있습니다. 고정 자세에는 영향이 없지만 MoveIt·비전 좌표를 쓰기 전에 풀어야 합니다 (`kitting_motion/calib/rt13_result.txt`).

자세한 변경 목록(대시보드 포함)은 [docs/changes/feature-bong-ui.md](docs/changes/feature-bong-ui.md) 에 있습니다.

#### 7.2.8 *업데이트*: PREMIUM 9구멍 시연, 상자 고정 자세, 화면 모델과 실시간 검출 (12/02)

기능 동결일에 시연 범위를 줄이고, 카메라 없이도 끝까지 돌 수 있게 상자 꺼내기를 고정 자세로 더했습니다. 화면에는 셀 물건이 보이는 로봇 모델과 리얼센스 실시간 검출 영상을 넣었습니다 (🟢 12/02, 문강호 측정·반영. 설정 값은 A가 정함).

- **시연 범위 (🟢 12/02)**: 맞춤 주문 대신 **보관 판의 블록 9개를 PREMIUM 상자 구멍 9개에** 차례로 넣습니다. 주문 로직은 그대로 두고 나중에 다시 씁니다.
  - 보관 판: 2x2 두 개(S4 빨강, S9 초록), 1x2 네 개(S5 노랑 2, S6 노랑, S7 보라, S8 주황), 1x1 세 개(S1~S3) → PREMIUM 구멍 0~1 / 2~5 / 6~8.
  - `products.yaml`: S5 를 `2x2_blue` 에서 `1x2_yellow_2` 로 바꿨습니다. 원래 설계로 돌아갈 때를 위해 `2x2_blue` 줄은 `# 12-02 전` 주석으로 남겼습니다.
  - 비전은 블록을 `<크기>_<색>` 으로 견줍니다(`config.block_kind_of`). 같은 품목 코드를 두 자리에 쓰면 시작하지 않습니다.
  - `cell.yaml` `HOLE_ABOVE_*`·`HOLE_PLACE_*` 이름을 BOX_VIEW 영상으로 확인해 구멍 번호에 맞게 바꿨습니다 (0↔1, 2↔3, 4↔5, 6↔8).
- **시연 모드 (`task.yaml` `demo_mode: true`, 12/02 박봉현)**: 대시보드 주문 버튼을 누르면 `demo_sequence` 순서(S2 → 8, S1 → 7, … S4 → 0, 작은 것부터)로 고정 자세 Pick·Place 만 합니다. 시작할 때의 자가 점검과 재고파악은 그대로 하고, 순서 계획·상자 꺼내기·품질검사는 건너뜁니다.
- **상자 집기·지그 놓기 고정 자세 (🟡 12/02, 계산값)**: 블록과 같은 방식으로 `Pick(SOURCE_BOX)`·`Place(TARGET_JIG)` 를 `cell.yaml` 점으로 합니다. 상자 손잡이는 긴 벽 가운데의 덧댄 판(벽 4 + 판 4 = 8 mm, `boxes.yaml` `structure.grip.wall_thickness_mm` 8.0)입니다.

  | 키 (`cell.yaml`) | 값 | 쓰는 곳 |
  |---|---|---|
  | `poses_deg.BOX_ABOVE_PREMIUM` | 계산값 (Tool 0 플랜지 z 250 mm) | 상자 대기 자리 위 MoveJ |
  | `taught_points_mm.BOX_PICK_PREMIUM` | [-222.0, -446.0, 126.0] | 손잡이를 잡는 점 (MoveL 하강) |
  | `poses_deg.JIG_ABOVE` | 계산값 | 지그 위 MoveJ |
  | `taught_points_mm.JIG_PLACE` | [-218.9, 484.0, 170.5] | 지그에 내려놓는 점 |
  | `BOX_ABOVE_BASIC`, `BOX_PICK_BASIC` | null | BASIC 은 아직 없음 (부르면 208) |

  ```bash
  # cmd 서버와 motion_node(dry_run:=false)를 켠 뒤, 상자만 따로
  ros2 run kitting_motion pick_place --box PREMIUM --jig
  ```

- **셀 값 (🟡 12/02, 사진 추정 ±2~3 cm)**: `box_stage` PREMIUM [-0.30, -0.45, -0.045]·BASIC [-0.34, -0.63, -0.045] (yaw -90), `box_jig` [-0.2205, 0.5590, -0.002] (yaw -178.8), `ng_tray` 중심 [0.21, 0.41], `floor_z_m` 0.125 (아래 주의 2). 보관 자리 `floor_z_m` 은 실물 detect_block 측정으로 -0.074 입니다.
- **launch 인자 (12/02)**: `motion`(motion_node, 기본 true), `dry_run`(기본 **true**, 로봇에 명령을 보내지 않음), `task_manager`(기본 true), `robot_state_publisher`(기본 true, 비전 TF 에 필요). 실제로 움직일 때는 `dry_run:=false` 를 꼭 줍니다 (9.1).
- **화면 로봇 모델 (🟢 12/02)**: `camera.html` 의 로봇 모델은 대시보드 서버가 시작할 때 순정 URDF 에 `cell.yaml`·`hand_eye.yaml` 값을 붙여 만듭니다 (`GET /api/robot-model.urdf`, `kitting_dashboard/cell_model.py`). 그리퍼, 손목 카메라, 작업대·보관 테이블, 보관 자리, 상자 대기 자리, 지그, NG 판, 고정 웹캠(C922, `WEBCAM_CHECK` 자세의 손가락 끝을 바라보는 참고 위치)이 보입니다. 만들다 실패하면 순정 URDF 를 보여 줍니다. TF 는 그대로 `robot_state_publisher`(순정 URDF)가 냅니다.
- **리얼센스 실시간 검출 (🟢 12/02)**: 리얼센스 칸은 처음부터 **[실시간 검출]** 로 열립니다 ([원본] 으로 바꿀 수 있음). `kitting_vision` 이 `/vision/live_image` 로 컬러 영상(15 장/s)마다 검출 표시를 얹어 보냅니다. 표시는 2 Hz 로 새로 고칩니다.
  - 색 블록: 그 색의 상자와 `red 1x2` 같은 이름 (크기는 깊이로 잰 mm).
  - 상자 마커와 `boxes.yaml` 구멍 경계: 빈 구멍 초록, 찬 구멍 빨강, `PREMIUM 1/9 filled`.
  - 기준 마커: 노랑 `ref`.
  - 서비스가 판정하면 그 판정 그림(`/vision/debug_image` 와 같은 그림)이 2초 동안 나옵니다.
  - 설정: `vision.yaml` `processing.live_view_hz`(검출, 기본 2, 0 이면 끔, 최대 5), `live_view_fps`(영상, 기본 15, 최대 30), `dashboard.yaml` `realsense_live_topic`.
  - 비전 노드가 꺼져 있으면 원본 영상을 대신 보여 줍니다.

**주의사항**:

1. **`dry_run` 기본값 (모두)**: launch 의 `dry_run` 기본값은 true 입니다. 로봇을 움직이려면 `dry_run:=false` 를 명령줄에 줍니다.
2. **Tool 0 과 좌표 경로 (B·C)**: `cell.yaml` `robot.tool_num` 이 0 이라 좌표로 보내는 Pick·Place 는 **플랜지**를 그 높이로 보냅니다. 그래서 `ng_tray.floor_z_m` 은 실제 판 윗면(약 -0.030)이 아니라 손가락 길이 155 mm 를 더한 **0.125** 입니다. 좌표 경로 키에 손가락 끝 실제 높이를 넣으면 손가락이 테이블에 박힙니다. `tool_num` 을 1 로 바꾸면 이 값들을 다시 정합니다.
3. **상자 키는 계산값 (모두)**: `BOX_ABOVE_PREMIUM`·`BOX_PICK_PREMIUM`·`JIG_ABOVE`·`JIG_PLACE` 는 교시가 아니라 사진·교시 점에서 계산한 값입니다. 처음에는 속도 10 % 로 위 자세까지만 보내 손가락이 손잡이 판을 사이에 두는지 보고, 어긋나면 WebApp 조그로 맞춘 값으로 바꿉니다. 손가락은 덧댄 판 높이 안에서 닫혀야 합니다.
4. **시연 모드와 상자 꺼내기 (C·D)**: `demo_mode: true` 는 상자 꺼내기를 건너뜁니다(박봉현 수정 중). 그동안은 상자를 사람이 지그에 두거나, 시작 재고파악이 끝나 IDLE 이 된 뒤 주문 전에 위 `pick_place --box PREMIUM --jig` 를 돌립니다.
5. **자가 점검의 카메라 보정 건너뜀 (A)**: 기준 마커가 떨어져 `vision.yaml` `calibration.check_enabled` 를 false 로 두었습니다. CheckCalibration 은 영상을 받지 않고 OK 로 답합니다. 마커를 다시 붙이고 `cell.yaml` `ref_marker` 를 다시 잰 뒤 true 로 돌립니다.
6. **로봇 모델은 `cell.yaml` 을 따름 (모두)**: 화면 모델용 URDF 를 손으로 고치지 않습니다. `cell.yaml` 값을 바꾸고 대시보드를 다시 켜면 모델이 따라옵니다 (12/02 문강호 규칙).
7. **실시간 검출 부하 (A)**: 보는 화면이 없으면 그리지 않고, 서비스 처리 중에는 검출을 쉽니다. PC 가 느리면 `live_view_fps` 를 낮추거나 `live_view_hz: 0` 으로 끕니다. 로봇이 움직이는 동안 표시는 영상보다 최대 0.5초 늦게 따라옵니다.

## 8. 파트 담당에게 넘긴 것

v0.8 개정(11/24 실물 결과 반영)에서 공통 문서에는 다른 파트와 닿는 것만 넣고, 파트 안의 세부는 파트 담당이 정하도록 넘겼습니다. 정해지면 해당 파트 문서에 반영하고, 공통 문서에 닿는 것만 다음 개정에서 함께 고칩니다. v0.7에서 넘긴 항목 중 그리퍼 대응표(11/24 확정), 상자 마커 대안(상자 안 15 mm 마커로 해결), 정지 명령 문자열(`StopMotion()`, 11/24 확정)은 끝났습니다.

| 파트 | 넘긴 것 | 참고 |
|---|---|---|
| B 임현진 | 상자 꺼내기의 잡는 깊이, 열림 폭, 속도(`Pick(SOURCE_BOX)`, `Place(TARGET_JIG)`)와 확인 시험 V9용 RT 항목 추가 | D09 5.3, 5.4, D03 V9 |
| B 임현진 | 떨어뜨려 넣는 높이 키 이름(`release_above_plate_mm`를 그대로 쓸지), 가이드 벽 위로 나온 부분만 잡는 다시 집기 깊이 | D09 5.1, 5.3, D03 V7·V10 |
| B 임현진 | 충돌 물체 크기(상자 대기 자리 `box_stage` 등)와 L 지그에서 `box_jig`까지의 오프셋 | D09 7.4, 9.1, D13 8.2 |
| B 임현진 | `Pick(SOURCE_POSE, top_pose)`로 구멍·자리 밖 블록을 집는 동작의 접근 높이와 속도 (v0.7에서 넘긴 것) | D07 7절, D09 |
| C 박준영 | 자리 다시 보기 허용치(`same_height_tol`, `same_xy_tol_mm`), 상자 꺼내기 중 정지 뒤 RETRY의 세부, 데이터 클래스 필드 | D10 5.2, 6.1 |
| C 박준영 | `mode:=fake`일 때 `motion:=` 인자와 가짜 Command Server로 B를 시험하는 경로 (v0.7에서 넘긴 것) | 브랜치 `feature/task-order-flow`, D06 9절 |
| D 박봉현 | `products.yaml`의 `display_name` 키, 상자 꺼내기 기록의 SQL `hole_index` −1 | D10 7절, 8.3 |
| D 박봉현 | 화면 세부(글자, 색, 배치)와 "상자 꺼내는 중" 표시 | D11 5절, 6절 |
| D 박봉현 | 상자 대기 자리 받침 제작(DWG-09)과 새 구조 상자의 재질·구멍 여유 | D12 6.4, 8절, D08 10절 7번 |
| 전원 | 실측 후 기입할 값: 구멍 좌표(제안 ±5 mm, BASIC은 2x2 옆 마커 기준으로 새로), 상자 대기 자리 치수, TCP 핀 확인(CT-2), 보관 테이블 위치 | D12 11절, D03 9절 10·13·14번 |

추가 작성 예정

## 9. 실행 순서 

### 9.1 빠른 시작

실물 시연 (12/02 기준, PREMIUM 9구멍). 터미널마다 `source install/setup.bash` 를 먼저 합니다.

```bash
# 1) FAIRINO cmd 서버 (따로 켠다, 7.2.7)
# 2) 전체 실행. 로봇을 움직이려면 dry_run:=false
ros2 launch kitting_bringup kitting.launch.py mode:=real dry_run:=false
# 3) 브라우저: http://127.0.0.1:8000/camera.html (리얼센스 실시간 검출, 로봇 모델)
#    시작 자가 점검과 재고파악이 끝나 IDLE 이 되면 대시보드에서 주문 → task.yaml demo_sequence 순서로 9개
```

- 작업 흐름 없이 고정 자세만 시험할 때: `task_manager:=false` 로 띄우고 `ros2 run kitting_motion pick_place ...` (7.2.7, 7.2.8).
- 로봇 없이 흐름만 볼 때: `ros2 launch kitting_bringup kitting.launch.py` (mode:=fake 기본값).
- `cell.yaml` 을 바꾸면 해당 노드와 대시보드를 다시 켭니다 (설정은 시작할 때 한 번 읽음).

### 9.2 처음 clone한 뒤

GitHub 기본 브랜치는 `main`(초기 커밋만 있음)이므로 `develop`을 받는다. 저장소 폴더가 곧 colcon 작업 공간이다.

```bash
git clone -b develop https://github.com/unitydt-ros2-class2-2026/makingrobot_main_project_03.git
cd makingrobot_main_project_03
```

Git 훅을 켜기 위해 한 번만 실행한다.

```bash
bash scripts/setup-git-hooks.sh
```

각 패키지의 `package.xml`에 적힌 의존 패키지를 한 번에 설치한다. `py_trees`(C 작업 흐름), `realsense2_camera`(A 손목 카메라), `web_video_server`(D 웹캠), `python3-fastapi`·`python3-uvicorn`(D 화면) 등이 여기서 설치된다. rosdep을 처음 쓰는 PC는 앞의 두 줄도 실행한다.

```bash
sudo rosdep init        # PC마다 처음 한 번만. 이미 했으면 나오는 오류는 무시한다
rosdep update
source /opt/ros/humble/setup.bash
rosdep install --from-paths src --ignore-src -r -y
```

빌드하고 환경을 불러온다. `source`는 새 터미널마다 다시 한다.

```bash
colcon build --symlink-install
source install/setup.bash
```

- 파트에서 새 의존 패키지를 쓰게 되면 자기 `package.xml`에 `<exec_depend>`로 적는다. 그러면 위 rosdep 한 줄로 모두의 PC에 설치된다.
- 화면(`kitting_dashboard`)의 pip·npm 의존성은 rosdep 대상이 아니다. `src/kitting_dashboard/README.md`를 따른다.
- FAIRINO 공식 패키지(`fairino_msgs` 등, frcobot_ros2)는 apt에 없으므로 따로 빌드하고 `source`한다. 가짜 노드 중에서는 `fake_cmd_server`만 이것이 필요하다 (`src/kitting_fake/package.xml` 주석).

추가 작성 예정
