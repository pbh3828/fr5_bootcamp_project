# ==============================================================================
# CMakeLists.txt  (kitting_interfaces)
# 셀의 모든 노드가 함께 쓰는 msg·srv·action 정의를 빌드하는 패키지이다.
#
# [사용] 워크스페이스 루트에서:  colcon build --packages-select kitting_interfaces
#        빌드 뒤 확인:            ros2 interface list | grep kitting_interfaces
# [주의] 파일을 더하거나 이름을 바꾸면 아래 목록도 함께 고친다. 목록에 없는 파일은
#        빌드되지 않는다.
# [!] 인터페이스를 바꾸는 변경은 D07을 먼저 고치고 4명 모두에게 알린다
#     (COMMIT_RULES 2절, D06 10.1).
# [근거] D05 7.1 (ament_cmake, 11/18 확정), D07 (msg 14 · srv 11 · action 3)
# ==============================================================================

cmake_minimum_required(VERSION 3.8)
project(kitting_interfaces)

# ---------------- 의존 패키지 ----------------
# ament_cmake: ROS 2의 CMake 빌드 도구
find_package(ament_cmake REQUIRED)
# rosidl_default_generators: msg·srv·action에서 C++·Python 코드를 만든다
find_package(rosidl_default_generators REQUIRED)
# builtin_interfaces: 시각 타입 Time (SlotStock.measured_at, AttemptRecord.stamp 등)
find_package(builtin_interfaces REQUIRED)
# std_msgs: Header (TaskState, TaskEvent, OperatorPrompt, InventoryState, RobotStatus)
find_package(std_msgs REQUIRED)
# geometry_msgs: Pose (블록·구멍·상자 자세, 모두 base_link 기준)
find_package(geometry_msgs REQUIRED)
# action_msgs: 액션(GoPose, Pick, Place)의 Goal 상태와 취소에 필요하다
find_package(action_msgs REQUIRED)

# ---------------- 메시지 14개 (D07 3절, 5절) ----------------
set(msg_files
  "msg/ResultCode.msg"       # 결과 코드 숫자 (D07 3절)
  "msg/BlockDetection.msg"   # 자리 맨 위 블록 인식 결과 (A → C)
  "msg/SlotStock.msg"        # 자리 하나의 재고
  "msg/InventoryState.msg"   # /inventory/state (C → D)
  "msg/OrderItem.msg"        # 구멍 하나에 넣을 품목
  "msg/HoleTarget.msg"       # 상자 구멍 위치 (A → C)
  "msg/HoleInspection.msg"   # 구멍 검사 결과 (A → C)
  "msg/GripState.msg"        # 그리퍼 파지 상태 (B → C)
  "msg/TaskState.msg"        # /task/state (C → D)
  "msg/TaskEvent.msg"        # /task/event (C → D)
  "msg/OperatorPrompt.msg"   # /task/prompt (C → D)
  "msg/AttemptRecord.msg"    # 시도 한 번의 기록
  "msg/OrderReport.msg"      # /task/order_report (C → D)
  "msg/RobotStatus.msg"      # /robot/status (B → C, D)
)

# ---------------- 서비스 11개 (D07 6절) ----------------
set(srv_files
  "srv/CheckCalibration.srv"      # /vision/check_calibration (A → C)
  "srv/DetectBlock.srv"           # /vision/detect_block (A → C)
  "srv/EstimateStock.srv"         # /vision/estimate_stock (A → C)
  "srv/LocateBox.srv"             # /vision/locate_box (A → C)
  "srv/InspectBox.srv"            # /vision/inspect_box (A → C)
  "srv/CheckHeldBlock.srv"        # /webcam/check_held_block (W → C)
  "srv/CheckReach.srv"            # /motion/check_reach (B → C)
  "srv/GetGripState.srv"          # /motion/get_grip_state (B → C)
  "srv/SubmitOrder.srv"           # /order/submit (C → D)
  "srv/OperatorCommand.srv"       # /operator/command (C → D)
  "srv/RequestInventoryScan.srv"  # /inventory/request_scan (C → D)
)

# ---------------- 액션 3개 (D07 7절) ----------------
set(action_files
  "action/GoPose.action"  # /motion/go_pose (B → C)
  "action/Pick.action"    # /motion/pick (B → C)
  "action/Place.action"   # /motion/place (B → C)
)

# ---------------- 코드 생성 ----------------
# DEPENDENCIES에는 위 정의 안에서 타입을 가져다 쓰는 패키지를 적는다.
rosidl_generate_interfaces(${PROJECT_NAME}
  ${msg_files}
  ${srv_files}
  ${action_files}
  DEPENDENCIES builtin_interfaces std_msgs geometry_msgs action_msgs
)

# 이 패키지를 쓰는 쪽이 실행할 때 필요한 런타임을 함께 내보낸다.
ament_export_dependencies(rosidl_default_runtime)

ament_package()
