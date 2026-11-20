"""
==============================================================================
kitting.launch.py
셀 전체를 띄운다. 인자 mode 하나로 실물과 가짜를 바꾼다.

[인자]
  mode               fake | real   (default: fake)
                     fake: A·B·W 자리에 가짜 노드가 뜬다. 로봇과 카메라가 필요 없다.
                     real: 실물 노드(kitting_vision, kitting_motion, kitting_webcam)가 뜬다.
  motion             fake | real   (default: fake)  — mode:=fake 일 때만 본다 (제안, D06 9.2)
                     fake: fake_motion 이 B를 대신한다
                     real: B의 진짜 노드(kitting_motion)를 fake_cmd_server 에 붙인다
  scenario           가짜 시나리오 이름 (default: basic_ok)
                     kitting_bringup/fake_scenarios/<이름>.yaml 을 읽는다
  inject_case        주입할 예외 사례 (default: 없음). 예: P5, T3, Q1 (D02 7절)
  inject_at_attempt  대상 호출이 몇 번째 불릴 때 주입할지 (default: 1)
  config_dir         설정 폴더 (default: 설치된 kitting_bringup/config)
                     모든 노드가 config_dir 파라미터로 받아 자기 yaml을 읽는다.

[실행 조합 예] (D06 9.2)
  # C·D 개발, 오류 주입 시험: 로봇 없이 전체 흐름
  ros2 launch kitting_bringup kitting.launch.py mode:=fake
  # 빈손(P5)을 첫 집기에서 일으킨다
  ros2 launch kitting_bringup kitting.launch.py mode:=fake scenario:=basic_ok inject_case:=P5
  # B의 명령 변환과 액션 확인: B의 진짜 노드 + fake_cmd_server
  ros2 launch kitting_bringup kitting.launch.py mode:=fake motion:=real
  # 실물 시험과 시연
  ros2 launch kitting_bringup kitting.launch.py mode:=real

[띄우는 노드]
  항상              kitting_task_manager(C), kitting_dashboard(D), kitting_recorder(D)
  mode:=fake        fake_vision, fake_webcam
    motion:=fake    fake_motion
    motion:=real    fake_cmd_server + kitting_motion(B)
  mode:=real        kitting_vision(A), kitting_motion(B), kitting_webcam(W)

[!] 같은 역할의 진짜 노드와 가짜 노드를 함께 띄우지 않는다. 같은 이름의 서비스와
    액션을 제공하기 때문이다 (D06 9.3, CONVENTIONS 4절).
[주의] 아래는 실물에서 이름과 인자를 확인해야 해서 아직 넣지 않았다. 담당 파트가 더한다.
    TODO(A): realsense2_camera (토픽 이름 미정, D07 9절 5번)
    TODO(B): ros2_cmd_server (fairino_hardware), move_group (CheckReach 용)
             gripper.yaml의 speed_percent·force_percent를 서버에 넘긴다 (D09 9.2)
             motion:=real 일 때 kitting_motion 의 reach_check_in_action 을 끌지 정한다
    TODO(D): web_video_server (MJPEG :8080). 없으면 화면의 영상 칸이 비어 있다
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
    motion = LaunchConfiguration("motion")
    scenario = LaunchConfiguration("scenario")
    inject_case = LaunchConfiguration("inject_case")
    inject_at_attempt = LaunchConfiguration("inject_at_attempt")
    config_dir = LaunchConfiguration("config_dir")

    bringup_share = FindPackageShare("kitting_bringup")

    # ---------------- 인자 선언 ----------------
    arguments = [
        DeclareLaunchArgument(
            "mode",
            default_value="fake",
            choices=["fake", "real"],
            description="fake: 가짜 노드로 로봇 없이 실행 / real: 실물",
        ),
        DeclareLaunchArgument(
            "motion",
            default_value="fake",
            choices=["fake", "real"],
            description="mode:=fake 일 때 B를 가짜로 둘지 (real: fake_cmd_server + kitting_motion)",
        ),
        DeclareLaunchArgument(
            "scenario",
            default_value="basic_ok",
            description="가짜 시나리오 이름 (fake_scenarios/<이름>.yaml)",
        ),
        DeclareLaunchArgument(
            "inject_case",
            default_value="",
            description="주입할 예외 사례 (비우면 주입 없음). 예: P5, T3, Q1",
        ),
        DeclareLaunchArgument(
            "inject_at_attempt",
            default_value="1",
            description="대상 호출이 몇 번째 불릴 때 주입할지",
        ),
        DeclareLaunchArgument(
            "config_dir",
            default_value=PathJoinSubstitution([bringup_share, "config"]),
            description="products·boxes·cell·gripper·vision·webcam·task.yaml 이 있는 폴더",
        ),
    ]

    # ---------------- 띄우는 조건 ----------------
    # PythonExpression: 문자열을 이어 붙여 파이썬 식으로 계산한다. 예: 'fake' == 'fake' → True
    is_fake = IfCondition(PythonExpression(["'", mode, "' == 'fake'"]))
    is_real = IfCondition(PythonExpression(["'", mode, "' == 'real'"]))
    is_fake_motion = IfCondition(
        PythonExpression(["'", mode, "' == 'fake' and '", motion, "' == 'fake'"])
    )
    is_fake_cmd_server = IfCondition(
        PythonExpression(["'", mode, "' == 'fake' and '", motion, "' == 'real'"])
    )

    # ---------------- 공통 파라미터 ----------------
    # 모든 노드가 같은 설정 폴더를 읽는다. value_type=str: 값을 항상 문자열로 넘긴다.
    params = [{"config_dir": ParameterValue(config_dir, value_type=str)}]
    # 가짜 노드 네 개가 똑같이 받는 파라미터 (kitting_fake/node_base.py)
    fake_params = [
        {
            **params[0],  # **: 사전의 내용을 여기에 펼쳐 넣는다
            # 리스트로 넘기면 차례로 이어 붙인다: <share>/fake_scenarios/<scenario>.yaml
            "scenario_file": ParameterValue(
                [bringup_share, "/fake_scenarios/", scenario, ".yaml"], value_type=str
            ),
            "inject_case": ParameterValue(inject_case, value_type=str),
            "inject_at_attempt": ParameterValue(inject_at_attempt, value_type=int),
        }
    ]

    def node(package: str, executable: str, condition=None, fake: bool = False) -> Node:
        """노드 하나를 띄우는 줄을 만든다. 노드 이름은 각 노드 코드가 정한 이름을 쓴다.

        [인자] condition: 띄우는 조건. None 이면 항상 띄운다
               fake: 가짜 노드면 True (시나리오와 오류 주입 파라미터를 함께 넘긴다)
        """
        return Node(
            package=package,
            executable=executable,
            output="screen",
            parameters=fake_params if fake else params,
            condition=condition,
        )

    return LaunchDescription(
        [
            *arguments,  # *: 리스트의 내용을 여기에 펼쳐 넣는다
            # ---------------- 두 모드 공통 ----------------
            node("kitting_task_manager", "task_manager"),  # C: 작업 흐름
            node("kitting_dashboard", "dashboard"),  # D: 화면 서버
            node("kitting_dashboard", "recorder"),  # D: 기록
            # ---------------- mode:=fake ----------------
            node("kitting_fake", "fake_vision", is_fake, fake=True),  # A를 대신한다
            node("kitting_fake", "fake_webcam", is_fake, fake=True),  # W를 대신한다
            node("kitting_fake", "fake_motion", is_fake_motion, fake=True),  # B를 대신한다
            # motion:=real: Command Server만 가짜로 두고 B의 진짜 노드를 붙인다
            node("kitting_fake", "fake_cmd_server", is_fake_cmd_server, fake=True),
            node("kitting_motion", "motion", is_fake_cmd_server),  # B
            # ---------------- mode:=real ----------------
            node("kitting_vision", "vision", is_real),  # A
            node("kitting_motion", "motion", is_real),  # B
            node("kitting_webcam", "webcam", is_real),  # W
        ]
    )
