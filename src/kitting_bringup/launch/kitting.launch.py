"""
==============================================================================
kitting.launch.py
작업 흐름 노드(C)를 띄운다. mode:=fake 이면 가짜 노드도 함께 띄운다.
mode:=real 이면 지금까지 올라온 실물 노드를 띄운다 (11-27: 손목 카메라 드라이버와 비전 노드, A).

[인자]
  mode               fake | real   (default: fake)
                     fake: A·B·W 자리에 가짜 노드가 뜬다. 로봇과 카메라가 필요 없다.
                     real: 작업 흐름 노드, 손목 카메라 드라이버와 비전 노드(A)가 뜬다.
                           다른 실물 노드는 각 파트가 이 파일에 더한다.
  scenario           가짜 시나리오 이름 (default: basic_ok)
                     kitting_bringup/fake_scenarios/<이름>.yaml 을 읽는다
  inject_case        주입할 예외 사례 (default: 없음). 예: K1, P5, T3, Q1 (D02 7절)
                     D02에 번호가 없는 상황은 임시 이름을 쓴다 (kitting_fake/injector.py):
                       DROP_GRASP, DROP_LYING, DROP_LOST, EXTRA_LYING, Q4_ON_BOX, K3_PLACE, CAL
                     쉼표로 여러 개를 줄 수 있고 사례 뒤 @N 으로 시점을 따로 정한다.
                       예: inject_case:="Q3,I1@10"
  inject_at_attempt  대상 호출이 몇 번째 불릴 때 주입할지 (default: 1). @N 이 없는 사례에 쓴다
  config_dir         설정 폴더 (default: 설치된 kitting_bringup/config)
  camera             mode:=real 에서 손목 카메라 드라이버를 띄울지 (default: true)
                     카메라 없이 로봇만 볼 때 false. mode:=fake 에서는 쓰지 않는다
                     비전 노드(kitting_vision)는 이 값과 상관없이 뜬다 (영상이 없으면 206 으로 답함)
  recorder           기록 노드 실행 여부 (default: true)
  recorder_data_dir  DB·보고서·영상 저장 폴더 (default: ~/kitting_data). 대시보드 record 페이지도 이 폴더를 읽는다
  webcam             mode:=real 에서 C922 고정 웹캠을 띄울지 (default: true)
  person_guard       mode:=real·webcam:=true 에서 사람 감지 정지(kitting_webcam person_guard)를 띄울지
                     (default: false). 켜도 webcam.yaml kitting_person_guard.enabled 가 false 면 감시하지 않는다
  robot_state_publisher
                     mode:=real 에서 로봇 관절 TF(base_link → wrist3_link)를 낼지 (default: true)
                     MoveIt(move_group) launch 가 같은 TF 를 내게 되면 false 로 둔다
                     (같은 TF 를 두 노드가 내지 않게)
  video_server       MJPEG web_video_server 실행 여부 (default: true)
  dashboard          웹 대시보드 서버 실행 여부 (default: true)
  motion             mode:=real 에서 kitting_motion motion_node 를 띄울지 (default: true)
                     cmd 서버(fairino_hardware_v3_9_7 ros2_cmd_server)는 다른 워크스페이스라 따로 켠다
  dry_run            motion_node 의 dry_run (default: true = 로봇에 이동 명령을 보내지 않음)
                     실제로 움직일 때만 dry_run:=false
  task_manager       kitting_task_manager 실행 여부 (default: true)
                     false: 고정 자세 시연(pick_place)처럼 작업 흐름 없이 로봇·화면만 쓸 때.
                     로봇이 연결되면 자가 점검(GoPose BOX_VIEW 등)이 자동으로 시작되는데,
                     관찰 자세가 비어 있는 동안 208 로 멈춰 대시보드에 정지 창이 뜨기 때문이다

[실행 조합 예]
  # 로봇 없이 주문 흐름 확인
  ros2 launch kitting_bringup kitting.launch.py mode:=fake
  # 빈손(P5)을 첫 집기에서 일으킨다 → 자동 재시도
  ros2 launch kitting_bringup kitting.launch.py mode:=fake inject_case:=P5
  # 이송 중 낙하(T3) → 즉시 정지, 버튼 대기
  ros2 launch kitting_bringup kitting.launch.py mode:=fake inject_case:=T3
  # 실물: 손목 카메라 드라이버(vision.yaml 노출·게인·화이트밸런스)와 비전 노드를 띄운다
  ros2 launch kitting_bringup kitting.launch.py mode:=real
  # 실물인데 카메라 없이
  ros2 launch kitting_bringup kitting.launch.py mode:=real camera:=false
  # 실물 로봇까지 (cmd 서버를 먼저 따로 켠다. 터미널에 fairino_course install 도 source)
  ros2 launch kitting_bringup kitting.launch.py mode:=real dry_run:=false
  # 고정 자세 시연: 작업 흐름(자가 점검·주문) 없이 로봇·카메라·화면만
  ros2 launch kitting_bringup kitting.launch.py mode:=real dry_run:=false task_manager:=false

[띄우는 노드]
  항상         kitting_task_manager (C, task_manager:=true 일 때)
  mode:=fake   fake_vision, fake_webcam, fake_motion (kitting_fake, C)
  mode:=real   realsense2_camera (손목 D435 드라이버, A, camera:=true 일 때)
               vision.yaml camera.exposure·gain·white_balance 를 드라이버에 넘긴다 (README 7.2.5)
               kitting_vision (비전 서비스 5개와 Hand-Eye 정적 TF, A, camera 값과 상관없이)
               kitting_webcam (C922 고정 웹캠, webcam:=true 일 때)
               robot_state_publisher (로봇 관절 TF, A, robot_state_publisher:=true 일 때, 12-02)
               kitting_motion motion_node (B, motion:=true 일 때. dry_run 기본 true)
  항상         web_video_server (video_server:=true 일 때)
               kitting_dashboard (dashboard:=true 일 때)

[!] 같은 역할의 진짜 노드와 가짜 노드를 함께 띄우지 않는다. 같은 이름의 서비스와
    액션을 제공하기 때문이다 (D06 9.3, CONVENTIONS 4절).
[주의] 이 파일에는 파트 C의 노드만 있다. 다른 파트는 자기 패키지를 올릴 때 여기에 더한다.
    A: realsense2_camera 와 kitting_vision 은 11-27 에 더했다 (mode:=real)
       robot_state_publisher 는 12-02 에 더했다 (mode:=real, 비전 TF 사슬의 첫 고리)
    B: kitting_motion motion_node (mode:=real) — 12-02 등록 (박봉현). cmd 서버는 따로 켠다
    TODO(B): ros2_cmd_server, move_group   (mode:=real)
             motion:=fake|real 인자와 fake_cmd_server 조합 (D06 9.2)
    D: kitting_webcam (mode:=real), kitting_dashboard,
       web_video_server (두 모드 공통) — 11-30 등록
    대시보드가 없는 동안 관리자 버튼은 서비스로 누른다:
      ros2 topic echo /task/prompt --once
      ros2 service call /operator/command kitting_interfaces/srv/OperatorCommand \
        "{prompt_id: '<위에서 본 값>', command: 'RETRY', area_clear_confirmed: true}"
[근거] D05 7.3, D06 9절, FR-705, 카메라 드라이버: D08 3.1, D13 6.2, 매뉴얼 3.0~3.2
==============================================================================
"""

