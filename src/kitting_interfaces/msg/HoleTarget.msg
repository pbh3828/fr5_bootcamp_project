# ==============================================================================
# HoleTarget.msg
# 상자 구멍 하나의 위치와 점유 상태이다.
#
# [연결] LocateBox.srv 응답의 holes (/vision/locate_box).
#        A(kitting_vision)가 채우고 C(kitting_task_manager)가 읽는다.
#        C는 pose와 yaw를 Place.action Goal과 CheckReach.srv 요청에 넘긴다.
# [주의] 좌표는 base_link 기준, 단위는 m·rad이다 (D07 2절).
# [!] 필드 순서와 타입을 바꾸지 않는다. 바꾸려면 D07을 먼저 고치고 4명에게 알린다.
# [근거] D07 5.1 (이름·구조 11/18 확정, 필드 세부는 제안), FR-308, D12 6.3
# ==============================================================================

# 구멍 번호. 0부터 센다 (boxes.yaml의 hole_index)
uint8 hole_index

# 구멍 크기. 다음 셋 중 하나이다.
#   1x1  25 x 25 mm
#   1x2  25 x 50 mm
#   2x2  50 x 50 mm (손잡이 블록)
string hole_size

# 구멍 중심의 자세 (높이는 가이드 벽 윗면). base_link 기준, 위치 m
geometry_msgs/Pose pose

# 구멍의 긴 축 방향. 단위 rad. 1x1은 0
float32 yaw

# 이미 블록이 들어 있는지. 주문한 구멍이 차 있으면 T6(204 BOX_PROBLEM)로 정지한다
bool occupied
