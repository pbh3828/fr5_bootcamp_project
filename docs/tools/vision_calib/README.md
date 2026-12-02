# A 파트 보정·색 점검·마커 도구 (11-23, 11-24·11-29 추가)

D13 6.3(색 범위)과 7절(Hand-Eye, CT-3)을 실물에서 할 때 쓰는 스크립트들입니다(11-24에 마커 만들기와 크기 비교 추가). 모두 제안입니다. 저장소에서는 이 폴더 `docs/tools/vision_calib/` 에 둡니다(12-02 문강호. D13 에 적힌 `kitting_bringup/scripts/` 대신 src 밖에 두어 colcon 빌드와 `ruff check src` 에 섞이지 않게 함). README 그림은 `images/` 에 있습니다. 모든 파일을 같은 폴더에 둡니다(`hand_eye_capture.py`는 `hand_eye_solve.py`를, `marker_compare.py`는 `aruco_print.py`를, `depth_offset.py`는 `frame_capture.py`·`hand_eye_solve.py`를 import합니다).

| 파일 | 하는 일 | D13 | ROS 2 필요 |
|---|---|---|---|
| `hsv_check.py` | 사진 찍기(grab), 블록 윗면에 네모 치기(mark), 분포·판정·새 범위 제안(report) | 6.3 | grab만 |
| `hand_eye_capture.py` | 보드 사진과 손목 끝 자세를 한 쌍으로 찍기 | 7.2 | 예 |
| `hand_eye_solve.py` | 보드 인쇄 파일(board), Hand-Eye 계산과 CT-3(solve), 자체 점검(selftest) | 7.1, 7.3~7.5 | 아니요 |
| `cell_markers_a4.pdf` | 셀 마커 인쇄 파일(11-24): 기준 마커 ID 0 40 mm, 상자 마커 ID 10·11 30 mm, DICT_4X4_50, A4 100%. 실제 상자에 붙인 마커는 15 mm라(매뉴얼 1.2, 11-25) 상자 마커는 `aruco_print.py --preset box15`로 뽑습니다 | 8 | 아니요 |
| `aruco_print.py` | 셀 마커 PDF/PNG 생성기(11-24). 강의 08 코드를 우리 주석 지침과 기본값(DICT_4X4_50, 상자 마커 ID 10·11 30 mm)으로 바꾼 판. `--preset ref/box/box15`, 저장 뒤 검출 확인, 100 mm 눈금자. 매뉴얼 0.6의 명령도 그대로 돕니다 | 8 | 아니요 |
| `marker_compare.py` | 상자 마커 크기 비교(11-24, 2-A 검토): 30·20·15 mm 비교 카드(sheet), 높이별 20장 촬영(grab), 크기별 흔들림과 구멍 오차 어림(report), 합성 자체 점검(selftest). `aruco_print.py`를 import하므로 같은 폴더에 둡니다 | 8 | grab만 |
| `frame_capture.py` | 실물 프레임 저장(11-29, D08 9.1): 관찰 자세에서 컬러·깊이·camera_info·TF 를 한 묶음으로 저장(grab), 폴더 검사(check), 자체 점검(selftest). pytest 시험 자료와 YOLO 학습 사진을 함께 모읍니다 | (D08 9.1) | grab만 |
| `yolo_dataset.py` | YOLO 학습 자료 만들기(11-29, D08 4.5): products.yaml·boxes.yaml 에서 분류 11개 목록과 Label Studio 설정(classes), frame_capture 폴더에서 라벨링할 컬러 사진 모으기(gather), 학습·검증 나누기와 data.yaml(split), 자료 폴더 검사(check), 자체 점검(selftest). 순서는 프로젝트 공유 문서 `MakingRobot_YOLO_처음부터_안내_1129.md` 3~5절 | (D08 4.5) | 아니요 |
| `depth_offset.py` | 깊이 치우침(11-29, 매뉴얼 3.4·4.8): frame_capture 로 찍은 보드 사진으로 `depth_offset_mm` 값 제안(report), 기준 마커 높이를 깊이로 재서 TCP 높이와 비교(ct6, CT-6), 자체 점검(selftest). `hand_eye_solve.py`, `frame_capture.py` 를 import 하므로 같은 폴더에 둡니다 | 6.4, CT-6 | 아니요 |
| `rt13_urdf_check.py` | 매뉴얼 2.4(RT-13)의 URDF 비교를 로봇 없이 한 번에(11-25). 기록한 관절값으로 URDF의 base_link → wrist3_link를 계산해 컨트롤러 값과 위치(mm), 두 오일러 순서('xyz', 'XYZ')의 회전 차(도)를 비교. 기본 자세는 11/25 2차 기록, `--poses`로 파일 지정, 자체 점검(selftest) | 7.2 | 아니요 |

## 준비

- Python 3.8 이상, numpy, PyYAML, aruco가 들어 있는 OpenCV(`opencv-contrib-python` 또는 Ubuntu `python3-opencv`)
- OpenCV 4.5.5와 5.1.0에서 시험했습니다. 4.7 전후의 ChArUco API 차이는 스크립트가 알아서 맞춥니다.
- 먼저 아래 두 줄이 "통과"로 끝나는지 봅니다. 실물 없이 합성 사진으로 돕니다.

```bash
python3 hand_eye_solve.py selftest
python3 hsv_check.py selftest
python3 marker_compare.py selftest
python3 rt13_urdf_check.py selftest
python3 frame_capture.py selftest
python3 yolo_dataset.py selftest
python3 depth_offset.py selftest
```

## 저장소에서 쓸 때 (12-02)