import os
import tempfile

import yaml  # vision.yaml 을 읽는다 (launch 가 이미 쓰는 PyYAML)
from launch import LaunchDescription
from launch.actions import (
    DeclareLaunchArgument,
    IncludeLaunchDescription,
    LogInfo,
    OpaqueFunction,
)
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution, PythonExpression
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare

# ---------------- A: 손목 카메라 드라이버 인자 ----------------
# 매뉴얼 3.0 에서 실물로 확인한 rs_launch.py 인자 그대로다 (11-26, realsense2_camera 4.59.2).
# 셀마다 바뀌는 값이 아니라 여기 둔다. 셀마다 바뀌는 노출·게인·화이트밸런스는
# vision.yaml 에서 읽는다 (_camera_driver).
#   rgb_camera.color_profile   색 영상 1280x720, 15 fps (vision.yaml '제안 설정')
#   depth_module.depth_profile 깊이 848x480, 15 fps (D435 깊이 권장 해상도)
#   align_depth.enable         깊이를 색 영상에 맞춘 토픽(aligned_depth_to_color)을 낸다.
#                              vision.yaml depth_topic 이 이 토픽이다
#   enable_sync                색과 깊이 프레임의 시각을 맞춘다
#   spatial·temporal_filter    깊이 잡음을 줄인다
# [주의] 드라이버 이름은 rs_launch.py 기본(camera_namespace camera, camera_name camera)을 쓴다.
#        그래서 토픽이 /camera/camera/... 이고 vision.yaml 토픽 이름과 같다.
#        이름을 바꾸면 vision.yaml 토픽도 고친다.
# [주의] 컬러 해상도를 바꾸면 camera_info 의 K 가 바뀐다. Hand-Eye(매뉴얼 4.2) 전에 정한다
#        (README 7.2.5 주의 5).
CAMERA_LAUNCH_ARGS = {
    "rgb_camera.color_profile": "1280x720x15",
    "depth_module.depth_profile": "848x480x15",
    "align_depth.enable": "true",
    "enable_sync": "true",
    "spatial_filter.enable": "true",
    "temporal_filter.enable": "true",
}


