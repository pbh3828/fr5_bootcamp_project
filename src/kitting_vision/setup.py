"""
==============================================================================
setup.py (kitting_vision)
비전 노드 패키지의 설치 정보다. colcon build가 이 파일을 읽는다.

[사용] 저장소 루트에서:  colcon build --packages-select kitting_vision
[주의] 여기 적은 실행 이름이 `ros2 run kitting_vision <이름>`과
       launch 파일(kitting_bringup)의 executable이 된다.
[근거] D05 4절 (패키지 구성), D08 2절
==============================================================================
"""

from setuptools import find_packages, setup

#: 패키지 이름. package.xml, setup.cfg, resource/ 파일 이름과 같아야 한다.
PACKAGE_NAME = "kitting_vision"

setup(
    name=PACKAGE_NAME,
    version="0.1.0",
    # test 폴더는 설치하지 않는다.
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
    description="FR5 선물 세트 키팅 로봇: 비전 노드와 Hand-Eye TF 발행 (파트 A)",
    license="TODO: License declaration",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            # <실행 이름> = <모듈 경로>:<함수>. 노드 이름은 kitting_vision 이다.
            "vision = kitting_vision.node:main",
        ],
    },
)
