"""
==============================================================================
codes.py
kitting_interfaces(D07)의 상수 가운데 비전이 쓰는 것을 순수 Python으로 옮긴 거울 파일이다.

block_analyzer.py, stock.py, inspector.py 같은 판단 모듈은 rclpy 없이 pytest로
시험해야 한다 (CONVENTIONS 3절, D08 9.1). 그런데 결과 코드와 판정 번호는 빌드된
kitting_interfaces 안에만 있어서, 같은 숫자를 여기에 한 번 더 적어 두고 판단 모듈은
이 파일만 import 한다.

[사용] from kitting_vision.codes import ResultCode, StockLevel, Verdict
[근거] D07 3절(결과 코드), 5.1(SlotStock·HoleInspection 상수), D08 5절
[!] 여기 숫자를 직접 고치지 않는다. 순서는 항상
    1) D07 수정 → 2) kitting_interfaces 의 msg 수정 → 3) 이 파일 수정.
    test/test_codes_sync.py 가 실제 메시지 상수와 같은지 확인한다 (ROS 환경에서만 실행).
[설계서와의 차이] D08 2.2 모듈 표에 없는 파일이다. 순수 모듈이 ROS 없이 시험되도록
    더했다 (제안, kitting_task_manager/codes.py 와 같은 방식).
==============================================================================
"""

# IntEnum: 이름 붙은 정수 묶음. ResultCode.OK == 0 처럼 숫자와 바로 비교할 수 있다.
from enum import IntEnum


# ---------------- 결과 코드 (D07 3절, msg/ResultCode.msg) ----------------
class ResultCode(IntEnum):
    """비전 서비스가 돌려주는 결과 코드. 백의 자리가 처리 분류다 (11/18 확정).

    [주의] 비전이 쓰는 코드만 옮겼다. 105, 108, 109는 C가 판단해 쓰는 코드라 여기에 없다.
    [주의] 보정 점검 실패 코드(제안 211)는 D07에 아직 없어 여기에 넣지 않았다.
           vision.yaml calibration.fail_code 로 둔다 (미정, D08 10절 2번).
    """

    OK = 0
    # 1xx 재시도
    BLOCK_NOT_FOUND = 101  # P3 인식 결과 없음, Depth 비어 있음
    BLOCK_NOT_GRASPABLE = 102  # P4 기울어짐, 손가락 틈 없음
    # 2xx 즉시 정지
    SLOT_STOCK_MISMATCH = 201  # P2 자리에 다른 품목
    BOX_PROBLEM = 204  # T6, Q6 상자 없음·어긋남·종류 틀림
    NODE_TIMEOUT = 206  # S1 카메라 영상이나 TF를 얻지 못함
    # 3xx 보충 대기
    OUT_OF_STOCK = 301  # P1 자리 비어 있음


# ---------------- 재고 단계 (msg/SlotStock.msg 의 LEVEL_*) ----------------
class StockLevel(IntEnum):
    """SlotStock.level 값.

    [주의] A는 OK, EMPTY, UNKNOWN 만 쓴다. WARN 과 CRITICAL 은 C가 products.yaml 의
           warn_at·critical_at 으로 계산한다 (D08 4.4).
    """

    OK = 0
    WARN = 1
    CRITICAL = 2
    EMPTY = 3  # 0개
    UNKNOWN = 4  # 측정 실패, 가려짐, 높이가 블록 높이의 배수와 맞지 않음


# ---------------- 구멍 판정 (msg/HoleInspection.msg 의 VERDICT_*) ----------------
class Verdict(IntEnum):
    """HoleInspection.verdict 값 (D08 5.5)."""

    OK = 0
    WRONG_COLOR = 1  # Q1
    WRONG_SIZE = 2  # Q2
    NOT_SEATED = 3  # Q3
    EMPTY = 4  # Q4
    SKIPPED = 5  # '다음'으로 건너뛴 구멍


#: SlotStock.source 값. 비전의 EstimateStock 응답은 항상 이 값이다 (D08 5.3)
SOURCE_SCAN = "scan"
