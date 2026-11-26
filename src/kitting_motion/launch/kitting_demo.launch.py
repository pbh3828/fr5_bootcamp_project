"""kitting_demo.launch.py - 임시 launch (최종 UI 를 만들 때 새로 만들 예정).

실행(터미널에서 ROS 와 워크스페이스를 source 한 뒤):
  ros2 launch ~/fairino_course/ros2_ws/src/kitting_motion/launch/kitting_demo.launch.py
  ros2 launch .../kitting_demo.launch.py live:=true speed:=3.0

인자
  live          true 면 실제 이동 (기본 false = dry-run)
  speed         속도 % (기본 3.0, 상한 10)
  grasp_gap_mm  블록을 잡을 때 손가락 간격 mm (기본 23.6)
  start_server  true 면 ros2_cmd_server 도 같이 실행 (기본 false: 이미 켜 둔 서버 사용)
  ui            true 면 관절 모니터 창 실행 (기본 true)

live:=true 이면 시작 전에 다른 터미널에서 go 신호가 필요하다:
  ros2 topic pub --once /kitting_demo/go std_msgs/msg/String "{data: MOVE}"
"""
import os

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, ExecuteProcess, TimerAction
from launch.conditions import IfCondition, UnlessCondition
from launch.substitutions import LaunchConfiguration

PKG_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def generate_launch_description():
    live = LaunchConfiguration("live")
    speed = LaunchConfiguration("speed")
    gap = LaunchConfiguration("grasp_gap_mm")

    base = ["python3", "-m", "kitting_motion.demo_origin_places",
            "--speed", speed, "--grasp-gap-mm", gap]

    server = ExecuteProcess(
        cmd=["ros2", "run", "fairino_hardware_v3_9_7", "ros2_cmd_server"],
        output="screen", condition=IfCondition(LaunchConfiguration("start_server")))
    ui = ExecuteProcess(
        cmd=["python3", "-m", "kitting_motion.joint_panel"],
        cwd=PKG_ROOT, output="screen", condition=IfCondition(LaunchConfiguration("ui")))
    demo_dry = ExecuteProcess(
        cmd=base, cwd=PKG_ROOT, output="screen", condition=UnlessCondition(live))
    demo_live = ExecuteProcess(
        cmd=base + ["--live"], cwd=PKG_ROOT, output="screen", condition=IfCondition(live))

    return LaunchDescription([
        DeclareLaunchArgument("live", default_value="false"),
        DeclareLaunchArgument("speed", default_value="3.0"),
        DeclareLaunchArgument("grasp_gap_mm", default_value="23.6"),
        DeclareLaunchArgument("start_server", default_value="false"),
        DeclareLaunchArgument("ui", default_value="true"),
        server,
        ui,
        TimerAction(period=3.0, actions=[demo_dry, demo_live]),
    ])
