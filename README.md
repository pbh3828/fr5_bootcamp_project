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
| M3 주문 1건 | 11/25 | 🟡 UI 주문부터 상자 완성까지 (01~05) |
| M4 검사·복구·기록 | 11/27 | 🟡 06~08, 보충 요청, 틀린 품목 회수 |
| M5 시연 준비 | 12/1 | 🟡 연속 주문, 오류 약 20회 주입해 자동 복구율 측정 |

## 2. 시스템 아키텍처

파트마다 패키지 하나를 맡고, C(kitting_task_manager)가 흐름을 지휘합니다. 화면(D)은 C하고만 주고받으며, **화면 E-STOP 하나만 B를 바로 부릅니다** (🟢 11/19 확정, 빨간 굵은 선).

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
        usb["USB 웹캠 C920 🟢"]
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

| 파트 | 패키지 · 노드 | 담당 | 하는 일 |
|---|---|---|---|
| A 비전 | `kitting_vision` | 문강호 | 요청이 올 때만, 로봇이 멈춘 뒤 영상으로 블록·상자·재고 판정, Hand-Eye TF |
| B 모션 | `kitting_motion` | 임현진 | Command Server로 로봇·그리퍼 제어, `/joint_states`·`/robot/status`, 단위 변환 |
| C 흐름·복구 | `kitting_task_manager`, `kitting_fake` | 박준영 | 주문 검사, 순서 계획, 행동 트리, 결과 코드 처리, 재고 표, 가짜 노드 |
| D 화면·데이터 | `kitting_dashboard`, `kitting_recorder` | 박봉현 | 화면 서버, 기록(SQLite·보고서), 통합, 고정 웹캠 |
| W 웹캠 | `kitting_webcam` | 박봉현 (D) 🟢 11/19 | 고정 웹캠 C920 영상 발행. 이송 중 든 블록 확인은 🟢 M3까지 끔(11/23 확정, 그동안 C가 건너뜀), 그 뒤 켤지는 V4로 정함. 🔴 위치 미정 |

## 3. 주문 1건 처리 흐름

정상 흐름(3.1)과 예외 처리(3.2)를 나눠 그렸습니다. 구멍 하나는 ⑥~⑪ 여섯 단계를 거치고, 구멍은 `hole_index` 순서로 채웁니다 (D02, D06 4절, D03 FR-307). 블록은 상자 윗판 3 mm 위에서 놓아 떨어뜨립니다 (🟢 11/19 드롭인). 상자는 관리자가 손으로 지그에 놓고, 상자 위 마커 ID(10 BASIC, 11 PREMIUM)로 종류를 확인합니다 (🟢 11/23). 구멍마다 진행 상태는 `TaskState.hole_status`로 화면에 보냅니다 (🟢 11/23).

### 3.1 패키지 구성
![패키지 구성도](/docs/visuals/MakingRobot_261123_structure.png)
![주문 흐름도](/docs/visuals/MakingRobot_261123_flowchart.png)

### 3.2 정상 흐름

```mermaid
flowchart TD
    classDef step fill:#F5F7FA,stroke:#6B7280,color:#1F2937
    classDef ok fill:#E8F5E9,stroke:#2E7D32,color:#1F2937
    classDef retry fill:#FDF3DC,stroke:#C27C0E,color:#1F2937
    classDef reject fill:#EEF1F5,stroke:#475569,color:#1F2937

    start(["시작 · 노드 연결"]) --> s00["00 자가 점검<br/>그리퍼 · 보정 (실패 211)"]
    s00 --> scan["시작 재고파악<br/>보관대 전체 촬영"]
    scan --> idle(["IDLE · 주문 대기"])
    idle -->|"/order/submit"| s01["01~03 주문 접수<br/>상자 · 구멍 · 품목 · 재고"]
    s01 -->|"걸림"| rej["4xx 요청 거부<br/>로봇은 안 움직임"]
    s01 -->|"통과 · order_id 발급"| s04["04 상자 확인 · 순서 계획<br/>LocateBox(마커 10·11)<br/>순서는 hole_index"]

    subgraph HOLE["05 구멍마다 반복"]
        h6["⑥ 자리 관찰<br/>DetectBlock"] --> h7["⑦ 집기 (2x2는 손잡이)<br/>파지 확인 ①"]
        h7 --> h8["⑧ 자리 다시 보기<br/>높이 변화 확인"]
        h8 --> h9["⑨ 이송<br/>파지 확인 ②"]
        h9 --> h10["⑩ 내려 넣기 (드롭인)<br/>파지 확인 ③"]
        h10 --> h11["⑪ 끼운 직후 확인<br/>InspectBox"]
        h11 -->|"빈 구멍 · 떨어진 블록"| h12["다시 끼우기 🟢<br/>Pick(SOURCE_POSE)<br/>같은 구멍 · 시도 +1<br/>끼운 뒤 다시 확인"]
    end

    s04 --> h6
    h11 -->|"채워짐"| more{"남은 구멍?"}
    h12 --> more
    more -->|"예 · 다음 구멍"| h6
    more -->|"아니오"| s06["06 완성 상자 검사<br/>최대 3번"]
    s06 -->|"고칠 구멍"| s07["07 복구<br/>NG 트레이 · 다시 집어 넣기<br/>구멍마다 1번 🟢"]
    s07 --> s06
    s06 -->|"모두 합격"| s08["08 보고서 · HOME<br/>DONE"]
    s08 --> next(["IDLE · 다음 주문"])
    rej --> back(["IDLE로 돌아감"])

    class start,idle,s00,scan,s01,s04,h6,h7,h8,h9,h10,h11,s06,next,back step
    class h12 retry
    class more step
    class s08 ok
    class s07 retry
    class rej reject
    style HOLE fill:transparent,stroke:#1D4ED8
```

