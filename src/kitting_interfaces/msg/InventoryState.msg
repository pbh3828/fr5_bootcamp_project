# ==============================================================================
# InventoryState.msg
# 보관 테이블 전체의 재고 표이다. 재고파악과 집기 때마다 갱신해 발행한다.
#
# [연결] 토픽 /inventory/state. C(kitting_task_manager) 발행 →
#        D(kitting_dashboard, kitting_recorder) 구독.
#        QoS: reliable, transient local, depth 1 (늦게 켠 화면도 마지막 값을 받는다).
# [주의] 바뀐 자리만 고치더라도 slots에는 항상 전체 자리를 싣는다 (D10 7.3).
# [!] 필드 순서와 타입을 바꾸지 않는다. 바꾸려면 D07을 먼저 고치고 4명에게 알린다.
# [근거] D07 4절, 5.1 (11/18 확정), FR-202, FR-206
# ==============================================================================

# 발행 시각과 프레임. stamp는 ROS 시간, frame_id는 base_link
std_msgs/Header header

# 모든 자리의 재고. 자리마다 하나 (S1 ~ S9)
SlotStock[] slots

# true면 재고파악 모드로 모든 자리를 이번에 실제로 잰 값이다.
# 스캔이 끝날 때 한 번만 true로 발행하고, 집기 중 갱신은 false이다
bool full_scan

# 자리 밖(자리 사이, 테이블 위)에 떨어진 블록의 자세. base_link 기준.
# 없으면 빈 배열. 로봇은 치우지 않고 관리자가 치운다 (D10 7.5)
geometry_msgs/Pose[] stray_blocks
