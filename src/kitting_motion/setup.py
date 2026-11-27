"""kitting_motion의 ament_python 설치 정보다."""

from glob import glob
from pathlib import Path

from setuptools import find_packages, setup


PACKAGE_NAME = "kitting_motion"


def package_data_files():
    """현재 작업 사본에 존재하는 설정·교정·launch 파일만 설치 목록에 넣는다."""
    data_files = [
        ("share/ament_index/resource_index/packages", ["resource/" + PACKAGE_NAME]),
        ("share/" + PACKAGE_NAME, ["package.xml"]),
    ]
    for directory, pattern in (
        ("launch", "launch/*.launch.py"),
        ("config", "config/*.yaml"),
        ("calib", "calib/*.txt"),
    ):
        files = [str(path) for path in map(Path, glob(pattern)) if path.is_file()]
        if files:
            data_files.append((f"share/{PACKAGE_NAME}/{directory}", files))
    return data_files


setup(
    name=PACKAGE_NAME,
    version="0.1.0",
    packages=find_packages(exclude=["test", "tests"]),
    data_files=package_data_files(),
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="임현진",
    maintainer_email="todo@todo.todo",
    description="FR5 선물 세트 키팅 로봇의 모션·Command Server 연결 패키지",
    license="TODO: License declaration",
    entry_points={
        "console_scripts": [
            "state_bridge = kitting_motion.bridge_main:main",
            "kitting_motion_node = kitting_motion.node:main",
            "first_move = kitting_motion.first_move:main",
            "move_sequence = kitting_motion.move_sequence:main",
            "demo_origin_places = kitting_motion.demo_origin_places:main",
            "joint_panel = kitting_motion.joint_panel:main",
            "euler_check = kitting_motion.euler_check:main",
            "rt13 = kitting_motion.rt13:main",
        ],
    },
)