- 이 폴더에서 실행합니다. 스크립트끼리 import 하므로 한 파일만 따로 옮기지 않습니다.
- 찍은 사진과 결과는 기본으로 지금 폴더 아래 `frames/`, `calib/`, `hsv/`, `cmp/`, `markers/` 에 생깁니다. 이 다섯 폴더와 YOLO 학습 결과(`runs/`, `*.pt`)는 저장소 `.gitignore` 에 있어 커밋되지 않지만, `--out` 으로 저장소 밖(예: `~/vision_calib_data`)에 두기를 권합니다. pre-commit 훅은 10 MB 넘는 단일 파일만 막습니다.
- `frame_capture.py` 의 `to_frame_bundle()` 은 kitting_vision 을 import 하므로 워크스페이스를 source 한 터미널에서 씁니다.
- `rt13_urdf_check.py` 의 기본 URDF 는 강의 워크스페이스 경로입니다. 저장소에서는
  `--urdf ../../../src/kitting_dashboard/kitting_dashboard/static/assets/robots/fr5/fairino_description/urdf/fairino5_v6.urdf` 를 줍니다.
- 저장소 ruff 검사(`ruff check src`)는 이 폴더를 보지 않습니다. 이 스크립트들은 줄 길이 등이 저장소 형식과 다릅니다.
- 강의 원본 `aruco_print_lesson08.py`, 예전 판 `old/`, RT-13 기록 `calib/2026-11-25/rt13_poses.txt`(같은 값이 rt13_urdf_check.py 기본값)는 프로젝트 공유 폴더에만 있습니다.

## 한눈에 보기: 돌리면 무엇이 생기나 (12-02)

각 절의 명령을 돌렸을 때 생기는 파일과, 그 값을 사람이 어디에 옮기는지입니다. 스크립트는 설정 파일을 고치지 않습니다. 파란 칸은 스크립트, 노란 칸은 생기는 파일, 초록 칸은 사람이 값을 옮기는 설정, 회색 칸은 화면에만 나오는 결과입니다. 점선은 그 값이 먼저 들어가 있어야 한다는 뜻입니다.

```mermaid
flowchart LR
  classDef tool fill:#e8f0fe,stroke:#4a6fa5,color:#1b2a41
  classDef file fill:#fff8e1,stroke:#b08900,color:#3d2f00
  classDef conf fill:#e6f4ea,stroke:#2e7d32,color:#123d17
  classDef note fill:#f3f4f6,stroke:#9aa0a6,color:#202124

  H1["1절 · hsv_check.py<br/>grab → mark → report"]:::tool --> H2["hsv/날짜/<br/>hsv_suggest.yaml"]:::file --> H3["vision.yaml<br/>colors"]:::conf
  E1["2절 · hand_eye_capture.py<br/>→ hand_eye_solve.py solve"]:::tool --> E2["calib/날짜/<br/>hand_eye_result.yaml"]:::file --> E3["hand_eye.yaml"]:::conf
  P1["3절 · aruco_print.py<br/>marker_compare.py sheet"]:::tool --> P2["markers/*.pdf"]:::file --> P3["100% 인쇄"]:::note
  C1["3절 · marker_compare.py<br/>grab → report"]:::tool --> C2["cmp/날짜/<br/>marker_compare_report.txt"]:::file --> C3["vision.yaml<br/>markers.box_marker_size_mm"]:::conf
  F1["4절 · frame_capture.py grab"]:::tool --> F2["frames/날짜/<br/>_color.png · _depth.png<br/>frames.yaml"]:::file
  F2 --> Y1["5절 · yolo_dataset.py<br/>gather → split"]:::tool --> Y2["kitting_dataset/<br/>data.yaml"]:::file --> Y3["YOLO 학습<br/>(안내서 5절)"]:::note
  F2 --> D1["6절 · depth_offset.py report"]:::tool --> D2["vision.yaml<br/>camera.depth_offset_mm"]:::conf
  F2 --> D3["6절 · depth_offset.py ct6"]:::tool --> D4["CT-6 합격 여부"]:::note
  E3 -.-> D3
  D2 -.-> D3
  R1["매뉴얼 2.4 · rt13_urdf_check.py"]:::tool --> R2["RT-13 비교 표"]:::note
```

| 절 | 명령 | 기본 폴더 | 생기는 것 | 사람이 옮기는 곳 |
|---|---|---|---|---|
| 1 | `hsv_check.py grab` → `mark` → `report` | `hsv/<날짜>/` | 사진 `<접두>_NNN.png`, 네모 `labels.json`, `hsv_report.txt`, `hsv_suggest.yaml`, `--preview` 면 `preview/*_map.png` | `vision.yaml` `colors` |
| 2 | `hand_eye_solve.py board` | 지금 폴더 | 보드 인쇄 파일(`--out` 이름, 예 `charuco_a4.pdf`) | 인쇄 |
| 2 | `hand_eye_capture.py` → `hand_eye_solve.py solve` | `calib/<날짜>/` | `img_NNN.png`, `session.yaml`(보드·카메라), `poses.yaml`(손목 자세), `deleted/`, `hand_eye_result.yaml`, `hand_eye_report.txt` | `hand_eye.yaml` |
| 3 | `aruco_print.py --preset …`, `marker_compare.py sheet` | `markers/` | `box_id10_11_15mm.pdf` 같은 마커 PDF, `compare_card.pdf` | 인쇄 |
| 3 | `marker_compare.py grab` → `report` | `cmp/<날짜>/` | `<label>/frame_NNN.png`, `camera_info.json`, `meta.json`, `marker_compare_report.txt`, `marker_compare_frames.csv` | `markers.box_marker_size_mm` 를 정할 근거 |
| 4 | `frame_capture.py grab` | `frames/<날짜>/` | `<이름표>_NNN_color.png`, `<이름표>_NNN_depth.png`, `frames.yaml`, `deleted/` | 5절, 6절, pytest 의 입력 |
| 5 | `yolo_dataset.py classes` → `gather` → `split` | `--out` 으로 정함 | `classes.txt`, `label_studio.xml`, 라벨링할 사진 폴더, `images/`·`labels/`(train, val), `data.yaml` | YOLO 학습 |
| 6 | `depth_offset.py report`, `ct6` | 파일 없음(화면) | 장별 표와 제안 줄 `camera.depth_offset_mm: 3.0` | `vision.yaml` `camera.depth_offset_mm` |
| - | `rt13_urdf_check.py` | 파일 없음(화면) | 자세별 위치(mm)·회전(도) 차이 표 | 매뉴얼 2.4 기록 |

