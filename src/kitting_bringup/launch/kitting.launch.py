"""
==============================================================================
kitting.launch.py
작업 흐름 노드(C)를 띄운다. mode:=fake 이면 가짜 노드도 함께 띄운다.

[인자]
  mode               fake | real   (default: fake)
                     fake: A·B·W 자리에 가짜 노드가 뜬다. 로봇과 카메라가 필요 없다.
                     real: 작업 흐름 노드만 뜬다. 실물 노드는 각 파트가 이 파일에 더한다.
  scenario           가짜 시나리오 이름 (default: basic_ok)
                     kitting_bringup/fake_scenarios/<이름>.yaml 을 읽는다
  inject_case        주입할 예외 사례 (default: 없음). 예: K1, P5, T3, Q1 (D02 7절)
                     D02에 번호가 없는 상황은 임시 이름을 쓴다 (kitting_fake/injector.py):
                       DROP_GRASP, DROP_LYING, DROP_LOST, EXTRA_LYING, Q4_ON_BOX, K3_PLACE, CAL
                     쉼표로 여러 개를 줄 수 있고 사례 뒤 @N 으로 시점을 따로 정한다.
                       예: inject_case:="Q3,I1@10"
  inject_at_attempt  대상 호출이 몇 번째 불릴 때 주입할지 (default: 1). @N 이 없는 사례에 쓴다
  config_dir         설정 폴더 (default: 설치된 kitting_bringup/config)
  recorder           기록 노드 실행 여부 (default: true)
  recorder_data_dir  DB·보고서·영상 저장 폴더 (default: ~/kitting_data)

[실행 조합 예]
  # 로봇 없이 주문 흐름 확인
  ros2 launch kitting_bringup kitting.launch.py mode:=fake
  # 빈손(P5)을 첫 집기에서 일으킨다 → 자동 재시도
  ros2 launch kitting_bringup kitting.launch.py mode:=fake inject_case:=P5
  # 이송 중 낙하(T3) → 즉시 정지, 버튼 대기
  ros2 launch kitting_bringup kitting.launch.py mode:=fake inject_case:=T3

[띄우는 노드]
  항상         kitting_task_manager (C)
  mode:=fake   fake_vision, fake_webcam, fake_motion (kitting_fake, C)

[!] 같은 역할의 진짜 노드와 가짜 노드를 함께 띄우지 않는다. 같은 이름의 서비스와
    액션을 제공하기 때문이다 (D06 9.3, CONVENTIONS 4절).
[주의] 이 파일에는 파트 C의 노드만 있다. 다른 파트는 자기 패키지를 올릴 때 여기에 더한다.
    TODO(A): kitting_vision, realsense2_camera            (mode:=real)
    TODO(B): kitting_motion, ros2_cmd_server, move_group   (mode:=real)
             motion:=fake|real 인자와 fake_cmd_server 조합 (D06 9.2)
    TODO(D): kitting_webcam (mode:=real), kitting_dashboard,
             web_video_server (두 모드 공통)
    대시보드가 없는 동안 관리자 버튼은 서비스로 누른다:
      ros2 topic echo /task/prompt --once
      ros2 service call /operator/command kitting_interfaces/srv/OperatorCommand \
        "{prompt_id: '<위에서 본 값>', command: 'RETRY', area_clear_confirmed: true}"
[근거] D05 7.3, D06 9절, FR-705
==============================================================================
"""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, LogInfo
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution, PythonExpression
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare


def generate_launch_description() -> LaunchDescription:
    """[호출] ros2 launch 가 이 함수를 불러 띄울 것의 목록을 받는다."""
    # LaunchConfiguration: 실행할 때 넘긴 인자 값을 나중에 꺼내 쓰는 자리 표시다.
    mode = LaunchConfiguration("mode")
    scenario = LaunchConfiguration("scenario")
    inject_case = LaunchConfiguration("inject_case")
    inject_at_attempt = LaunchConfiguration("inject_at_attempt")
    config_dir = LaunchConfiguration("config_dir")
    recorder = LaunchConfiguration("recorder")
    recorder_data_dir = LaunchConfiguration("recorder_data_dir")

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
            description="products·boxes·cell·task.yaml 이 있는 폴더",
        ),
        DeclareLaunchArgument(
            "recorder",
            default_value="true",
            choices=["true", "false"],
            description="kitting_recorder 실행 여부",
        ),
        DeclareLaunchArgument(
            "recorder_data_dir",
            default_value="~/kitting_data",
            description="SQLite·보고서·영상 저장 루트",
        ),
    ]

    # ---------------- 띄우는 조건 ----------------
    # PythonExpression: 문자열을 이어 붙여 파이썬 식으로 계산한다. 예: 'fake' == 'fake' → True
    is_fake = IfCondition(PythonExpression(["'", mode, "' == 'fake'"]))
    is_real = IfCondition(PythonExpression(["'", mode, "' == 'real'"]))

    # ---------------- 공통 파라미터 ----------------
    # 모든 노드가 같은 설정 폴더를 읽는다. value_type=str: 값을 항상 문자열로 넘긴다.
    params = [{"config_dir": ParameterValue(config_dir, value_type=str)}]
    # 가짜 노드가 똑같이 받는 파라미터 (kitting_fake/node_base.py)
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

    def fake_node(executable: str) -> Node:
        """가짜 노드 하나를 띄우는 줄을 만든다 (mode:=fake 일 때만)."""
        return Node(
            package="kitting_fake",
            executable=executable,
            output="screen",
            parameters=fake_params,
            condition=is_fake,
        )

    return LaunchDescription(
        [
            *arguments,  # *: 리스트의 내용을 여기에 펼쳐 넣는다
            # ---------------- C: 작업 흐름 (항상 띄움) ----------------
            Node(
                package="kitting_task_manager",
                executable="task_manager",
                output="screen",
                parameters=params,
            ),
            # ---------------- D: 작업 기록 (두 모드 공통) ----------------
            Node(
                package="kitting_recorder",
                executable="recorder",
                output="screen",
                parameters=[
                    {
                        "data_dir": ParameterValue(
                            recorder_data_dir, value_type=str
                        )
                    }
                ],
                condition=IfCondition(recorder),
            ),
            # ---------------- 가짜 노드 (mode:=fake) ----------------
            fake_node("fake_vision"),  # A를 대신한다
            fake_node("fake_webcam"),  # W를 대신한다
            fake_node("fake_motion"),  # B를 대신한다
            # ---------------- 실물 노드 (mode:=real) ----------------
            LogInfo(
                condition=is_real,
                msg="mode:=real — 실물 노드(A·B·W)는 아직 이 launch 에 없습니다. "
                "각 파트가 자기 패키지를 올릴 때 더합니다.",
            ),
        ]
    )
