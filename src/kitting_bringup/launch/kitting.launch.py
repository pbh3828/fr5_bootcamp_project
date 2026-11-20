"""
==============================================================================
kitting.launch.py
셀 전체를 띄운다. 인자 mode 하나로 실물과 가짜를 바꾼다.

[인자]
  mode   fake | real   (default: fake)
         fake: A·B·W 자리에 가짜 노드가 뜬다. 로봇과 카메라가 필요 없다.
         real: 실물 노드가 뜬다.
[실행 조합 예]
  ros2 launch kitting_bringup kitting.launch.py mode:=fake
  ros2 launch kitting_bringup kitting.launch.py mode:=real
[띄우는 노드]
  항상         kitting_task_manager(C), kitting_dashboard(D), kitting_recorder(D)
  mode:=fake   fake_vision, fake_motion, fake_webcam
  mode:=real   kitting_vision(A), kitting_motion(B), kitting_webcam(W)
[!] 같은 역할의 진짜 노드와 가짜 노드를 함께 띄우지 않는다 (D06 9.3, CONVENTIONS 4절).
[주의] 지금은 뼈대다. 파라미터, motion·scenario·inject_case 인자(D06 9.2~9.3),
       fake_cmd_server, realsense2_camera, ros2_cmd_server 는 담당 파트가 더한다.
[근거] D05 7.3, D06 9절
==============================================================================
"""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration, PythonExpression
from launch_ros.actions import Node


def generate_launch_description() -> LaunchDescription:
    """[호출] ros2 launch 가 이 함수를 불러 띄울 것의 목록을 받는다."""
    # LaunchConfiguration: 실행할 때 넘긴 인자 값을 나중에 꺼내 쓰는 자리 표시다.
    mode = LaunchConfiguration("mode")
    # PythonExpression: 문자열을 이어 붙여 파이썬 식으로 계산한다. 예: 'fake' == 'fake'
    is_fake = IfCondition(PythonExpression(["'", mode, "' == 'fake'"]))
    is_real = IfCondition(PythonExpression(["'", mode, "' == 'real'"]))

    return LaunchDescription(
        [
            DeclareLaunchArgument(
                "mode",
                default_value="fake",
                choices=["fake", "real"],
                description="fake: 가짜 노드로 로봇 없이 실행 / real: 실물",
            ),
            # ---------------- 두 모드 공통 ----------------
            Node(package="kitting_task_manager", executable="task_manager", output="screen"),  # C
            Node(package="kitting_dashboard", executable="dashboard", output="screen"),  # D
            Node(package="kitting_dashboard", executable="recorder", output="screen"),  # D
            # ---------------- mode:=fake ----------------
            Node(package="kitting_fake", executable="fake_vision", output="screen",
                 condition=is_fake),  # A를 대신한다
            Node(package="kitting_fake", executable="fake_motion", output="screen",
                 condition=is_fake),  # B를 대신한다
            Node(package="kitting_fake", executable="fake_webcam", output="screen",
                 condition=is_fake),  # W를 대신한다
            # ---------------- mode:=real ----------------
            Node(package="kitting_vision", executable="vision", output="screen",
                 condition=is_real),  # A
            Node(package="kitting_motion", executable="motion", output="screen",
                 condition=is_real),  # B
            Node(package="kitting_webcam", executable="webcam", output="screen",
                 condition=is_real),  # W
        ]
    )
