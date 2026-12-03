# ==============================================================================
# CMakeLists.txt  (kitting_bringup)
# launch 파일, 설정 YAML, 가짜 시나리오 파일을 설치하는 패키지이다. 코드는 없다.
#
# [사용] 저장소 루트에서:  colcon build --packages-select kitting_bringup
#        설정만 고쳤을 때도 다시 빌드해야 설치 폴더(install/)에 반영된다.
#        (colcon build --symlink-install 로 빌드하면 고친 파일이 바로 반영된다)
# [주의] 새 폴더(예: scripts, rviz)를 더하면 아래 install(DIRECTORY ...)에도 더한다.
# [근거] D05 7.1 (kitting_bringup: launch, config/*.yaml, 실행 모드 인자 — 11/18 확정)
# ==============================================================================

cmake_minimum_required(VERSION 3.8)
project(kitting_bringup)

# ament_cmake: ROS 2의 CMake 빌드 도구. 파일을 설치하는 데만 쓴다.
find_package(ament_cmake REQUIRED)

# ---------------- 설치할 폴더 ----------------
# launch         : 실행 파일 (kitting.launch.py)
# config         : 공용 설정 YAML 8개. 모든 파트가 함께 쓴다 (주로 고치는 파트는 각 파일 머리말)
# fake_scenarios : 가짜 노드가 돌려줄 값 (주 담당 C, D06 9.3)
install(
  DIRECTORY launch config fake_scenarios
  DESTINATION share/${PROJECT_NAME}
)

ament_package()
