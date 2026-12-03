# ==============================================================================
# OrderItem.msg
# 주문에서 상자 구멍 하나에 넣을 품목을 나타낸다.
#
# [연결] SubmitOrder.srv 요청의 items (/order/submit, D → C),
#        InspectBox.srv 요청의 expected (/vision/inspect_box, C → A),
#        OrderReport.items (/task/order_report, C → D).
# [!] 필드 순서와 타입을 바꾸지 않는다. 바꾸려면 D07을 먼저 고치고 4명에게 알린다.
# [근거] D07 5.1 (11/18 확정), FR-101, FR-102
# ==============================================================================

# 상자의 구멍 번호. 0부터 센다 (boxes.yaml의 hole_index). 9구멍 상자는 0 ~ 8
uint8 hole_index

# 그 구멍에 넣을 품목 코드. 형식은 크기_색 소문자. 예: 1x2_purple
string item_code
