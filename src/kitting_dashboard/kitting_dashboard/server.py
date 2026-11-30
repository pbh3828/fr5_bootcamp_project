"""HTTP로 정적 자산을 제공하고 WebSocket으로 표시용 관절 상태를 보낸다 (D06)."""
import argparse
import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path

import yaml
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from .joint_state import JointStateStore
from .ros_bridge import RosBridge
from .webcam_state import WebcamState


def resource_paths():
    package = Path(__file__).resolve().parents[1]
    if (package / 'static').is_dir():
        return package / 'static', package.parent / 'kitting_bringup/config/dashboard.yaml'
    from ament_index_python.packages import get_package_share_directory
    share = Path(get_package_share_directory('kitting_dashboard'))
    return share / 'static', share / 'config/dashboard.yaml'


def load_config(path=None):
    _, default = resource_paths()
    with Path(path or os.environ.get('KITTING_DASHBOARD_CONFIG', default)).open() as stream:
        config = yaml.safe_load(stream)
    if config['broadcast_hz'] <= 0 or config['stale_timeout_s'] <= 0:
        raise ValueError('broadcast_hz와 stale_timeout_s는 양수여야 한다.')
    if len(config['joint_names']) != len(set(config['joint_names'])):
        raise ValueError('joint_names는 중복될 수 없다.')
    return config


def create_app(config=None, store=None, enable_ros=True):
    config = config or load_config()
    static, _ = resource_paths()
    store = store or JointStateStore(config['joint_names'], config['stale_timeout_s'])
    webcam = WebcamState(config['webcam_timeout_s'])
    bridge = RosBridge(store, config['joint_topic'], webcam, config['webcam_topic'])

    @asynccontextmanager
    async def lifespan(app):
        if enable_ros:
            bridge.start()
        try:
            yield
        finally:
            if enable_ros:
                await asyncio.to_thread(bridge.stop)

    app = FastAPI(title='Kitting Dashboard', lifespan=lifespan)
    app.state.joint_store = store

    @app.get('/api/health')
    async def health():
        return dict(server='READY', joint_topic=config['joint_topic'],
                    webcam=webcam.snapshot(store.snapshot()['ros_status'] == 'SUBSCRIBED'), **store.snapshot())

    @app.get('/api/webcam-config')
    async def webcam_config():
        return dict(image_topic=config['webcam_topic'], video_port=config['video_port'],
                    publish_fps=config['webcam_publish_fps'], jpeg_quality=config['webcam_jpeg_quality'],
                    request_timeout_s=config['webcam_request_timeout_s'], status_interval_s=config['webcam_status_interval_s'])

    @app.get('/api/viewer-config')
    async def viewer_config():
        return dict(model_url=config['model_url'], packages=config['model_packages'],
                    joint_names=config['joint_names'], joint_topic=config['joint_topic'],
                    stale_timeout_s=config['stale_timeout_s'])

    @app.websocket('/ws/joint-states')
    async def joint_states(socket: WebSocket):
        # 같은 서버의 화면과 Origin이 없는 ROS 검증 클라이언트만 허용한다.
        origin = socket.headers.get('origin')
        if origin and origin not in ('http://' + socket.headers.get('host', ''),
                                     'https://' + socket.headers.get('host', '')):
            await socket.close(code=1008)
            return
        await socket.accept()
        try:
            while True:
                await socket.send_json(store.snapshot())
                try:
                    await asyncio.wait_for(socket.receive_text(), timeout=1 / config['broadcast_hz'])
                except asyncio.TimeoutError:
                    pass
        except (WebSocketDisconnect, OSError):
            pass

    @app.get('/')
    async def home():
        return RedirectResponse('/index.html')

    app.mount('/', StaticFiles(directory=static, html=True), name='static')
    return app


def main():
    import uvicorn
    parser = argparse.ArgumentParser(description='FR5 표시용 대시보드 서버')
    parser.add_argument('--config')
    parser.add_argument('--host')
    parser.add_argument('--port', type=int)
    args = parser.parse_args()
    config = load_config(args.config)
    uvicorn.run(create_app(config), host=args.host or config['host'],
                port=args.port if args.port is not None else config['port'])


if __name__ == '__main__':
    main()
