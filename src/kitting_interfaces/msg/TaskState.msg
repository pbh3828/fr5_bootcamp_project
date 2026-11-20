# ==============================================================================
# TaskState.msg
# 셀 운영 상태와 지금 진행 중인 주문·단계·구멍을 알린다.
#
# [연결] 토픽 /task/state. C(kitting_task_manager) 발행 →
#        D(kitting_dashboard, kitting_recorder) 구독.
#        QoS: reliable, transient local, depth 1 (늦게 켠 화면도 마지막 상태를 받는다).
# [순서] 상태, phase, 구멍, 시도 번호 중 하나라도 바뀌면 바로 발행하고,
#        바뀜이 없어도 1초마다 다시 발행한다 (D10 2.3, task.yaml state_period_s).
# [주의] 화면은 이 메시지만 보고 상태를 그린다. 다른 파트의 토픽을 직접 읽지 않는다.
# [!] 상수 숫자와 필드 순서를 바꾸지 않는다. 바꾸려면 D07을 먼저 고치고 4명에게 알린다.
# [근거] D07 5.2 (11/18 확정), D06 3절 상태 기계, D02 4절 단계 00 ~ 08
# ==============================================================================

# ---------------- 상수: 셀 상태 (state 값) ----------------
# 주문 대기. 로봇은 HOME에 있다
uint8 IDLE=0
# 자가 점검(phase 0) 또는 주문 처리(phase 1 ~ 8) 중
uint8 RUNNING=1
# 즉시 정지 뒤 관리자 버튼 대기. 로봇은 그 자리에 멈춰 있다
uint8 WAITING_OPERATOR=2
# 보관 자리가 비어 보충 대기
uint8 WAITING_RESTOCK=3
# 재고파악 중. 집기와 놓기는 하지 않는다
uint8 SCANNING_INVENTORY=4
# 주문 완료. 보고서 발행 뒤 자동으로 IDLE로 간다
uint8 DONE=5
# 주문 중단. 보고서 발행 뒤 자동으로 IDLE로 간다
uint8 ABORTED=6

# ---------------- 필드 ----------------
# 발행 시각 (ROS 시간)
std_msgs/Header header

# 셀 상태. 위 상수 중 하나
uint8 state

# 진행 중인 주문 번호. 예: ORD-0007. 주문이 없으면 빈 문자열
string order_id

# 키트 종류. BASIC 또는 PREMIUM. 주문이 없으면 빈 문자열
string box_type

# 지금 단계. 범위 0 ~ 8 (00 자가 점검 ~ 08 기록, D02 4절)
uint8 phase

# 세부 단계 이름. 구멍 작업 중에는 HoleTree 단계 이름을 그대로 쓴다 (D10 3.3).
# 예: observe_slot, pick, reobserve, transit_check, place, post_insert_check
string step

# 지금 작업 중인 구멍 번호. 없으면 -1
int8 current_hole

# 지금 작업 중인 품목 코드. 없으면 빈 문자열
string current_item

# 현재 품목의 시도 번호. 1부터 센다
uint8 attempt

# 품목당 최대 시도 수. task.yaml의 attempts 값 (초기값 3, 세는 법은 미정 D07 9절 2번)
uint8 max_attempts

# 끝낸 구멍 수. 범위 0 ~ total_holes
uint8 done_holes

# 이 주문의 전체 구멍 수. 순서 계획(phase 4)을 통과하면 채운다
uint8 total_holes

# 마지막 결과 코드 (ResultCode.msg의 상수 값)
uint16 last_code

# 화면 표시용 한 줄
string text
