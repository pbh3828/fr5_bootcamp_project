# ==============================================================================
# SlotStock.msg
# 보관 자리 하나의 재고(개수, 경고 단계, 블록 상태)이다.
#
# [연결] InventoryState.slots (/inventory/state, C → D),
#        TaskEvent.stock_snapshot (/task/event, C → D),
#        EstimateStock.srv 응답의 slots (/vision/estimate_stock, A → C).
# [주의] A는 count와 LEVEL_EMPTY·LEVEL_UNKNOWN만 정한다. LEVEL_WARN·LEVEL_CRITICAL은
#        C가 products.yaml의 warn_at·critical_at으로 계산한다 (D08 4.4, D10 7.2).
# [!] 상수 숫자와 필드 순서를 바꾸지 않는다. 바꾸려면 D07을 먼저 고치고 4명에게 알린다.
# [근거] D07 5.1 (이름·구조 11/18 확정, 필드 세부는 제안, 펼쳐 두기는 11/24 확정),
#        FR-201 ~ FR-206
# ==============================================================================

# ---------------- 상수: 재고 단계 (level 값) ----------------
# 정상. count가 warn_at보다 많음
uint8 LEVEL_OK=0
# 경고. warn_at 이하 (화면 노랑)
uint8 LEVEL_WARN=1
# 위험. critical_at 이하 (화면 빨강 + 팝업)
uint8 LEVEL_CRITICAL=2
# 0개. 집을 수 없고 보충 대기로 간다
uint8 LEVEL_EMPTY=3
# 측정 실패, 가려짐, 아직 관찰하지 않음
uint8 LEVEL_UNKNOWN=4

# ---------------- 필드 ----------------
# 자리 이름. 범위 S1 ~ S9
string slot_id

# 그 자리에 두는 품목 코드 (products.yaml). 예: 1x1_yellow
string item_code

# 남은 개수. 범위 0 ~ capacity. level이 LEVEL_UNKNOWN이면 믿지 않는다
uint8 count

# 그 자리의 최대 개수 (products.yaml capacity). 1x1·1x2는 4, 2x2는 2
uint8 capacity

# 재고 단계. 위 LEVEL_* 상수 중 하나
uint8 level

# 가장 높은 블록 윗면의 높이. 단위 m, base_link z
float32 top_height

# 보이는 블록의 색·크기가 그 자리 품목과 같은지
bool item_matches

# item_matches가 false일 때 인식한 품목 코드. 같으면 빈 문자열
string detected_item

# 자리 경계를 벗어난 블록의 최대 거리 (펼쳐 두기, 11/24).
# 단위 mm (사람이 읽는 값이라 mm 예외, D07 2절)
float32 offset_mm

# 기운 블록이 있는지. true면 C는 개수를 믿지 않고 LEVEL_UNKNOWN으로 둔다 (D10 7.1)
bool tilted

# 이 값을 잰 시각 (ROS 시간)
builtin_interfaces/Time measured_at

# 값을 얻은 방법. 다음 셋 중 하나이다.
#   scan            재고파악·전체 보기에서 잼
#   pick            집으러 가며 자리를 관찰함
#   pick_minus_one  집은 뒤 이전 개수에서 1을 뺌
string source
