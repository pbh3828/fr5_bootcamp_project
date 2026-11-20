"""
==============================================================================
gripper.py
PGEA-100-40 그리퍼의 위치 % 를 간격으로 바꾸고, 간격으로 파지 상태(GripState)를 판정한다.

그리퍼 명령 문자열(ActGripper, MoveGripper, GetGripperCurPosition)은 robot_io.py 가
만들고, 명령을 보내고 완료를 기다리는 순서는 motions.py 의 실행기가 맡는다.
이 파일은 숫자 계산만 한다 (rclpy 없음).

[사용] width_m = percent_to_width(62.5, cfg.gripper.percent_to_m)
       reading = make_reading(62.5, cfg.gripper, expected_width_m=0.025)
       reading.state   # GripStateValue.HOLDING 등
[설정] gripper.yaml: percent_to_mm, expected_width_mm, width_tolerance_mm,
       empty_below_mm, verified
[근거] D09 6절 (6.1 간격 읽기, 6.2 GripState 판정), D07 5.1 GripState,
       D03 V3, 결과 코드 103·104, 사례 P5·P6·T5, 시험 RT-4, RT-14(실물)
[설계서와의 차이]
    1) D09 2.2는 '활성화, 열기·닫기'도 gripper.py 에 적었지만, 명령을 보내는 부분은
       motions.py 의 실행기에 둔다. 명령 문자열은 robot_io.py 한 곳에만 두고(D06 10.1)
       완료 대기는 상태 감시(8.3)와 함께 해야 하기 때문이다.
[미정] TODO(B): [실측 필요] percent_to_mm 대응표와 판정 기준 (RT-14, D13 4절).
       WebApp 그리퍼 등록(PGI-140)을 정한 뒤에 잰다 (D09 6.3, 11절 6번).
==============================================================================
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from kitting_motion.codes import GripStateValue
from kitting_motion.config import GripperCfg


@dataclass(frozen=True)
class GripReading:
    """그리퍼 간격을 한 번 읽은 결과. GripState 메시지의 내용이다 (D07 5.1)."""

    #: 간격 (m). 메시지에는 mm 로 넣는다 (width_mm)
    width_m: float
    #: GripStateValue
    state: int
    #: gripper.yaml verified (확인 시험 V3 통과 여부)
    verified: bool


# ---------------- 위치 % ↔ 간격 (D09 6.1) ----------------
def percent_to_width(percent: float, table: Sequence[tuple[float, float]]) -> float:
    """위치 % 를 대응표로 간격(m)으로 바꾼다. 표의 점 사이는 선형 보간한다.

    [인자] percent: GetGripperCurPosition() 의 위치 (%)
           table: (위치 %, 간격 m) 쌍. % 오름차순 (config.py 가 정렬해 둔다)
    [반환] 간격 (m). 표 범위를 벗어난 값은 양 끝 값으로 자른다
    """
    if percent <= table[0][0]:
        return table[0][1]
    if percent >= table[-1][0]:
        return table[-1][1]
    # zip(a, a[1:]): 이웃한 두 점씩 묶어 구간을 차례로 본다.
    # strict=False: 두 목록의 길이가 달라도 짧은 쪽에 맞춘다 (뒤쪽이 하나 짧다)
    for (p0, w0), (p1, w1) in zip(table, table[1:], strict=False):
        if p0 <= percent <= p1:
            if p1 == p0:
                return w0
            return w0 + (w1 - w0) * (percent - p0) / (p1 - p0)
    return table[-1][1]


def width_to_percent(width_m: float, table: Sequence[tuple[float, float]]) -> float:
    """간격(m)을 위치 % 로 바꾼다. percent_to_width 의 역이다.

    [주의] 대응표의 간격이 % 에 따라 늘어난다고 본다 (0 % = 닫힘, 100 % = 열림).
           표 범위를 벗어난 값은 양 끝 % 로 자른다.
    """
    if width_m <= table[0][1]:
        return table[0][0]
    if width_m >= table[-1][1]:
        return table[-1][0]
    for (p0, w0), (p1, w1) in zip(table, table[1:], strict=False):
        if w0 <= width_m <= w1:
            if w1 == w0:
                return p0
            return p0 + (p1 - p0) * (width_m - w0) / (w1 - w0)
    return table[-1][0]


# ---------------- GripState 판정 (D09 6.2) ----------------
def classify_width(
    width_m: float,
    expected_m: float,
    tolerance_m: float,
    empty_below_m: float,
    verified: bool,
) -> int:
    """간격으로 파지 상태를 판정한다 (기준 수치는 제안).

    [규칙] verified 가 false           → UNKNOWN (판정하지 않고 기록만, D09 6.2)
           간격 ≤ empty_below          → EMPTY   (빈손, 끝까지 닫힘)
           |간격 − expected| ≤ 허용치  → HOLDING (경계값 포함. 25 ± 3 이면 22 ~ 28 mm)
           그 외                       → ABNORMAL (비스듬히 잡음, 두 개 잡음)
    [반환] GripStateValue
    """
    if not verified:
        return GripStateValue.UNKNOWN
    eps = 1e-9  # 부동소수 오차로 경계값(22, 28 mm)이 밖으로 밀리지 않게 한다
    if width_m <= empty_below_m + eps:
        return GripStateValue.EMPTY
    if abs(width_m - expected_m) <= tolerance_m + eps:
        return GripStateValue.HOLDING
    return GripStateValue.ABNORMAL


def make_reading(
    percent: float, cfg: GripperCfg, expected_width_m: float | None = None
) -> GripReading:
    """위치 % 한 값을 GripReading 으로 바꾼다.

    [호출] 실행기가 GetGripperCurPosition() 응답을 받은 직후 (Pick 의 close·lift,
           Place 의 above_target), node.py 의 /motion/get_grip_state 와 1 s 갱신
    [인자] expected_width_m: 액션 Goal 의 expected_width_mm 를 m 로 바꾼 값.
                             None 이거나 0 이하면 gripper.yaml expected_width_mm 을 쓴다
    """
    width_m = percent_to_width(percent, cfg.percent_to_m)
    expected = cfg.expected_width_m
    if expected_width_m is not None and expected_width_m > 0.0:
        expected = expected_width_m
    state = classify_width(
        width_m, expected, cfg.width_tolerance_m, cfg.empty_below_m, cfg.verified
    )
    return GripReading(width_m=width_m, state=state, verified=cfg.verified)


def unknown_reading(cfg: GripperCfg) -> GripReading:
    """간격을 아직 한 번도 읽지 못했을 때의 값 (UNKNOWN, 간격 0)."""
    return GripReading(width_m=0.0, state=GripStateValue.UNKNOWN, verified=cfg.verified)