모든 절을 이 폴더에서 돌린 뒤의 모습입니다. 줄 끝 설명은 이해를 돕는 주석입니다.

```text
docs/tools/vision_calib/
├── *.py, README.md, *.pdf, images/      저장소에 있는 것 (여기까지만 커밋)
├── hsv/2026-11-23/                      ↓ 여기부터는 .gitignore 라 커밋되지 않음
│   ├── SLOT_VIEW_000.png …  BOX_VIEW_000.png …
│   ├── labels.json                      mark 로 친 네모와 색 이름
│   ├── hsv_report.txt                   분포, 지금·제안 범위 판정, 종합
│   ├── hsv_suggest.yaml                 vision.yaml colors 에 옮길 줄 ([이력] 포함)
│   └── preview/SLOT_VIEW_000_map.png …  원본 | 색 판정 지도
├── calib/2026-11-23/
│   ├── img_000.png … img_019.png        보드 사진 (자세마다 1장)
│   ├── session.yaml                     보드 크기, 카메라 K·왜곡, 손목 링크 이름
│   ├── poses.yaml                       사진마다 base_link → 손목 자세
│   ├── deleted/                         U 로 지운 사진
│   ├── hand_eye_result.yaml             hand_eye.yaml 에 옮길 값
│   └── hand_eye_report.txt              방법별 결과, TSAI-PARK 차이, CT-3 퍼짐
├── markers/
│   ├── box_id10_11_15mm.pdf             aruco_print.py --preset box15
│   └── compare_card.pdf                 marker_compare.py sheet
├── cmp/2026-11-25/
│   ├── h300/ h350/ h400/                높이마다 frame_000.png … frame_019.png, camera_info.json, meta.json
│   ├── marker_compare_report.txt        크기별 흔들림·오차 어림·판정
│   └── marker_compare_frames.csv        사진별 값
└── frames/2026-11-29/
    ├── SLOT_VIEW_S1_000_color.png       컬러 (BGR)
    ├── SLOT_VIEW_S1_000_depth.png       깊이 16비트 (1 = 1 mm)
    ├── frames.yaml                      묶음마다 camera_info, 깊이 단위·치우침, TF, 관절값, 메모
    └── deleted/
```

아래 각 절의 "돌리면 생기는 것" 그림과 글은 셀프테스트(합성 사진)로 만든 예시입니다. 실물에서는 값이 다릅니다. 그림을 다시 만드는 스크립트는 프로젝트 공유 폴더의 `tools/vision_calib/readme_images/make_readme_images.py` 입니다(저장소에는 넣지 않음).

## 1. 색 범위 (D13 6.3, M1 전)

노출과 화이트밸런스를 고정한 뒤 합니다(D13 6.2).

```bash
python3 hsv_check.py grab --out hsv/2026-11-23 --prefix SLOT_VIEW   # SLOT_VIEW 자세에서 10장 이상
python3 hsv_check.py grab --out hsv/2026-11-23 --prefix BOX_VIEW    # BOX_VIEW 자세에서 10장 이상
python3 hsv_check.py mark hsv/2026-11-23
python3 hsv_check.py report hsv/2026-11-23 --vision-yaml <작업공간>/src/kitting_bringup/config/vision.yaml --who 문강호 --preview
```

- mark 화면에서는 마우스로 끌어 네모를 친 뒤 색 키를 누릅니다. r 빨강, o 주황, y 노랑, g 초록, b 파랑, p 보라, k 배경입니다. Space는 다음 사진, Backspace는 앞 사진, z는 지우기, q는 끝내기입니다.
- 네모는 블록 윗면 안쪽에만 칩니다. 보관 판, 상자, 작업대, 그림자도 k로 몇 개 쳐 두면 배경 검사(D13 6.3 3번)가 됩니다.
- report는 판정 규칙이 D08 4.1과 같습니다. 가장자리 3 px를 빼고, 가장 많은 색이 60% 이상이면 그 색입니다. 지금 범위와 제안 범위로 각각 판정해 보여 줍니다.
- 제안 범위는 D08 시작값처럼 H 0~179를 빈틈없이 색마다 나눕니다. 결과는 `hsv_suggest.yaml`에 [이력] 줄과 함께 적힙니다. vision.yaml에는 확인한 뒤 직접 옮깁니다.
- `--preview`를 주면 `preview/`에 "원본 | 색 판정 지도" 그림이 생깁니다. 배경이 색으로 잡히는 곳을 눈으로 확인할 수 있습니다.

### 돌리면 생기는 것

