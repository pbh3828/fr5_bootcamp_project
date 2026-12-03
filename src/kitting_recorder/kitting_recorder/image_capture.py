"""
==============================================================================
image_capture.py (실패·검사·구멍 완료 순간의 카메라 영상을 JPEG 로 저장하는 규칙과 도구)

- node.py 가 /task/event 를 받을 때마다 capture_reason() 으로 영상을 남길 순간인지 본다.
- 남길 순간이면 마지막으로 받아 둔 영상을 image_to_bgr() 로 바꾸고 save_jpeg() 로 저장한다.
- 저장한 파일은 SQLite images 표에 한 줄씩 적는다 (database.py save_image).
- ROS 없이 pytest 로 시험할 수 있도록 ROS 를 쓰지 않는다 (12-03 추가).

[연결] 영상 두 가지 (node.py 파라미터로 토픽을 바꿀 수 있다)
       judge  : /vision/debug_image  비전 판정 그림. 서비스 요청 하나에 한 장
                (vision.yaml processing.publish_debug_image: true 일 때만 나온다)
       webcam : /webcam/image_raw    고정 웹캠(C922) 영상. 셀 전체가 보인다
[순서] 남기는 순간과 영상 (CAPTURE_SOURCES)
       fail      : WARN·HALT 이벤트이고 code 가 0 이 아님 (재시도, 정지)    → judge, webcam
       inspect   : INFO "06 검사 ..." (06 품질검사 결과)                     → judge, webcam
       hole_done : INFO "구멍 N 완료", "구멍 N: 손으로 끼운 블록 확인됨"     → webcam
[주의] 재고 경고 이벤트(stock_snapshot 이 있는 것)는 남기지 않는다. 로봇 동작과 상관없다.
       판단은 kitting_task_manager 가 정한 문장(TaskEvent.text)의 앞부분을 본다.
       task_manager 의 문장을 바꾸면 INSPECT_PREFIX, HOLE_DONE_PATTERN 도 같이 바꾼다.
       OpenCV(cv2)가 없으면 OPENCV_READY 가 False 이고 영상 저장만 쉰다 (기록 DB 는 그대로).
[설계서와의 차이]
  * D10 8.4 는 "검사 영상은 BOX_VIEW 에 멈춘 동안 찍힌 것" 이라고만 적었다. 구현은 06 검사 결과
    이벤트를 받는 순간의 마지막 영상을 쓴다 (task_manager 가 결과 이벤트를 낸 뒤 다음 이동을 시작한다).
  * 시연 모드에는 06 검사가 없어서, 구멍마다 hole_done 웹캠 영상을 남긴다.

[이름 풀이]
  BGR / RGB     색 순서. OpenCV 는 파랑·초록·빨강(BGR) 순서를 쓴다
  bgr8 / rgb8   sensor_msgs/Image.encoding 값. 화소 하나가 3 바이트 (8 bit × 3)
  bgra8 / rgba8 투명도(alpha) 1 바이트가 붙은 4 바이트 화소
  mono8         흑백 1 바이트 화소
  step          영상 한 줄의 바이트 수 (sensor_msgs/Image.step). 줄 끝에 빈 바이트가 붙을 수 있다
  np.ndarray    NumPy n차원 배열. 영상은 (H, W, 3) 모양 = (높이, 너비, 색 3개)
  dtype uint8   0 ~ 255 정수 한 바이트
  cv2           OpenCV 파이썬 모듈. imencode 는 영상을 JPEG 바이트로 바꾼다
  KST           한국 표준시 (UTC+9)
==============================================================================
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

import numpy as np

try:  # OpenCV 가 없는 PC 에서도 노드는 뜨게 한다 (영상 저장만 쉰다)
    import cv2

    OPENCV_READY = True
except ImportError:  # pragma: no cover - 시험 PC 에는 cv2 가 있다
    cv2 = None
    OPENCV_READY = False

# ---------------- 남기는 순간 (TaskEvent 로 판단) ----------------
#: 실패 순간 (재시도 경고, 정지)
REASON_FAIL = "fail"
#: 06 품질검사 결과
REASON_INSPECT = "inspect"
#: 구멍 하나를 끝낸 순간 (시연 모드에는 06 검사가 없어서 이 영상이 구멍별 증거가 된다)
REASON_HOLE_DONE = "hole_done"

#: 순간마다 저장할 영상 종류. 판정 그림(judge)은 구멍 완료 때는 남기지 않는다 (같은 그림이 반복된다)
CAPTURE_SOURCES = {
    REASON_FAIL: ("judge", "webcam"),
    REASON_INSPECT: ("judge", "webcam"),
    REASON_HOLE_DONE: ("webcam",),
}

#: 실패로 보는 이벤트 등급 (TaskEvent.level 이름). INFO, CRITICAL(재고)은 뺀다
FAIL_LEVELS = ("WARN", "HALT")
#: 06 검사 결과 문장의 앞부분 (kitting_task_manager node.py _on_inspect_done)
INSPECT_PREFIX = "06 검사"
#: 구멍 완료 문장 (kitting_task_manager node.py _on_hole_done, _on_manual_check_done)
HOLE_DONE_PATTERN = re.compile(r"^구멍 (\d+)(?: 완료|: 손으로 끼운 블록 확인됨)")
#: 문장 속 구멍 번호 ("구멍 3: 빈손으로 집음(P5) ..." 의 3)
HOLE_IN_TEXT = re.compile(r"구멍 (\d+)")
#: 파일 이름에 쓸 수 없는 글자를 _ 로 바꾼다 (report_writer.py 의 SAFE_NAME 과 같은 규칙)
SAFE_NAME = re.compile(r"[^A-Za-z0-9_.-]+")


def capture_reason(level: str, code: int, text: str, has_stock: bool) -> Optional[str]:
    """이 이벤트가 영상을 남길 순간인지 보고, 남길 이유(REASON_*)를 돌려준다. 아니면 None.

    [호출] node.py KittingRecorder._capture_images (/task/event 를 받을 때마다)
    [인자] level: 이벤트 등급 이름 (INFO, WARN, CRITICAL, HALT)
           has_stock: TaskEvent.stock_snapshot 이 비어 있지 않음 (재고 메시지)
    """
    if has_stock:
        return None  # 재고 경고·위험 메시지
    if level in FAIL_LEVELS and code != 0:
        return REASON_FAIL
    if level == "INFO" and text.startswith(INSPECT_PREFIX):
        return REASON_INSPECT
    if level == "INFO" and HOLE_DONE_PATTERN.match(text):
        return REASON_HOLE_DONE
    return None


def hole_from_text(text: str) -> Optional[int]:
    """이벤트 문장에서 구멍 번호를 찾는다. 없으면 None ("06 검사 ..." 처럼 구멍이 여럿인 문장)."""
    found = HOLE_IN_TEXT.search(text)
    return int(found.group(1)) if found else None


def image_to_bgr(encoding: str, height: int, width: int, step: int, data) -> np.ndarray:
    """sensor_msgs/Image 의 내용을 OpenCV 가 쓰는 BGR 영상 (H, W, 3) uint8 로 바꾼다.

    [인자] data: Image.data (bytes, bytearray, array.array 모두 된다)
    [예외] 모르는 encoding 이거나 크기가 맞지 않으면 ValueError
    [주의] 반환값은 새 배열이다. 받아 둔 메시지를 고치지 않는다.
    """
    channels = {"bgr8": 3, "rgb8": 3, "bgra8": 4, "rgba8": 4, "mono8": 1}.get(encoding)
    if channels is None:
        raise ValueError(f"저장할 수 없는 영상 encoding: {encoding}")
    buffer = np.frombuffer(memoryview(data), dtype=np.uint8)
    if step < width * channels or buffer.size < step * height:
        raise ValueError(f"영상 크기가 맞지 않음: {width}x{height}, step {step}, {buffer.size} 바이트")
    # 줄마다 step 바이트를 읽고, 줄 끝의 빈 바이트는 버린다
    rows = buffer[: step * height].reshape(height, step)[:, : width * channels]
    image = rows.reshape(height, width, channels)
    if encoding == "bgr8":
        return image.copy()
    if encoding == "rgb8":
        return image[:, :, ::-1].copy()
    if encoding == "bgra8":
        return image[:, :, :3].copy()
    if encoding == "rgba8":
        return image[:, :, 2::-1].copy()
    return np.repeat(image, 3, axis=2)  # mono8: 같은 값을 세 색에 넣는다


def image_relative_path(
    order_id: str, stamp_kst: str, reason: str, code: int, source: str
) -> str:
    """저장 파일의 data_dir 기준 상대 경로를 만든다.

    [인자] stamp_kst: "2026-12-03 18:20:05" (report_writer.utc_to_kst_text 결과)
    [반환] "images/2026-12-03/ORD-0005_182005_fail_102_webcam.jpg" 처럼.
           주문과 무관한 이벤트(재고파악 중 실패 등)는 주문 번호 대신 SYS 를 쓴다.
    """
    day, clock = stamp_kst[:10], stamp_kst[11:19].replace(":", "")
    name = SAFE_NAME.sub("_", order_id or "SYS")
    return f"images/{day}/{name}_{clock}_{reason}_{int(code)}_{source}.jpg"


def unique_path(path: Path) -> Path:
    """같은 초에 같은 이름이 또 나오면 _2, _3 을 붙인 새 경로를 돌려준다."""
    if not path.exists():
        return path
    number = 2
    while True:
        candidate = path.with_name(f"{path.stem}_{number}{path.suffix}")
        if not candidate.exists():
            return candidate
        number += 1


def save_jpeg(image_bgr: np.ndarray, path: Path, quality: int = 85) -> None:
    """BGR 영상을 JPEG 파일로 저장한다. 폴더가 없으면 만든다.

    [인자] quality: JPEG 품질 1 ~ 100 (default: 85). 높을수록 선명하고 파일이 크다
    [예외] OpenCV 가 없거나 인코딩에 실패하면 RuntimeError
    """
    if not OPENCV_READY:
        raise RuntimeError("OpenCV(cv2)가 없어 영상을 저장할 수 없음")
    ok, encoded = cv2.imencode(".jpg", image_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
    if not ok:
        raise RuntimeError("JPEG 인코딩 실패")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encoded.tobytes())