def _camera_driver(context, *args, **kwargs):
    """
    손목 카메라 드라이버(realsense2_camera)를 vision.yaml 의 값으로 띄운다.

    [호출] mode:=real, camera:=true 일 때 launch 가 노드를 띄우기 직전에 부른다 (OpaqueFunction).
    [순서] 1) config_dir/vision.yaml 의 camera.exposure·gain·white_balance 를 읽는다
           2) 드라이버 매개변수 이름으로 바꿔 임시 yaml 에 쓴다 (예: /tmp/kitting_camera_xxxx.yaml)
           3) rs_launch.py 를 CAMERA_LAUNCH_ARGS 와 config_file:=<임시 yaml> 로 띄운다.
              rs_launch.py 는 config_file 의 '매개변수 이름: 값' 을 드라이버 노드에 그대로 넘긴다
    [주의] 값이 null 이면 그 항목은 넘기지 않고 자동으로 둔 채 경고만 낸다 (D13 6.2 를 하기 전).
           gain 은 노출을 고정할 때만 넘긴다 (자동 노출이면 드라이버가 게인도 정한다).
    [주의] 드라이버는 뜰 때 한 번 값을 받는다. vision.yaml 을 고쳤으면 launch 를 다시 띄운다
           (colcon build 도 다시. --symlink-install 이면 바로 반영).
    [!] rgb_camera.white_balance 는 실수형만 받는다. 5200 을 넘기면 expected [double] got [integer]
        오류가 나므로 float() 로 바꿔 넘긴다.
    [!] OpaqueFunction 안에서는 인자 값을 .perform(context) 로 문자열로 꺼낼 수 있다.
        그래서 config_dir 을 실행할 때 정해진 폴더로 읽을 수 있다.
    """
    config_dir = os.path.expanduser(LaunchConfiguration("config_dir").perform(context))
    vision_path = os.path.join(config_dir, "vision.yaml")
    with open(vision_path, encoding="utf-8") as f:
        camera = (yaml.safe_load(f) or {}).get("camera") or {}

    # 드라이버 매개변수 이름 (README 7.2.5 의 ros2 param set 다섯 줄과 같다, 11-26 확인)
    driver_params = {}
    warnings = []
    exposure = camera.get("exposure")
    gain = camera.get("gain")
    if exposure is None:
        warnings.append("vision.yaml camera.exposure 가 null 이라 자동 노출로 둡니다 (D13 6.2)")
    else:
        driver_params["rgb_camera.enable_auto_exposure"] = False
        driver_params["rgb_camera.exposure"] = int(exposure)
        if gain is not None:
            driver_params["rgb_camera.gain"] = int(gain)
    white_balance = camera.get("white_balance")
    if white_balance is None:
        warnings.append(
            "vision.yaml camera.white_balance 가 null 이라 자동 화이트밸런스로 둡니다 (D13 6.2)"
        )
    else:
        driver_params["rgb_camera.enable_auto_white_balance"] = False
        driver_params["rgb_camera.white_balance"] = float(white_balance)

    # rs_launch.py 는 config_file 이 "''" 이면 파일을 읽지 않는다
    config_file = "''"
    if driver_params:
        fd, config_file = tempfile.mkstemp(prefix="kitting_camera_", suffix=".yaml")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            yaml.safe_dump(driver_params, f, sort_keys=False)

    summary = ", ".join(f"{k} {v}" for k, v in driver_params.items()) or "없음 (모두 자동)"
    actions = [
        LogInfo(
            msg=f"[VISION] 손목 카메라 드라이버를 띄웁니다. vision.yaml 에서 넘기는 값: {summary}"
        )
    ]
    actions += [LogInfo(msg=f"[VISION][경고] {w}") for w in warnings]
    actions.append(
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                PathJoinSubstitution(
                    [FindPackageShare("realsense2_camera"), "launch", "rs_launch.py"]
                )
            ),
            launch_arguments={**CAMERA_LAUNCH_ARGS, "config_file": config_file}.items(),
        )
    )
    return actions


