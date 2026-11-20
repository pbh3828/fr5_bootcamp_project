"""
==============================================================================
setup.py (kitting_dashboard)
대시보드 서버와 기록 노드 패키지의 설치 정보다. colcon build가 이 파일을 읽는다.

[사용] 저장소 루트에서:  colcon build --packages-select kitting_dashboard
[주의] 1) 여기 적은 실행 이름이 `ros2 run kitting_dashboard <이름>` 과
          launch 파일(kitting_bringup)의 executable 이 된다.
       2) 화면 파일(HTML, CSS, JS)은 kitting_dashboard/static/ 에 있고 두 곳에 설치한다.
          - package_data: 파이썬 패키지 안 (site-packages/kitting_dashboard/static)
          - data_files  : share/kitting_dashboard/static (ROS 패키지의 관례 위치)
          실행할 때는 webfiles.find_static_dir() 가 둘 중 있는 곳을 찾는다.
          static/ 아래에 폴더를 더하면 STATIC_DIRS 에 한 줄 더한다.
[근거] D05 7.1 (패키지 구성), D10 2.1, D11 2.3 (정적 화면 파일, 빌드 도구 없음)
==============================================================================
"""

from glob import glob

from setuptools import find_packages, setup

#: 패키지 이름. package.xml, setup.cfg, resource/ 파일 이름과 같아야 한다.
PACKAGE_NAME = "kitting_dashboard"

#: 화면 파일이 있는 폴더들 (kitting_dashboard/static 기준 상대 경로). "" 는 static 바로 아래다.
STATIC_DIRS = ["", "js"]


def static_data_files() -> list[tuple[str, list[str]]]:
    """화면 파일을 share/kitting_dashboard/static 아래에 같은 폴더 구조로 설치할 목록."""
    entries = []
    for sub in STATIC_DIRS:
        source = "/".join(part for part in (PACKAGE_NAME, "static", sub) if part)
        target = "/".join(part for part in ("share", PACKAGE_NAME, "static", sub) if part)
        # glob: 폴더 안에서 무늬(*.html 등)에 맞는 파일 이름을 모두 찾는다.
        files = [f for pattern in ("*.html", "*.css", "*.js") for f in glob(f"{source}/{pattern}")]
        if files:
            entries.append((target, sorted(files)))
    return entries


setup(
    name=PACKAGE_NAME,
    version="0.1.0",
    # test 폴더는 설치하지 않는다.
    packages=find_packages(exclude=["test"]),
    # 파이썬 패키지 안에 화면 파일을 함께 넣는다 (.py 가 아닌 파일은 적어야 들어간다).
    package_data={PACKAGE_NAME: ["static/*.html", "static/*.css", "static/js/*.js"]},
    data_files=[
        # ament가 패키지를 찾을 때 쓰는 표식 파일
        ("share/ament_index/resource_index/packages", ["resource/" + PACKAGE_NAME]),
        ("share/" + PACKAGE_NAME, ["package.xml"]),
        *static_data_files(),  # * : 목록의 항목을 풀어서 넣는다
    ],
    install_requires=["setuptools"],
    # 화면 파일을 경로로 읽으므로 압축된 egg 로 설치하지 않는다.
    zip_safe=False,
    maintainer="MakingRobot",
    maintainer_email="todo@todo.todo",
    description="FR5 선물 세트 키팅 로봇: 대시보드 서버와 기록 노드 (파트 D)",
    license="TODO: License declaration",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            # <실행 이름> = <모듈 경로>:<함수>. 노드 이름은 kitting_dashboard, kitting_recorder 다.
            "dashboard = kitting_dashboard.node:main",
            "recorder = kitting_dashboard.recorder:main",
        ],
    },
)
