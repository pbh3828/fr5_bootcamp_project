// 영상은 web_video_server(:8080)에서 받고 상태는 ROS 수신 시각으로 검증한다.
// Humble 영상 서버가 토픽 경로를 URL 디코딩하지 않으므로 슬래시는 원문을 유지한다.
// [이력] 12-03 박봉현: 오른쪽 위 [원본]/[사람 검출] 버튼. 사람 검출은 person_guard 가 내는
//        /person_guard/image (사람 상자·ROI 를 그린 영상)를 같은 영상 서버로 받는다.
(() => {
  const image = document.querySelector('#webcam-image');
  const placeholder = document.querySelector('#webcam-placeholder');
  const message = document.querySelector('#webcam-stream-status');
  const badge = document.querySelector('#webcam-connection');
  const modeButtons = [...document.querySelectorAll('#webcam-mode [data-mode]')];
  const GUARD_TOPIC = '/person_guard/image';
  let config, streamUrl, snapshotUrl, timer, probe, stopped = false, active = false;
  let mode = 'raw';
  try { if (localStorage.getItem('webcam-mode') === 'guard') mode = 'guard'; } catch {}
  function show(state, text) {
    badge.dataset.state = state;
    message.textContent = text;
    message.dataset.state = state;
    if (state !== 'RECEIVING') {
      active = false; image.hidden = true; image.removeAttribute('src'); placeholder.hidden = false;
    } else {
      if (!active) { image.src = streamUrl.href.replace(/%2F/gi, '/'); active = true; }
      image.hidden = false; placeholder.hidden = true;
    }
  }
  function probeSnapshot() {
    return new Promise(resolve => {
      probe = new Image();
      const timeout = setTimeout(() => finish(false), config.request_timeout_s * 1000);
      function finish(ok) { clearTimeout(timeout); probe.onload = probe.onerror = null; probe.removeAttribute('src'); resolve(ok); }
      probe.onload = () => finish(probe.naturalWidth > 0);
      probe.onerror = () => finish(false);
      const url = new URL(snapshotUrl); url.searchParams.set('_', Date.now()); probe.src = url.href.replace(/%2F/gi, '/');
    });
  }
  function topic() { return mode === 'guard' ? GUARD_TOPIC : config.image_topic; }
  function buildUrls() {
    // 다른 PC에서도 localhost가 아닌 현재 접속한 Ubuntu 호스트로 영상을 요청한다.
    streamUrl = new URL(location.origin); streamUrl.port = String(config.video_port); streamUrl.pathname = '/stream';
    streamUrl.search = new URLSearchParams({topic:topic(), type:'mjpeg', quality:String(config.jpeg_quality), qos_profile:'sensor_data'});
    snapshotUrl = new URL(streamUrl); snapshotUrl.pathname = '/snapshot'; snapshotUrl.searchParams.set('type','jpeg');
  }
  function setMode(next) {
    mode = next;
    try { localStorage.setItem('webcam-mode', mode); } catch {}
    modeButtons.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.mode === mode)));
    if (!config) return;
    buildUrls();
    active = false; image.removeAttribute('src');  // 다음 refresh 에서 새 토픽으로 다시 연다
    clearTimeout(timer); refresh();
  }
  modeButtons.forEach(button => button.addEventListener('click', () => setMode(button.dataset.mode)));
  async function refresh() {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), config.request_timeout_s * 1000);
    try {
      const response = await fetch('/api/health', {cache: 'no-store', signal: controller.signal});
      if (!response.ok) throw new Error('서버 오류');
      const health = await response.json();
      const state = health.webcam?.state || 'UNAVAILABLE';
      if (state !== 'RECEIVING') {
        show(state, state === 'STALE' ? '영상 수신 끊김 · C922 연결을 확인해 주세요' : 'C922 영상 대기 · 웹캠 실행을 확인해 주세요');
      } else if (active || await probeSnapshot()) {
        // [이력] 12-03 박봉현: 이미 영상이 나오고 있으면 스냅샷 확인을 하지 않는다. 매초 스냅샷을 열면
        // 브라우저의 같은 서버(8080) 동시 연결 수(6)를 넘겨 확인이 시간 초과 → 영상을 끊고 다시 여는
        // 일이 반복됐다 (끊김). 영상이 실제로 끊기면 <img> error 가 알려 준다.
        show('RECEIVING', mode === 'guard'
          ? `사람 검출 · 빨간 상자 = 정지 대상, 초록 = 무시, 테두리 = 감시 영역`
          : `C922 · ${health.webcam.width} × ${health.webcam.height} · 최대 ${config.publish_fps}fps`);
      } else {
        show('UNAVAILABLE', mode === 'guard'
          ? '사람 검출 영상 없음 · bringup 을 person_guard:=true 로 켰는지 확인해 주세요'
          : '영상 서버 연결 대기 · 8080 포트를 확인해 주세요');
      }
    } catch {
      show('UNAVAILABLE', '대시보드 서버 연결 끊김');
    } finally {
      clearTimeout(timeout);
      if (!stopped) timer = setTimeout(refresh, config.status_interval_s * 1000);
    }
  }
  async function start() {
    if (!['http:', 'https:'].includes(location.protocol)) throw new Error('HTTP 서버 주소로 열어 주세요');
    const response = await fetch('/api/webcam-config');
    if (!response.ok) throw new Error('웹캠 설정을 불러올 수 없습니다. 대시보드 서버를 재시작해 주세요');
    config = await response.json();
    modeButtons.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.mode === mode)));
    buildUrls();
    image.addEventListener('error', () => show('UNAVAILABLE', '영상 연결 끊김 · 재연결 중'));
    refresh();
  }
  window.addEventListener('pagehide', () => { stopped = true; clearTimeout(timer); image.removeAttribute('src'); probe?.removeAttribute('src'); });
  start().catch(error => show('UNAVAILABLE', error.message));
})();
