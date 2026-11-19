# makingrobot_main_project_03
MakingRobot팀의 Fairino FR5 매니퓰레이터 프로젝트 진행에 사용되는 저장소입니다.


# 시스템 구조

```mermaid
flowchart TB
    classDef pa fill:#E0F2EF,stroke:#0F766E,color:#1F2937
    classDef pb fill:#FDEBDD,stroke:#C2410C,color:#1F2937
    classDef pc fill:#E3EBFD,stroke:#1D4ED8,color:#1F2937
    classDef pd fill:#F1E5FB,stroke:#7E22CE,color:#1F2937
    classDef pw fill:#ECEDEF,stroke:#4B5563,color:#1F2937,stroke-dasharray:5 4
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

    subgraph PW["W · 선택 🔴"]
        web["kitting_webcam<br/>이송 중 든 블록 확인"]
    end

    subgraph PR["D · 기록"]
        rec["kitting_recorder<br/>기록은 이 노드만"]
        db[("kitting.db<br/>보고서 JSON · CSV")]
    end

    subgraph EXT["공식 패키지 · 장치"]
        rs["realsense2_camera<br/>D435 손목 카메라"]
        cmd["ros2_cmd_server<br/>FR5 + PGEA-100-40"]
        mg["move_group<br/>IK · 충돌 확인만"]
        usb["USB 웹캠"]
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
    web -.- usb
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
    style PW fill:transparent,stroke:#4B5563,stroke-dasharray:5 4
    style EXT fill:transparent,stroke:#9CA3AF
    style COM fill:transparent,stroke:#9CA3AF
    linkStyle 1,6 stroke:#C62828,stroke-width:3px
```