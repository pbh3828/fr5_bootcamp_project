"""
==============================================================================
webfiles.py
화면 파일(static 폴더의 HTML, CSS, JS)을 찾고, 요청한 경로가 그 폴더 안인지 확인한다.

화면 파일은 kitting_dashboard/static/ 에 있고 setup.py 가 두 곳에 설치한다.
  1) 파이썬 패키지 안 (package_data)            … site-packages/kitting_dashboard/static
  2) share/kitting_dashboard/static (data_files) … ROS 패키지의 관례 위치
find_static_dir() 는 파라미터 → 1) → 2) 순서로 찾으므로 colcon build 뒤에도,
--symlink-install 로 빌드해도, 소스 폴더에서 바로 돌려도 찾는다.

[사용] static_dir = find_static_dir("");  path = resolve_static(static_dir, "js/core.js")
[근거] D11 2.3 (정적 HTML·CSS·JS, 빌드 도구 없음), D11 9.2 (GET /)
[설계서와의 차이] 없음
==============================================================================
"""

from __future__ import annotations

from pathlib import Path

#: 화면의 첫 파일 이름. 이 파일이 있어야 화면 폴더로 본다
INDEX_FILE = "index.html"

#: 확장자 → HTTP Content-Type. 표에 없는 확장자는 내려주지 않는다 (resolve_static 이 None)
MEDIA_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".ico": "image/x-icon",
}


def media_type(path: Path) -> str:
    """파일 확장자에 맞는 Content-Type. 모르면 application/octet-stream."""
    return MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")


def _share_static_dir() -> Path | None:
    """설치된 share/kitting_dashboard/static 을 찾는다. ROS 환경이 아니면 None."""
    try:
        # 함수 안에서 import 한다. ROS 가 없는 PC(시험, 화면만 고칠 때)에서도 이 파일을
        # import 할 수 있게 하려는 것이다.
        from ament_index_python.packages import get_package_share_directory

        return Path(get_package_share_directory("kitting_dashboard")) / "static"
    except Exception:  # noqa: BLE001  패키지를 못 찾는 모든 경우를 '없음'으로 본다
        return None


def find_static_dir(param: str = "") -> Path:
    """화면 파일 폴더를 찾는다.

    [호출] kitting_dashboard 가 시작할 때 한 번
    [인자] param: 노드의 web_dir 파라미터. 비우면 설치 위치에서 찾는다
    [반환] index.html 이 들어 있는 폴더
    [예외] 어디에도 없으면 FileNotFoundError (노드가 이유를 남기고 시작을 멈춘다)
    """
    candidates: list[Path] = []
    if param:
        candidates.append(Path(param).expanduser())
    candidates.append(Path(__file__).resolve().parent / "static")
    share = _share_static_dir()
    if share is not None:
        candidates.append(share)
    for folder in candidates:
        if (folder / INDEX_FILE).is_file():
            return folder
    tried = ", ".join(str(c) for c in candidates)
    raise FileNotFoundError(f"화면 파일({INDEX_FILE})을 찾지 못했습니다. 찾아본 곳: {tried}")


def resolve_static(static_dir: Path, relative: str) -> Path | None:
    """요청한 경로를 화면 폴더 안의 파일로 바꾼다.

    [호출] web.py 의 GET /static/{경로}
    [인자] relative: URL 의 경로 부분. 예: "js/core.js"
    [반환] 파일 경로. 폴더 밖을 가리키거나("../"), 파일이 없거나, 내려줄 수 없는 확장자면
           None (web.py 가 404 로 돌려준다)
    [!] resolve() 로 실제 경로를 구한 뒤 화면 폴더 안인지 본다. 이 확인을 빼면
        "/static/../../etc/passwd" 같은 요청으로 다른 파일을 읽을 수 있다.
    """
    root = static_dir.resolve()
    path = (root / relative).resolve()
    if root != path and root not in path.parents:
        return None
    if not path.is_file() or path.suffix.lower() not in MEDIA_TYPES:
        return None
    return path
