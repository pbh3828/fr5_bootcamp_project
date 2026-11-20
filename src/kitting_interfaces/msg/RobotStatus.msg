# ==============================================================================
# RobotStatus.msg
# 로봇과 그리퍼의 현재 상태이다.
#
# [연결] 토픽 /robot/status, 10 Hz. B(kitting_motion) 발행 →
#        C(kitting_task_manager), D(kitting_dashboard) 구독.
#        발행자는 실물과 가짜 모두 B 하나이다 (D07 2절).
# [주의] connected가 false인 동안 나머지 필드는 마지막 값 그대로이므로,
#        C와 D는 connected를 먼저 본다 (D09 8.1).
# [주의] connected가 1초 넘게 false이면 C는 진행 중인 동작을 멈추고 HALT 이벤트를
#        낸다 (제안, D07 9절 6번).
# [!] 필드 순서와 타입을 바꾸지 않는다. 바꾸려면 D07을 먼저 고치고 4명에게 알린다.
# [근거] D07 5.3 (11/18 확정, soft_estop은 11/19 확정), D06 8절 5번
# ==============================================================================

# 발행 시각 (ROS 시간)
std_msgs/Header header

# Command Server의 /nonrt_state_data를 받고 있는지
bool connected

# 제어기의 물리 비상정지가 눌렸는지. 풀리기 전에는 C가 버튼을 받지 않는다
bool estop

# 화면 E-STOP으로 잠긴 상태인지. 물리 비상정지(estop)와 다르다.
# true가 되면 C는 WAITING_OPERATOR로 가고 버튼 창에 RESET만 둔다 (D06 전이 16)
bool soft_estop

# 로봇 오류가 있는지. main_error·sub_error 중 0이 아닌 것이 있으면 true
bool fault

# 제어기의 주 오류 코드. 0이면 오류 없음
uint16 main_error

# 제어기의 부 오류 코드. 0이면 오류 없음
uint16 sub_error

# 마지막 이동 명령이 끝났는지
bool motion_done

# 그리퍼 간격으로 본 파지 상태
GripState grip