![hsv_check: 원본 사진, mark 로 친 네모, report --preview 의 색 판정 지도](images/hsv_check.png)

`hsv_report.txt` 는 지금 범위와 제안 범위로 각각 판정하고 끝에 종합을 적습니다. 아래는 합성 사진에서 지금 범위가 주황을 노랑으로 잘못 본 경우입니다.

```text
지금 범위로 판정 (VT-1 예행)
  red         6/ 6 맞음  (가장 낮은 맞는 색 비율 100%)
  orange      0/ 6 맞음  (가장 낮은 맞는 색 비율 19%)
      틀림: SLOT_VIEW_000.png [245, 65, 70, 70]: 판정 'yellow', orange 비율 19%
  ...
제안 범위로 판정
  orange      6/ 6 맞음  (가장 낮은 맞는 색 비율 100%)
  → 모두 맞음
종합: 합격, vision.yaml에 옮기고 VT-1을 돌리세요
```

`hsv_suggest.yaml` 은 `vision.yaml` 의 `colors` 와 같은 모양이라, 확인한 줄을 [이력] 줄과 함께 그대로 옮깁니다.

```yaml
colors:
  measured_on: "2026-12-02"
  # [이력] 12-02 문강호 {h: [[9, 20]], s_min: 100, v_min: 70} → {h: [[10, 26]], s_min: 170, v_min: 165} (D13 6.3)
  orange: {h: [[10, 26]], s_min: 170, v_min: 165}
  ...
```

## 2. Hand-Eye (D13 7절, M1)

```bash
python3 hand_eye_solve.py board --out charuco_a4.pdf     # A4 가로, 100%로 인쇄
# 인쇄 후 사각형 한 변을 캘리퍼스로 잽니다. 30.0 mm가 아니면 아래에 --square-mm, --marker-mm로 넣습니다.

source /opt/ros/humble/setup.bash                        # 작업 공간 setup.bash도 함께
python3 hand_eye_capture.py --out calib/2026-11-23 --wrist-frame wrist3_link
python3 hand_eye_solve.py solve calib/2026-11-23 --who 문강호
```

- 촬영 화면의 테두리가 초록일 때만 Space로 찍힙니다. 빨강이면 아래 줄에 이유가 나옵니다. 로봇이 0.3 s 멈추지 않았거나, 모서리가 12개 미만이거나, 재투영 오차가 1 px를 넘는 경우입니다.
- 화면에는 지금까지 찍은 자세의 기울기 범위와 손목 회전 폭이 나옵니다. 15~30° 기울기와 ±45° 손목 회전을 섞어 15개 이상, 목표 20개를 찍습니다.
- U는 마지막 한 장을 지웁니다(사진은 `deleted/`로 옮겨짐). 같은 `--out`으로 다시 켜면 이어서 찍습니다.
- 로봇 자세는 기본으로 /tf의 `base_link → wrist3_link`를 씁니다. /tf가 없으면 `--pose-source nonrt --euler xyz`로 Command Server의 `/nonrt_state_data` 값을 씁니다. 이때 컨트롤러는 Tool 0이어야 하고, Tool 0이 아니면 찍히지 않습니다.
- solve는 TSAI와 PARK의 차이(2 mm 이하), CT-3의 보드 원점 퍼짐(2 mm, 1° 이하)을 보고 `hand_eye_result.yaml`(hand_eye.yaml 형식)과 `hand_eye_report.txt`를 씁니다. 결과는 camera_link 기준이며, 촬영 때 /tf에서 읽은 camera_link → 광학 프레임 변환으로 바꿉니다.
- CT-3에서 많이 벗어난 자세 3개를 번호로 보여 줍니다. `--exclude 3,7`로 빼고 다시 계산할 수 있습니다. 다만 빼서 15개 밑으로 내려가면 더 찍습니다.

### 돌리면 생기는 것

![hand_eye: 거리와 기울기를 바꿔 찍은 보드 사진 4장](images/hand_eye.png)

`hand_eye_report.txt` 끝의 판정 줄입니다. 세 줄이 모두 기준 안이면 결과를 씁니다.

```text
사용한 자세: 20 / 20
손목 자세끼리 가장 큰 회전 차이: 80.8°
TSAI-PARK 위치 차이 0.00 mm (기준 2.0 mm 이하): 합격
CT-3 보드 원점 퍼짐: 최대 0.21 mm, 평균 0.07 mm (기준 2.0 mm 이하)
CT-3 보드 회전 퍼짐: 최대 0.17°, 평균 0.03° (기준 1.0° 이하)
```

`hand_eye_result.yaml` 은 `hand_eye.yaml` 과 같은 키입니다. `parent_frame` 은 촬영 때 `--wrist-frame` 값이고(지금 저장소 `hand_eye.yaml` 은 11-29 에 `flange` 로 잰 값), `# ---` 아래는 기록용입니다.

```yaml
parent_frame: wrist3_link
child_frame: camera_link
translation_m: [0.06197, -0.01112, 0.03306]
rotation_quat_xyzw: [0.018306, -0.006163, 0.710123, 0.703812]
rpy_deg: [0.976, -1.987, 90.495]       # 사람이 읽는 참고값 (ROS roll, pitch, yaw)
measured_on: "2026-12-02"
n_poses: 20
verify_error_mm: 0.0           # CT-4(VT-4)에서 잰 기준 마커 오차를 나중에 적는다
# --- 아래는 기록용 (hand_eye.yaml에는 옮기지 않아도 된다) ---
# ct3_spread_mm: 0.206, ct3_rot_deg: 0.166, tsai_park_mm: 0.004
```

