// URDF는 브라우저에서만 그린다. 수신한 rad 관절값을 표시하며 제어 명령은 보내지 않는다.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import URDFLoader from 'urdf-loader';
import { SVGRenderer } from 'three/addons/renderers/SVGRenderer.js';

const viewport = document.querySelector('#robot-viewport');
const status = document.querySelector('#robot-stream-status');
const modelStatus = document.querySelector('#robot-model-status');
const serverStatus = document.querySelector('#server-connection');
const sourceStatus = document.querySelector('#joint-connection');
const rows = document.querySelector('#robot-joints');
let robot, latest, config, socket, retryTimer, lastPacketAt = 0;
let modelFailed = false;
let dirty = true;
const stateLabels = {RECEIVING: '관절 데이터 수신 중', WAITING: '관절 데이터 대기',
  STALE: '관절 데이터 수신 끊김', UNAVAILABLE: 'ROS 연결 대기'};
function displayState(state, label) {
  status.textContent = label || stateLabels[state] || '서버 연결 대기';
  status.dataset.state = state;
  sourceStatus.dataset.state = state;
  sourceStatus.querySelector('.connection-label').textContent = state === 'RECEIVING' ? '관절 수신' : '관절 대기';
}
function applyPacket(packet) {
  latest = packet;
  displayState(packet.state);
  document.querySelector('#robot-source').textContent = `ROS 토픽: ${config.joint_topic}`;
  document.querySelector('#robot-age').textContent = packet.age_s === null ? '—' : `${packet.age_s.toFixed(1)}초 전`;
  // 관절 이름으로 매핑한다. 배열 순서에 의존하거나 단위를 추측하지 않는다.
  if (robot && packet.units === 'rad') {
    for (const name of config.joint_names) {
      const angle = packet.positions[name];
      if (Number.isFinite(angle) && robot.setJointValue(name, angle)) dirty = true;
      const field = document.getElementById(`joint-${name}`);
      if (field) field.textContent = Number.isFinite(angle) ? `${THREE.MathUtils.radToDeg(angle).toFixed(1)}°` : '—';
    }
  }
  // 그리퍼 간격(mm)을 손가락 관절값(m)으로 바꾼다. 관절값은 열린 자리에서 한쪽 손가락이 닫힌 거리다.
  // 측정값이 없으면 손대지 않는다. 처음에는 URDF 기본인 열린 모습이고, 끊긴 뒤에는 마지막 모습이 남는다.
  const gripper = packet.gripper;
  if (robot && gripper && gripper.measured && Number.isFinite(gripper.width_mm)) {
    const open = config.gripper_open_width_mm;
    const closed = Math.min(Math.max((open - gripper.width_mm) / 2, 0), open / 2) / 1000;
    for (const name of config.gripper_joints || []) {
      if (robot.joints[name] && robot.setJointValue(name, closed)) dirty = true;
    }
  }
}
function connect() {
  socket = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws/joint-states`);
  socket.onopen = () => { serverStatus.dataset.state = 'RECEIVING'; };
  socket.onmessage = event => {
    try { const packet = JSON.parse(event.data); lastPacketAt = performance.now(); applyPacket(packet); }
    catch (error) { console.error('관절 데이터 처리 실패', error); }
  };
  socket.onclose = () => {
    serverStatus.dataset.state = 'UNAVAILABLE';
    displayState('UNAVAILABLE', '서버 연결 끊김 · 재연결 중');
    retryTimer = setTimeout(connect, 2000);
  };
  socket.onerror = () => socket.close();
}
async function start() {
  const response = await fetch('/api/viewer-config');
  if (!response.ok) throw new Error('표시 설정을 읽을 수 없습니다.');
  config = await response.json();
  rows.replaceChildren();
  for (const name of config.joint_names) {
    const row = document.createElement('div');
    const label = document.createElement('dt'); label.textContent = name;
    const value = document.createElement('dd'); value.id = `joint-${name}`; value.textContent = '—';
    row.append(label, value); rows.append(row);
  }
  // WebGL 사용 불가 환경에서도 ROS 연결 안내는 제공한다.
  connect();
  setInterval(() => {
    if (lastPacketAt && performance.now() - lastPacketAt > config.stale_timeout_s * 1000) {
      displayState('STALE', '서버 데이터 지연 · 마지막 자세 유지');
    }
  }, 500);
  let renderer, software = false;
  try {
    renderer = new THREE.WebGLRenderer({antialias: true, alpha: false});
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  } catch (error) {
    // VirtualBox에서 WebGL 초기화가 실패해도 같은 URDF를 SVG로 표시한다.
    software = true; renderer = new SVGRenderer(); renderer.setQuality('low');
    console.warn('WebGL 대신 SVG 표시를 사용합니다.');
  }
  renderer.setClearColor(new THREE.Color(0xeaf0f6));
  renderer.domElement.setAttribute('aria-label', 'FR5 3D 로봇 모델. 마우스로 회전하고 휠로 확대합니다.');
  viewport.prepend(renderer.domElement);
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(40, 1, 0.01, 100);
  camera.up.set(0, 0, 1);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = !software;
  controls.addEventListener('change', () => { dirty = true; });
  scene.add(new THREE.HemisphereLight(0xffffff, 0x566477, 1.0));
  const light = new THREE.DirectionalLight(0xffffff, 0.8); light.position.set(2, -3, 4); scene.add(light);
  const grid = new THREE.GridHelper(2, 20, 0x9baec3, 0xcdd8e3);
  grid.rotation.x = Math.PI / 2; grid.position.z = -0.003; scene.add(grid);
  scene.add(new THREE.AxesHelper(0.15));
  let modelSize = 1;
  function fitView() {
    const box = robot ? new THREE.Box3().setFromObject(robot) : new THREE.Box3(new THREE.Vector3(-.3,-.3,0), new THREE.Vector3(.3,.3,1));
    const center = box.getCenter(new THREE.Vector3());
    const size = box.getSize(new THREE.Vector3()); modelSize = Math.max(size.x,size.y,size.z,0.5);
    const distance = modelSize / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov/2))) / Math.min(camera.aspect,1) * 1.35;
    camera.position.copy(center).add(new THREE.Vector3(1,-1,.75).normalize().multiplyScalar(distance));
    controls.target.copy(center); controls.minDistance = modelSize*.3; controls.maxDistance = modelSize*10; controls.update();
  }
  const observer = new ResizeObserver(() => {
    const {width,height} = viewport.getBoundingClientRect();
    if (!width || !height) return;
    renderer.setSize(width,height); camera.aspect = width/height; camera.updateProjectionMatrix(); fitView();
  }); observer.observe(viewport);
  fitView();
  document.querySelector('#reset-robot-view').addEventListener('click', fitView);
  const manager = new THREE.LoadingManager();
  manager.onError = url => { modelFailed = true; modelStatus.textContent = '모델 파일 로딩 실패 · 새로고침해 주세요'; console.error('모델 로딩 실패', url); };
  manager.onLoad = () => {
    if (modelFailed || !robot) return;
    fitView(); modelStatus.textContent = 'FR5 · 마우스 회전 / 휠 확대';
    viewport.dataset.loaded = 'true';
    if (software) modelStatus.textContent += ' · 호환 모드';
    dirty = true;
  };
  const loader = new URDFLoader(manager);
  loader.packages = config.packages;
  loader.load(config.model_url, loadedRobot => {
    robot = loadedRobot;
    // 실제 측정값을 기다리는 동안 URDF 기본 자세만 표시한다.
    scene.add(robot);
    const missing = config.joint_names.filter(name => !robot.joints[name]);
    if (missing.length) { modelFailed = true; modelStatus.textContent = `모델 관절 이름 불일치: ${missing.join(', ')}`; }
    if (latest) applyPacket(latest);
  }, undefined, error => { modelFailed = true; modelStatus.textContent = 'URDF 로딩 실패'; console.error(error); });
  let animationId, previousFrame = 0;
  function animate(now) {
    animationId = requestAnimationFrame(animate);
    if (software && now - previousFrame < 100) return;
    controls.update();
    if (!software || dirty) { renderer.render(scene,camera); dirty = false; previousFrame = now; }
  }
  animationId = requestAnimationFrame(animate);
  window.addEventListener('pagehide', () => { observer.disconnect(); cancelAnimationFrame(animationId); renderer.dispose?.(); controls.dispose(); });
}
window.addEventListener('pagehide', () => { clearTimeout(retryTimer); if(socket) { socket.onclose = null; socket.close(); } });
start().catch(error => { modelStatus.textContent = '모델 표시 실패 · HTTP 서버 또는 WebGL을 확인해 주세요'; console.error(error); });
