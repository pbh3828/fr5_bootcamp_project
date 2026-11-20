# ==============================================================================
# CMakeLists.txt  (kitting_bringup)
# launch 파일과 공용 설정 YAML을 설치하는 패키지이다. 코드는 없다. 담당: 공동
#
# [주의] 새 폴더(예: fake_scenarios, scripts)를 더하면 install(DIRECTORY ...)에도 더한다.
# [근거] D05 7.1
# ==============================================================================

cmake_minimum_required(VERSION 3.8)
project(kitting_bringup)

# ament_cmake: ROS 2의 CMake 빌드 도구. 파일을 설치하는 데만 쓴다.
find_package(ament_cmake REQUIRED)

# launch: 실행 파일, config: 공용 설정 YAML (파일마다 관리 파트가 있다)
install(
  DIRECTORY launch config
  DESTINATION share/${PROJECT_NAME}
)

ament_package()