### 3.3 예외 처리

결과 코드의 백의 자리로 처리가 갈립니다: 🟢 1xx 재시도 · 2xx 즉시 정지 · 3xx 보충 대기 · 4xx 요청 거부 (D06 5절, D07 3절). 관리자 화면에는 그 상황에서 쓸 수 있는 버튼만, 한 창에 최대 4개 나옵니다 (🟢 11/23, D11 6절). 실패 창은 재시도 · 다음으로 건너뛰기 · 확인 후 계속 · 주문 중단, 보충 창은 보충 완료 · 주문 중단입니다. 시스템 오류 사례 번호는 자리 이름 S1~S9와 겹치지 않게 X1~X4로 씁니다 (🟢 11/23).

```mermaid
flowchart TD
    classDef step fill:#F5F7FA,stroke:#6B7280,color:#1F2937
    classDef stop fill:#FBEBEB,stroke:#C62828,color:#7F1D1D
    classDef wait fill:#E2F0F8,stroke:#1B78A8,color:#1F2937
    classDef reject fill:#EEF1F5,stroke:#475569,color:#1F2937
    classDef ok fill:#E8F5E9,stroke:#2E7D32,color:#1F2937

    fail["단계 실패<br/>결과 코드 하나로 판단"] --> cls{"백의 자리"}
    cls -->|"1xx"| left{"이 구멍<br/>시도 남음?"}
    cls -->|"2xx · 211 포함"| op{{"WAITING_OPERATOR<br/>상황에 맞는 버튼만"}}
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

팀원 인터페이스 정의서 수정본 기준 (🟢 11/19 확정). 화면 E-STOP은 편의 정지이며, 안전 장치는 제어기의 물리 비상정지 버튼입니다.

```mermaid
sequenceDiagram
    autonumber
    participant D as 관리자 화면 (D)
    participant C as kitting_task_manager (C)
    participant B as kitting_motion (B)
    participant R as Command Server
    D->>B: /motion/emergency_stop (화면 E-STOP 버튼)
    B->>R: 정지 명령 (그리퍼는 열지 않음)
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
| 식별자 | 품목 코드 `<크기>_<색>` 소문자(예: `1x2_purple`), 자리 `S1~S9`, 구멍 `hole_index` 0부터, 시스템 오류 사례 `X1~X4`. '칸'은 쓰지 않음 | 🟢 11/18 · 품목 9종과 S1~S9는 11/19 · X는 11/23 |
| 좌표계 | 모든 Pose는 `base_link` 기준. Hand-Eye는 A가 손목 끝 링크 → `camera_link` 정적 TF로 발행 | 🟢 11/18 · 🔴 링크 이름 |
| 단위 | 인터페이스는 m, rad, 초, 쿼터니언. mm·도 변환은 `kitting_motion` 안의 한 모듈에서만 | 🟢 11/18 |
| 설정 값 단위 | 설정 파일 키 끝에 단위(`_mm`, `_deg`, `_s`)를 붙이고 읽을 때 m, rad, 초로 바꿈. 메시지에서 사람이 읽는 값도 필드 이름 끝에 단위를 붙임 (CONVENTIONS 3절, D07 8절 1번) | 🟢 설정 키 11/19 · 메시지 필드 11/23 |
| 결과 코드 | 숫자 하나로 판단하고 문자열은 비교하지 않음. 백의 자리 = 처리 분류. 화면 E-STOP은 210, 보정 점검 실패는 211 | 🟢 11/18 · 210은 11/19 · 211은 11/23 |
| 시도 횟수 | 구멍마다 따로, 처음 1번 + 재시도 2번 = 최대 3번(task.yaml `attempts`), 3xx는 세지 않음. 07 복구에서는 구멍마다 1번만 더(`recovery_attempts`) | 🟢 3xx 제외 11/18 · 나머지 11/23 |
| 호출 경로 | C가 지휘, D는 C하고만. 예외는 화면 E-STOP(D → B `/motion/emergency_stop`). 정지 해제 `/motion/reset_stop`은 C만 | 🟢 11/18 · E-STOP 11/19 |
| 로봇 이동 | 실물은 Command Server로만 움직임. MoveIt 2는 시뮬레이션과 CheckReach에만 | 🟢 11/18 |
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

