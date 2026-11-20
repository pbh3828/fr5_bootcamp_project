# ==============================================================================
# GripState.msg
# 그리퍼 손가락 간격으로 본 파지 상태이다.
#
# [연결] RobotStatus.grip (/robot/status, B → C·D),
#        GetGripState.srv 응답의 grip (/motion/get_grip_state, B → C),
#        Pick.action 결과의 grip, Place.action 결과의 grip_above_target (B → C).
# [주의] verified가 false인 동안 C는 간격을 기록만 하고 판정에 쓰지 않는다.
#        그때는 자리 재관찰, 끼운 직후 확인, 웹캠(이송 확인을 켰을 때)으로 판단한다.
# [!] 상수 숫자와 필드 순서를 바꾸지 않는다. 바꾸려면 D07을 먼저 고치고 4명에게 알린다.
# [근거] D07 5.1 (11/18 확정), FR-303, FR-304, 확인 시험 V3 (D07 9절 8번)
# ==============================================================================

# ---------------- 상수: 파지 상태 (state 값) ----------------
# 블록을 잡고 있음. 간격이 약 25 mm 안팎 (허용치는 gripper.yaml)
uint8 HOLDING=0
# 빈손. 빈손 기준(gripper.yaml empty_below_mm) 이하로 끝까지 닫힘
uint8 EMPTY=1
# 예상 폭 밖. 비스듬히 잡았거나 두 개를 잡음
uint8 ABNORMAL=2
# 간격 값을 믿을 수 없음. verified가 false일 때 이 값을 쓴다
uint8 UNKNOWN=3

# ---------------- 필드 ----------------
# 손가락 사이 간격. 단위 mm (사람이 읽는 값이라 mm 예외, D07 2절). 범위 0 ~ 40
float32 width_mm

# 파지 상태. 위 상수 중 하나
uint8 state

# 그리퍼 위치값이 실제 간격을 준다는 확인 시험 V3을 통과했는지 (gripper.yaml verified).
# 통과 전에는 false이다
bool verified
