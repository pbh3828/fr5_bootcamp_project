// main에서도 camera와 같은 서버·관절·웹캠·D435 상태를 표시한다.
(() => {
  const server = document.querySelector('#server-connection');
  const joint = document.querySelector('#joint-connection');
  let timer, controller, stopped = false;
  function setState(serverState, jointState) {
    server.dataset.state = serverState;
    joint.dataset.state = jointState;
    joint.querySelector('.connection-label').textContent =
      jointState === 'RECEIVING' ? '관절 수신' : '관절 대기';
  }
  async function update() {
    if (!['http:', 'https:'].includes(location.protocol)) {
      setState('UNAVAILABLE', 'WAITING');
      return;
    }
    controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 3000);
    try {
      const response = await fetch('/api/health', {signal: controller.signal, cache: 'no-store'});
      if (!response.ok) throw new Error('서버 상태 확인 실패');
      const status = await response.json();
      setState(status.server === 'READY' ? 'RECEIVING' : 'UNAVAILABLE', status.state);
      document.querySelector('#webcam-connection').dataset.state = status.webcam?.state || 'WAITING';
      const realsense = document.querySelector('#realsense-connection');
      if (realsense) realsense.dataset.state = status.realsense?.state || 'WAITING';
    } catch {
      setState('UNAVAILABLE', 'WAITING');
      document.querySelector('#webcam-connection').dataset.state = 'UNAVAILABLE';
      const realsense = document.querySelector('#realsense-connection');
      if (realsense) realsense.dataset.state = 'UNAVAILABLE';
    } finally {
      clearTimeout(timeout);
      if (!stopped) timer = setTimeout(update, 1000);
    }
  }
  window.addEventListener('pagehide', () => { stopped = true; clearTimeout(timer); controller?.abort(); });
  update();
})();