모든 문서는 같은 세트 번호(현재 v0.7)로 함께 배포합니다. 파일 이름은 `MakingRobot_문서유형_버전`입니다. '팀이 정할 것'은 각 문서 끝의 미정 항목 수이며, 같은 항목이 여러 문서에 걸쳐 있을 수 있습니다. 구분은 🧭 공통 기준 문서(팀 전체가 지킴)와 📝 파트 계획 문서(참고용, 담당 자율)입니다.

| 번호 | 문서 | 구분 | 파일 | 주 담당 | 팀이 정할 것 |
|---|---|---|---|---|---|
| D01 | 기획서 | 🧭 | [docs/](docs/temp/MakingRobot_기획서_v0.7.pdf) | 전체 | 3 |
| D02 | 서비스 시나리오 명세서 | 🧭 | [docs/](docs/temp/MakingRobot_서비스시나리오명세서_v0.7.pdf) | C | 3 |
| D03 | 요구사항 명세서 (SRS) | 🧭 | [docs/](docs/temp/MakingRobot_SRS_v0.7.pdf) | 전체 | 4 |
| D04 | WBS·일정표 | 🧭 | [docs/](docs/temp/MakingRobot_WBS_v0.7.pdf) | 전체 | - |
| D05 | 시스템 아키텍처 | 🧭 | [docs/](docs/temp/MakingRobot_시스템아키텍처_v0.7.pdf) | 전체 | 6 |
| D06 | 시스템 설계서 | 🧭 | [docs/](docs/temp/MakingRobot_시스템설계서_v0.7.pdf) | C | 6 |
| D07 | 통신 인터페이스 명세서 | 🧭 | [docs/](docs/temp/MakingRobot_통신인터페이스명세서_v0.7.pdf) | C (전원 검토) | 7 |
| D08 | 상세설계서: 비전 | 📝 | [docs/](docs/temp/MakingRobot_상세설계서_비전_v0.7.pdf) | A | 6 |
| D09 | 상세설계서: 로봇 제어 | 📝 | [docs/](docs/temp/MakingRobot_상세설계서_로봇제어_v0.7.pdf) | B | 9 |
| D10 | 상세설계서: planner·데이터 | 📝 | [docs/](docs/temp/MakingRobot_상세설계서_planner데이터_v0.7.pdf) | C · D | 1 |
| D11 | GUI 설계서 | 📝 | [docs/](docs/temp/MakingRobot_GUI설계서_v0.7.pdf) | D | 4 |
| D12 | 셀 배치·제작 도면과 부품표 | 🧭 | [docs/](docs/temp/MakingRobot_셀배치도면과부품표_v0.7.pdf) | B · D | 10 |
| D13 | 캘리브레이션 절차서 | 📝 | [docs/](docs/temp/MakingRobot_캘리브레이션절차서_v0.7.pdf) | B · A | 9 |

D14 이후 문서(위험성 평가서, QA Sheet, 운영·시연 절차서, 결과보고서, 발표자료 등)는 아직 이 세트에 들어 있지 않습니다.

## 8. 파트 담당에게 넘긴 것

공통 문서 개정(v0.7)에서 다루지 않고 파트 담당이 정하도록 넘긴 항목입니다. 정해지면 해당 파트 문서에 반영하고, 공통 문서에 닿는 것만 다음 개정에서 함께 고칩니다.

| 파트 | 넘긴 것 | 참고 |
|---|---|---|
| B 임현진 | 팀원 측정 그리퍼 대응표(11/20)를 `gripper.yaml`의 `percent_to_mm`에 언제 어떻게 넣을지 | D13 4.1 (CT-1 미실시), D09 9.2 |
| B 임현진 | `Pick(SOURCE_POSE, top_pose)`로 구멍·자리 밖 블록을 집는 동작의 접근 높이와 속도 | D07 7절, D09 |
| C 박준영 | `mode:=fake`일 때 `motion:=` 인자와 가짜 Command Server로 B를 시험하는 경로 | 브랜치 `feature/task-order-flow`, D06 9절 |
| A 문강호 | 상자 위에 마커를 붙일 수 없을 때의 대안(지그 옆 마커와 2x2 구멍 수로 키트 구별) | D08 11절 8번 |
| 전원 | 11/23 실측 뒤 정할 값: 손목 링크 이름·오일러 순서·TCP, 보관 테이블 위치, RealSense 토픽 이름, 정지 명령 문자열 | D07 9절, D03 9절 10번 |
| D 박봉현 | 상자 재질(구멍 여유 시험 뒤) | D12, D08 11절 7번 |

추가 작성 예정

## 9. 실행 순서 

### 9.1 빠른 시작

작성 예정

### 9.2 처음 clone한 뒤

Git 훅을 켜기 위해 한 번만 실행한다.

```bash
bash scripts/setup-git-hooks.sh
```