## 3. 셀 마커 만들기와 상자 마커 크기 비교 (매뉴얼 0.6, 1.2, 11-24)

```bash
python3 aruco_print.py --preset box15        # 상자 마커 ID 10, 11, 15 mm (2-A 시험). box = 30 mm, ref = ID 0 40 mm
python3 marker_compare.py sheet              # 비교 카드: ID 30 = 30 mm, ID 20 = 20 mm, ID 15 = 15 mm
python3 marker_compare.py grab --out cmp/2026-11-25 --label h300    # 높이마다 --label을 바꿔 20장씩
python3 marker_compare.py report cmp/2026-11-25 --sizes 30=29.92,20=19.95,15=14.96
```

- 인쇄는 100%로 하고, 용지 아래 100 mm 눈금자를 자로 재서 100 ± 0.5 mm인지 먼저 봅니다.
- 비교 카드는 모서리 표시를 따라 한 장으로 자르고 휘지 않는 판에 붙입니다. 마커를 하나씩 자르지 않습니다.
- 카드를 상자 자리에 두고, B가 로봇을 카드 위 0.30, 0.35, 0.40 m에서 수직으로 내려다보게 옮길 때마다 grab을 한 번씩 돌립니다. Space를 누르면 20장을 찍고 끝납니다. 찍는 동안 아무것도 건드리지 않습니다.
- report는 크기마다 위치와 방향의 흔들림(σ), 상자 가운데 마커에서 가장 먼 구멍(94 mm)과 200 mm 떨어진 구멍의 오차 95% 어림(1장, 3장 평균), 30 mm 마커와의 방향·거리 차이를 표로 보여 줍니다. 판정 기준은 제안입니다. 3장 평균 0.5 mm 이하면 좋음, 1.0 mm 이하면 쓸 수 있음입니다.
- 모서리 다듬기 기본은 `subpix`입니다. OpenCV 기본값(`none`)은 모서리가 정수 화소에 붙어서, 합성 시험에서 작은 마커 방향이 0.7~1.2° 치우쳤습니다. `--refine all`로 셋(subpix, none, contour)을 같이 볼 수 있습니다.
- 위치와 방향은 큰 마커(30 mm)로 정한 카드 평면에 모서리 4점을 비춰서 구합니다(`--method plane`, 기본). 마커 자신의 solvePnP 방향(`--method pnp`)은 작은 마커에서 사진마다 0.2~0.4° 튈 수 있습니다.

### 돌리면 생기는 것

![markers: 15 mm 상자 마커 PDF, 비교 카드 PDF, 0.30 m 에서 찍은 비교 사진](images/markers.png)

PDF 를 만들면 화면에 저장 뒤 검출 확인이 나옵니다. 한 변이 0.1 mm 작게 나오는 것은 정상입니다(위 '시험한 것' 11-24).

```text
[완료] 저장됨: markers/box_id10_11_15mm.pdf
[확인] ID 10  한 변 14.90 mm (기대 15.0 ± 0.2)  맞음
[확인] ID 11  한 변 14.90 mm (기대 15.0 ± 0.2)  맞음
[확인] 통과
```

`marker_compare_report.txt` 는 높이마다 이런 표가 하나씩 있고, 끝에 크기별로 가장 나쁜 판정을 모읍니다(합성 사진이라 실물보다 좋게 나옴).

```text
[h300] refine=subpix, method=pnp  사진 20장, 카드까지 300 mm, 기울기 3.0°
  ID  크기   검출   칸px  σx·σy mm    σθ °  L94 1장/3장  L200 1장/3장  방향차 °   거리차 mm  판정
  30  30.0  20/20  15.1  0.006·0.004  0.016   0.05/0.03   0.10/0.05     (기준)            좋음
  20  20.0  20/20  10.1  0.004·0.005  0.025   0.07/0.04   0.15/0.09  -0.04±0.03   +0.12  좋음
  15  15.0  20/20   7.6  0.008·0.006  0.059   0.17/0.10   0.36/0.21  +0.01±0.06   +0.19  좋음

[정리] 크기별로 모든 높이 중 가장 나쁜 판정
  refine=subpix: 30 mm 좋음 (h400),  20 mm 좋음 (h400),  15 mm 좋음 (h400)
```

## 4. 실물 프레임 저장 (D08 9.1, 11-29)

```bash
python3 frame_capture.py grab --out frames/2026-11-29 --label SLOT_VIEW_S1 \
    --vision-yaml ~/makingrobot_main_project_03/src/kitting_bringup/config/vision.yaml
python3 frame_capture.py grab --no-gui --out frames/2026-11-29 --label BOX_VIEW ...   # 화면 없이
python3 frame_capture.py check frames/2026-11-29
```

