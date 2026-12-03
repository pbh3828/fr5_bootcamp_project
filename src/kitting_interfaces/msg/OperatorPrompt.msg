# ==============================================================================
# OperatorPrompt.msg
# 관리자 버튼 창의 내용이다. 셀이 멈췄을 때 누를 수 있는 버튼을 알린다.
#
# [연결] 토픽 /task/prompt. C(kitting_task_manager) 발행 → D(kitting_dashboard) 구독.
#        QoS: reliable, transient local, depth 1.
#        관리자가 누른 버튼은 OperatorCommand.srv(/operator/command)로 돌아온다.
# [순서] 버튼 창은 한 번에 하나만 연다. 버튼을 처리하면 active = false로 닫는 메시지를
#        발행하고, 다음 창은 새 prompt_id를 받는다 (D10 6.1).
# [주의] 한 창의 버튼은 최대 4개다. 실패 창에는 RETRY, NEXT, MANUAL_DONE, ABORT가 함께 들어간다
#        (11/23 확정, NFR-10). 화면 이름은 OperatorCommand.srv 주석을 따른다.
# [!] 필드 순서와 타입을 바꾸지 않는다. 바꾸려면 D07을 먼저 고치고 4명에게 알린다.
# [근거] D07 5.2 (11/18 확정, RESET은 11/19 확정), D02 8절, FR-502, FR-503
# ==============================================================================

# 발행 시각 (ROS 시간)
std_msgs/Header header

# 창이 열려 있는지. false면 화면은 버튼 창을 닫는다
bool active

# 창 번호. 버튼 응답(OperatorCommand)에 그대로 돌려준다 (중복 클릭 방지).
# 예: ORD-0007-P2 (주문 안의 창), SYS-0001 (주문 밖의 창) (형식은 제안, D10 6.1)
string prompt_id

# 멈춘 원인의 결과 코드 (ResultCode.msg의 상수 값)
uint16 code

# 멈춘 원인의 예외 사례 번호. 예: T3 (D02 7절). 없으면 빈 문자열
string case_id

# 창에 보일 문장. 구멍·품목·단계, 원인, 관리자가 할 일을 적는다 (D11 6.3)
string text

# 지금 누를 수 있는 버튼. OperatorCommand.srv의 문자열 상수 중에서 고른다.
#   RETRY, NEXT, ABORT, MANUAL_DONE, RESTOCK_DONE, RESET
# 비어 있으면 로봇 오류가 풀리기를 기다리는 중이다 (D10 6.1)
string[] allowed

# true면 화면에서 '작업 영역에 사람 없음'을 체크해야 버튼이 눌린다.
# RESET 하나만 있는 창(화면 E-STOP 뒤)은 로봇이 움직이지 않으므로 false이다 (제안)
bool need_area_clear_check
