"""kitting_recorder 단독 실행 launch."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description() -> LaunchDescription:
    data_dir = LaunchConfiguration("data_dir")
    return LaunchDescription(
        [
            DeclareLaunchArgument(
                "data_dir",
                default_value="~/kitting_data",
                description="SQLite·보고서·영상 저장 루트",
            ),
            Node(
                package="kitting_recorder",
                executable="recorder",
                name="kitting_recorder",
                output="screen",
                parameters=[{"data_dir": data_dir}],
            ),
        ]
    )

