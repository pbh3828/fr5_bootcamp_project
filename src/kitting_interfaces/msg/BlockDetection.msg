# ==============================================================================
# BlockDetection.msg
# 보관 자리 위 0.3 m에서 다시 본 결과이다 (두 단계 보기의 둘째).
#
# [연결] DetectBlock.srv 응답(/vision/detect_block)의 detection 필드.
#        A(kitting_vision)가 채우고 C(kitting_task_manager)가 읽는다.
#        C는 top_pose와 grasp_yaw를 Pick.action Goal에 그대로 넘긴다.
# [주의] 좌표는 모두 base_link 기준, 단위는 m·rad이다 (D07 2절).
# [!] 필드 순서와 타입을 바꾸지 않는다. 바꾸려면 D07을 먼저 고치고 4명에게 알린다.
# [근거] D07 5.1 (이름·구조 11/18 확정, 필드 세부는 제안, 펼쳐 두기는 11/24 확정),
#        FR-301, D02 7절 P1~P4
# ==============================================================================

# 관찰한 자리. 범위 S1 ~ S9. 요청의 slot_id를 그대로 돌려준다
string slot_id

# 그 자리에 있어야 할 품목 코드 (products.yaml). 예: 1x2_purple
string expected_item

# 집을 블록을 찾았는지 (자리 안에 펼쳐 둔 블록 중 하나, 겹친 곳은 위쪽).
# false면 아래 자세·높이 값은 믿지 않는다
bool found

# 색과 윗면 윤곽이 expected_item과 같은지.
# false면 서비스 응답 code는 SLOT_STOCK_MISMATCH(201, P2)이다
bool matches

# 인식한 품목 코드. 모르면 빈 문자열
string detected_item

# 고른 블록 윗면 중심의 자세. base_link 기준, 위치 m
geometry_msgs/Pose top_pose

# 잡을 방향. 블록의 짧은 축 기준. 단위 rad, 범위 -pi/2 ~ +pi/2 (제안, D07 8절 2번).
# 180도 차이 나는 두 방향 중 어느 쪽으로 잡을지는 B가 고른다 (cell.yaml camera_side)
float32 grasp_yaw

# 고른 블록 윗면의 높이. 단위 m, base_link z.
float32 top_height

# 자리 안 블록 수 (집기 전). 위에서 보이는 블록 윗면을 세고, 겹친 곳은 윗면 높이를
# 품목별 블록 높이(1x1·1x2 25 mm, 2x2 50 mm)로 나눠 아래 블록을 더한다
# (11/24 확정 펼쳐 두기, 세는 법은 D08 5.3). 범위 0 ~ capacity
uint8 count_estimate

# 손가락이 들어갈 틈이 있는지 (이웃 블록·고정대와).
# false면 응답 code는 BLOCK_NOT_GRASPABLE(102, P4)이다
bool graspable

# 인식 신뢰도. 범위 0 ~ 1. 기록용이며 판단에는 쓰지 않는다
float32 confidence