- 로봇이 관찰 자세에 멈추면 Space 를 누릅니다. 누른 뒤 `settle_time_s`(0.3 s)가 지나서 찍힌 컬러·깊이 쌍 `n_frames`(3)개를 모아, 컬러는 마지막 장, 깊이는 픽셀별 중앙값으로 저장합니다. kitting_vision 이 서비스마다 영상을 받는 규칙(frame_source.py)과 같습니다. U 는 마지막 묶음을 `deleted/` 로 옮기고, Q 는 끝냅니다.
- 한 묶음 = `<이름표>_<번호>_color.png`(BGR), `<이름표>_<번호>_depth.png`(16비트, 1 = 1 mm, 0 = 빈 픽셀), `frames.yaml` 한 줄(camera_info, 깊이 단위와 치우침, TF, 관절값, 메모). 자세마다 `--label` 을 바꾸고, 같은 폴더면 이어서 저장합니다. `--no-gui` 에서는 Enter 앞에 메모(조명, 배치)를 적을 수 있습니다.
- 토픽 이름, 장 수, 깊이 단위·치우침은 `--vision-yaml` 에서 읽습니다. 읽기만 하고 고치지 않습니다.
- Hand-Eye 전에는 `base_link ← 광학 좌표계` TF 가 없어서 `null` 로 남습니다. 대신 `base_link ← wrist3_link` 와 `camera_link ← 광학 좌표계` 를 따로 남기므로, Hand-Eye 를 구한 뒤 이어 붙여 쓸 수 있습니다. kitting_vision 을 Hand-Eye 값과 함께 켜 두고 찍으면 처음부터 채워집니다.
- 모은 묶음은 두 곳에 씁니다. pytest 에서는 `load_capture()` 와 `to_frame_bundle()` 로 읽어 판정 함수에 그대로 넣고(D08 9.1), YOLO 를 쓰기로 하면 `*_color.png` 를 라벨링 도구에 넣습니다(D08 4.5).
- 1280×720 이면 한 묶음이 PNG 두 장으로 몇 MB 입니다. 품목·조명·배치를 바꿔 자세마다 수십 묶음을 모으는 것을 권합니다.

### 돌리면 생기는 것

![frame_capture: 컬러 사진과 색을 입힌 깊이 사진 한 묶음](images/frame_capture.png)

`frames.yaml` 에는 묶음마다 아래 같은 항목이 하나씩 붙습니다. Hand-Eye 전에 찍으면 `base_from_camera` 가 `null` 입니다.

```yaml
frames:
- name: DEPTH_000
  label: DEPTH
  color_image: DEPTH_000_color.png
  depth_image: DEPTH_000_depth.png
  camera_frame: camera_color_optical_frame
  width: 1280
  height: 720
  camera_info:
    k: [912.9, 0.0, 644.4, 0.0, 910.8, 387.8, 0.0, 0.0, 1.0]
    d: [0.0, 0.0, 0.0, 0.0, 0.0]
  depth: {encoding: 16UC1, unit_mm: 1.0, offset_mm: 0.0, frames_used: 1, valid_ratio: 1.0}
  transforms: {base_from_camera: null, base_from_wrist: null, camera_link_from_optical: null}
  joints: null
  note: selftest
```

## 5. YOLO 학습 자료 만들기 (D08 4.5, 11-29)

```bash
python3 yolo_dataset.py classes \
    --config-dir ~/makingrobot_main_project_03/src/kitting_bringup/config --out ~/yolo/classes
python3 yolo_dataset.py gather ~/frames/2026-11-30 ~/frames/2026-12-01 --out ~/yolo/to_label
python3 yolo_dataset.py split --images ~/yolo/export/images --labels ~/yolo/export/labels \
    --classes ~/yolo/export/classes.txt --out ~/yolo/kitting_dataset
python3 yolo_dataset.py check ~/yolo/kitting_dataset
```

- `classes` 는 분류 11개(품목 9개를 products.yaml 순서대로, 다음 `box_BASIC`, `box_PREMIUM`)를 `classes.txt` 와 Label Studio 에 붙여 넣을 `label_studio.xml` 로 씁니다. kitting_vision 은 이 이름으로 YOLO 결과를 판정과 맞춥니다 (detector.py).
- `gather` 는 4절 폴더들에서 `*_color.png` 만 `<폴더 이름>__<파일 이름>` 으로 한 폴더에 모읍니다. 날짜가 다른 폴더의 같은 이름이 겹치지 않습니다.
- `split` 은 라벨을 검사(분류 번호 범위, 0 ~ 1 값, 다섯 칸)한 뒤 80:20 으로 나누고 `data.yaml` 을 씁니다. Label Studio 가 라벨 이름 앞에 붙이는 `1a2b3c4d-` 는 알아서 맞추고, 라벨은 사진과 같은 이름으로 복사합니다. `data.yaml` 에 `path` 를 적지 않아 폴더를 통째로 다른 PC 로 옮겨도 됩니다.
- `check` 는 분류마다 학습·검증 상자 수를 세고, 학습 상자 20개 미만이나 검증 상자 없는 분류를 알려 줍니다.
- ultralytics 없이 돕니다 (PyYAML 만 있으면 됨). 학습 명령은 안내서 5절입니다.

### 돌리면 생기는 것

```text
~/yolo/classes/
├── classes.txt          0 1x1_yellow … 8 2x2_green, 9 box_BASIC, 10 box_PREMIUM (12-02 PREMIUM9 기준 11개)
└── label_studio.xml     Label Studio 'Labeling Interface' 에 붙여 넣을 설정
~/yolo/to_label/
└── 2026-11-30__SLOT_VIEW_S1_000_color.png …   <폴더 이름>__<파일 이름>
~/yolo/kitting_dataset/
├── images/train/  images/val/
├── labels/train/  labels/val/      사진과 같은 이름의 .txt (분류 번호, 가운데 x·y, 너비, 높이)
└── data.yaml                        train: images/train, val: images/val, names (path 없음)
```

`check` 는 분류마다 상자 수를 세고 모자란 분류를 적습니다(가짜 자료 예).

```text
train: 사진 7장 (상자 없는 배경 1장, 라벨 없는 사진 0장), 상자 12개
val: 사진 2장 (상자 없는 배경 0장, 라벨 없는 사진 0장), 상자 4개
  번호  분류              train   val
   0  1x1_yellow          4     0  학습 상자 20개 미만  검증 상자 없음
   2  box_BASIC           6     2  학습 상자 20개 미만
검사 통과
```

