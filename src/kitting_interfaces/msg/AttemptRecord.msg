# ==============================================================================
# AttemptRecord.msg
# 구멍 하나에 대한 시도 한 번의 기록이다.
#
# [연결] OrderReport.attempts (/task/order_report, C → D recorder).
#        C(kitting_task_manager)가 시도 하나가 끝날 때마다 쌓고, 주문이 끝날 때
#        OrderReport에 실어 보낸다. recorder가 SQLite attempts 표에 저장한다.
# [주의] 04 순서 계획 실패처럼 구멍에 속하지 않는 일은 여기 넣지 않고 TaskEvent로만
#        남긴다 (D10 8.1).
# [!] 필드 순서와 타입을 바꾸지 않는다. 바꾸려면 D07을 먼저 고치고 4명에게 알린다.
# [근거] D07 5.2 (11/18 확정), D10 8.1, FR-105, FR-602
# ==============================================================================

# 시도가 끝난 시각 (ROS 시간)
builtin_interfaces/Time stamp

# 구멍 번호. 0부터 센다. 상자 꺼내기(box_pick)는 -1 (제안)
int8 hole_index

# 품목 코드. 예: 1x2_purple
string item_code

# 시도 번호. 1부터 센다. 06 품질검사 기록에서는 검사 횟수(kit_inspections)를 쓴다
uint8 attempt

# 단계. 다음 여섯 중 하나이다 (HoleTree 단계에서 바꾸는 표는 D10 8.1).
#   box_pick (상자 꺼내기, hole_index -1, 제안), detect, pick, transit_check, place, inspect
string stage

# 결과 코드 (ResultCode.msg의 상수 값). 성공한 시도는 0
uint16 code

# 예외 사례 번호. 예: P5 (D02 7절). 없으면 빈 문자열
string case_id

# 이 시도 뒤 관리자가 누른 버튼. 없으면 빈 문자열.
#   RETRY, NEXT, ABORT, MANUAL_DONE 중 하나
string operator_action
