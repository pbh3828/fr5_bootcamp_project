# ==============================================================================
# HoleInspection.msg
# 상자 구멍 하나를 검사한 결과이다.
#
# [연결] InspectBox.srv 응답의 holes (/vision/inspect_box).
#        A(kitting_vision)가 채우고 C(kitting_task_manager)가 읽는다.
#        끼운 직후 확인(그 구멍 하나)과 06 품질검사(전체)에서 쓴다.
# [주의] A는 verdict만 돌려준다. 결과 코드(107, 108, 109, 203)는 C가 verdict와
#        구멍 상태를 보고 정한다 (D10 5.2).
# [!] 상수 숫자와 필드 순서를 바꾸지 않는다. 바꾸려면 D07을 먼저 고치고 4명에게 알린다.
# [근거] D07 5.1 (이름·구조 11/18 확정, 필드 세부는 제안), FR-401 ~ FR-404, D02 7절 Q1~Q4
# ==============================================================================

# ---------------- 상수: 판정 (verdict 값) ----------------
# 합격. 주문한 품목이 제대로 끼워져 있음
uint8 VERDICT_OK=0
# Q1: 다른 색
uint8 VERDICT_WRONG_COLOR=1
# Q2: 다른 크기. 윗면 윤곽으로 판정한다 (2x2는 손잡이와 둘레의 바탕으로 확인)
uint8 VERDICT_WRONG_SIZE=2
# Q3: 덜 끼워짐
uint8 VERDICT_NOT_SEATED=3
# Q4: 빈 구멍
uint8 VERDICT_EMPTY=4
# '다음' 버튼으로 건너뛴 구멍. 검사에서 제외한다
uint8 VERDICT_SKIPPED=5

# ---------------- 필드 ----------------
# 구멍 번호. 0부터 센다
uint8 hole_index

# 주문한 품목 코드 (요청의 expected에서 온 값)
string expected_item

# 인식한 품목 코드. 비었거나 모르면 빈 문자열
string detected_item

# 판정. 위 VERDICT_* 상수 중 하나
uint8 verdict

# 구멍에 든 블록 윗면의 높이. 단위 m, base_link z.
# A가 boxes.yaml의 seated_top_by_size_mm과 비교해 VERDICT_NOT_SEATED를 가린다
float32 top_height