# ---------------- A: 로봇 관절 TF (robot_state_publisher) ----------------
#! [이력] 12-02 문강호 추가. 실물 모드에서 자가 점검 다음 단계(시작 재고 파악)부터 비전이 206 으로
#         멈췄다 (base_link → 카메라 TF 없음). 12-01 실물 시험에서 손으로 띄운 것을 launch 로 옮겼다
# 비전이 영상 좌표를 base_link 로 바꾸는 TF 사슬 (D06 2.2):
#   base_link →(이 노드, URDF + /joint_states)→ wrist3_link →(kitting_motion tcp_tf)→ flange
#             →(kitting_vision Hand-Eye 정적 TF)→ 카메라
# 관절 값 /joint_states 는 kitting_motion(state_bridge)이 낸다. motion_node 가 없으면 TF 도 없다.
# URDF 는 D 대시보드 패키지가 share 에 설치한 것을 같이 쓴다
# (kitting_dashboard setup.py data_files).
#   관절 j1 ~ j6, 링크 base_link ~ wrist3_link (cell.yaml joint_names 와 같다)
ROBOT_URDF_IN_DASHBOARD_SHARE = (
    "static", "assets", "robots", "fr5", "fairino_description", "urdf", "fairino5_v6.urdf",
)


def _robot_state_publisher(context, *args, **kwargs):
    """
    로봇 관절 TF 를 내는 robot_state_publisher 를 URDF 문자열로 띄운다.

    [호출] mode:=real, robot_state_publisher:=true 일 때 launch 가 노드를 띄우기 직전에
           부른다 (OpaqueFunction)
    [순서] 1) kitting_dashboard share 에서 URDF 를 찾아 문자열로 읽는다
           2) robot_description 파라미터(문자열)로 넘겨 robot_state_publisher 를 띄운다
    [반환] 띄울 것의 목록. URDF 를 못 찾으면 경고 한 줄만 (다른 노드는 그대로 뜬다)
    [!] 명령줄 -p robot_description:="$(cat ...urdf)" 는 URDF 를 YAML 로 읽으려다 죽었다 (12-01).
        여기서는 ParameterValue(value_type=str) 로 문자열 그대로 넘겨 그 문제가 없다.
    [주의] URDF 를 못 찾으면 비전 서비스는 TF 가 없어 206 으로 답한다
           (vision.yaml calibration.check_enabled: false 인 check_calibration 만 OK).
    """
    from ament_index_python.packages import PackageNotFoundError, get_package_share_directory

    try:
        share = get_package_share_directory("kitting_dashboard")
    except PackageNotFoundError:
        share = ""
    urdf_path = os.path.join(share, *ROBOT_URDF_IN_DASHBOARD_SHARE) if share else ""
    if not urdf_path or not os.path.isfile(urdf_path):
        return [
            LogInfo(
                msg="[TF][경고] 로봇 URDF 를 찾지 못해 robot_state_publisher 를 띄우지 않습니다 "
                f"(kitting_dashboard 를 colcon build 했는지 확인: {urdf_path or 'share 없음'}). "
                "비전 서비스는 TF 가 없어 206 으로 답합니다"
            )
        ]
    with open(urdf_path, encoding="utf-8") as urdf_file:
        robot_description = urdf_file.read()
    return [
        LogInfo(msg=f"[TF] robot_state_publisher: {urdf_path}"),
        Node(
            package="robot_state_publisher",
            executable="robot_state_publisher",
            output="screen",
            parameters=[
                {"robot_description": ParameterValue(robot_description, value_type=str)}
            ],
        ),
    ]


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
    camera = LaunchConfiguration("camera")
    webcam = LaunchConfiguration("webcam")
    person_guard = LaunchConfiguration("person_guard")
    robot_state_publisher = LaunchConfiguration("robot_state_publisher")
    video_server = LaunchConfiguration("video_server")
    dashboard = LaunchConfiguration("dashboard")
    motion = LaunchConfiguration("motion")
    dry_run = LaunchConfiguration("dry_run")
    task_manager = LaunchConfiguration("task_manager")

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
            description="products·boxes·cell·task·vision.yaml 등 설정 yaml 이 있는 폴더",
        ),
        DeclareLaunchArgument(
            "camera",
            default_value="true",
            choices=["true", "false"],
            description="mode:=real 에서 손목 카메라 드라이버(realsense2_camera)를 띄울지",
        ),
        DeclareLaunchArgument(
            "robot_state_publisher",
            default_value="true",
            choices=["true", "false"],
            description="mode:=real 에서 로봇 관절 TF(robot_state_publisher)를 띄울지. "
            "MoveIt launch 가 같은 TF 를 내면 false",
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
        DeclareLaunchArgument(
            "webcam",
            default_value="true",
            choices=["true", "false"],
            description="mode:=real 에서 C922 고정 웹캠(kitting_webcam)을 띄울지",
        ),
        DeclareLaunchArgument(
            "person_guard",
            default_value="false",
            choices=["true", "false"],
            description="mode:=real·webcam:=true 에서 사람 감지 정지 노드를 띄울지 (12-03)",
        ),
        DeclareLaunchArgument(
            "video_server",
            default_value="true",
            choices=["true", "false"],
            description="MJPEG web_video_server 실행 여부",
        ),
        DeclareLaunchArgument(
            "dashboard",
            default_value="true",
            choices=["true", "false"],
            description="kitting_dashboard 웹 서버 실행 여부",
        ),
        DeclareLaunchArgument(
            "motion",
            default_value="true",
            choices=["true", "false"],
            description="mode:=real 에서 kitting_motion motion_node 를 띄울지 (cmd 서버는 따로 켠다)",
        ),
        DeclareLaunchArgument(
            "dry_run",
            default_value="true",
            choices=["true", "false"],
            description="motion_node dry_run. true 면 로봇에 이동 명령을 보내지 않는다 (실제로 움직일 때 false)",
        ),
        DeclareLaunchArgument(
            "task_manager",
            default_value="true",
            choices=["true", "false"],
            description="kitting_task_manager 실행 여부 (false: 고정 자세 시연처럼 작업 흐름 없이 쓸 때)",
        ),
    ]

    # ---------------- 띄우는 조건 ----------------
    # PythonExpression: 문자열을 이어 붙여 파이썬 식으로 계산한다. 예: 'fake' == 'fake' → True
    is_fake = IfCondition(PythonExpression(["'", mode, "' == 'fake'"]))
    is_real = IfCondition(PythonExpression(["'", mode, "' == 'real'"]))
    # mode:=real 이고 camera:=true 일 때만 카메라 드라이버를 띄운다
    is_real_camera = IfCondition(
        PythonExpression(["'", mode, "' == 'real' and '", camera, "' == 'true'"])
    )
    # 로봇 관절 TF 는 실물 모드에서 robot_state_publisher:=true 일 때만 띄운다 (12-02)
    is_real_robot_state = IfCondition(
        PythonExpression(["'", mode, "' == 'real' and '", robot_state_publisher, "' == 'true'"])
    )
    # C922 고정 웹캠은 실물 모드에서 webcam:=true 일 때만 띄운다.
    is_real_webcam = IfCondition(
        PythonExpression(["'", mode, "' == 'real' and '", webcam, "' == 'true'"])
    )
    # 사람 감지 정지는 실물 모드·웹캠이 켜져 있고 person_guard:=true 일 때만 (12-03)
    is_real_person_guard = IfCondition(
        PythonExpression(
            ["'", mode, "' == 'real' and '", webcam, "' == 'true' and '", person_guard, "' == 'true'"]
        )
    )
    # 실물 모드에서 motion:=true 일 때만 motion_node 를 띄운다 (fake 모드에는 fake_motion 이 뜬다)
    is_real_motion = IfCondition(
        PythonExpression(["'", mode, "' == 'real' and '", motion, "' == 'true'"])
    )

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
                condition=IfCondition(task_manager),
            ),
            # ---------------- B: 로봇 동작 (mode:=real) ----------------
            # cmd 서버(fairino_hardware_v3_9_7 ros2_cmd_server)는 다른 워크스페이스라 따로 켠다.
            # dry_run 기본값은 true 다. 실제로 움직일 때만 dry_run:=false 를 준다.
            Node(
                package="kitting_motion",
                executable="motion_node",
                output="screen",
                parameters=[
                    {
                        **params[0],
                        "dry_run": ParameterValue(dry_run, value_type=bool),
                    }
                ],
                condition=is_real_motion,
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
            # ---------------- D·W: 화면과 고정 웹캠 ----------------
            # 대시보드는 두 모드에서 공통으로 실행한다. dashboard.launch.py가
            # FastAPI 서버와 ROS 관절 상태 브리지를 한 프로세스로 띄운다.
            IncludeLaunchDescription(
                PythonLaunchDescriptionSource(
                    PathJoinSubstitution(
                        [FindPackageShare("kitting_dashboard"), "launch", "dashboard.launch.py"]
                    )
                ),
                # 12-03 추가: record 페이지가 recorder 와 같은 기록 폴더를 읽게 한다
                launch_arguments={"record_data_dir": recorder_data_dir}.items(),
                condition=IfCondition(dashboard),
            ),
            # 영상 서버도 공통으로 하나만 띄운다. webcam.launch.py에서는 영상 서버를
            # 끄므로 mode:=real에서도 포트 8080을 두 프로세스가 차지하지 않는다.
            Node(
                package="web_video_server",
                executable="web_video_server",
                name="web_video_server",
                output="screen",
                parameters=[PathJoinSubstitution([config_dir, "webcam.yaml"])],
                condition=IfCondition(video_server),
            ),
            # ---------------- 가짜 노드 (mode:=fake) ----------------
            fake_node("fake_vision"),  # A를 대신한다
            fake_node("fake_webcam"),  # W를 대신한다
            fake_node("fake_motion"),  # B를 대신한다
            # ---------------- 실물 노드 (mode:=real) ----------------
            # A: 손목 카메라 드라이버. vision.yaml 값을 읽어야 해서 OpaqueFunction 으로 띄운다
            OpaqueFunction(function=_camera_driver, condition=is_real_camera),
            # A: 비전 노드. /vision/* 서비스 5개와 Hand-Eye 정적 TF (D07 6.1, D08 2절).
            #    fake_vision 과 서비스 이름이 같으므로 mode:=real 일 때만 띄운다 (D06 9.3)
            Node(
                package="kitting_vision",
                executable="vision",
                output="screen",
                parameters=params,
                condition=is_real,
            ),
            # A: 로봇 관절 TF. 비전의 base_link → 카메라 TF 사슬 첫 고리 (12-02)
            OpaqueFunction(function=_robot_state_publisher, condition=is_real_robot_state),
            # W·D: C922 고정 웹캠. 자체 launch의 web_video_server는 끄고 위의 공통
            # 서버 하나를 사용한다.
            IncludeLaunchDescription(
                PythonLaunchDescriptionSource(
                    PathJoinSubstitution(
                        [FindPackageShare("kitting_webcam"), "launch", "webcam.launch.py"]
                    )
                ),
                launch_arguments={
                    "config": PathJoinSubstitution([config_dir, "webcam.yaml"]),
                    "start_video_server": "false",
                }.items(),
                condition=is_real_webcam,
            ),
            # W·D: 사람 감지 정지 (12-03 박봉현). 작업 중 작업 영역에 사람이 보이면 /motion/emergency_stop
            Node(
                package="kitting_webcam",
                executable="person_guard",
                output="screen",
                parameters=[PathJoinSubstitution([config_dir, "webcam.yaml"])],
                condition=is_real_person_guard,
            ),
            LogInfo(
                condition=is_real,
                msg="mode:=real — A(손목 카메라·비전·로봇 관절 TF), W(C922), D(대시보드·영상 서버), "
                "B(kitting_motion, motion:=true 일 때)를 실행합니다. cmd 서버는 따로 켭니다. "
                "motion_node 가 /joint_states 를 내야 로봇 관절 TF 가 나옵니다.",
            ),
        ]
    )
