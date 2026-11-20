"""
==============================================================================
setup.py (kitting_fake)
가짜 노드와 오류 주입 (mode:=fake) 패키지의 설치 정보다. colcon build가 이 파일을 읽는다.

[담당] C (박준영)
[주의] 노드 파일을 더하면 console_scripts 에도 한 줄 더한다. 여기 적은 이름이
       `ros2 run kitting_fake <이름>` 과 launch 파일의 executable 이 된다.
==============================================================================
"""

from setuptools import find_packages, setup

#: 패키지 이름. package.xml, setup.cfg, resource/ 파일 이름과 같아야 한다.
PACKAGE_NAME = "kitting_fake"

setup(
    name=PACKAGE_NAME,
    version="0.0.1",
    packages=find_packages(exclude=["test"]),
    data_files=[
        # ament가 패키지를 찾을 때 쓰는 표식 파일
        ("share/ament_index/resource_index/packages", ["resource/" + PACKAGE_NAME]),
        ("share/" + PACKAGE_NAME, ["package.xml"]),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="MakingRobot",
    maintainer_email="todo@todo.todo",
    description="FR5 선물 세트 키팅 로봇: 가짜 노드와 오류 주입 (mode:=fake)",
    license="TODO: License declaration",
    entry_points={
        "console_scripts": [
            # <실행 이름> = <모듈 경로>:<함수>
            "fake_vision = kitting_fake.fake_vision:main",
            "fake_motion = kitting_fake.fake_motion:main",
            "fake_webcam = kitting_fake.fake_webcam:main",
            "fake_cmd_server = kitting_fake.fake_cmd_server:main",
        ],
    },
)