## 6. 깊이 치우침과 CT-6 (매뉴얼 3.4, 4.8, 11-29)

```bash
# 3.4: 보드를 작업대에 평평하게 두고 0.3, 0.4, 0.5 m 에서 정면으로 한 장씩
python3 frame_capture.py grab --out frames/depth_1130 --label DEPTH --vision-yaml <작업공간>/src/kitting_bringup/config/vision.yaml
python3 depth_offset.py report frames/depth_1130 --label DEPTH --vision-yaml <작업공간>/src/kitting_bringup/config/vision.yaml
# 4.8 CT-6: depth_offset_mm 을 넣은 vision.yaml 로 kitting_vision 을 켜고, 기준 마커가 보이는 자세 두세 곳에서
python3 frame_capture.py grab --out frames/depth_1130 --label CT6 --vision-yaml <작업공간>/src/kitting_bringup/config/vision.yaml
python3 depth_offset.py ct6 frames/depth_1130 --label CT6 --cell-yaml <작업공간>/src/kitting_bringup/config/cell.yaml --vision-yaml <작업공간>/src/kitting_bringup/config/vision.yaml
```

- report 는 장마다 보드 자세(solvePnP)로 보드 평면을 구하고, 보드 영역 픽셀마다 '깊이 − 그 픽셀 광선이 평면에 닿는 거리'의 중앙값을 냅니다. 보드가 조금 기울어도 맞습니다. 제안 값은 장별 중앙값의 평균이고, 장끼리 2 mm 넘게 다르면 값을 내지 않고 On-Chip 보정을 권합니다(끝 코드 2). 거리에 따른 변화(mm/m)도 보여 줍니다.
- 왜곡 계수는 `--dist` > `--vision-yaml` 의 `camera.distortion_coefficients` > `--session` 의 `camera.dist` > camera_info(0) 순서로 고릅니다. 합성 시험에서 왜곡이 없는 영상에 0.112/−0.237 을 잘못 주면 1.2~1.8 mm 틀렸습니다. 실물에서는 왜곡 값 묶음(vision_distortion_1129)을 넣은 vision.yaml 을 주거나, `--dist 0.11204,-0.23668,0,0,0` 으로 줍니다.
- 실제 거리는 보드 인쇄 크기에 비례합니다(1 % 크면 0.4 m 에서 4 mm). session.yaml 의 실측 `board.square_mm` 를 쓰거나 `--square-mm` 로 줍니다.
- ct6 은 마커 ID 0 안쪽 60 % 깊이 픽셀을 3차원 점으로 바꾸고, 찍을 때의 `depth_offset_mm`(frames.yaml, 또는 `--offset`)을 뺀 뒤 `base_link` 로 옮겨 z 중앙값을 냅니다. cell.yaml `ref_marker.xyz_m` 의 z(11-29 −35.4 mm)와 모든 장이 2 mm 안이면 합격입니다. kitting_vision 을 켜지 않고 찍어 TF 가 없으면 `--hand-eye hand_eye.yaml` 을 주고, grab 은 `--wrist-frame flange` 로 찍어야 합니다.
- 이 스크립트는 vision.yaml, cell.yaml 을 고치지 않습니다. 값은 사람이 넣습니다.

### 돌리면 생기는 것

파일은 만들지 않고 화면에만 씁니다. report 의 마지막 줄을 확인한 뒤 `vision.yaml` 의 `camera.depth_offset_mm` 에 [이력] 줄과 함께 넣습니다.

```text
  묶음                        거리 m     기울기°    모서리     재투영     깊이 비율      깊이−실제 mm   IQR mm
  DEPTH_000                0.299      3.6     24    0.14      100%         +3.03     1.40
  DEPTH_001                0.400      3.7     24    0.18      100%         +2.99     1.43
  DEPTH_002                0.500      3.8     24    0.19      100%         +3.07     1.41
[Depth] 장별 차이 범위(최대 − 최소): 0.08 mm (기준 2.0 mm 이하)
[Depth] 제안 값: camera.depth_offset_mm: 3.0
        #! [이력] MM-DD 이름 0.0 -> 3.0 (3.4 깊이 치우침, 3장, 거리별 차이 0.1 mm)
```

ct6 은 모든 장이 2 mm 안이면 합격입니다. 치우침을 넣지 않고 돌리면 같은 쪽으로 어긋나 불합격이 납니다.

```text
[CT-6] 2장, 평균 차이 +0.00 mm, 가장 큰 차이 0.00 mm (기준 2.0 mm) → 합격
[CT-6] 2장, 평균 차이 -3.00 mm, 가장 큰 차이 3.00 mm (기준 2.0 mm) → 불합격   (치우침을 안 뺀 경우)
```

## 시험한 것과 아직 안 한 것

