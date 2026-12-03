# kitting_recorder

`/task/order_report`, `/task/event`, `/inventory/state`를 구독해 작업 이력을 저장한다.
다른 노드는 SQLite에 직접 쓰지 않는다.

## 저장 위치

기본값은 `~/kitting_data`이며 recorder가 시작될 때 자동으로 만든다.

```text
~/kitting_data/
├── kitting.db
├── reports/YYYY-MM-DD/ORDER_ID.json
├── reports/YYYY-MM-DD/ORDER_ID.csv
└── images/YYYY-MM-DD/ORDER_ID_시분초_순간_코드_영상.jpg
```

SQLite 시각은 UTC ISO 8601이고 JSON·CSV 보고서 시각은 한국 시간이다.

## SQLite 표

| 표 | 한 줄의 뜻 |
|---|---|
| `orders` | 주문 하나 (결과, 시작·끝 시각, 시도 수) |
| `order_holes` | 주문의 구멍 하나 (품목, 최종 상태, 마지막 검사 코드) |
| `attempts` | 시도 하나 (단계, 결과 코드, 예외 사례, 관리자 버튼) |
| `events` | `/task/event` 한 건 |
| `inventory_log` | 재고 측정 한 줄 (자리별) |
| `images` | 저장한 영상 한 장 (12-03 추가) |

## 구멍 상태 (`order_holes.status`)

`hole_status.py`가 위에서부터 처음 맞는 것으로 정한다.

1. 건너뛴 구멍: `SKIPPED`
2. 관리자가 손으로 끼운 구멍: `MANUAL`
3. 검사 기록(`stage inspect`)이 있으면 마지막 검사 코드가 0일 때 `DONE`, 아니면 `FAILED`
4. 검사 기록이 없고 마지막 시도가 놓기(`stage place`) 성공이면 `DONE`. 시연 모드는 06 품질검사 없이 놓기로 끝나기 때문이다.
5. 나머지는 `FAILED` (주문 중단으로 시작하지 못한 구멍 포함)

## 영상 저장 (12-03 추가)

`/task/event`를 받을 때 아래 순간이면 마지막으로 받은 영상을 `images/날짜/`에 JPEG로 저장하고 `images` 표에 적는다.
주문 보고서 JSON의 `images` 목록에도 들어간다.

| 순간 | 판단 (`TaskEvent`) | 저장하는 영상 |
|---|---|---|
| 실패 | WARN·HALT 이고 code가 0이 아님 | 판정 그림, 웹캠 |
| 06 검사 | INFO 문장이 "06 검사"로 시작 | 판정 그림, 웹캠 |
| 구멍 완료 | INFO "구멍 N 완료", "구멍 N: 손으로 끼운 블록 확인됨" | 웹캠 |

- 판정 그림: `/vision/debug_image` (vision.yaml `publish_debug_image: true`일 때만 나온다). 10초보다 오래된 그림은 저장하지 않는다.
- 웹캠: `/webcam/image_raw`. 2초보다 오래된 영상은 끊긴 것으로 보고 저장하지 않는다.
- 파일 이름: `<주문 번호>_<시분초>_<순간>_<코드>_<영상>.jpg` (예: `ORD-0005_182005_fail_102_webcam.jpg`). 주문과 무관한 이벤트는 주문 번호 대신 `SYS`.
- OpenCV(`cv2`)가 없으면 영상 저장만 쉬고 기록 DB와 보고서는 그대로 남긴다.

| 파라미터 | 기본값 | 뜻 |
|---|---|---|
| `save_images` | `true` | 영상 저장 여부 |
| `judge_image_topic` | `/vision/debug_image` | 판정 그림 토픽 |
| `webcam_image_topic` | `/webcam/image_raw` | 웹캠 토픽 |
| `judge_image_max_age_s` | `10.0` | 판정 그림을 쓸 수 있는 최대 나이 (초) |
| `webcam_image_max_age_s` | `2.0` | 웹캠 영상을 쓸 수 있는 최대 나이 (초) |
| `jpeg_quality` | `85` | JPEG 품질 (1 ~ 100) |

## 기록 보기

대시보드 record 페이지(`http://127.0.0.1:8000/record.html`)가 이 DB를 읽어 주문 목록, 구멍별 결과, 시도 기록, 저장한 영상을 보여 준다.

## 실행

```bash
colcon build --symlink-install --packages-select kitting_interfaces kitting_recorder
source install/setup.bash
ros2 launch kitting_recorder recorder.launch.py
```

저장 위치를 바꾸려면 다음처럼 실행한다.

```bash
ros2 launch kitting_recorder recorder.launch.py data_dir:=/원하는/경로
```

