# ==============================================================================
# OrderReport.msg
# 주문 하나의 결과 보고서이다. 주문이 끝날 때 1건 발행한다.
#
# [연결] 토픽 /task/order_report. C(kitting_task_manager) 발행 →
#        D(kitting_recorder) 구독.
#        QoS: reliable, transient local, depth 10 (recorder가 늦게 켜져도 받는다).
#        recorder가 이 한 건을 SQLite에 저장하고 JSON·CSV 보고서로 내보낸다.
# [주의] 같은 order_id를 두 번 받아도 recorder는 한 번만 저장한다 (D06 7.3).
# [!] 상수 숫자와 필드 순서를 바꾸지 않는다. 바꾸려면 D07을 먼저 고치고 4명에게 알린다.
# [근거] D07 5.2 (11/18 확정), D10 8.1, FR-105, FR-601, FR-602
# ==============================================================================

# ---------------- 상수: 주문 결과 (result 값) ----------------
# 모든 구멍을 끝냄. 수동 처리 구멍이 있어도 COMPLETE이다 (제안, D10 8.1)
uint8 COMPLETE=0
# '다음' 버튼으로 건너뛴 구멍이 있음
uint8 PARTIAL=1
# '주문 중단' 버튼으로 끝남
uint8 ABORTED=2
# 06에서 수동 처리 완료 뒤 검사도 불합격인 채 끝남 (제안, D10 8.1)
uint8 FAILED=3

# ---------------- 필드 ----------------
# 주문 번호. 예: ORD-0007
string order_id

# 키트 종류. BASIC 또는 PREMIUM
string box_type

# 주문받은 구멍별 품목. SubmitOrder로 받은 그대로이다
OrderItem[] items

# 주문 결과. 위 상수 중 하나
uint8 result

# '다음' 버튼으로 건너뛴 구멍 번호. 없으면 빈 배열
uint8[] skipped_holes

# '수동 처리 완료' 버튼으로 관리자가 손으로 끼운 구멍 번호. 없으면 빈 배열
uint8[] manual_holes

# SubmitOrder를 받은 시각 (ROS 시간)
builtin_interfaces/Time started_at

# 보고서를 발행하기 직전 시각 (ROS 시간)
builtin_interfaces/Time finished_at

# 시도 기록. 시도가 끝난 순서대로 쌓는다
AttemptRecord[] attempts
