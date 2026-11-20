"""
==============================================================================
setup.py (kitting_fake)
가짜 노드 패키지의 설치 정보다. colcon build가 이 파일을 읽는다.

[사용] 저장소 루트에서:  colcon build --packages-select kitting_fake
[주의] 노드 파일을 추가하면 entry_points의 console_scripts에도 한 줄 더한다.
       여기 적은 이름이 `ros2 run kitting_fake <이름>`과 launch의 executable이 된다.
[근거] D06 9.1 (가짜 노드 4개)
==============================================================================
"""

from setuptools import find_packages, setup

#: 패키지 이름. package.xml, setup.cfg, resource/ 파일 이름과 같아야 한다.
PACKAGE_NAME = "kitting_fake"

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
    maintainer="박준영",
    maintainer_email="todo@todo.todo",
    description="FR5 선물 세트 키팅 로봇: 가짜 노드와 오류 주입 (mode:=fake)",
    license="TODO: License declaration",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            # <실행 이름> = <모듈 경로>:<함수>. launch 파일(kitting_bringup)과 약속한 이름이다.
            "fake_vision = kitting_fake.fake_vision:main",
            "fake_motion = kitting_fake.fake_motion:main",
            "fake_webcam = kitting_fake.fake_webcam:main",
            "fake_cmd_server = kitting_fake.fake_cmd_server:main",
        ],
    },
)
