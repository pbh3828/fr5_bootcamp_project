"""사람 감지 정지(person_guard)의 판단 부분. ROS·YOLO 없이 시험할 수 있는 순수 계산이다.

[역할] 프레임마다 "작업 영역(ROI) 안에 기준 신뢰도 이상의 사람이 있나"를 받아,
       감시 중인 작업 상태에서 연속 N 프레임이 이어지면 정지를 한 번 요청하라고 알려 준다.
[주의] 한 번 정지를 요청한 뒤에는 작업 상태가 감시 밖으로 나갔다가(정지 창, 대기 등)
       다시 감시 상태로 들어올 때까지 다시 요청하지 않는다. 해제는 사람이 [정지 해제]로 한다.
[이력] 12-03 박봉현 신규 (문서 밖 추가)
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Iterable, Optional, Sequence, Tuple

Box = Tuple[float, float, float, float]  # x1, y1, x2, y2 (픽셀)


def boxes_in_roi(boxes: Iterable[Tuple[Box, float]], roi_ratio: Sequence[float],
                 width: int, height: int, confidence: float) -> list[Tuple[Box, float]]:
    """ROI(화면 비율 [x1, y1, x2, y2])와 겹치고 신뢰도가 기준 이상인 사람 상자만 돌려준다."""
    rx1, ry1, rx2, ry2 = (float(v) for v in roi_ratio)
    rx1, rx2 = rx1 * width, rx2 * width
    ry1, ry2 = ry1 * height, ry2 * height
    hits = []
    for (x1, y1, x2, y2), conf in boxes:
        if conf < confidence:
            continue
        if x2 <= rx1 or x1 >= rx2 or y2 <= ry1 or y1 >= ry2:
            continue  # ROI 와 겹치지 않음
        hits.append(((x1, y1, x2, y2), conf))
    return hits


@dataclass
class GuardLogic:
    """연속 프레임 판단과 '한 번만 정지 요청'을 맡는다."""

    consecutive_frames: int = 3
    count: int = 0
    tripped: bool = False
    watching: bool = False

    def update(self, watch: bool, person_hit: bool) -> bool:
        """[인자] watch: 지금 감시할 작업 상태인지, person_hit: 이 프레임에 ROI 안 사람이 있는지
        [반환] 지금 정지를 요청해야 하면 True (한 번만)"""
        if not watch:
            # 감시 밖(대기, 정지 창, 보충 등): 세던 것을 버리고, 다음 감시 때 다시 요청할 수 있게 한다
            self.watching = False
            self.count = 0
            self.tripped = False
            return False
        self.watching = True
        if self.tripped:
            return False
        self.count = self.count + 1 if person_hit else 0
        if self.count >= max(1, int(self.consecutive_frames)):
            self.tripped = True
            return True
        return False

    def retry_later(self) -> None:
        """정지 요청이 실패했을 때: 다음 프레임에 다시 요청할 수 있게 한다."""
        self.tripped = False
        self.count = max(0, int(self.consecutive_frames) - 1)


def parse_watch_states(names: Sequence[str], mapping: dict) -> set:
    """['RUNNING', ...] → TaskState 상수 값 집합. 모르는 이름은 무시하지 않고 ValueError."""
    values = set()
    for name in names:
        key = str(name).strip().upper()
        if key not in mapping:
            raise ValueError(f"모르는 작업 상태 이름: {name} (가능: {sorted(mapping)})")
        values.add(mapping[key])
    return values


def roi_ok(roi: Sequence[float]) -> Optional[str]:
    """ROI 값 검사. 문제가 있으면 이유 문자열, 없으면 None."""
    if len(roi) != 4:
        return "roi 는 [x1, y1, x2, y2] 네 값이어야 합니다"
    x1, y1, x2, y2 = (float(v) for v in roi)
    if not (0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0):
        return "roi 는 화면 비율 0 ~ 1 이고 x1 < x2, y1 < y2 여야 합니다"
    return None


def resolve_model_path(value: str, bases: Sequence[str]) -> Tuple[Optional[str], list]:
    """webcam.yaml model_path 를 실제 파일 경로로 바꾼다 (12-03 박봉현).

    [규칙] ~ 나 절대 경로면 그대로 쓴다. 상대 경로(예: models/yolo11n.pt)면 bases 를 앞에서부터
           붙여 보고 처음 있는 파일을 쓴다 (설치 폴더 share/kitting_webcam → 소스 폴더 → 홈 순서).
    [반환] (찾은 경로 또는 None, 시도한 경로 목록)
    """
    path = os.path.expanduser(str(value).strip())
    if os.path.isabs(path):
        return (path if os.path.isfile(path) else None), [path]
    tried = []
    for base in bases:
        if not base:
            continue
        candidate = os.path.join(os.path.expanduser(base), path)
        tried.append(candidate)
        if os.path.isfile(candidate):
            return candidate, tried
    return None, tried