- **시험함:** 합성 보드 사진 20장으로 계산 전체를 돌렸습니다. 정답과의 차이는 0.14~0.33 mm, 0.03~0.06°였습니다(OpenCV 5.1과 4.5).
- **시험함:** ROS 메시지를 흉내 낸 환경에서 촬영 스크립트로 20장을 찍고, 한 장을 지우고, 계산까지 이어지는 것을 확인했습니다.
- **시험함:** hsv_check의 mark 키 동작, grab 저장, report의 판정, 범위 제안, 배경 경고를 합성 사진으로 확인했습니다.
- **시험함:** 오일러 순서를 틀리게 넣으면 CT-3이 수백 mm로 크게 불합격합니다. 그래서 순서가 틀리면 바로 드러납니다.
- **시험함(11-24):** aruco_print.py의 프리셋 3개, 매뉴얼 0.6 명령, ID 범위·확장자 오류, A4 한 장 넘침을 OpenCV 4.5.5와 5.1에서 확인했습니다. 저장 뒤 확인에서 한 변은 정해진 값보다 약 0.1 mm 작게 나옵니다(모서리 점 사이를 재기 때문).
- **시험함(11-24):** marker_compare.py selftest(0.30/0.35/0.40 m 합성 사진 20장씩)가 두 OpenCV 판에서 통과하고, ROS 메시지를 흉내 낸 환경에서 grab이 20장과 camera_info를 저장했습니다. 합성 사진의 잡음은 실물보다 작으므로 selftest의 오차 값은 실물 예상치가 아닙니다.
- **시험함(11-25):** rt13_urdf_check.py selftest가 FR5 공칭 DH로 만든 URDF에서 위치 0 mm, 'xyz' 0°로 맞고, 11/25 2차 기록 5자세에서 'xyz' 0.004° 이하, 'XYZ' 4.5~62.7°, 위치 0.87~1.15 mm가 나옵니다. 실물 URDF(fairino5_v6.urdf)로는 아직 돌려 보지 않았습니다.
- **고침(11-26):** hsv_check, marker_compare, hand_eye_capture가 컬러 영상을 RELIABLE로 받게 바꿨습니다. D435 드라이버는 영상을 RELIABLE로 보내는데, 전에는 best effort(sensor_data)로 받아서 VirtualBox VM에서 한 장 약 2.7 MB인 영상이 한 장도 들어오지 않았습니다(`ros2 topic hz`가 아무것도 안 찍던 것과 같은 까닭). camera_info는 작아서 그대로 둡니다.
- **시험함(11-29):** frame_capture.py selftest(rgb8 줄 끝 채움, 깊이 중앙값과 빈 픽셀, 32FC1, 이름 매기기와 지우기, 이어 저장, 다시 읽기, check)가 Python 3.10, OpenCV 4.5.4, numpy 1.21.5 에서 통과합니다. ROS 메시지를 흉내 낸 환경에서 `grab --no-gui` 로 3묶음을 찍고 1묶음을 지운 뒤 check 와 `to_frame_bundle()`(kitting_vision geometry)까지 이어지는 것을 확인했습니다. 화면 모드(cv2 창)는 화면이 없는 곳이라 그리기 함수만 확인했습니다.
- **더함(11-29):** hand_eye_capture.py `--auto [초]`. 혼자 찍을 때, 로봇을 옮기고 손을 떼면 READY가 1.5 s(기본) 이어질 때 저절로 찍습니다. 이미 찍은 자세와 30 mm 미만이면서 5° 미만이면 찍지 않고(`--auto-move-mm`, `--auto-rot-deg`), 찍히면 테두리가 1초 흰색, 오른쪽 아래 큰 글씨 장수(n/20)가 오릅니다. 로봇은 움직이지 않습니다. 흉내 낸 ROS 환경(OpenCV 5.1)에서 같은 자세 1장, 50 mm 옮긴 뒤 1장, 같은 자리 중복 없음을 확인했습니다. 11-26 판은 프로젝트 공유 폴더의 `old/hand_eye_capture_1126.py`(저장소에는 넣지 않음).
- **고침(11-29 19시):** hand_eye_capture.py 영상·자세 신선도 검사. 첫 촬영 18장 중 13, 17번이 사진과 자세가 다른 순간의 것이라 CT-3가 94 mm로 떨어졌습니다(같은 때 드라이버가 'Frames didn't arrive'를 냄). 이제 영상이 0.5 s 안에 들어왔고 촬영 시각이 로봇이 멈춘 뒤이며, 자세 메시지도 0.5 s 안에 들어왔을 때만 찍습니다(화면 'image stale', 'image before stop', 'pose stale'). 흉내 낸 환경에서 영상이 멈춘 동안과 멈추기 전 영상일 때 찍지 않는 것을 확인했습니다. 첫 --auto 판은 프로젝트 공유 폴더의 `old/hand_eye_capture_1129a.py`(저장소에는 넣지 않음).
- **시험함(11-29):** yolo_dataset.py selftest(분류 목록, 모으기, Label Studio 이름 앞 글자, 틀린 라벨 찾기, 나누기, check)가 Python 3.10 에서 통과합니다. 합성 사진 90장으로 split 을 한 뒤 그 data.yaml 로 ultralytics 8.4.220 `yolo11n.pt` 학습(CPU 30 epoch, 7분)이 끝나는 것과, 그 모델을 kitting_vision 그림자 비교에 물려 판정이 그대로인 것까지 확인했습니다.
- **아직 안 함:** 실제 ROS 2, D435, FR5에서는 아직 돌려 보지 않았습니다. 처음 켤 때 토픽 이름, 영상 형식, 손목 끝 링크 이름이 맞는지부터 봅니다.
- **시험함(11-29 22시):** depth_offset.py selftest(합성 보드 0.3/0.4/0.5 m 에 치우침 3 mm·잡음 1 mm, 합성 기준 마커 2장)가 OpenCV 4.5.5, 5.1.0 에서 통과합니다. report 3.0 mm 제안(장별 3.03, 2.99, 3.07), ct6 은 치우침을 빼면 0.00 mm 합격, 안 빼면 −3.00 mm 불합격으로 나옵니다. 실물 D435 에서는 아직 안 돌렸습니다.
