# makingrobot_main_project_03
MakingRobot 팀의 FAIRINO FR5 매니퓰레이터 프로젝트 저장소이다.
[GitHub 저장소 이동](https://github.com/unitydt-ros2-class2-2026/makingrobot_main_project_03)

![시연 중 대시보드 camera 페이지](docs/visuals/MakingRobot_261203_demo_camera_page.gif) <br />
> ***무인 선물 세트 키팅 로봇 시연:*** <br />
  *대시보드 camera 페이지. 왼쪽은 손목 카메라의 실시간 검출, 가운데는 `cell.yaml`로 만든 3D 셀 모델, 오른쪽은 고정 웹캠이다. 보관대에서 블록 하나를 집어 상자 구멍에 넣고 돌아오는 한 번의 동작이다 (실제 시간의 약 12배속).*

| 항목 | 내용 |
|---|---|
| 프로젝트 | 무인 선물 세트 키팅 로봇 |
| 팀 | MakingRobot (문강호, 임현진, 박준영, 박봉현) |
| 기간 | 2026-11-18 ~ 2026-12-04 (기능 마감 12-03, 발표 12-04) |
| 로봇 | FAIRINO FR5 + DH PGEA-100-40 그리퍼 + RealSense D435 손목 카메라 + Logitech C922 고정 웹캠 |
| 환경 | Ubuntu 22.04, ROS 2 Humble, Python 3.10 |
| 상태 표기 | ● 구현 · ○ 미구현 |

---
# 목차
> [1. 프로젝트 소개](#1-프로젝트-소개) <br />
  [2. 서비스 시나리오](#2-서비스-시나리오) <br />
  [3. 일정과 마일스톤](#3-일정과-마일스톤) <br />
  [4. 하드웨어 구성](#4-하드웨어-구성) <br />
  [5. 소프트웨어 구성](#5-소프트웨어-구성) <br />
  [6. 시스템 아키텍처](#6-시스템-아키텍처) <br />
  [7. ROS 2 패키지 구조](#7-ros-2-패키지-구조) <br />
  [8. Topic / Service / Action](#8-topic--service--action) <br />
  [9. 작업 흐름과 셀 상태](#9-작업-흐름과-셀-상태) <br />
  [10. 비전](#10-비전) <br />
  [11. 로봇 제어](#11-로봇-제어) <br />
  [12. 작업 관리와 기록](#12-작업-관리와-기록) <br />
  [13. 화면](#13-화면) <br />
  [14. 안전](#14-안전) <br />
  [15. 캘리브레이션](#15-캘리브레이션) <br />
  [16. 설치 방법](#16-설치-방법) <br />
  [17. Build 방법](#17-build-방법) <br />
  [18. 실행 방법](#18-실행-방법) <br />
  [19. 시험 결과](#19-시험-결과) <br />
  [20. 알려진 문제와 향후 개선](#20-알려진-문제와-향후-개선) <br />
  [21. 설계 문서](#21-설계-문서) <br />
  [22. 팀원 및 역할](#22-팀원-및-역할) <br />
  [23. 시연 영상](#23-시연-영상) <br />

---
# 1. 프로젝트 소개

## 1-1. 개요
사람이 상주하지 않는 작업 공간에서, 운영자가 화면에서 선물 세트를 주문하면 FR5가 빈 상자를 상자 대기 자리에서 꺼내 지그에 놓고, 보관대의 나무 블록(상품)을 집어 상자 구멍에 떨어뜨려 넣은 뒤 보고서를 남긴다. 손목 카메라(RealSense D435)로 블록·상자·재고를 판정하고, 결과 코드 하나로 재시도와 정지를 가른다.

![셀 전경](docs/visuals/MakingRobot_261203_cell_photo.jpg) <br />
> ***셀 전경:*** <br />
  *FR5와 작업대, 보관 테이블. 보관대(테이프 테두리 420 × 260 mm) 안에 블록 9자리가 있고, 오른쪽에 PREMIUM 상자가 있다.*

| 블록 크기 | 상품 (색) | 상자 구멍 |
|---|---|---|
| 1x1 (25 × 25 mm) | 참치 3종: 살코기 (노랑), 고추 (보라), 야채 (주황) | 1x1 구멍 |
| 1x2 (25 × 50 mm) | 햄 3종: 오리지널 (노랑), 저염 (보라), 치즈 (주황) | 1x2 구멍 |
| 2x2 (50 × 50 mm, 손잡이 달림) | 기름: 참기름 (빨강), 식용유 (초록) | 2x2 구멍 |

## 1-2. 목표
- 화면 주문 한 건으로 빈 상자 꺼내기부터 구멍 9개 채우기, 보고서까지 사람 손 없이 한 번에 끝낸다.
- 손목 카메라(Eye-in-Hand)와 ArUco 마커, 색·깊이 영상으로 블록 종류·위치, 상자 종류·자세, 보관대 재고를 판정한다.
- 모든 실패를 결과 코드 하나로 나타내고, 백의 자리로 재시도 · 즉시 정지 · 보충 대기 · 요청 거부를 가른다. 사람이 누르는 버튼은 그 상황에서 쓸 수 있는 것만 보여 준다.
- 로봇과 카메라 없이도 가짜 노드와 오류 주입으로 같은 작업 흐름을 시험한다.
- 주문, 시도, 이벤트, 재고, 판정 영상을 SQLite에 남기고 화면에서 조회한다.

## 1-3. 실물에서 도는 범위
> 시연 모드(`task.yaml` `demo_mode: true`)로 PREMIUM 상자를 교시 자세로 꺼내 지그에 놓고, 보관대의 블록 9개를 정해진 순서로 구멍 9개에 넣은 뒤 보고서를 남긴다 ([9-2](#9-2-시연-흐름-지금-설정)). 작업 중에는 화면 E-STOP과 웹캠 사람 감지 정지가 로봇을 멈출 수 있다. 주문 내용대로 계획하고 카메라 판정, 품질검사, 복구까지 하는 정상 흐름([9-3](#9-3-정상-흐름-demo_mode-false))은 코드로 구현되어 가짜 노드로 시험했고, 실물에서는 돌리지 않았다.

[▲ 목차](#목차)

---
# 2. 서비스 시나리오

## 2-1. 시연 시나리오 (실물)
1. **켜기와 자가 점검**:
   - Command Server와 `kitting.launch.py`를 켜면 작업 관리 노드가 00 자가 점검을 한다. 로봇 연결(`/robot/status`)을 확인하고 BOX_VIEW 자세로 가서 보정 상태를 본다.
   - 이어서 SHELF_VIEW_ALL 자세에서 보관대 한 장을 찍어 자리별 재고를 세고(시작 재고 스캔), 주문 대기(IDLE)가 된다.
2. **주문**:
   - 운영자가 main 페이지에서 Premium 세트와 상품별 수량(합 9개)을 고르고 [선택 완료] → [OK]를 누른다.
   - 작업 관리 노드가 주문 번호(`ORD-0001` 형식)를 붙여 접수한다. 시연 모드에서는 주문 내용은 기록만 하고 정해진 순서로 채운다.
3. **상자 꺼내기**: 상자 대기 자리의 PREMIUM 상자를 긴 벽 가운데 손잡이 판으로 잡아 지그에 놓는다 (교시 자세).
4. **구멍 9개 채우기**: `demo_sequence`의 자리 → 구멍 순서대로 블록을 집고, 구멍 위에서 그리퍼를 75 % 열어 떨어뜨려 넣은 뒤 올라가 완전히 연다.
5. **보고서와 대기**: 08 단계에서 주문 보고서를 내고 HOME으로 돌아가 DONE → IDLE이 된다. 기록은 record 페이지에서 본다.
6. **사람이 하는 일**: 완성 상자 꺼내기, 상자 대기 자리에 빈 상자 놓기, 보관대 보충, 관리자 확인 버튼 누르기.

## 2-2. 정상 시나리오 (설계, 가짜 노드로 시험)
- 주문 내용을 검사(상자 종류, 구멍 크기, 품목, 재고)하고 통과하면 구멍 순서를 계획한다.
- 상자 대기 자리를 보고(LocateBox) 상자를 꺼내 지그에 놓은 뒤 다시 확인한다.
- 구멍마다 자리 관찰(DetectBlock) → 집기와 그리퍼 간격 확인 → 자리 다시 보기 → 이송 → 떨어뜨려 넣기 → 끼운 직후 확인(InspectBox)을 한다.
- 모든 구멍을 채우면 06 완성 상자 검사(최대 3번)와 07 복구(NG 판에 버리고 다시 넣기)를 거쳐 08 보고서로 끝낸다.

## 2-3. 예외 시나리오
- **자동 재시도 (1xx)**: 블록을 못 찾음, 틈이 없음, 빈손, 폭 이상, 놓침, 덜 끼워짐, 다른 블록, 빈 구멍. 구멍마다 처음 1번 + 재시도 2번까지 스스로 다시 한다.
- **즉시 정지 (2xx)**: 자리 품목 다름, 낙하, 상자 문제, 노드 응답 없음, 로봇 오류, 이동 실패, 화면 E-STOP, 보정 점검 실패. 로봇을 세우고 관리자 확인 창에 그 상황에서 쓸 수 있는 버튼(재시도 · 다음으로 건너뛰기 · 확인 후 계속 · 주문 중단)만 띄운다.
- **보충 대기 (3xx)**: 자리가 비면 WAITING_RESTOCK으로 기다리고, 사람이 채운 뒤 [보충 완료]를 누르면 그 자리만 다시 보고 멈춘 구멍부터 이어 간다.
- **요청 거부 (4xx)**: 잘못된 주문, 재고 0, 작업 중 주문, 지금 쓸 수 없는 버튼은 로봇을 움직이지 않고 거절한다.
- **화면 E-STOP**: 화면 오른쪽 위 [E-stop]을 누르면 확인 창 없이 로봇이 멈추고(소프트 잠금 + `StopMotion`), 관리자 확인 칸의 [정지 해제]로 푼다.
- **사람 감지 정지**: 주문을 처리하는 동안 고정 웹캠에 사람이 작업 영역 안에 연속으로 보이면 화면 E-STOP과 같은 정지를 건다. 자동으로 풀리지 않는다.
- **상자 꺼내기 실패 (K1~K3)**: 상자·마커 없음, 마커와 2x2 구멍 수 다름, 잡기·놓기 실패는 재시도 없이 204로 멈춘다.

자세한 처리 순서는 [9-4. 예외 처리](#9-4-예외-처리), 코드 목록은 [8-4. 결과 코드](#8-4-결과-코드)에 있다.

[▲ 목차](#목차)

---
# 3. 일정과 마일스톤
착수 2026-11-18, 기능 마감 2026-12-03, 발표 2026-12-04이다. 마일스톤 날짜는 계획 기준선이고, 달성일은 실물에서 완료 기준을 처음 만족한 날이다 (D03 8.2, D04 '마일스톤' 시트).

![마일스톤 계획일과 달성일](docs/visuals/MakingRobot_261203_milestones.png) <br />
> ***마일스톤:*** <br />
  *빈 동그라미는 계획일, 채운 동그라미는 달성일이다. M4·M5는 시연 모드 범위 밖이라 달성하지 못했다.*

```mermaid
gantt
    title MakingRobot 일정 (2026)
    dateFormat YYYY-MM-DD
    axisFormat %m/%d
    todayMarker off
    section 계획
    M0 그리퍼·TCP           :milestone, p0, 2026-11-18, 0d
    M1 Hand-Eye             :milestone, p1, 2026-11-23, 0d
    M2 블록 하나            :milestone, p2, 2026-11-24, 0d
    M3 주문 하나            :milestone, p3, 2026-11-25, 0d
    M4 검사·복구·기록       :milestone, p4, 2026-11-27, 0d
    M5 시연 준비            :milestone, p5, 2026-12-01, 0d
    section 달성
    M0 달성                 :done, milestone, a0, 2026-11-26, 0d
    M1 달성                 :done, milestone, a1, 2026-11-29, 0d
    M2·M3 달성 (시연 흐름)  :done, milestone, a2, 2026-12-02, 0d
    section 개발
    설계 문서와 골격         :done, doc, 2026-11-18, 2026-11-22
    구현과 실물 시험         :done, dev, 2026-11-22, 2026-12-03
    기능 마감               :milestone, ff, 2026-12-03, 0d
    section 발표
    발표                    :milestone, pr, 2026-12-04, 0d
```

| 마일스톤 | 목표일 | 완료 기준 | 결과 | 달성일 | 상태 |
|---|---|---|---|---|---|
| M0 그리퍼·TCP | 11-18 | 그리퍼 열기·닫기 10번 연속 오판정 없음, % ↔ mm 표 실측, Tool(TCP) 등록 | 대응표 0 % 1.09 mm, 100 % 41.79 mm (CT-1 차 0.31 mm 이하). Tool 1 = 플랜지 + 155 mm | 11-26 | ● 구현 |
| M1 Hand-Eye | 11-23 | 작업대 기준 마커 위치 오차 3 mm 이내 | 자세 30개로 보정, 기준 마커 위치 오차 1.2 mm (VT-4) | 11-29 | ● 구현 |
| M2 블록 하나 | 11-24 | 한 자리에서 1개 집어 지그 상자 구멍에 끼우기, 로봇 속도 10 % | 교시 자세로 집기·끼우기. 집기 전 관찰(DetectBlock)은 9자리 모두 통과 | 12-02 | ● 구현 |
| M3 주문 하나 | 11-25 | 화면 주문부터 상자 꺼내기와 상자 완성까지 (01~05) | 시연 모드로 PREMIUM 상자 꺼내기와 9구멍 채우기 | 12-02 | ● 구현 |
| M4 검사·복구·기록 | 11-27 | 06~08, 재고 경고와 보충 대기, 재고파악 모드, 틀린 품목 회수 | 08 보고서와 기록, 시작 재고파악은 돈다. 06 검사와 07 복구는 시연 모드에 없어 실물에서 하지 않았다 | - | ○ 미구현 |
| M5 시연 준비 | 12-01 | 연속 주문, 오류 약 20번 주입해 자동 복구율 측정 | 오류 주입 시험과 복구율 측정은 하지 않았다 | - | ○ 미구현 |

작업 70개의 일별 진행과 담당은 WBS(D04, Excel)에 있다.

[▲ 목차](#목차)

---
# 4. 하드웨어 구성
| 구성 요소 | 모델 | 역할 |
|---|---|---|
| 협동 로봇 | FAIRINO FR5 (V6.0, 제어 SW V3.9.7, 컨트롤러 IP 192.168.57.2) | 6축 팔. 도달 약 0.92 m, 시연 속도 10 % |
| 그리퍼 | DH PGEA-100-40 (행정 40 mm) | 블록 25 mm 폭과 상자 손잡이 판 8 mm를 잡는다. 손가락 끝 TCP = 플랜지 + 155 mm |
| 손목 카메라 | Intel RealSense D435 | 그리퍼 옆 L 브래킷에 매단 Eye-in-Hand. 컬러 1280 × 720, 정렬된 깊이 |
| 고정 웹캠 | Logitech C922 | 로봇 앞쪽 높은 곳에서 셀 전체를 본다. 화면 영상, 기록 영상, 사람 감지 |
| 작업대 | 지그(테이프 자리), 기준 마커 ID 0 (40 mm), 캘리브레이션 판 | 상자를 놓고 채우는 곳 |
| 보관 테이블 | 보관대(테이프 테두리 420 × 260 mm, 3 × 3 자리), 상자 대기 자리 | 블록과 빈 상자를 두는 곳 |
| 상자 | BASIC (마커 ID 10), PREMIUM (마커 ID 11), 250 × 150 mm, 구멍 9개 | 블록을 끼우는 선물 세트 상자 |
| 블록 | 나무 블록 1x1 · 1x2 · 2x2 (손잡이 달린 2x2), 6색 | 상품 |
| PC | Ubuntu 22.04 (유선 192.168.57.x) | ROS 2 노드 전부와 웹 대시보드 |

## 4-1. 로봇과 셀 사진
![FR5와 그리퍼, 손목 카메라](docs/visuals/MakingRobot_261203_robot_photo.jpg) <br />
> ***FR5와 손목 장치:*** <br />
  *PGEA 그리퍼 옆면의 흰 L 브래킷 판 아래에 D435가 매달려 있다. 뒤쪽 작업대에 지그와 상자가 놓인다.*

![3D 셀 모델](docs/visuals/MakingRobot_261202_cell_model_3d.png) <br />
> ***3D 셀 모델:*** <br />
  *대시보드가 순정 URDF에 `cell.yaml`의 그리퍼, 손목 카메라, 테이블, 보관 자리, 상자 대기 자리, 지그, NG 판, 웹캠 위치를 붙여 만든 모델이다. 실측 값을 바꾸면 모델이 따라 바뀐다.*

## 4-2. 셀 배치
로봇 `base_link` 기준으로 +y 쪽에 작업대(지그, 기준 마커, NG 판으로 쓰는 캘리브레이션 판 자리), −y 쪽에 보관 테이블(보관대 420 × 260, 상자 대기 자리)이 있다. 상자 대기 자리는 보관 테이블 위, 보관대의 1x1 줄 옆이고 로봇 앞에는 테이블이 없다. HOME은 두 테이블 사이에서 앞을 향하는 자세이고, 고정 웹캠은 로봇 앞쪽 높은 곳에서 셀 전체를 본다.

![셀 배치](docs/visuals/MakingRobot_261203_cell_layout.png) <br />
> ***셀 배치도:*** <br />
  *로봇 base_link 기준 위에서 본 배치이다.*

| 위치 (`cell.yaml`) | 값 (base_link) | 근거 | 상태 |
|---|---|---|---|
| 보관 자리 `slots.S1~S9` | 중심은 측정표, 바닥 `floor_z_m` −0.074 m | 팀원 측정표, detect_block 실측 | ● 구현 |
| 지그 `box_jig` | [−0.2205, 0.5590, −0.002] m, yaw −178.8° | 교시 점에서 계산 | ● 구현 |
| 상자 대기 자리 `box_stage` | PREMIUM [−0.30, −0.45, −0.045], BASIC [−0.34, −0.63, −0.045] m, yaw −90° | 사진 추정 ±2~3 cm | ● 구현 |
| 기준 마커 `ref_marker` (ID 0, 40 mm) | [−0.0934, 0.6539, −0.0354] m | TCP로 짚어 잼. 마커가 떨어져 다시 재야 함 | ● 구현 |
| NG 판 `ng_tray` | 중심 [0.21, 0.41] m, `floor_z_m` 0.125 (Tool 0 기준) | 캘리브레이션 판 자리, 사진 추정 | ● 구현 |
| 충돌 물체 `collision_objects` | 크기·위치 null (`box_jig` 크기만 0.26 × 0.16 × 0.056 m) | 실측 안 함 | ○ 미구현 |

## 4-3. 그리퍼와 손목 카메라
카메라는 손가락이 닫히는 방향과 직각 쪽으로 나와 있고, 그리퍼 몸체 옆면에 붙은 흰 L 브래킷의 판 아래에 매달려 있다. 그림에 축척은 없다.

![그리퍼·손목 카메라 실측 치수](docs/visuals/MakingRobot_261125_gripper_dims.png) <br />
> ***그리퍼와 손목 카메라 실측 치수***

| 기호 | 재는 곳 | 실측 (mm) | 쓰는 곳 |
|---|---|---|---|
| G1 | 손가락 두께 (닫히는 방향) | 14.6 | `vision.yaml` `block.finger_thickness_mm` 14 |
| G2 | 손가락 폭 (G1과 직각) | 17 | 보관대 줄 간격 |
| G3 | TCP 축에서 흰 판 바깥 끝까지 (카메라 쪽) | 80 | 보관대 열 간격, 블록 고르기 |
| G4 | TCP 축에서 반대쪽 몸체 면까지 | 17 | 보관대 열 간격 |
| G5 | 손가락 끝에서 카메라 아랫면 / 몸체 아랫면까지 | 38 / 25 | 상자 벽 여유 |
| G6 | 브래킷과 카메라 덩어리 | 흰 판 106 × 64 × 9, 카메라 85 × 22 × 26, 받침 높이 64 | `cell.yaml` `collision_objects.wrist_camera` [0.106, 0.064, 0.035] m |
| TCP | 플랜지 면에서 닫은 손가락 끝 | [0, 0, 155] (부품 합 153) | `cell.yaml` `tcp`, WebApp Tool 1 |

| 그리퍼 (`gripper.yaml`) | 값 | 상태 |
|---|---|---|
| % ↔ mm 대응 `percent_to_mm` | 0 % 1.09 mm, 100 % 41.79 mm (CT-1: 20/59/80 % → 8.98/25.09/33.34 mm, 차 0.31 mm 이하) | ● 구현 |
| 놓을 때 조금 열기 `release_partial_percent` | 75 % (약 31.6 mm) 연 뒤 올라가 다 엶 | ● 구현 |
| 잡음 판정 | 간격 22~28 mm HOLDING, 5 mm 아래 EMPTY. 상자 손잡이는 약 4.5 mm 이하 빈손, 5~11 mm 잡음 | ● 구현 |
| 판정 사용 `verified` | false (V3 시험 전). GripState UNKNOWN, 103·104 판정 안 함 | ○ 미구현 |

**지킬 점**: 브래킷은 몸체 옆면의 세로로 긴 나사 구멍으로 고정되어 있다. 나사가 풀리면 카메라 높이가 바뀌어 Hand-Eye 보정을 다시 해야 하므로, 보정 전에 나사를 조이고 위치를 표시해 둔다.

## 4-4. 보관대
보관대는 판과 가이드 없이 보관 테이블 위에 420 × 260 mm 테두리를 테이프로 표시하고(두께 0), 그 안에 자리 9개를 3 × 3으로 둔다. 긴 변 420이 로봇에서 멀어지는 쪽이다. 줄은 크기(뒤부터 2x2 / 1x2 / 1x1, 1x1이 상자 쪽), 열은 색이다. S5는 2x2 파랑 대신 1x2 노랑을 하나 더 둔 자리이다 (`1x2_yellow_2`, `products.yaml`의 `2x2_blue` 줄은 주석으로 남김). 그림은 축척대로이고, 상자 위치만 사진으로 본 대략이다.

![보관대 배치](docs/visuals/MakingRobot_261203_storage_layout.png) <br />
> ***보관대 배치:*** <br />
  *테이프 테두리 안의 자리 9개와 판 좌표(mm).*

| 자리 | 품목 (`products.yaml`) | 상품 | 판 좌표 (mm, 로봇 쪽 선에서, 뒤 선에서) |
|---|---|---|---|
| S4 · S9 · S5 | `2x2_red` · `2x2_green` · `1x2_yellow_2` | 참기름 · 식용유 · 오리지널 햄 2 | 57, 56 · 208, 59 · 363, 56 |
| S8 · S6 · S7 | `1x2_orange` · `1x2_yellow` · `1x2_purple` | 치즈 햄 · 오리지널 햄 · 저염 햄 | 58, 135 · 209, 134 · 359, 136 |
| S3 · S1 · S2 | `1x1_orange` · `1x1_yellow` · `1x1_purple` | 야채 참치 · 살코기 참치 · 고추참치 | 47, 214 · 211, 213 · 375, 222 |

- 판 좌표는 카메라 화면에서 잰 값(±5 mm)이다. `cell.yaml` `slots`에는 base_link 값을 쓰고, 로봇은 자리마다 교시한 `SLOT_PICK_Sn` 점으로 집는다.
- 테두리 바깥 눈금(긴 변 135·285 mm, 짧은 변 95·165 mm)은 칸 경계이다. 블록은 칸 가운데에 둔다.
- 용량: 1x1·1x2는 자리마다 4개(경고 2, 위험 1), 2x2는 2개(경고 1, 위험 1).

**지킬 점**

1. **1x2 방향**: 1x2는 긴 쪽이 420 방향이다. 손가락은 앞뒤(260 방향)로 닫혀 25 mm 폭을 잡는다.
2. **가이드가 없다**: 블록이 밀려도 잡아 줄 벽이 없다. 채울 때 칸 가운데에 맞춰 반듯하게 쌓는다. 모든 자리의 바닥은 테이블 윗면 하나이고, `vision.yaml` `guides.height_mm`은 0이다.
3. **판 위에 두지 않을 것**: 쇠자처럼 광택 있는 물건은 시험·시연 때 테두리 안팎에서 치운다. 깊이 점이 튀거나 빠진다. 테이프 색은 판정에 쓰지 않는다.

## 4-5. 상자
상자 두 개(BASIC, PREMIUM)는 바깥 250 × 150 mm, 구멍 9개이고, 받침판과 가이드 벽 구조가 같다. 높이는 모두 받침판 윗면(= 마커 면)을 0으로 잰다. 상자 손잡이는 긴 벽 가운데의 덧댄 판이다 (바깥 벽 4 + 판 4 = 8 mm).

![손목 카메라로 본 PREMIUM 상자와 마커·구멍 인식](docs/visuals/MakingRobot_261202_box_view_detect.jpg) <br />
> ***BOX_VIEW 자세에서 본 PREMIUM 상자와 인식 결과:*** <br />
  *분홍 사각형은 ArUco 마커(ID 11, 15 mm) 검출 결과이고 빨간 변이 마커 +x 방향이다. 초록 사각형은 마커 자세에 붙인 방향 180°를 더하고 `boxes.yaml` 구멍 표를 놓아 계산한 구멍 9개(0·1 2x2, 2~5 1x2, 6~8 1x1)로, `locate_box` 디버그 화면과 같은 색과 모양으로 원영상 위에 그렸다. 사각형 크기는 구멍에 드는 블록 윗면이다.*

![상자 단면과 잡기 판정](docs/visuals/MakingRobot_261203_box_section.png) <br />
> ***상자 단면과 잡기 판정:*** <br />
  *높이는 축척대로이고 가로는 대략이다.*

| 높이 (받침판 윗면 = 0) | 실측 (mm) | `boxes.yaml` |
|---|---|---|
| 상자 안 바닥 (2x2가 놓이는 면) | −25 (BASIC은 4 mm 판 윗면) | `structure.plate_above_floor_mm` 25.0 |
| 가이드 벽 윗면 | +11 | `structure.guide_wall_mm` 11.0 |
| 가이드 벽 윗면에서 블록이 놓이는 면까지 | 1x1·1x2 11, 2x2 36 | `structure.depth_by_size_mm` |
| 끼운 블록 윗면 (2x2 손잡이 윗면 포함) | 세 크기 모두 +25 | `structure.seated_top_by_size_mm` |
| 바깥 벽 윗면 | BASIC 24·25, PREMIUM 21·23 | 상자마다 `wall_top_mm` 25.0 / 23.0 |
| 책상 면 (바닥판 아랫면) | −29. 바깥 높이 평균 54, 낮은 곳 52 | `cell.yaml` `box_jig` 높이 0.056 m |

| 상자 | 마커 | 구멍 | 상태 |
|---|---|---|---|
| PREMIUM | ID 11, 15 mm, 가운데 띠, 180° 돌려 붙음 (`box_marker_yaw_deg` 11: 180) | 0·1 2x2, 2~5 1x2, 6~8 1x1. 시연은 교시 `HOLE_PLACE_n`을 써서 설계 xy를 쓰지 않음 | ● 구현 |
| BASIC | ID 10, 15 mm, 2x2 구멍과 모퉁이 사이 | 0 2x2, 1·2 1x2, 3~8 1x1. 구멍 xy는 설계값이라 마커 자리와 맞지 않음 | ○ 미구현 (실측 전) |

**지킬 점**: 상자를 새로 만들면 2x2 손잡이 윗면이 옆 1x1 윗면과 같은지 먼저 본다. BASIC 구멍을 실측하기 전에는 실물 BASIC 주문을 하지 않는다 (가짜 모드는 그대로 써도 된다).

[▲ 목차](#목차)

---
# 5. 소프트웨어 구성
| 계층 | 패키지 및 구성 요소 | 역할 |
|---|---|---|
| 운영체제 · 미들웨어 | Ubuntu 22.04 LTS <br /> ROS 2 Humble | 전체 노드 실행 환경과 노드 사이 통신(DDS) |
| 작업 흐름 | `kitting_task_manager` (py_trees) | 주문 검사, 순서 계획, 행동 트리로 단계 00~08 진행, 결과 코드 처리, 재고 표, 관리자 버튼 창, 보고서, 시연 모드 |
| 비전 | `kitting_vision` (OpenCV, ArUco `DICT_4X4_50`) | 요청이 올 때 손목 카메라 영상으로 블록·상자·재고 판정, Hand-Eye 정적 TF, 실시간 검출 영상 |
| 로봇 제어 | `kitting_motion` | Command Server 문자열 명령으로 FR5와 그리퍼 제어, 교시 경로 Pick·Place, 상자 꺼내기, 정지와 해제, 로봇 상태·관절 발행 |
| 화면 · 데이터 | `kitting_dashboard` (FastAPI + rclpy, Three.js) <br /> `kitting_recorder` (SQLite) | 웹 대시보드(main · camera · record), 3D 셀 모델, 화면 E-STOP <br /> 주문·시도·이벤트·재고·영상 기록과 보고서 파일 |
| 웹캠 · 안전 | `kitting_webcam` (OpenCV, YOLO11n) | 고정 웹캠 영상 발행, 사람 감지 정지(person_guard) |
| 시험 | `kitting_fake` | 가짜 비전·모션·웹캠과 오류 주입 (로봇 없이 흐름 시험) |
| 공통 | `kitting_interfaces` <br /> `kitting_bringup` | msg 14 · srv 11 · action 3, 결과 코드 <br /> `kitting.launch.py`, 설정 YAML 9개, 가짜 시나리오, URDF |
| 외부 | `fairino_hardware_v3_9_7` (`ros2_cmd_server`), `realsense2_camera`, `web_video_server`, `robot_state_publisher` | 로봇 명령 서버, 카메라 드라이버, MJPEG 영상 서버, 관절 TF |

[▲ 목차](#목차)

---
# 6. 시스템 아키텍처
패키지마다 노드 하나를 두고, 작업 관리 노드(`kitting_task_manager`)가 흐름을 지휘한다. 대시보드는 작업 관리 노드하고만 주고받고, 로봇 명령은 모션 노드(`kitting_motion`)만 보낸다. 예외는 정지 두 가지이다. 화면 E-STOP 버튼과 웹캠의 사람 감지 정지는 모션 노드의 `/motion/emergency_stop`을 바로 부른다. 실행은 `kitting.launch.py` 하나로 하고 `mode:=real` / `mode:=fake`로 실물과 가짜 노드를 바꾼다.

## 6-1. 시스템 설계도
```mermaid
flowchart TB
    classDef pa fill:#E0F2EF,stroke:#0F766E,color:#1F2937
    classDef pb fill:#FDEBDD,stroke:#C2410C,color:#1F2937
    classDef pc fill:#E3EBFD,stroke:#1D4ED8,color:#1F2937
    classDef pd fill:#F1E5FB,stroke:#7E22CE,color:#1F2937
    classDef pw fill:#ECEDEF,stroke:#4B5563,color:#1F2937
    classDef px fill:#F5F7FA,stroke:#6B7280,color:#1F2937
    classDef stop fill:#FBEBEB,stroke:#C62828,color:#7F1D1D
    classDef todo fill:#F3F4F6,stroke:#9CA3AF,color:#6B7280,stroke-dasharray:4 3

    subgraph UI["브라우저"]
        estop["E-STOP 버튼"]
        browser["main · camera · record<br/>주문 · 작업 현황 · 버튼 창<br/>재고 · 카메라 · 3D 모델 · 기록"]
    end

    subgraph PD["화면 · 데이터"]
        dash["kitting_dashboard<br/>FastAPI + rclpy :8000"]
        vid["web_video_server<br/>영상 :8080"]
        rec["kitting_recorder<br/>SQLite · JSON · CSV · 영상"]
    end

    subgraph PC["작업 흐름"]
        tm["kitting_task_manager<br/>py_trees 행동 트리<br/>단계 00~08 · 시연 모드"]
    end

    subgraph PA["비전"]
        vis["kitting_vision<br/>서비스 5개 · Hand-Eye TF<br/>실시간 검출 영상"]
    end

    subgraph PB["모션"]
        mot["kitting_motion<br/>액션 3 · 서비스 4<br/>교시 경로 · 좌표 계획"]
    end

    subgraph PW["웹캠"]
        web["kitting_webcam<br/>/webcam/image_raw"]
        guard["person_guard<br/>YOLO 사람 감지"]
    end

    subgraph EXT["외부 패키지 · 장치"]
        rs["realsense2_camera<br/>D435 손목 카메라"]
        cmd["ros2_cmd_server<br/>FR5 + PGEA-100-40<br/>따로 실행"]
        mg["move_group ○<br/>실행 구성에 없음"]
        usb["Logitech C922"]
    end

    browser <-->|"HTTP · WebSocket"| dash
    estop -->|"/api/estop"| dash
    browser <-.->|"MJPEG"| vid
    dash <-->|"주문 · 버튼<br/>상태 · 안내 · 재고"| tm
    tm <-->|"서비스 5개"| vis
    tm <-->|"액션 3 · 서비스 3<br/>/robot/status 10 Hz"| mot
    dash -->|"/motion/emergency_stop"| mot
    guard -->|"/motion/emergency_stop"| mot
    tm -->|"보고서 · 이벤트 · 재고"| rec
    tm -.->|"○ check_held_block"| web
    vis ---|"컬러 · 깊이"| rs
    mot <-->|"명령 · 상태"| cmd
    mot -.->|"○ /compute_ik"| mg
    web --- usb
    web -->|"영상"| guard
    vis -->|"/vision/live_image"| dash
    vis -->|"판정 그림"| rec
    web -->|"웹캠 영상"| rec
    dash -->|"kitting.db 읽기 (record)"| rec

    class browser,dash,rec,vid pd
    class estop,guard stop
    class mg todo
    class tm pc
    class vis pa
    class mot pb
    class web,usb pw
    class rs,cmd px
    style UI fill:transparent,stroke:#7E22CE
    style PD fill:transparent,stroke:#7E22CE
    style PC fill:transparent,stroke:#1D4ED8
    style PA fill:transparent,stroke:#0F766E
    style PB fill:transparent,stroke:#C2410C
    style PW fill:transparent,stroke:#4B5563
    style EXT fill:transparent,stroke:#9CA3AF
    linkStyle 1,6,7 stroke:#C62828,stroke-width:2px
```
> *빨간 선은 정지 경로이다. 점선과 ○는 설계에는 있으나 실행 구성에 없는 연결이다. 공통 패키지 `kitting_interfaces`, `kitting_bringup`, `kitting_fake`는 그림에서 뺐다.*

## 6-2. 시스템 구성도
장치, ROS 2 노드, 화면을 한 장에 그린 구성도이다 (D05, D07과 같은 그림).

![시스템 구성도](docs/visuals/MakingRobot_261203_system_diagram.png) <br />
> ***시스템 구성도***

[▲ 목차](#목차)

---
# 7. ROS 2 패키지 구조
저장소 폴더가 곧 colcon 작업 공간이다. 팀이 만든 패키지는 모두 `kitting_` 접두를 쓰고, FAIRINO 공식 패키지(`frcobot_ros2`)는 다른 작업 공간에서 빌드해 `source`로 겹쳐 쓴다 ([16-2](#16-2-fairino-ros-2-패키지-frcobot_ros2)).

## 7-1. 테이블 요약
| 패키지 | 빌드 | 담당 | 하는 일 | 규모 (Python 줄 · 시험 함수) | 상태 |
|---|---|---|---|---|---|
| `kitting_task_manager` | ament_python | 박준영 | 주문 검사, 순서 계획, py_trees 행동 트리, 결과 코드 처리, 재고 표, 보고서, 시연 모드 | 12,584 · 246 | ● 구현 |
| `kitting_vision` | ament_python | 문강호 | 서비스 5개(`check_calibration`, `detect_block`, `estimate_stock`, `locate_box`, `inspect_box`), Hand-Eye 정적 TF, 판정 그림 `/vision/debug_image`, 실시간 검출 영상 `/vision/live_image` | 8,605 · 87 | ● 구현. YOLO 보조 검출은 ○ 미구현 (머지하지 않음) |
| `kitting_motion` | ament_python | 임현진 | 액션 `go_pose`·`pick`·`place`, 서비스 `get_grip_state`·`emergency_stop`·`reset_stop`·`check_reach`, `/robot/status` 10 Hz, `/joint_states`, TCP TF, 교시 경로 집기·놓기와 상자 꺼내기, `pick_place` 시험 명령 | 5,603 · 111 | ● 구현. CheckReach(move_group 없음)와 충돌 물체는 ○ 미구현 |
| `kitting_dashboard` | ament_python | 박봉현 | FastAPI + rclpy 화면 서버. 주문, 작업 현황과 버튼 창, 재고, 로그, 카메라 화면, 3D 셀 모델, 기록 조회, 화면 E-STOP | 약 2,230 + JS 1,320 · 22 | ● 구현. 수동 운전, 재고파악 버튼은 ○ 미구현 |
| `kitting_recorder` | ament_python | 박봉현 | SQLite 표 6개와 주문별 JSON·CSV, 실패·06 검사·구멍 완료 순간의 판정 그림과 웹캠 영상(JPEG) | 1,338 · 14 | ● 구현 |
| `kitting_webcam` | ament_python | 박봉현 | 고정 웹캠 영상 발행(`/webcam/image_raw`), 끊기면 다시 연결, 사람 감지 정지(`person_guard`) | 약 780 · 7 | ● 구현. 든 블록 확인(CheckHeldBlock)은 ○ 미구현 |
| `kitting_fake` | ament_python | 박준영 | 가짜 비전·모션·웹캠과 오류 주입 | 4,393 · 52 | ● 구현. `fake_cmd_server`는 실행 구성에 없음 (○) |
| `kitting_bringup` | ament_cmake | 공통 | `kitting.launch.py`, 설정 YAML 9개, 가짜 시나리오, URDF | 519 · 0 | ● 구현 |
| `kitting_interfaces` | ament_cmake | 공통 | msg 14, srv 11, action 3, 결과 코드 | 30파일 | ● 구현 |

## 7-2. 트리 구조 (핵심 파일)
```text
📦makingrobot_main_project_03
 ┣ 📂src
 ┃ ┣ 📂kitting_bringup                     # 통합 실행과 셀 설정 (모든 노드가 여기 값을 읽는다)
 ┃ ┃ ┣ 📂launch
 ┃ ┃ ┃ ┗ 📜kitting.launch.py               # mode:=real|fake 하나로 전체 실행, 카메라·웹캠·사람 감지·대시보드 인자
 ┃ ┃ ┣ 📂config
 ┃ ┃ ┃ ┣ 📜cell.yaml                       # 셀 위치, 교시 자세(poses_deg), 교시 점(taught_points_mm), 플랜지·TCP
 ┃ ┃ ┃ ┣ 📜boxes.yaml                      # BASIC·PREMIUM 상자 구멍과 높이 구조
 ┃ ┃ ┃ ┣ 📜products.yaml                   # 품목 코드, 화면 이름, 자리
 ┃ ┃ ┃ ┣ 📜task.yaml                       # 시도 횟수, 시연 모드(demo_mode, demo_sequence)
 ┃ ┃ ┃ ┣ 📜vision.yaml                     # 카메라 값, HSV 6색, 판정 기준, 실시간 검출
 ┃ ┃ ┃ ┣ 📜hand_eye.yaml                   # flange → camera_link 보정 결과
 ┃ ┃ ┃ ┣ 📜gripper.yaml                    # % ↔ mm 대응표, 잡음 판정
 ┃ ┃ ┃ ┣ 📜webcam.yaml                     # C922 영상, 사람 감지 정지(kitting_person_guard)
 ┃ ┃ ┃ ┗ 📜dashboard.yaml                  # 화면 토픽, 기록 폴더
 ┃ ┃ ┣ 📂fake_scenarios                    # basic_ok, premium_ok (가짜 모드 시나리오)
 ┃ ┃ ┗ 📂urdf
 ┃ ┃   ┗ 📜kitting_model.urdf
 ┃ ┣ 📂kitting_task_manager                # 작업 흐름 (지휘 노드)
 ┃ ┃ ┗ 📂kitting_task_manager
 ┃ ┃   ┣ 📜node.py                         # 주문 접수, 서비스·액션 호출, 상태·안내 발행
 ┃ ┃   ┣ 📜order.py · validate.py          # 주문 검사 (4xx 거부)
 ┃ ┃   ┣ 📜planner.py                      # 구멍 순서 계획
 ┃ ┃   ┣ 📜policy.py · codes.py            # 결과 코드 → 재시도·정지·보충 대기 결정
 ┃ ┃   ┣ 📜prompt.py                       # 관리자 버튼 창 (상황별 허용 버튼)
 ┃ ┃   ┣ 📜inventory.py                    # 자리별 재고 표, 경고·위험
 ┃ ┃   ┣ 📜cell_state.py                   # 셀 상태 7개와 전이
 ┃ ┃   ┣ 📜report.py                       # 주문 보고서
 ┃ ┃   ┗ 📂tree                            # py_trees 행동 트리 (trees.py, behaviours.py)
 ┃ ┣ 📂kitting_vision                      # 비전 (요청이 올 때만 판정)
 ┃ ┃ ┗ 📂kitting_vision
 ┃ ┃   ┣ 📜node.py                         # 서비스 5개, Hand-Eye 정적 TF
 ┃ ┃   ┣ 📜frame_source.py                 # 컬러·깊이·camera_info 묶음, TF 조회
 ┃ ┃   ┣ 📜color_segmentation.py           # HSV 6색 분할
 ┃ ┃   ┣ 📜block_analyzer.py               # 블록 크기·자세·집기 위치
 ┃ ┃   ┣ 📜stock.py                        # 보관대 한 장으로 재고 세기
 ┃ ┃   ┣ 📜marker.py                       # ArUco 마커 자세, 상자 종류
 ┃ ┃   ┣ 📜inspector.py                    # 구멍 판정 (끼운 뒤, 06 검사)
 ┃ ┃   ┣ 📜geometry.py                     # 영상 ↔ base_link 좌표
 ┃ ┃   ┣ 📜live_view.py · debug_view.py    # 실시간 검출 영상, 판정 그림
 ┃ ┃   ┗ 📜config.py                       # vision.yaml 읽기와 검사
 ┃ ┣ 📂kitting_motion                      # 로봇 제어 (Command Server 로만 움직인다)
 ┃ ┃ ┗ 📂kitting_motion
 ┃ ┃   ┣ 📜node.py                         # 액션 3개, 서비스 4개
 ┃ ┃   ┣ 📜motions.py                      # Pick·Place 계획, 교시 경로, 상자 꺼내기
 ┃ ┃   ┣ 📜robot_io.py                     # Command Server 명령 문자열 (MoveJ, MoveL, 그리퍼)
 ┃ ┃   ┣ 📜gripper.py                      # % ↔ mm, 잡음 판정
 ┃ ┃   ┣ 📜state_bridge.py                 # /nonrt_state_data → /robot/status, /joint_states
 ┃ ┃   ┣ 📜tcp_tf.py                       # wrist3_link → flange → tcp 정적 TF
 ┃ ┃   ┣ 📜pose_conv.py · reach.py         # 자세 변환, 도달 확인
 ┃ ┃   ┗ 📜pick_place_cli.py               # ros2 run kitting_motion pick_place
 ┃ ┣ 📂kitting_dashboard                   # 웹 화면
 ┃ ┃ ┣ 📂kitting_dashboard
 ┃ ┃ ┃ ┣ 📜server.py                       # FastAPI 주소 (/api/orders, /api/estop, /api/records ...)
 ┃ ┃ ┃ ┣ 📜ros_bridge.py · task_link.py    # ROS 토픽·서비스 연결
 ┃ ┃ ┃ ┣ 📜cell_model.py                   # 순정 URDF + cell.yaml → 3D 셀 모델
 ┃ ┃ ┃ ┗ 📜record_store.py                 # kitting.db 읽기 (record 페이지)
 ┃ ┃ ┣ 📂static                            # index.html(main), camera.html, record.html, js, css
 ┃ ┃ ┗ 📜run_dashboard.sh                  # .venv-dashboard 로 서버 실행
 ┃ ┣ 📂kitting_recorder                    # 기록 (SQLite 에 쓰는 유일한 노드)
 ┃ ┃ ┗ 📂kitting_recorder
 ┃ ┃   ┣ 📜node.py · database.py           # 구독과 표 6개
 ┃ ┃   ┣ 📜image_capture.py                # 실패·검사·구멍 완료 순간 영상 저장
 ┃ ┃   ┣ 📜hole_status.py                  # 구멍 최종 상태 정하기
 ┃ ┃   ┗ 📜report_writer.py                # JSON·CSV 보고서
 ┃ ┣ 📂kitting_webcam                      # 고정 웹캠과 사람 감지 정지
 ┃ ┃ ┗ 📂kitting_webcam
 ┃ ┃   ┣ 📜node.py · capture.py            # C922 영상 발행, 다시 연결
 ┃ ┃   ┣ 📜person_guard.py                 # YOLO 사람 감지 → /motion/emergency_stop
 ┃ ┃   ┗ 📜guard_logic.py                  # ROI 겹침, 연속 프레임 판정
 ┃ ┣ 📂kitting_fake                        # 가짜 비전·모션·웹캠, 오류 주입(injector.py)
 ┃ ┗ 📂kitting_interfaces                  # msg 14 · srv 11 · action 3
 ┣ 📂docs
 ┃ ┣ 📂documents                           # 설계 문서 PDF · DOCX (21절)
 ┃ ┗ 📂visuals                             # README 그림
 ┣ 📂scripts                               # setup-git-hooks.sh
 ┣ 📜COMMIT_RULES.md                       # 브랜치 · PR 규칙
 ┗ 📜CONVENTIONS.md                        # 이름 · 코드 규칙
```

## 7-3. 패키지 구성도
비전 패키지 구성도는 [10절](#10-비전)에 있다. 상자 하나가 파일(모듈) 하나이고 위 작은 글씨가 파일 이름이다. 실선은 호출, 점선은 토픽 발행 · 구독이다.

![공통 패키지 구성도](docs/visuals/MakingRobot_261203_pkg_common.png) <br />
> ***공통 패키지 구성도:*** <br />
  *`kitting_bringup` 실행 인자와 띄우는 노드, 설정 YAML 9개와 읽는 패키지, `kitting_interfaces`의 msg · srv · action과 제공하는 쪽, `kitting_fake` 가짜 노드.*

![kitting_motion 구성도](docs/visuals/MakingRobot_261203_pkg_motion.png) <br />
> ***kitting_motion 구성도:*** <br />
  *다른 노드 → `MotionNode` 처리 ①~⑥ → 동작 · 계획 · 그리퍼 → Command Server 통신 · 상태 · 좌표. 빨간 선은 정지 경로이다.*

![kitting_task_manager 구성도](docs/visuals/MakingRobot_261203_pkg_task_manager.png) <br />
> ***kitting_task_manager 구성도:*** <br />
  *노드 → 판단 · 데이터 모듈 → 행동 트리 순서로, 부르는 노드와 그 단계에서 끝나는 결과 코드를 함께 적었다.*

![kitting_dashboard 구성도](docs/visuals/MakingRobot_261203_pkg_dashboard.png) <br />
> ***kitting_dashboard 구성도:*** <br />
  *브라우저 페이지(main · camera · record) → 서버(app, 설정, 상태 저장, ROS 다리) → 다른 노드. 정지는 `POST /api/estop`을 거쳐 모션 노드로 바로 간다.*

![kitting_recorder 구성도](docs/visuals/MakingRobot_261203_pkg_recorder.png) <br />
> ***kitting_recorder 구성도:*** <br />
  *받는 토픽 → `KittingRecorder` → SQLite · 주문 보고서 · 영상 JPEG 저장. record 페이지는 이 파일을 읽기만 한다.*

![kitting_webcam 구성도](docs/visuals/MakingRobot_261203_pkg_webcam.png) <br />
> ***kitting_webcam 구성도:*** <br />
  *웹캠 노드(C922, 10 Hz)와 사람 감지 정지 노드(YOLO, 연속 3프레임, ROI). 정지는 화면 E-STOP과 같은 `/motion/emergency_stop`을 부른다.*

[▲ 목차](#목차)

---
# 8. Topic / Service / Action
모든 Pose는 `base_link` 기준이고 단위는 m, rad, 초이다. 타입은 따로 적지 않으면 `kitting_interfaces`이다.

## 8-1. Topic
| 이름 | 타입 | 발행 | 구독 |
|---|---|---|---|
| `/task/state` | `TaskState` | kitting_task_manager | 대시보드, person_guard |
| `/task/prompt` | `OperatorPrompt` | kitting_task_manager | 대시보드 |
| `/task/event` | `TaskEvent` | kitting_task_manager (person_guard는 정지 때 한 줄) | 대시보드, recorder |
| `/task/order_report` | `OrderReport` | kitting_task_manager | recorder |
| `/inventory/state` | `InventoryState` | kitting_task_manager | 대시보드, recorder |
| `/robot/status` | `RobotStatus` (10 Hz) | kitting_motion | kitting_task_manager |
| `/joint_states` | `sensor_msgs/JointState` | kitting_motion | robot_state_publisher, 대시보드 |
| `/vision/debug_image` | `sensor_msgs/Image` | kitting_vision (서비스 판정 그림) | 대시보드, recorder |
| `/vision/live_image` | `sensor_msgs/Image` | kitting_vision (실시간 검출) | 대시보드 |
| `/webcam/image_raw` | `sensor_msgs/Image` (640 × 360, 10 fps 이하) | kitting_webcam | 대시보드, recorder, person_guard |
| `/person_guard/image` | `sensor_msgs/Image` | person_guard (사람 상자·ROI) | 대시보드 |
| `/camera/camera/color/image_raw` 외 | `sensor_msgs/Image`, `CameraInfo` | realsense2_camera | kitting_vision |

## 8-2. Service
| 이름 | 타입 | 서버 | 부르는 쪽 | 상태 |
|---|---|---|---|---|
| `/order/submit` | `SubmitOrder` | kitting_task_manager | 대시보드 | ● 구현 |
| `/operator/command` | `OperatorCommand` | kitting_task_manager | 대시보드 (관리자 버튼) | ● 구현 |
| `/inventory/request_scan` | `RequestInventoryScan` | kitting_task_manager | 화면 버튼 없음 | ● 구현 · 버튼 ○ |
| `/vision/check_calibration` | `CheckCalibration` | kitting_vision | kitting_task_manager | ● 구현 |
| `/vision/detect_block` | `DetectBlock` | kitting_vision | kitting_task_manager | ● 구현 |
| `/vision/estimate_stock` | `EstimateStock` | kitting_vision | kitting_task_manager | ● 구현 |
| `/vision/locate_box` | `LocateBox` | kitting_vision | kitting_task_manager | ● 구현 |
| `/vision/inspect_box` | `InspectBox` | kitting_vision | kitting_task_manager | ● 구현 |
| `/motion/get_grip_state` | `GetGripState` | kitting_motion | kitting_task_manager | ● 구현 |
| `/motion/emergency_stop` | `std_srvs/Trigger` | kitting_motion | 대시보드 (E-STOP), person_guard | ● 구현 |
| `/motion/reset_stop` | `std_srvs/Trigger` | kitting_motion | kitting_task_manager (정지 해제) | ● 구현 |
| `/motion/check_reach` | `CheckReach` | kitting_motion | kitting_task_manager | ○ 미구현 (move_group 없음) |
| `/webcam/check_held_block` | `CheckHeldBlock` | (kitting_webcam) | kitting_task_manager | ○ 미구현 |
| `/fairino_remote_command_service` | `fairino_msgs/RemoteCmdInterface` | ros2_cmd_server | kitting_motion | ● 구현 |

## 8-3. Action
| 이름 | 타입 | 서버 | 부르는 쪽 | 하는 일 |
|---|---|---|---|---|
| `/motion/go_pose` | `GoPose` | kitting_motion | kitting_task_manager | 이름 붙은 자세(HOME, BOX_VIEW, SHELF_VIEW_ALL, SAFE_LIFT 등)로 MoveJ |
| `/motion/pick` | `Pick` | kitting_motion | kitting_task_manager, `pick_place` | 자리·상자·좌표에서 집기. pose를 비우면 교시 경로 |
| `/motion/place` | `Place` | kitting_motion | kitting_task_manager, `pick_place` | 구멍·지그·NG 판에 놓기. pose를 비우면 교시 경로 |

## 8-4. 결과 코드
숫자 하나로 판단하고 문자열은 비교하지 않는다. 백의 자리가 처리 분류이다 (`ResultCode.msg`).

| 분류 | 코드 |
|---|---|
| 0 성공 | `OK` 0 |
| 1xx 재시도 | 101 블록 못 찾음 · 102 집을 틈 없음 · 103 빈손 · 104 폭 이상 · 105 놓쳐 자리로 돌아감 · 106 든 블록이 다름 · 107 덜 끼워짐 · 108 구멍에 틀린 블록 · 109 빈 구멍 |
| 2xx 즉시 정지 | 201 자리 품목 다름 · 202 보호 정지 · 203 낙하 · 204 상자 문제 · 205 상자 위 남는 블록 · 206 노드 응답 없음 · 207 로봇 오류 · 208 이동 실패 · 209 취소 · 210 화면 E-STOP · 211 보정 점검 실패 |
| 3xx 보충 대기 | 301 자리 비었음 |
| 4xx 요청 거부 | 401 잘못된 주문 · 402 주문 때 재고 0 · 403 작업 중 · 404 지금 쓸 수 없는 명령 |

[▲ 목차](#목차)

---
# 9. 작업 흐름과 셀 상태
노드가 시작하면 자가 점검과 시작 재고 스캔을 마치고 주문을 기다린다. 주문이 오면 `task.yaml` `demo_mode`에 따라 시연 흐름(9-2)이나 정상 흐름(9-3)으로 상자 하나를 채운 뒤 다시 기다린다. 완성 상자를 꺼내고 대기 자리에 빈 상자를 채우는 일은 사람이 한다. 구멍마다 진행 상태는 `TaskState.hole_status`로 화면에 보낸다.

## 9-1. 전체 흐름
![운영 흐름 활동도](docs/visuals/MakingRobot_261203_operation_flow.png) <br />
> ***운영 흐름 활동도***

## 9-2. 시연 흐름 (지금 설정)
`task.yaml` `demo_mode: true`, `demo_box_type: PREMIUM`, `demo_box_pick: true`이다. 주문(`/order/submit`)의 내용은 기록만 하고, `demo_sequence`의 자리 → 구멍 순서로 구멍 9개를 만든다. 모든 집기와 놓기는 교시 자세로 하고, 비전은 시작 자가 점검과 시작 재고 스캔에만 쓴다.

```mermaid
flowchart TD
    classDef step fill:#F5F7FA,stroke:#6B7280,color:#1F2937
    classDef ok fill:#E8F5E9,stroke:#2E7D32,color:#1F2937
    classDef stop fill:#FBEBEB,stroke:#C62828,color:#7F1D1D
    classDef todo fill:#F3F4F6,stroke:#9CA3AF,color:#6B7280,stroke-dasharray:4 3

    start(["kitting.launch.py<br/>mode:=real"]) --> s00["00 자가 점검<br/>/robot/status · BOX_VIEW<br/>CheckCalibration"]
    s00 -->|"실패"| op1{{"WAITING_OPERATOR"}}
    s00 --> scan["시작 재고 스캔<br/>SHELF_VIEW_ALL<br/>EstimateStock"]
    scan --> idle(["IDLE · 주문 대기"])
    idle -->|"/order/submit<br/>내용은 기록만"| plan["구멍 9개 만들기<br/>demo_sequence"]

    subgraph BOX["05 상자 꺼내기 (교시)"]
        b1["Pick(SOURCE_BOX)<br/>BOX_PICK_PREMIUM"] --> b2["TRANSIT"]
        b2 --> b3["Place(TARGET_JIG)<br/>JIG_PLACE"]
    end

    subgraph HOLE["구멍마다 (교시)"]
        h1["Pick(SOURCE_SLOT)<br/>SLOT_PICK_Sn"] --> h2["① 그리퍼 간격 확인<br/>GetGripState ○ 판정 꺼짐"]
        h2 --> h3["Place(TARGET_HOLE)<br/>HOLE_PLACE_n<br/>75 % 열고 올라가 다 엶"]
    end

    plan --> b1
    b3 --> h1
    h3 --> more{"남은 구멍?"}
    more -->|"예"| h1
    more -->|"아니오"| s08["08 보고서 · HOME<br/>DONE"]
    h1 -->|"실패 · E-STOP · 사람 감지"| op2{{"WAITING_OPERATOR<br/>RETRY · NEXT<br/>MANUAL_DONE · ABORT"}}
    h3 -->|"실패 · E-STOP · 사람 감지"| op2
    s08 --> idle

    class start,s00,scan,idle,plan,b1,b2,b3,h1,h3,more step
    class h2 todo
    class s08 ok
    class op1,op2 stop
    style BOX fill:transparent,stroke:#C2410C
    style HOLE fill:transparent,stroke:#1D4ED8
```

| 순서 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
|---|---|---|---|---|---|---|---|---|---|
| 자리 → 구멍 | S2 → 8 | S1 → 7 | S3 → 6 | S7 → 5 | S6 → 4 | S8 → 3 | S5 → 2 | S9 → 1 | S4 → 0 |
| 품목 | 1x1 보라 | 1x1 노랑 | 1x1 주황 | 1x2 보라 | 1x2 노랑 | 1x2 주황 | 1x2 노랑 2 | 2x2 초록 | 2x2 빨강 |

- 자가 점검의 보정 확인은 건너뛴다. 기준 마커가 떨어져 `vision.yaml` `calibration.check_enabled`를 false로 두었고, CheckCalibration은 영상을 받지 않고 OK로 답한다.
- 04 순서 계획(CheckReach), 재고 전체 보기, 자리 관찰과 재관찰, 이송 중간 확인, 끼운 직후 확인, 06 품질검사, 07 복구는 하지 않는다.
- `gripper.yaml` `verified`가 false라 GripState가 UNKNOWN이고, 빈손(103)과 폭 이상(104) 판정은 하지 않는다.
- 버튼: 재시도(RETRY)는 SAFE_LIFT 뒤 집기나 놓기부터 다시 한다. 다음으로 건너뛰기(NEXT)는 그리퍼를 열고 그 구멍을 SKIPPED로 두며, 든 블록은 사람이 치운다. 확인 후 계속(MANUAL_DONE)은 카메라 확인 없이 MANUAL로 기록한다. 주문 중단(ABORT)은 그 자리에서 멈추고 SAFE_LIFT, NG, HOME 이동을 하지 않는다.

## 9-3. 정상 흐름 (demo_mode false)
주문 내용대로 계획하고 카메라로 보며 채우는 흐름이다. 코드는 ● 구현이고 가짜 노드(`mode:=fake`)로 시험했다. 실물에서는 돌리지 않았다. 좌표로 집는 경로는 `cell.yaml` `slots.*.camera_side`가 비어 있어 실물에서 208로 거부되므로, 실물에서는 집기와 놓기를 교시 자세로 한다. 좌표로 놓을 때는 블록을 구멍 위에서 놓아 떨어뜨리고, 높이는 `cell.yaml` `heights.release_above_plate_mm`(2 mm)로 정한다.

```mermaid
flowchart TD
    classDef step fill:#F5F7FA,stroke:#6B7280,color:#1F2937
    classDef ok fill:#E8F5E9,stroke:#2E7D32,color:#1F2937
    classDef retry fill:#FDF3DC,stroke:#C27C0E,color:#1F2937
    classDef reject fill:#EEF1F5,stroke:#475569,color:#1F2937
    classDef todo fill:#F3F4F6,stroke:#9CA3AF,color:#6B7280,stroke-dasharray:4 3

    idle(["IDLE · 주문 대기"]) -->|"/order/submit"| s01["01~03 주문 접수<br/>상자 · 구멍 · 품목 · 재고"]
    s01 -->|"걸림"| rej["4xx 요청 거부<br/>로봇은 안 움직임"]
    s01 -->|"통과 · order_id"| s04["04 순서 계획<br/>CheckReach ○<br/>순서는 hole_index"]

    subgraph BOX["05 상자 꺼내기"]
        b1["대기 자리 관찰<br/>BOX_STAGE_VIEW · LocateBox"] --> b2["Pick(SOURCE_BOX)<br/>긴 벽 가운데 손잡이"]
        b2 --> b3["Place(TARGET_JIG)"]
        b3 --> b4["지그에서 확인<br/>BOX_VIEW · LocateBox"]
    end

    subgraph HOLE["05 구멍마다"]
        h6["자리 관찰<br/>SLOT_VIEW_Sn · DetectBlock"] --> h7["집기 · ① 간격 확인"]
        h7 --> h8["자리 다시 보기<br/>집은 블록이 남았는지"]
        h8 --> h9["이송 · ② 웹캠 확인 ○"]
        h9 --> h10["떨어뜨려 넣기<br/>③ 넣기 전 간격"]
        h10 --> h11["끼운 직후 확인<br/>InspectBox"]
    end

    s04 --> b1
    b4 --> ov["전체 보기<br/>SHELF_VIEW_ALL · 재고 갱신"]
    ov --> h6
    h11 --> more{"남은 구멍?"}
    more -->|"예"| h6
    more -->|"아니오"| s06["06 완성 상자 검사<br/>최대 3번"]
    s06 -->|"고칠 구멍"| s07["07 복구<br/>NG 판 · 다시 넣기<br/>구멍마다 1번"]
    s07 --> s06
    s06 -->|"모두 합격"| s08["08 보고서 · HOME<br/>DONE"]
    s08 --> idle
    rej --> idle

    class idle,s01,b1,b2,b3,b4,ov,h6,h7,h8,h10,h11,more,s06 step
    class s04,h9 todo
    class s08 ok
    class s07 retry
    class rej reject
    style HOLE fill:transparent,stroke:#1D4ED8
    style BOX fill:transparent,stroke:#C2410C
```

## 9-4. 예외 처리
결과 코드의 백의 자리로 처리가 갈린다: 1xx 재시도 · 2xx 즉시 정지 · 3xx 보충 대기 · 4xx 요청 거부 (D06 5절, D07 3절). 관리자 버튼 창에는 그 상황에서 쓸 수 있는 버튼만, 한 창에 최대 4개 나온다. 실패 창은 재시도 · 다음으로 건너뛰기 · 확인 후 계속 · 주문 중단, 보충 창은 보충 완료 · 주문 중단이다. 상자 꺼내기 실패(K1 상자·마커 없음, K2 마커와 2x2 구멍 수 다름, K3 잡기·놓기 실패)는 재시도 없이 204로 멈춘다.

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
    estop["화면 E-STOP<br/>사람 감지 정지"] -->|"210 SOFT_ESTOP"| op
    cls -->|"3xx"| rs["WAITING_RESTOCK<br/>보충 대기 · 시도로 안 셈"]
    cls -->|"4xx"| rj["요청 거부<br/>IDLE 유지"]

    left -->|"예 · 최대 3번"| again["같은 구멍<br/>자리 관찰부터"]
    left -->|"아니오"| op
    rs -->|"보충 완료"| reob["그 자리만 다시 봄<br/>멈춘 구멍부터"]

    op -->|"재시도 · 건너뛰기<br/>확인 후 계속"| lift["SAFE_LIFT 뒤 계속<br/>작업 영역 확인 뒤"]
    op -->|"주문 중단"| ab["ABORTED<br/>08 보고서 · HOME"]
    rs -->|"주문 중단"| ab

    class fail,cls,left,again,reob,lift step
    class op,estop stop
    class rs wait
    class rj reject
    class ab ok
```

1xx 자동 처리는 원인마다 다르다. 101·102·103·105는 자리 관찰부터 다시 한다. 104는 든 블록을 보관대에 되돌린 뒤, 106은 NG 판에 놓은 뒤 관찰부터 한다. 107은 구멍에서 다시 집어 넣고, 108은 구멍의 틀린 블록을 NG 판에 놓은 뒤 관찰부터 한다. 109는 끼운 뒤 확인에서 나오면 떨어진 블록을 다시 집어(`Pick(SOURCE_POSE)`) 넣는다. 자리 재관찰에서 나온 1xx(105 제외)는 멈춘다 (D06 5.2).

## 9-5. 셀 상태
상태 7개, 전이 18개이다 (D06 3절). 7은 로봇 연결 끊김(1초)도 포함하고, 8·9·10은 재시도·다음으로 건너뛰기·확인 후 계속 버튼이다. 16은 화면 E-STOP과 사람 감지 정지가 함께 쓰는 전이이다.

```mermaid
stateDiagram-v2
    [*] --> RUNNING : 1 시작 · 00 자가 점검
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
    RUNNING --> WAITING_OPERATOR : 16 화면 E-STOP · 사람 감지 210
    WAITING_OPERATOR --> WAITING_OPERATOR : 17 정지 해제 RESET
    WAITING_RESTOCK --> ABORTED : 18 주문 중단
```

- 전이 6의 재고파악 요청(`/inventory/request_scan`)은 작업 관리 노드에 있으나 화면에서 부르는 버튼이 없다.
- 상태 번호: IDLE 0, RUNNING 1, WAITING_OPERATOR 2, WAITING_RESTOCK 3, SCANNING_INVENTORY 4, DONE 5, ABORTED 6 (`TaskState`).

## 9-6. 공통 규칙
전체 목록과 근거는 시스템 설계서(D06) 1.4절에 있다.

| 구분 | 규칙 | 상태 |
|---|---|---|
| 이름 | 패키지는 `kitting_` 접두. 노드는 `kitting_task_manager`, `kitting_vision`, `kitting_motion`, `kitting_webcam`, `kitting_person_guard`, `kitting_dashboard`, `kitting_recorder`. 줄인 이름을 쓰지 않는다 (CONVENTIONS) | ● 구현 |
| 식별자 | 품목 코드 `<크기>_<색>` 소문자(예: `1x2_purple`, `1x2_yellow_2`), 자리 `S1~S9`, 구멍 `hole_index` 0부터, 시스템 오류 사례 `X1~X4`, 상자 꺼내기 사례 `K1~K3`. 화면의 상품 이름은 `products.yaml` `display_name` | ● 구현 |
| 좌표계 | 모든 Pose는 `base_link` 기준. `wrist3_link` → `flange`(z 100 mm) → `tcp`(z 155 mm), Hand-Eye는 `flange` → `camera_link` 정적 TF | ● 구현 |
| 단위 | 인터페이스는 m, rad, 초, 쿼터니언. mm·도 변환은 `kitting_motion` 안에서만. 설정 키와 사람이 읽는 메시지 필드는 이름 끝에 단위(`_mm`, `_deg`, `_s`) | ● 구현 |
| 결과 코드 | 숫자 하나로 판단하고 문자열은 비교하지 않는다. 백의 자리 = 처리 분류 | ● 구현 |
| 시도 횟수 | 구멍마다 따로, 처음 1번 + 재시도 2번 = 최대 3번(`task.yaml` `attempts`), 3xx는 세지 않는다. 07 복구에서는 구멍마다 1번만 더(`recovery_attempts`) | ● 구현 |
| 호출 경로 | 작업 관리 노드가 지휘하고, 대시보드는 작업 관리 노드하고만 주고받는다. 정지 해제 `/motion/reset_stop`은 작업 관리 노드만 부른다. 예외는 정지(`/motion/emergency_stop`)로, 화면 E-STOP과 사람 감지 정지가 바로 부른다 | ● 구현 |
| 로봇 이동 | 실물은 Command Server로만 움직인다. 교시 자세는 Tool 0(플랜지) 기준, 속도 10 % (`speed_scale_percent`). MoveIt 2는 도달 확인에만 쓰도록 설계했으나 실행 구성에 없다 | ● 구현 · MoveIt 2 ○ 미구현 |
| 설정 파일 | 셀마다 달라지는 값은 `kitting_bringup/config`의 YAML 9개에만 두고 코드에 숫자를 직접 쓰지 않는다. 값을 바꾸면 이전 값을 `[이력]` 주석으로 남긴다. 화면 로봇 모델도 `cell.yaml`을 따른다 | ● 구현 |
| 실행 모드 | `mode:=fake` / `mode:=real` 하나로 바꾸고 작업 관리 노드와 화면은 같은 코드. `dry_run` 기본값 true (로봇에 명령을 보내지 않음) | ● 구현 |
| 안전 | 물리 비상정지가 항상 우선. 정지 뒤 첫 동작은 SAFE_LIFT. 움직이는 버튼은 '작업 영역에 사람 없음' 확인 뒤에만. 첫 실물 운전은 속도 10 % 이하 | ● 구현 |
| 기록 | `kitting_recorder` 하나가 기록하고, 대시보드는 `kitting.db`를 읽기만 한다. ROS 시간(UTC)으로 저장하고, 보고서 파일과 화면에서만 한국 시간 | ● 구현 |
| 코드·주석 | Python 3.10, 타입 힌트, ruff, ROS 2 로거, pytest. 모든 파일에 문서처럼 읽히는 한국어 주석 | ● 구현 |
| 저장소 | `COMMIT_RULES.md`를 따른다. 작업 브랜치(feature·fix·docs·chore·test)에서 PR로 `develop`에 머지하고, `develop`을 `main`에 머지한다. 새 clone 뒤 Git 훅을 켠다. 마일스톤 태그는 붙이지 않았다 | ● 구현 · 태그 ○ 미구현 |

[▲ 목차](#목차)

---
# 10. 비전
`kitting_vision`은 로봇이 멈춘 뒤 요청이 올 때만 손목 카메라 영상 한 묶음(컬러, 정렬된 깊이, camera_info, TF)으로 판정한다. 색은 HSV 6색 범위로 나누고, 크기와 높이는 깊이와 TF로 `base_link` 좌표로 바꿔 잰다. 상자와 기준 마커는 ArUco(`DICT_4X4_50`)로 자세를 구한다.

## 10-1. 서비스
| 서비스 | 부르는 자세 | 하는 일 | 시연 모드 | 상태 |
|---|---|---|---|---|
| `check_calibration` | BOX_VIEW | 작업대 기준 마커(ID 0)의 위치를 저장값과 비교해 보정이 틀어졌는지 본다 (211) | 꺼 둠 (`check_enabled: false`, 영상 없이 OK) | ● 구현 |
| `detect_block` | SLOT_VIEW_Sn | 자리 안 블록의 품목, 위치, 집기 자세, 이웃과의 틈을 판정한다 (101·102·201·301) | 쓰지 않음. 9자리 수동 호출 통과 | ● 구현 |
| `estimate_stock` | SHELF_VIEW_ALL | 보관대 한 장으로 자리별 개수와 자리 밖 블록을 센다 | 시작 재고 스캔 | ● 구현 |
| `locate_box` | BOX_STAGE_VIEW, BOX_VIEW | 상자 마커로 상자 종류와 자세, 2x2 구멍 수를 확인한다 (204) | 쓰지 않음. 수동 호출 | ● 구현 |
| `inspect_box` | BOX_VIEW | 구멍마다 빈 구멍, 덜 끼워짐, 틀린 블록을 판정한다 (107·108·109) | 쓰지 않음. 수동 호출 | ● 구현 |

## 10-2. 구조와 처리 흐름
![kitting_vision 구조](docs/visuals/MakingRobot_261203_vision_structure.png) <br />
> ***kitting_vision 구조:*** <br />
  *모듈마다 다른 바탕색이고, 다른 패키지와 외부 라이브러리는 빗금 상자이다.*

![비전 처리 흐름](docs/visuals/MakingRobot_261203_vision_flow.png) <br />
> ***비전 처리 흐름:*** <br />
  *서비스 요청부터 영상 묶음, 색 분할, 깊이·TF 변환, 판정 그림 발행까지.*

## 10-3. 블록 판정 (detect_block)
![detect_block 9자리](docs/visuals/MakingRobot_261202_detect_block_9slots.gif) <br />
> ***보관 자리 9곳의 detect_block:*** <br />
  *S1부터 S9까지 모두 code 0. 노란 사각형은 자리, 초록 윤곽은 찾은 블록, `pick`은 집기 위치이다. S5가 2x2 파랑이던 품목 구성에서 시험했다.*

![detect_block S1](docs/visuals/MakingRobot_261202_detect_block_s1.jpg) <br />
> ***S1 판정 그림 한 장:*** <br />
  *1x1 노랑을 찾아 품목이 맞는지(`match True`), 개수와 집기 위치를 표시한다.*

## 10-4. 결과 코드로 멈추는 판정
![같은 자리의 세 가지 판정](docs/visuals/MakingRobot_261202_judge_cases.gif) <br />
> ***같은 자리 S3에서 세 가지 판정:*** <br />
  *다른 품목은 201(즉시 정지), 기울어 집을 틈이 없으면 102(재시도), 정상은 0이다.*

![임시 TF에서 실제 TF로](docs/visuals/MakingRobot_261202_real_tf_steps.gif) <br />
> ***실제 TF를 이은 과정:*** <br />
  *임시 TF에서 211, 301, 101이 나오던 것을 robot_state_publisher와 Hand-Eye TF로 이은 뒤 S1에서 처음 code 0을 받았다.*

## 10-5. 재고 세기 (estimate_stock)
보관대 위 약 0.4 m에서 손목을 90° 돌려 화면 가로가 420 변을 따르게 찍는다. 보관대 범위(자리 영역 + 20 mm) 안의 블록을 크기와 허용 색으로 세고, 범위 밖은 자리 밖 블록이다.

![재고 세기 9자리](docs/visuals/MakingRobot_261202_stock_count_9slots.jpg) <br />
> ***보관대 한 장으로 9자리 세기***

![재고 세기를 고친 과정](docs/visuals/MakingRobot_261202_stock_count_steps.gif) <br />
> ***재고 세기를 고친 과정:*** <br />
  *처음에는 3자리만 맞고 6자리를 모름으로 냈다. 찍는 높이와 손목 방향, 윗면 띠 기준을 바꾼 뒤 5번 중 4번 9자리 모두 맞았다.*

## 10-6. 실시간 검출
`kitting_vision`이 `/vision/live_image`로 컬러 영상(15장/s)마다 검출 표시를 얹어 보내고, 표시는 2 Hz로 새로 고친다. 색 블록(색과 크기), 상자 마커와 구멍 경계(빈 구멍 초록, 찬 구멍 빨강), 기준 마커(노랑 `ref`)가 보이고, 서비스가 판정하면 그 판정 그림이 2초 동안 나온다.

![실시간 검출](docs/visuals/MakingRobot_261202_live_detection.gif) <br />
> ***시연 중 손목 카메라 실시간 검출:*** <br />
  *보관대로 내려가며 블록을 크기·색으로 표시하고 집는 장면이다 (4배속).*

- 설정: `vision.yaml` `processing.live_view_hz`(검출, 기본 2, 0이면 끔, 최대 5), `live_view_fps`(영상, 기본 15, 최대 30), `dashboard.yaml` `realsense_live_topic`.
- PC가 느리면 `live_view_fps`를 낮추거나 `live_view_hz: 0`으로 끈다. 로봇이 움직이는 동안 표시는 영상보다 최대 0.5초 늦게 따라온다.

## 10-7. 카메라 설정
손목 카메라(D435)는 노출과 화이트밸런스의 자동을 끄고 고정한다. 값은 `vision.yaml` `camera`에 두고, `kitting.launch.py mode:=real`이 드라이버를 켤 때 넘긴다. 왼쪽 그림은 높이만 대략 축척이다.

![카메라 설정 실측](docs/visuals/MakingRobot_261126_camera_settings.png) <br />
> ***카메라 설정 실측***

| 항목 | 값 | 설정 |
|---|---|---|
| 토픽 | 컬러 `/camera/camera/color/image_raw`, 깊이 `/camera/camera/aligned_depth_to_color/image_raw`, `/camera/camera/color/camera_info` | `vision.yaml` `camera.*_topic` |
| 해상도·속도 | 컬러 1280 × 720 15 fps, 깊이 848 × 480 15 fps, `align_depth` 켬 | `kitting.launch.py` 고정 인자 |
| 영상 QoS | RELIABLE (드라이버 기본). best effort로 받으면 VM에서 영상이 오지 않음 | 노드 구독 |
| 노출 · 게인 · 화이트밸런스 | 83 (8.3 ms) · 72 · 5200.0 K | `vision.yaml` `camera.exposure`, `gain`, `white_balance` |
| 내부 파라미터 | fx 912.88, fy 910.81, cx 644.37, cy 387.83, k1 0.112, k2 −0.237 | `camera_info`, D13 6절 |
| 색 범위 | 30장, 윗면 521개로 정한 HSV 6색 | `vision.yaml` `colors` |
| 깊이 치우침 | 재지 않음 (`depth_offset_mm` 0.0) | ○ 미구현 |

`rs_launch.py`로 드라이버를 따로 켰을 때만 아래 명령으로 넣는다. 자동을 먼저 끄고, `white_balance`만 소수점을 붙인다 (`5200`으로 넣으면 `expected [double] got [integer]` 오류).

```bash
ros2 param set /camera/camera rgb_camera.enable_auto_exposure false --no-daemon
ros2 param set /camera/camera rgb_camera.exposure 83 --no-daemon
ros2 param set /camera/camera rgb_camera.gain 72 --no-daemon
ros2 param set /camera/camera rgb_camera.enable_auto_white_balance false --no-daemon
ros2 param set /camera/camera rgb_camera.white_balance 5200.0 --no-daemon
```

**지킬 점**

1. **설정을 바꾸면 색 범위를 다시 잰다**: 노출·게인·화이트밸런스나 조명(천장 등, 블라인드, 다른 실습실)이 바뀌면 `vision.yaml` `colors`를 다시 잰다 (D13 6.3).
2. **VM에서 카메라를 쓸 때**: VM 안 브라우저에서 WebApp(3D 화면)을 열면 VM CPU를 차지해 영상이 0.6~1 Hz로 떨어진다. WebApp은 Windows 브라우저에서 연다. VM 네트워크는 유선으로 두고(와이파이로 바꾸면 DDS가 끊김), `ros2` 명령에는 `--no-daemon`을 붙인다.
3. **`Frames didn't arrive` 경고**: 가끔 나고 영상이 다시 이어지면 기록만 한다. 영상이 돌아오지 않으면 드라이버를 다시 켠다.

[▲ 목차](#목차)

---
# 11. 로봇 제어

## 11-1. 좌표계, 플랜지, TCP
실물 URDF의 `wrist3_link`는 원점이 플랜지 면보다 손목 쪽으로 100 mm 안쪽에 있다. 컨트롤러 Tool 0, TCP(Tool 1), Hand-Eye 결과는 모두 플랜지 면 기준이므로 `wrist3_link`에서 z 100 mm 앞에 `flange` 좌표계를 두고 TCP와 카메라를 그 아래에 붙인다. 방향은 같고(오일러 순서 'xyz', RT-13) 위치만 다르다. 실측은 다섯 자세에서 98.9~99.2 mm였고, URDF와 같은 공칭값 100 mm를 쓴다.

![좌표계 구성](docs/visuals/MakingRobot_261203_frames.png) <br />
> ***좌표계 구성:*** <br />
  *base_link → wrist3_link → flange → tcp, flange → camera_link.*

| 좌표계 | 부모 | 값 | 설정 | 발행 |
|---|---|---|---|---|
| `flange` | `wrist3_link` | [0, 0, 100] mm, 회전 0 | `cell.yaml` `flange` | `kitting_motion` 정적 TF |
| `tcp` | `flange` | [0, 0, 155] mm, 회전 0 (WebApp Tool 1과 같음) | `cell.yaml` `tcp` | `kitting_motion` 정적 TF |
| `camera_link` | `flange` | 위치 [−28.9, −56.4, 110.7] mm, 쿼터니언 [0.4978, −0.4998, 0.4979, 0.5044] | `hand_eye.yaml` | `kitting_vision` 정적 TF |

**지킬 점**

1. **교시 점은 Tool 0 기준**: `cell.yaml` `robot.tool_num`이 0이라 교시 자세와 좌표로 보내는 Pick·Place는 플랜지를 그 높이로 보낸다. 그래서 `ng_tray.floor_z_m`은 실제 판 윗면(약 −0.030)이 아니라 손가락 길이 155 mm를 더한 0.125이다. 좌표 경로 키에 손가락 끝 실제 높이를 넣으면 손가락이 테이블에 박힌다. `tool_num`을 1로 바꾸면 이 값들을 다시 정한다.
2. **Hand-Eye 촬영은 Tool 0**: 촬영할 때 컨트롤러 도구 번호를 Tool 0으로 둔다. Tool 1로 찍으면 결과가 TCP 기준이 되어 쓸 수 없다.
3. **확인**: `ros2 run tf2_ros tf2_echo base_link flange`의 위치가 WebApp의 Tool 0 위치와, `tf2_echo base_link tcp`가 Tool 1 위치와 1~2 mm 안에서 같으면 맞다 (tf2_echo는 m, WebApp은 mm).

## 11-2. 교시 자세 Pick·Place와 상자 꺼내기
팀원이 WebApp(Tool 0)으로 잰 위 자세와 집기·놓기 점으로 Pick·Place 한다. 인터페이스는 D07 그대로이고, `Pick(SOURCE_SLOT, slot_id)`·`Place(TARGET_HOLE, hole_index)`를 pose를 비워 보내면 교시 경로로, pose를 주면 좌표 계획으로 간다. 상자는 늘 교시 경로이다.

```bash
# Command Server와 motion_node(dry_run:=false)를 켠 뒤
ros2 run kitting_motion pick_place --slot S1 --hole T7   # 집어서 놓기
ros2 run kitting_motion pick_place --slot S1             # 집기만
ros2 run kitting_motion pick_place --hole 8              # 놓기만 (hole_index 8 = T7)
ros2 run kitting_motion pick_place --box PREMIUM --jig   # 상자만 꺼내 지그에 놓기
```

| 크기 | 집는 자리 | 놓는 곳 (팀원 T 번호 → hole_index) |
|---|---|---|
| 2x2 | S4 · S9 | T1 → 1, T2 → 0 |
| 1x2 | S5 · S6 · S7 · S8 | T3 → 3, T4 → 2, T5 → 5, T6 → 4 |
| 1x1 | S1 · S2 · S3 | T7 → 8, T8 → 7, T9 → 6 |

T 번호와 hole_index는 같은 줄 안에서 좌우가 반대이다 (`cell.yaml` `HOLE_ABOVE_*` 줄 끝 `# T` 주석). `--hole T7`처럼 T 번호로 주면 `pick_place`가 hole_index로 바꾼다.

- **블록 순서**: Pick은 `SLOT_ABOVE_<id>`로 MoveJ → 수직 MoveL 하강(끝 15 mm 느리게) → 닫기 → 상승 → 간격 판정. Place는 `HOLE_ABOVE_<n>`으로 MoveJ → 빈손이면 203 → 수직 하강 → 그리퍼 75 %로 조금 열기 → 상승 → 위 자세에서 완전히 열기.
- **상자 순서**: Pick(SOURCE_BOX)은 그리퍼 열기 → `BOX_ABOVE_PREMIUM`으로 MoveJ → `BOX_PICK_PREMIUM`까지 수직 하강 → 닫기 → 상승 → 손잡이 판 두께로 간격 판정. Place(TARGET_JIG)는 `TRANSIT` → `JIG_ABOVE` → 빈손이면 203 → `JIG_PLACE`까지 하강 → 열기 → 물러남.
- **거부**: 교시 짝이 없거나 `cell.yaml` 필수 값이 null이면 208, 위·아래 점의 XY 차가 5 mm를 넘으면 거부, 도달 0.92 m 초과면 거부, 동시 goal은 거부한다.
- **정지**: `/motion/emergency_stop`을 받으면 소프트 잠금을 걸고 `StopMotion()`을 보낸다(그리퍼는 열지 않음). 진행 중 액션은 210으로 끝나고, `/motion/reset_stop` 전에는 새 동작을 받지 않는다.

| 키 (`cell.yaml`) | 값 | 상태 |
|---|---|---|
| `poses_deg.SLOT_ABOVE_S1~S9`, `taught_points_mm.SLOT_PICK_S1~S9` | 교시 (S5 집는 점은 계산) | ● 구현 |
| `poses_deg.HOLE_ABOVE_0~8`, `taught_points_mm.HOLE_PLACE_0~8` | 교시, PREMIUM 구멍 | ● 구현 |
| `poses_deg.BOX_ABOVE_PREMIUM`, `taught_points_mm.BOX_PICK_PREMIUM` | 계산값, [−222, −446, 126] mm | ● 구현 |
| `poses_deg.JIG_ABOVE`, `taught_points_mm.JIG_PLACE` | 교시, [−223.557, 481.227, 157.780] mm | ● 구현 |
| `BOX_ABOVE_BASIC`, `BOX_PICK_BASIC` | null (부르면 208) | ○ 미구현 |

**지킬 점**

1. **MoveL 인자**: `fairino_hardware_v3_9_7` Command Server의 MoveL은 speed 다음 tool, user를 끝 검사 없이 읽는다. `MoveL(CART1,20)`으로 보내면 서버가 `Segmentation fault`로 죽으므로 `robot_io.build_movel_point`가 `MoveL(CART1,20,0,0)`처럼 보낸다.
2. **Tool 0 기준**: 교시 값과 `safe_height_m`(0.25 m)은 Tool 0(플랜지)으로 잰 값이다. Tool 1로 바꾸면 다시 잰다.
3. **처음 돌릴 때**: 속도 10 %에서 펜던트·물리 비상정지를 우선 쓴다. 계산값인 상자 키는 위 자세까지만 보내 손가락이 손잡이 판을 사이에 두는지 먼저 보고, 어긋나면 WebApp 조그로 맞춘 값으로 바꾼다.

[▲ 목차](#목차)

---
# 12. 작업 관리와 기록

![시연 주문 ORD-0010 동안 쌓인 작업 이벤트](docs/visuals/MakingRobot_261203_order_event_log.gif) <br />
> ***시연 주문 ORD-0010의 작업 이벤트:*** <br />
  *대시보드 camera 페이지의 웹캠, 3D 셀 모델, 로그 패널을 이어 붙였다. 작업 관리 노드가 `/task/event`로 낸 "PREMIUM 상자를 지그에 놓았습니다", "구멍 N 완료"가 로그 맨 위에 쌓이고, 기록 노드는 같은 이벤트를 SQLite와 웹캠 영상으로 남긴다. 17:54부터 18:14까지 약 20분을 약 100배속으로 줄였다.*

## 12-1. 작업 관리 노드
- **주문 검사**: 상자 종류, 구멍 9개와 품목 크기, 품목 코드, 시작 재고를 보고 걸리면 4xx로 거부한다. 통과하면 `ORD-0001` 형식의 주문 번호를 붙인다.
- **순서 계획**: 구멍 순서는 `hole_index` 순서이다. 시연 모드에서는 `demo_sequence`(자리 → 구멍 9쌍)를 그대로 쓴다.
- **행동 트리**: 단계 00 자가 점검부터 08 보고서까지 py_trees 트리로 진행하고, 결과 코드는 정책 함수 하나(`policy.py`)가 재시도·정지·보충 대기로 바꾼다.
- **재고 표**: 시작 재고 스캔과 집기 결과로 자리별 개수를 고친다. 1x1·1x2는 자리당 4개(경고 2, 위험 1), 2x2는 2개(경고 1, 위험 1)이다.
- **관리자 버튼 창**: `/task/prompt`에 상황별 허용 버튼(`allowed`)을 담아 보내고, `/operator/command`로 받은 버튼이 허용 목록에 없으면 404로 거절한다.

## 12-2. 기록 (kitting_recorder)
`/task/order_report`, `/task/event`, `/inventory/state`를 구독해 작업 이력을 저장한다. 다른 노드는 SQLite에 직접 쓰지 않는다. SQLite 시각은 UTC ISO 8601이고 JSON·CSV 보고서 시각은 한국 시간이다.

```text
~/kitting_data/
├── kitting.db
├── reports/YYYY-MM-DD/ORDER_ID.json
├── reports/YYYY-MM-DD/ORDER_ID.csv
└── images/YYYY-MM-DD/ORDER_ID_시분초_순간_코드_영상.jpg
```

```mermaid
erDiagram
    orders ||--o{ order_holes : "구멍 9개"
    orders ||--o{ attempts : "집기·놓기 시도"
    orders |o--o{ events : "order_id (없을 수 있음)"
    orders |o--o{ images : "order_id (없을 수 있음)"
    orders {
        TEXT order_id PK "ORD-0001"
        TEXT box_type "BASIC, PREMIUM"
        TEXT result "COMPLETE, PARTIAL, ABORTED, FAILED"
        TEXT started_at "UTC"
        TEXT finished_at "UTC"
        INTEGER n_attempts
    }
    order_holes {
        TEXT order_id PK, FK
        INTEGER hole_index PK
        TEXT item_code
        TEXT status "DONE, FAILED, SKIPPED, MANUAL"
        INTEGER inspect_code
    }
    attempts {
        INTEGER id PK
        TEXT order_id FK
        TEXT stamp
        INTEGER hole_index
        TEXT item_code
        INTEGER attempt
        TEXT stage
        INTEGER code
        TEXT case_id
        TEXT operator_action
    }
    events {
        INTEGER id PK
        TEXT stamp
        TEXT order_id
        TEXT level "INFO, WARN, CRITICAL, HALT"
        INTEGER code
        TEXT case_id
        TEXT text
    }
    images {
        INTEGER id PK
        TEXT stamp
        TEXT order_id
        INTEGER hole_index
        TEXT reason "fail, inspect, hole_done"
        INTEGER code
        TEXT source "judge, webcam"
        TEXT path
    }
    inventory_log {
        INTEGER id PK
        TEXT stamp
        TEXT slot_id "S1~S9"
        TEXT item_code
        INTEGER count
        TEXT level "OK, WARN, CRITICAL, EMPTY, UNKNOWN"
        TEXT source
        INTEGER full_scan
    }
```

| 표 | 한 줄의 뜻 |
|---|---|
| `orders` | 주문 하나 (결과, 시작·끝 시각, 시도 수) |
| `order_holes` | 주문의 구멍 하나 (품목, 최종 상태, 마지막 검사 코드) |
| `attempts` | 시도 하나 (단계, 결과 코드, 예외 사례, 관리자 버튼) |
| `events` | `/task/event` 한 건 |
| `inventory_log` | 재고 측정 한 줄 (자리별) |
| `images` | 저장한 영상 한 장 |

| 영상을 남기는 순간 | 판단 (`TaskEvent`) | 저장하는 영상 |
|---|---|---|
| 실패 | WARN·HALT 이고 code가 0이 아님 | 판정 그림, 웹캠 |
| 06 검사 | INFO 문장이 "06 검사"로 시작 | 판정 그림, 웹캠 |
| 구멍 완료 | INFO "구멍 N 완료", "구멍 N: 손으로 끼운 블록 확인됨" | 웹캠 |

- 구멍 최종 상태는 위에서부터 처음 맞는 것으로 정한다: 건너뜀 `SKIPPED` → 손으로 끼움 `MANUAL` → 검사 기록의 마지막 코드(0이면 `DONE`) → 검사 없이 놓기 성공이면 `DONE` (시연 모드) → 나머지 `FAILED`.
- 판정 그림은 10초, 웹캠 영상은 2초보다 오래되면 저장하지 않는다. OpenCV가 없으면 영상 저장만 쉬고 DB와 보고서는 그대로 남긴다.

[▲ 목차](#목차)

---
# 13. 화면
웹 대시보드는 `http://127.0.0.1:8000`에서 연다. 위쪽 탭으로 main · camera · record를 오가고, 가운데 점 4개는 서버 연결, 관절 수신, 리얼센스 영상, cctv(웹캠) 영상 상태이다. 오른쪽 위 [E-stop]은 모든 페이지에 있다.

## 13-1. main 페이지: 주문과 작업 현황
![main 페이지](docs/visuals/MakingRobot_261203_dashboard_main.png) <br />
> ***main 페이지 (주문 대기):*** <br />
  *왼쪽부터 주문, 작업현황(현재 작업, 진행률, 단계 6개, 성공률, 경과 시간), 재고(자리별 개수와 마지막 확인 시각). 아래는 로그와 관리자 확인 칸이다.*

![주문 넣기](docs/visuals/MakingRobot_261202_order_entry.gif) <br />
> ***주문 넣기:*** <br />
  *Premium을 고르고 상품별 수량을 9개로 맞춘 뒤 [선택 완료] → [OK]. 접수 메시지가 나오고 작업현황이 상자 꺼내기부터 시작한다 (2배속).*

![시작 재고 스캔](docs/visuals/MakingRobot_261203_dashboard_scan.png) <br />
> ***시작 재고 스캔:*** <br />
  *실행하면 로봇이 BOX_VIEW와 SHELF_VIEW_ALL 자세로 가서 자가 점검과 재고 스캔을 하고, 재고 칸에 자리별 개수가 채워진 뒤 주문 대기가 된다.*

1. 세트(Basic · Premium)를 고른다. Basic은 상자 실측 전이라 고를 수 없게 막아 두었다.
2. 참치 · 햄 · 기름 수량을 상자 구멍 크기에 맞게 고른다 (합 9개).
3. [선택 완료] → 확인 창에서 [OK]를 누르면 `/order/submit`으로 가고, 접수 메시지와 주문 번호가 나온다.
4. 멈추면 관리자 확인 칸에 이유와 버튼이 나온다. 작업 영역에 사람이 없는지 확인하고 누른다.

## 13-2. camera 페이지: 카메라와 3D 모델
![camera 페이지](docs/visuals/MakingRobot_261203_dashboard_camera.png) <br />
> ***camera 페이지:*** <br />
  *윗줄은 리얼센스 카메라([원본] · [실시간 검출]), 로봇 움직임(3D 셀 모델), 웹캠 카메라([원본] · [사람 검출]), 로봇 정보(관절 6개, TCP 자세). 아래는 로그와 수동 운전 칸이다.*

- **로봇 모델**: 대시보드 서버가 요청마다 순정 URDF에 `cell.yaml`·`hand_eye.yaml` 값을 붙여 만든다 (`GET /api/robot-model.urdf`, `cell_model.py`). 만들다 실패하면 순정 URDF를 보여 준다. 화면 모델용 URDF를 손으로 고치지 않는다.
- **리얼센스**: 처음부터 [실시간 검출]로 열린다. 비전 노드가 꺼져 있으면 원본 영상을 보여 준다 ([10-6](#10-6-실시간-검출)).
- **웹캠**: [사람 검출]을 누르면 person_guard의 확인 영상(`/person_guard/image`)으로 바뀐다. 빨간 상자는 정지 대상, 초록 상자는 무시, 주황 테두리는 감시 중인 ROI이다.
- **수동 운전**: 칸 모양만 있고 동작은 연결하지 않았다 (○ 미구현).

## 13-3. record 페이지: 기록 조회
![record 페이지](docs/visuals/MakingRobot_261203_dashboard_record.png) <br />
> ***record 페이지:*** <br />
  *위는 주문 수, 성공률, 평균 소요 시간, 자동 복구율. 왼쪽은 주문 목록과 최근 경고·정지 20건, 오른쪽은 고른 주문의 보고서 내려받기(JSON, CSV), 구멍별 결과, 저장한 영상, 시도 기록이다. 그림은 예시 데이터로 채운 화면이다.*

| 주소 | 내용 |
|---|---|
| `GET /api/records?limit=100` | 주문 목록과 요약 |
| `GET /api/records/{order_id}` | 주문 하나의 상세 |
| `GET /api/record-images/{path}` | 저장한 영상 파일 (기록 폴더의 `images/` 안 `.jpg`만) |
| `GET /api/record-reports/{path}` | 주문 보고서 내려받기 (기록 폴더의 `reports/` 안 `.json`, `.csv`만) |

## 13-4. 화면 주소 요약
| 주소 | 내용 |
|---|---|
| `http://127.0.0.1:8000` | main (주문, 작업 현황, 재고, 로그, 관리자 확인) |
| `http://127.0.0.1:8000/camera.html` | camera (실시간 검출, 3D 모델, 웹캠, 로봇 정보) |
| `http://127.0.0.1:8000/record.html` | record (통계, 주문 이력, 영상, 보고서) |
| `http://127.0.0.1:8080` | web_video_server (MJPEG 영상 직접 확인) |

다른 PC에서 볼 때는 Ubuntu IP와 같은 포트로 접속하고, 8000·8080 두 포트가 모두 열려 있어야 한다.

[▲ 목차](#목차)

---
# 14. 안전

## 14-1. 안전 원칙
- 물리 비상정지(제어기 버튼)가 1차 안전 수단이다. 화면 E-STOP과 사람 감지 정지는 네트워크와 서버를 거치는 편의 정지이다.
- 정지 뒤 첫 동작은 SAFE_LIFT이고, 움직이는 버튼은 '작업 영역에 사람 없음'을 확인한 뒤에만 누른다.
- 첫 실물 운전과 시연은 속도 10 % 이하, `dry_run:=true`로 로그를 먼저 본다.

## 14-2. 화면 E-STOP과 정지 해제
정지 명령은 Command Server의 `StopMotion()`이다. [E-stop]을 누르면 확인 창 없이 `/api/estop` → `/motion/emergency_stop`을 부른다. 서버가 응답하지 않으면 화면에 "본체 비상정지를 누르세요"가 나온다.

```mermaid
sequenceDiagram
    autonumber
    participant D as 대시보드 · person_guard
    participant C as kitting_task_manager
    participant B as kitting_motion
    participant R as Command Server
    D->>B: /motion/emergency_stop
    B->>R: StopMotion() (그리퍼는 열지 않음)
    Note over B: RobotStatus.soft_estop = true
    B-->>C: 진행 중 액션 결과 210 SOFT_ESTOP
    C->>D: /task/prompt · allowed = [RESET] · WAITING_OPERATOR
    D->>C: /operator/command RESET ([정지 해제])
    C->>B: /motion/reset_stop
    B-->>C: success · soft_estop = false (로봇은 그대로)
    C->>D: /task/prompt · allowed = [RETRY, NEXT, ABORT]
    D->>C: 버튼 (예: RETRY) · 작업 영역 사람 없음 확인 뒤
    C->>B: GoPose(SAFE_LIFT) · 다시 움직일 때 첫 동작
```

## 14-3. 사람 감지 정지 (person_guard)
고정 웹캠 영상에서 YOLO(`yolo11n.pt`, COCO person)로 사람을 찾는다. 주문을 처리하는 동안(작업 상태 RUNNING이고 주문 번호가 있을 때) 기준 신뢰도 이상인 사람이 작업 영역(ROI)과 겹치는 프레임이 연속으로 이어지면 `/motion/emergency_stop`을 한 번 부르고, `/task/event`에 "[사람 감지] …" 한 줄을 남긴다. 자가 점검과 주문 대기, 보충 대기 중에는 보지 않는다. 다시 움직이려면 사람이 [정지 해제]를 누른다.

| 설정 (`webcam.yaml` `kitting_person_guard`) | 값 | 뜻 |
|---|---|---|
| `enabled` | true | false면 노드가 떠도 감시하지 않는다 |
| `model_path` | `models/yolo11n.pt` | 설치 share → 소스 패키지 → 홈 순서로 찾는다 |
| `device` | `cuda:0` | GPU가 없으면 `cpu` |
| `confidence` | 0.6 | 이 신뢰도 이상인 사람만 센다 |
| `consecutive_frames` | 3 | 10 Hz에서 약 0.3초 이어져야 정지 |
| `roi_ratio` | [0.0, 0.0, 1.0, 1.0] | 작업 영역, 화면 비율 [x1, y1, x2, y2] |
| `watch_states` | [RUNNING] | 감시할 작업 상태 |
| `watch_only_with_order` | true | 주문 번호가 있을 때만 (자가 점검 제외) |
| `process_hz` · `frame_max_age_s` | 10.0 · 1.0 | 초당 판단 횟수, 쓸 수 있는 영상 나이 |

- 켜는 법: `enabled: true`와 함께 `kitting.launch.py ... person_guard:=true` (`mode:=real`, `webcam:=true`일 때만 뜬다).
- 맞추는 법: camera 페이지 웹캠 [사람 검출] 화면을 보며 `roi_ratio`와 `confidence`를 고친다.
- 인증된 안전 장치가 아니다. 카메라 끊김, 가림, 조명에 따라 놓칠 수 있다.

## 14-4. 위험성 평가
![위험 행렬](docs/visuals/MakingRobot_261203_risk_matrix.png) <br />
> ***위험 행렬 (D14):*** <br />
  *위험 14개(H-01~H-14)를 가능성 × 심각도로 놓고, 구현된 대책만 반영해 남은 위험을 다시 놓았다.*

[▲ 목차](#목차)

---
# 15. 캘리브레이션
Hand-Eye는 ChArUco 보드를 작업대에 두고 손목 카메라로 자세 30개를 찍어 `flange` → `camera_link`를 구했다. 결과는 `hand_eye.yaml`에 있고 `kitting_vision`이 정적 TF로 낸다.

| 번호 | 확인 | 합격 기준 | 결과 | 상태 |
|---|---|---|---|---|
| CT-1 | 그리퍼 % ↔ mm 대응표 | 차 1 mm 이하 | 20/59/80 %에서 차 0.31 mm 이하 | ● 구현 |
| CT-2 | TCP(Tool 1) 위치 | 1 mm 이하 | 기록 없음 | ○ 미구현 |
| CT-3 | Hand-Eye 보드 자세 퍼짐 | 2 mm · 1° 이하 | 기록만 남김 | ● 구현 |
| CT-4 | 기준 마커 위치 (VT-4) | 3 mm 이하 | 1.2 mm | ● 구현 |
| CT-5 | 마커 + 50 mm 높이 위치 (NFR-01) | 3 mm 이하 | 기록 없음 | ○ 미구현 |
| CT-6 | 깊이 치우침 | 2 mm 이하 | 재지 않음 | ○ 미구현 |
| CT-7 | 셀 위치 (자리, 지그, 상자 대기 자리) | 2 mm 이하 | 기록 없음 | ○ 미구현 |
| CT-8 | 그리퍼 잡음 판정 (V3) | 잡음 30번, 빈손 10번 모두 맞음 | 하지 않음 (`verified: false`) | ○ 미구현 |

다시 보정할 때: 카메라 브래킷 나사가 풀렸을 때, 그리퍼나 카메라를 떼었다 붙였을 때, 컬러 해상도를 바꿨을 때(카메라 내부 파라미터가 바뀜), 기준 마커 위치가 3 mm 넘게 어긋날 때.

[▲ 목차](#목차)

---
# 16. 설치 방법
**전제 조건**: Ubuntu 22.04, ROS 2 Humble(`ros-humble-desktop`), 유선 랜으로 FR5 컨트롤러(192.168.57.2)와 같은 대역(예: PC 192.168.57.10). RealSense D435와 C922는 PC USB에 꽂는다.

## 16-1. 기본 도구
```bash
sudo apt update
sudo apt install -y git python3-pip python3-colcon-common-extensions python3-rosdep python3-vcstool \
  ros-humble-ros2-control ros-humble-ros2-controllers ros-humble-xacro \
  ros-humble-robot-state-publisher ros-humble-tf2-tools
sudo rosdep init        # PC마다 처음 한 번만. 이미 했으면 나오는 오류는 무시한다
rosdep update
ping -c 4 192.168.57.2  # 컨트롤러 연결 확인
```

## 16-2. FAIRINO ROS 2 패키지 (frcobot_ros2)
Command Server(`ros2_cmd_server`)와 `fairino_msgs`는 apt에 없으므로 공식 저장소를 따로 빌드한다. 제어 SW V3.9.7에 맞는 태그를 쓴다.

```bash
source /opt/ros/humble/setup.bash
mkdir -p ~/fairino_course/ros2_ws/src && cd ~/fairino_course/ros2_ws/src
git clone https://github.com/FAIR-INNOVATION/frcobot_ros2.git
cd frcobot_ros2
git fetch origin --tags
git switch --detach v3.0.0_RobotV3.9.7

# 컨트롤러 IP: 공장 기본 192.168.58.2 → 192.168.57.2 로 고친다
grep -R -n 'CONTROLLER_IP' --include='*.h' --include='*.hpp' --include='*.cpp' .
#   찾은 파일의 #define CONTROLLER_IP "192.168.58.2" 를 "192.168.57.2" 로 바꾼다

cd ~/fairino_course/ros2_ws
rosdep install --from-paths src --ignore-src --rosdistro humble -r -y
colcon build --symlink-install --packages-up-to fairino_msgs fairino_hardware_v3_9_7
source install/setup.bash
```

확인: 다음 명령에서 "Robot connected!"가 나오면 된다. Ctrl+C로 끈다.

```bash
ros2 run fairino_hardware_v3_9_7 ros2_cmd_server
```

## 16-3. 프로젝트 저장소
```bash
mkdir -p ~/robot_ws && cd ~/robot_ws
git clone https://github.com/unitydt-ros2-class2-2026/makingrobot_main_project_03.git
cd makingrobot_main_project_03
bash scripts/setup-git-hooks.sh     # Git 훅 켜기 (한 번만)
```

## 16-4. 의존 패키지
각 패키지의 `package.xml`에 적힌 의존 패키지를 rosdep으로 한 번에 설치한다. `py_trees`, `realsense2_camera`, `web_video_server`, `python3-opencv`, `python3-fastapi`·`python3-uvicorn` 등이 여기서 들어온다.

```bash
cd ~/robot_ws/makingrobot_main_project_03
source /opt/ros/humble/setup.bash
rosdep install --from-paths src --ignore-src -r -y
```

- 대시보드는 처음 실행할 때 `run_dashboard.sh`가 `.venv-dashboard`(시스템 패키지 공유)를 만들고 `requirements.txt`(FastAPI, uvicorn, PyYAML)를 pip로 설치한다. 처음 한 번은 인터넷이 필요하다.
- 비전의 numpy는 1.x를 쓴다 (apt의 OpenCV 4.5.4가 numpy 1.x로 빌드됨). `pip install --user`로 numpy 2가 들어오면 `import cv2`에서 죽는다.

## 16-5. 사람 감지 모델 (YOLO)
`person_guard`는 ultralytics YOLO를 쓴다. 모델 파일(`*.pt`)은 Git에 올리지 않으므로 받아서 패키지 폴더에 둔다.

```bash
python3 -m pip install --user ultralytics "numpy<2"
mkdir -p src/kitting_webcam/models && cd src/kitting_webcam/models
python3 -c "from ultralytics import YOLO; YOLO('yolo11n.pt')"   # yolo11n.pt 를 이 폴더에 받는다
cd ~/robot_ws/makingrobot_main_project_03
```

- `colcon build` 때 `models/*.pt`가 설치 폴더(`share/kitting_webcam/models`)로 복사된다.
- GPU가 없으면 `webcam.yaml` `kitting_person_guard.device`를 `cpu`로 바꾼다.
- ultralytics와 YOLO11 모델은 AGPL-3.0이다.

[▲ 목차](#목차)

---
# 17. Build 방법
```bash
cd ~/robot_ws/makingrobot_main_project_03
source /opt/ros/humble/setup.bash
source ~/fairino_course/ros2_ws/install/setup.bash   # fairino_msgs
colcon build --symlink-install
source install/setup.bash
```

- 일부만 다시 빌드할 때: `colcon build --symlink-install --packages-select kitting_bringup kitting_dashboard`
- 설정 파일은 노드가 시작할 때 한 번 읽는다. `--symlink-install`로 빌드했으면 `config/*.yaml`을 고친 뒤 노드만 다시 켠다. 아니면 `kitting_bringup`을 다시 빌드한다.
- 새 터미널마다 `source`를 다시 한다. `~/.bashrc`에 넣어 두면 편하다.

```bash
echo 'source /opt/ros/humble/setup.bash' >> ~/.bashrc
echo 'source ~/fairino_course/ros2_ws/install/setup.bash' >> ~/.bashrc
echo 'source ~/robot_ws/makingrobot_main_project_03/install/setup.bash' >> ~/.bashrc
```

[▲ 목차](#목차)

---
# 18. 실행 방법

## 18-1. 실물 시연
터미널 두 개를 쓴다. 두 터미널 모두 위 17절의 `source` 세 줄이 되어 있어야 한다.

```bash
# 터미널 1. Command Server. "Robot connected!" 가 나올 때까지 기다린다
ros2 run fairino_hardware_v3_9_7 ros2_cmd_server
```

```bash
# 터미널 2. 브링업 (실물, 로봇 이동, 사람 감지 정지까지)
cd ~/robot_ws/makingrobot_main_project_03
ros2 launch kitting_bringup kitting.launch.py mode:=real dry_run:=false person_guard:=true
```

1. 브라우저에서 `http://127.0.0.1:8000`을 연다. 위쪽 점 4개가 초록인지 본다.
2. 자가 점검과 시작 재고 스캔이 끝나 작업현황이 "주문을 기다리고 있어요"가 되면 주문을 넣는다 ([13-1](#13-1-main-페이지-주문과-작업-현황)).
3. 상자 꺼내기와 `demo_sequence` 순서로 블록 9개를 넣고, 보고서를 낸 뒤 HOME으로 돌아간다.
4. 기록은 `http://127.0.0.1:8000/record.html`에서 본다.

끌 때: 로봇이 HOME에서 멈춘 것을 보고 터미널 2 → 터미널 1 순서로 Ctrl+C. 이상하면 먼저 제어기의 물리 비상정지를 누른다.

## 18-2. launch 인자
| 인자 | 기본값 | 뜻 |
|---|---|---|
| `mode` | `fake` | `fake`: 가짜 비전·모션·웹캠으로 로봇 없이 / `real`: 실물 노드 |
| `dry_run` | `true` | motion_node가 로봇에 이동 명령을 보내지 않는다. 실제로 움직일 때만 `false` |
| `person_guard` | `false` | `mode:=real`, `webcam:=true`에서 사람 감지 정지 노드를 띄운다 |
| `camera` | `true` | `mode:=real`에서 손목 카메라 드라이버(realsense2_camera)를 띄운다 |
| `webcam` | `true` | `mode:=real`에서 C922 웹캠 노드를 띄운다 |
| `motion` | `true` | `mode:=real`에서 kitting_motion motion_node를 띄운다 (cmd 서버는 따로) |
| `task_manager` | `true` | false면 작업 흐름 없이 로봇·카메라·화면만 (교시 자세 시험) |
| `robot_state_publisher` | `true` | `mode:=real`에서 로봇 관절 TF를 낸다 |
| `recorder` · `recorder_data_dir` | `true` · `~/kitting_data` | 기록 노드와 저장 폴더 (record 페이지도 이 폴더를 읽는다) |
| `dashboard` · `video_server` | `true` · `true` | 웹 대시보드(:8000), MJPEG 영상 서버(:8080) |
| `scenario` | `basic_ok` | 가짜 시나리오 (`fake_scenarios/<이름>.yaml`) |
| `inject_case` · `inject_at_attempt` | 없음 · `1` | 주입할 예외 사례와 시점 (예: `P5`, `T3`, `"Q3,I1@10"`) |
| `config_dir` | 설치된 `kitting_bringup/config` | 설정 YAML 폴더 |

## 18-3. 로봇 없이 흐름 시험
```bash
# 가짜 비전·모션·웹캠으로 주문 흐름 확인
ros2 launch kitting_bringup kitting.launch.py
# 빈손(P5)을 첫 집기에서 일으킨다 → 자동 재시도
ros2 launch kitting_bringup kitting.launch.py mode:=fake inject_case:=P5
# 이송 중 낙하(T3) → 즉시 정지, 버튼 대기
ros2 launch kitting_bringup kitting.launch.py mode:=fake inject_case:=T3
```

## 18-4. 교시 자세만 시험
```bash
# 작업 흐름(자가 점검·주문) 없이 로봇·카메라·화면만
ros2 launch kitting_bringup kitting.launch.py mode:=real dry_run:=false task_manager:=false
# 다른 터미널에서
ros2 run kitting_motion pick_place --slot S1 --hole T7
```

## 18-5. 대시보드 없이 버튼 누르기
```bash
ros2 topic echo /task/prompt --once
ros2 service call /operator/command kitting_interfaces/srv/OperatorCommand \
  "{prompt_id: '<위에서 본 값>', command: 'RETRY', area_clear_confirmed: true}"
```

[▲ 목차](#목차)

---
# 19. 시험 결과

![V·M 시험 판정과 단위 시험 수](docs/visuals/MakingRobot_261203_test_results.png) <br />
> ***시험 결과 한눈에 보기:*** <br />
  *왼쪽은 시험 항목 V1~V10과 마일스톤 M0~M5의 판정(합격 5, 부분 5, 미시험 6)이고, 오른쪽은 패키지별 pytest 시험 함수 수이다. 자세한 내용은 아래 두 표에 있다.*

## 19-1. V · M 시험 항목
SRS(D03) 8.1 시험 항목(V)과 8.2 마일스톤(M)의 결과이다. 판정은 합격 · 부분 · 불합격 · 미시험이다 (QA Sheet D15).

| ID | 확인할 것 | 합격 기준 | 결과 | 판정 |
|---|---|---|---|---|
| V1 | 고정대 높이별 고정대 옆 블록 집기 | 닿지 않고 10번 모두 집음 | 고정대 없이 테이프로 자리만 표시해 시험하지 않음 | 미시험 |
| V2 | 적재 자리 간격과 카메라 아랫면 높이 | 이웃 블록과 상자 구멍을 건드리지 않음 | 자리 중심과 교시 집기 자세는 실측. `camera_side`는 정하지 않음 | 부분 |
| V3 | 그리퍼 손가락 간격으로 파지 판정 | 잡음 30번, 빈손 10번 모두 맞음 | 하지 않음 (`verified: false`) | 미시험 |
| V4 | 집은 뒤 다시 보기, 웹캠 이송 확인, 끼운 뒤 구멍 보기 | 방법마다 판정 성공률을 잼 | 하지 않음. 시연 모드는 세 확인을 쓰지 않음 | 미시험 |
| V5 | 집기 한 번의 사이클 시간 | 측정 뒤 NFR-03 목표를 정함 | 재지 않음 | 미시험 |
| V6 | 전체 보기에서 전체 재고 세기 | 모든 자리 오차 없음 | 보관대 전체 보기 한 장으로 세어 합격 기준을 통과함 | 합격 |
| V7 | 상자에 끼운 블록 다시 집기 | 크기마다 10번 모두 빼고 닿지 않음 | 하지 않음 | 미시험 |
| V8 | 손잡이 2x2 운반과 겹친 2x2 세기 | 10번 모두 성공, 1·2개를 셈 | 시연 모드에서 2x2 두 개를 손잡이로 집어 끼움. 반복과 겹친 2x2 세기는 하지 않음 | 부분 |
| V9 | 빈 상자를 잡아 지그에 놓기 | BASIC·PREMIUM 각 10번, 위치 오차 3 mm 이내 | PREMIUM을 교시 자세로 지그에 놓음. BASIC 교시 없음 | 부분 |
| V10 | 떨어뜨려 넣기 높이에서 놓기 | 크기마다 10번 모두 들어감 | 75 %까지 열어 놓는 방식으로 합격 기준을 통과함 | 합격 |
| M0 | 그리퍼 대응표, Tool 등록 | 열기·닫기 10회 오판정 없음, 대응표 실측, TCP 등록 | 대응표 실측, Tool 1 = 플랜지 + 155 mm | 합격 |
| M1 | Hand-Eye | 기준 마커 위치 오차 3 mm 이내 | 자세 30개, 오차 1.2 mm | 합격 |
| M2 | 단일 품목 | 속도 10 %에서 5회 중 5회 | 교시 자세로 집기·끼우기, 집기 전 관찰 9자리 통과. 시도별 기록이 없다 | 부분 |
| M3 | 주문 1건 | UI 주문부터 상자 꺼내기와 상자 완성까지 | 시연 모드로 PREMIUM 상자 꺼내기와 9구멍 채우기 | 합격 |
| M4 | 검사·복구·기록 | 06~08, 재고 경고와 보충, 재고파악, 틀린 품목 회수 | 08 보고서와 기록, 시작 재고파악은 동작. 06 검사와 07 복구는 실물에서 하지 않음 | 부분 |
| M5 | 시연 준비 | 연속 주문, 오류 약 20회 주입해 자동 복구율 측정 | 오류 주입 시험과 복구율 측정은 하지 않음 | 미시험 |

![M3 시연 주문으로 PREMIUM 상자를 채운 과정](docs/visuals/MakingRobot_261203_box_fill_stages.png) <br />
> ***M3 주문 1건: PREMIUM 상자 채우기 (시연 주문 ORD-0010):*** <br />
  *고정 웹캠 화면에서 지그 위 상자만 잘라 낸 네 장면이다. 시연 순서대로 구멍 8부터 0까지 1x1 셋, 1x2 넷, 2x2 둘을 차례로 끼웠다.*

## 19-2. 단위 시험 (pytest)
| 패키지 | 시험 함수 | 다루는 것 |
|---|---|---|
| `kitting_task_manager` | 246 | 주문 검사, 순서 계획, 결정 함수, 상태 전이, 재고·버튼 창, 노드 동작 |
| `kitting_motion` | 111 | 자세 변환, 응답 해석, 도착 판정, 그리퍼 대응표, Pick·Place 단계, 교시 경로, 설정 읽기 |
| `kitting_vision` | 87 | 색 분할, 블록 찾기, 재고 세기, 마커 자세, 구멍 판정, 설정 읽기 (합성 영상과 저장한 실물 프레임) |
| `kitting_fake` | 52 | 가짜 노드 응답, 오류 주입 사례 |
| `kitting_dashboard` | 22 | 구멍 배정, 응답 문장, 버튼 창 전달, 정적 파일, 셀 모델, 기록 조회, 화면 E-stop |
| `kitting_recorder` | 14 | 보고서 저장, 중복 저장 방지, 구멍 상태, 영상 저장 |
| `kitting_webcam` | 7 | 설정 읽기, 영상 발행, 사람 감지 판정(ROI 겹침, 연속 프레임, 모델 경로) |

```bash
cd ~/robot_ws/makingrobot_main_project_03
colcon test --packages-select kitting_task_manager kitting_vision kitting_fake kitting_recorder
colcon test-result --verbose
# 한 패키지만 빠르게
python3 -m pytest src/kitting_task_manager/test -q
```

`kitting_motion`에는 설정 변경(2x2 파랑 제거 등)을 따라가지 못해 실패하는 시험이 남아 있다 (D09 10.1).

[▲ 목차](#목차)

---
# 20. 알려진 문제와 향후 개선

## 20-1. 알려진 문제
| 문제 | 증상 | 대응 |
|---|---|---|
| MoveIt 2 실물 연결 | `ros2_control_node`가 하드웨어 활성화 중 `malloc.c: sysmalloc: Assertion`으로 죽는다 (frcobot_ros2 Issue #35) | MoveIt 대신 Command Server로만 움직인다 |
| Command Server MoveL | `MoveL(CART1,20)`에서 서버가 `Segmentation fault` | tool, user까지 `MoveL(CART1,20,0,0)`로 보낸다 (11-2) |
| numpy 2 | `import cv2`에서 죽는다 | numpy 1.x 유지 (`"numpy<2"`) |
| VM에서 카메라 | 영상이 0.6~1 Hz로 떨어지거나 오지 않는다 | WebApp은 Windows 브라우저에서, 영상 QoS RELIABLE, 유선 네트워크, `--no-daemon` |
| 기준 마커 | 떨어져서 보정 점검을 할 수 없다 | `check_enabled: false`로 건너뛴다. 다시 붙이고 재야 한다 |
| 그리퍼 판정 | GripState UNKNOWN, 103·104를 판정하지 않는다 | V3 시험 뒤 `verified: true` |
| 사람 감지 | 가림, 조명, 웹캠 끊김에 따라 놓치거나 잘못 멈출 수 있다 | 물리 비상정지가 우선. ROI·신뢰도를 셀에 맞춘다 |
| kitting_motion 시험 | 설정 변경 뒤 일부 시험이 실패한다 | 시험 기대값을 지금 설정에 맞춘다 |

## 20-2. 향후 개선 계획에 고려할 점
| # | 고려할 점 | 관련 |
|---|---|---|
| 1 | 시연 모드를 끄고(`demo_mode: false`) 재고 보기, 자리 관찰, 품질검사, 복구를 포함한 정상 흐름을 실물에서 시험한다 | 9-3, D06 4.6 |
| 2 | 정상 흐름의 좌표 집기를 실물에서 쓴다. 좌표 집기의 공구 보정(Tool 0과 손가락 끝 155 mm 차이)과 자리별 `camera_side`를 정하고, `tcp.camera_axis`(+y)를 실물에서 확인한다 | 11-1, D06 2.5 |
| 3 | 화면 E-STOP과 사람 감지 정지를 정지 시험(전이 16·17)으로 반복하고, 사람 감지의 ROI·신뢰도를 셀에 맞춰 줄여 오탐과 놓침을 잰다 | 14절, D14 |
| 4 | 기준 마커를 다시 붙여 위치를 재고 `vision.yaml` `calibration.check_enabled`를 켠다 | 9-2, D13 |
| 5 | 그리퍼 간격 판정 확인 시험(V3) 뒤 `gripper.yaml` `verified`를 켠다 | 4-3, D09 |
| 6 | 셀 구조물의 충돌 물체를 실측해 `cell.yaml`에 넣고, 머지되지 않은 충돌 확인 코드(`feature/hj/motion-package`)를 합친다. `move_group`과 `ros2_cmd_server`를 실행 구성에 넣는다 | 6절, D09 |
| 7 | BASIC 상자의 교시 자세(`BOX_ABOVE_BASIC`, `BOX_PICK_BASIC`)와 구멍 위치를 실측해 채운다 | 4-5, 11-2, D12 |
| 8 | 보호 정지(202)를 판별할 제어기 오류 코드를 실물에서 기록해 `cell.yaml` `robot.protective_stop_codes`를 채운다. 지금은 그 밖의 로봇 오류(207)로 처리된다 | D06 5절 |
| 9 | 웹캠 노드에 CheckHeldBlock을 만들고 확인 시험(V4) 뒤 `use_webcam`을 켠다 | 7-1, D02 |
| 10 | 남은 확인 시험(V1~V5, V7~V9)과 오류 주입 약 20번으로 자동 복구율을 재고, 사이클 시간과 복구율 목표(NFR-03, NFR-06)를 정한다 | 19-1, D03 8.2 |
| 11 | 화면의 재고파악 버튼, 재고 위험 팝업, 수동 운전을 더하고, 기록 화면에 날짜·결과 거르기와 사례별 횟수를 더한다. 그리퍼 표시 브랜치(`feature/junyoung-dashboard-urdf`)를 합친다 | 13절, D11 |
| 12 | 깊이 치우침(`depth_offset_mm`)과 비전 처리 시간(VT-7)을 재고, YOLO 보조 검출(`detector.py`)을 합칠지 정한다 | D08 |
| 13 | `fake_cmd_server`를 실행 구성에 넣고, 가짜 노드에 도달 불가와 비상정지 흉내를 더한다 | D06 9절 |
| 14 | 시연 속도를 10 %에서 통합 시험 뒤 올리고, 제어기 쪽 안전 설정(충돌 감지 감도, 작업 영역 제한)을 기록한다 | D09, D14 |
| 15 | 마일스톤 태그를 붙이고 저장소 공개 범위를 정한다. ultralytics(AGPL-3.0) 라이선스를 함께 확인한다. 2x2 파랑을 다시 쓰면 `products.yaml` 주석 줄을 되살리고 자리를 정한다 | 9-6, 4-4 |

[▲ 목차](#목차)

---
# 21. 설계 문서
모든 문서는 같은 세트 번호 v1.0으로 함께 배포하고 `docs/documents/`에 PDF와 원본(DOCX, XLSX)을 같이 둔다. 문서마다 항목의 상태를 ● 구현 / ○ 미구현으로 적고, 하지 못한 일과 정하지 못한 일은 각 문서 끝의 '향후 개선 계획에 고려할 점'에 모았다.

| 번호 | 문서 | 파일 | 주 담당 |
|---|---|---|---|
| D01 | 기획서 | [PDF](docs/documents/MakingRobot_D01_ProjectPlan_v1.0.pdf) · [DOCX](docs/documents/MakingRobot_D01_ProjectPlan_v1.0.docx) | 전원 |
| D02 | 서비스 시나리오 명세서 | [PDF](docs/documents/MakingRobot_D02_ServiceScenarioSpec_v1.0.pdf) · [DOCX](docs/documents/MakingRobot_D02_ServiceScenarioSpec_v1.0.docx) | 박준영 |
| D03 | 요구사항 명세서 (SRS) | [PDF](docs/documents/MakingRobot_D03_SRS_v1.0.pdf) · [DOCX](docs/documents/MakingRobot_D03_SRS_v1.0.docx) | 전원 |
| D04 | WBS · 일정표 | [PDF](docs/documents/MakingRobot_D04_WBS_v1.0.pdf) · [XLSX](docs/documents/MakingRobot_D04_WBS_v1.0.xlsx) | 전원 |
| D05 | 시스템 아키텍처 | [PDF](docs/documents/MakingRobot_D05_SystemArchitecture_v1.0.pdf) · [DOCX](docs/documents/MakingRobot_D05_SystemArchitecture_v1.0.docx) | 전원 |
| D06 | 시스템 설계서 | [PDF](docs/documents/MakingRobot_D06_SystemDesignSpec_v1.0.pdf) · [DOCX](docs/documents/MakingRobot_D06_SystemDesignSpec_v1.0.docx) | 박준영 |
| D07 | 통신 인터페이스 명세서 | [PDF](docs/documents/MakingRobot_D07_InterfaceSpec_v1.0.pdf) · [DOCX](docs/documents/MakingRobot_D07_InterfaceSpec_v1.0.docx) | 박준영 (전원 검토) |
| D08 | 상세설계서: 비전 | [PDF](docs/documents/MakingRobot_D08_DetailedDesign_Vision_v1.0.pdf) · [DOCX](docs/documents/MakingRobot_D08_DetailedDesign_Vision_v1.0.docx) | 문강호 |
| D09 | 상세설계서: 로봇 제어 | [PDF](docs/documents/MakingRobot_D09_DetailedDesign_RobotControl_v1.0.pdf) · [DOCX](docs/documents/MakingRobot_D09_DetailedDesign_RobotControl_v1.0.docx) | 임현진 |
| D10 | 상세설계서: planner · 데이터 | [PDF](docs/documents/MakingRobot_D10_DetailedDesign_PlannerData_v1.0.pdf) · [DOCX](docs/documents/MakingRobot_D10_DetailedDesign_PlannerData_v1.0.docx) | 박준영 · 박봉현 |
| D11 | GUI 설계서 | [PDF](docs/documents/MakingRobot_D11_GUIDesignSpec_v1.0.pdf) · [DOCX](docs/documents/MakingRobot_D11_GUIDesignSpec_v1.0.docx) | 박봉현 |
| D12 | 셀 배치 · 제작 도면과 부품표 | [PDF](docs/documents/MakingRobot_D12_CellLayoutBOM_v1.0.pdf) · [DOCX](docs/documents/MakingRobot_D12_CellLayoutBOM_v1.0.docx) | 임현진 · 박봉현 |
| D13 | 캘리브레이션 절차서 | [PDF](docs/documents/MakingRobot_D13_CalibrationProcedure_v1.0.pdf) · [DOCX](docs/documents/MakingRobot_D13_CalibrationProcedure_v1.0.docx) | 임현진 · 문강호 |
| D14 | 위험성 평가서 | [PDF](docs/documents/MakingRobot_D14_RiskAssessment_v1.0.pdf) · [DOCX](docs/documents/MakingRobot_D14_RiskAssessment_v1.0.docx) | 전원 |
| D15 | QA Sheet | [PDF](docs/documents/MakingRobot_D15_QASheet_v1.0.pdf) · [XLSX](docs/documents/MakingRobot_D15_QASheet_v1.0.xlsx) | 전원 |
| D16 | 소스 코드 | 이 저장소 (`src/`) | 전원 |
| D17 | README | 이 문서 | 전원 |
| D18 | 운영 · 시연 절차서 | [PDF](docs/documents/MakingRobot_D18_OperationDemoProcedure_v1.0.pdf) · [DOCX](docs/documents/MakingRobot_D18_OperationDemoProcedure_v1.0.docx) | 전원 |
| D19 | 발표자료 | [PDF](docs/documents/MakingRobot_D19_PresentationSlide_v1.0.pdf) · [PPTX](https://github.com/unitydt-ros2-class2-2026/makingrobot_main_project_03/releases) | 전원 |
| D20 | 결과보고서 | [PDF](docs/documents/MakingRobot_D20_ResultReport_v1.0.pdf) · [DOCX](docs/documents/MakingRobot_D20_ResultReport_v1.0.docx) | 전원 |
| D23 | 사용자 매뉴얼 | [PDF](docs/documents/MakingRobot_D23_UserManual_v1.0.pdf) · [DOCX](docs/documents/MakingRobot_D23_UserManual_v1.0.docx) | 박봉현 |

- 브랜치 · PR 규칙: [COMMIT_RULES.md](COMMIT_RULES.md)
- 명명 · 코드 규칙: [CONVENTIONS.md](CONVENTIONS.md)
- 패키지별 사용법: [kitting_dashboard](src/kitting_dashboard/README.md) · [kitting_recorder](src/kitting_recorder/README.md) · [kitting_webcam](src/kitting_webcam/README.md)

[▲ 목차](#목차)

---
# 22. 팀원 및 역할
| 이름 | 역할 | 맡은 패키지 · 문서 |
|---|---|---|
| 문강호 | 비전, Hand-Eye 보정, 셀 실측, 기록 조회 화면 | `kitting_vision` · D08, D13 |
| 임현진 | 로봇 제어, 교시 자세, 그리퍼 | `kitting_motion` · D09, D12, D13 |
| 박준영 | 작업 흐름, 예외 처리와 복구, 가짜 노드 | `kitting_task_manager`, `kitting_fake` · D02, D06, D07, D10 |
| 박봉현 | 화면, 기록, 웹캠, 통합, 시연 모드, 화면 E-STOP, 사람 감지 정지 | `kitting_dashboard`, `kitting_recorder`, `kitting_webcam` · D10, D11, D12 |

[▲ 목차](#목차)

---
# 23. 시연 영상
[시연 영상 모음](https://drive.google.com/drive/folders/1LhlAkvjd--0Cys6uqcKg8Txj74KeWVEC)

[▲ 목차](#목차)
