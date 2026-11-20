"""
==============================================================================
kitting.launch.py
셀 전체를 띄운다. 인자 mode 하나로 실물과 가짜를 바꾼다.

[인자]
  mode        fake | real   (default: fake)
              fake: A·B·W 자리에 가짜 노드가 뜬다. 로봇과 카메라가 필요 없다.
              real: 실물 노드(kitting_vision, kitting_motion, kitting_webcam)가 뜬다.
  config_dir  설정 폴더 (default: 설치된 kitting_bringup/config)
              모든 노드가 config_dir 파라미터로 받아 자기 yaml을 읽는다.

[실행 조합 예] (D06 9.2)
  # C·D 개발: 로봇 없이 전체 흐름
  ros2 launch kitting_bringup kitting.launch.py mode:=fake
  # 실물 시험과 시연
  ros2 launch kitting_bringup kitting.launch.py mode:=real

[띄우는 노드]
  항상         kitting_task_manager(C), kitting_dashboard(D), kitting_recorder(D)
  mode:=fake   fake_vision, fake_motion, fake_webcam (kitting_fake, C)
  mode:=real   kitting_vision(A), kitting_motion(B), kitting_webcam(W)

[!] 같은 역할의 진짜 노드와 가짜 노드를 함께 띄우지 않는다. 같은 이름의 서비스와
    액션을 제공하기 때문이다 (D06 9.3, CONVENTIONS 4절).
[주의] 아래는 실물에서 이름과 인자를 확인해야 해서 아직 넣지 않았다. 담당 파트가 더한다.
    TODO(A): realsense2_camera (토픽 이름 미정, D07 9절 5번)
    TODO(B): ros2_cmd_server (fairino_hardware), move_group (CheckReach 용)
             gripper.yaml의 speed_percent·force_percent를 서버에 넘긴다 (D09 9.2)
    TODO(D): web_video_server (MJPEG :8080)
    TODO(C): motion·scenario·inject_case 인자와 fake_cmd_server (D06 9.2~9.3)
[근거] D05 7.3, D06 9절, FR-705
==============================================================================
"""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution, PythonExpression
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare


def generate_launch_description() -> LaunchDescription:
    """[호출] ros2 launch 가 이 함수를 불러 띄울 것의 목록을 받는다."""
    # LaunchConfiguration: 실행할 때 넘긴 인자 값을 나중에 꺼내 쓰는 자리 표시다.
    mode = LaunchConfiguration("mode")
    config_dir = LaunchConfiguration("config_dir")

    # ---------------- 띄우는 조건 ----------------
    # PythonExpression: 문자열을 이어 붙여 파이썬 식으로 계산한다. 예: 'fake' == 'fake'
    is_fake = IfCondition(PythonExpression(["'", mode, "' == 'fake'"]))
    is_real = IfCondition(PythonExpression(["'", mode, "' == 'real'"]))

    # ---------------- 공통 파라미터 ----------------
    # 모든 노드가 같은 설정 폴더를 읽는다. value_type=str: 값을 항상 문자열로 넘긴다.
    params = [{"config_dir": ParameterValue(config_dir, value_type=str)}]

    def node(package: str, executable: str, condition: IfCondition | None = None) -> Node:
        """노드 하나를 띄우는 줄을 만든다. 노드 이름은 각 노드 코드가 정한 이름을 쓴다."""
        return Node(
            package=package,
            executable=executable,
            output="screen",
            parameters=params,
            condition=condition,
        )

    return LaunchDescription(
        [
            DeclareLaunchArgument(
                "mode",
                default_value="fake",
                choices=["fake", "real"],
                description="fake: 가짜 노드로 로봇 없이 실행 / real: 실물",
            ),
            DeclareLaunchArgument(
                "config_dir",
                default_value=PathJoinSubstitution([FindPackageShare("kitting_bringup"), "config"]),
                description="products·boxes·cell·gripper·vision·webcam·task.yaml 이 있는 폴더",
            ),
            # ---------------- 두 모드 공통 ----------------
            node("kitting_task_manager", "task_manager"),  # C: 작업 흐름
            node("kitting_dashboard", "dashboard"),  # D: 화면 서버
            node("kitting_dashboard", "recorder"),  # D: 기록
            # ---------------- mode:=fake ----------------
            node("kitting_fake", "fake_vision", is_fake),  # A를 대신한다
            node("kitting_fake", "fake_motion", is_fake),  # B를 대신한다
            node("kitting_fake", "fake_webcam", is_fake),  # W를 대신한다
            # ---------------- mode:=real ----------------
            node("kitting_vision", "vision", is_real),  # A
            node("kitting_motion", "motion", is_real),  # B
            node("kitting_webcam", "webcam", is_real),  # W
        ]
    )
