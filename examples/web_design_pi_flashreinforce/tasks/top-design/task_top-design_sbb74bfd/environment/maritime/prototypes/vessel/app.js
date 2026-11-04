import * as THREE from '../../vendor/three.module.min.js';
const sceneHost = document.querySelector('#scene');
const scene = new THREE.Scene();
scene.background = new THREE.Color('#112c35');
const camera = new THREE.PerspectiveCamera(55, innerWidth/innerHeight, .1, 100);
camera.position.set(0,0,7);
const renderer = new THREE.WebGLRenderer({antialias:true});
renderer.setPixelRatio(devicePixelRatio);
renderer.setSize(sceneHost.clientWidth, sceneHost.clientHeight);
sceneHost.append(renderer.domElement);
const sun = new THREE.DirectionalLight('#ead6ac',4); sun.position.set(3,4,6); scene.add(sun);
scene.add(new THREE.AmbientLight('#bbd8cc',1));
const heroObject = new THREE.Mesh(new THREE.TorusKnotGeometry(1.5,.28,256,64),new THREE.MeshStandardMaterial({color:'#8ea38b',roughness:.26,metalness:.7}));
scene.add(heroObject);
function renderHero(t) {
  heroObject.rotation.y=t*.0002;
  heroObject.rotation.z=Math.sin(t*.0003)*.2;
  renderer.render(scene,camera);
  requestAnimationFrame(renderHero);
}
requestAnimationFrame(renderHero);
window.addEventListener('resize',()=>{ camera.aspect=sceneHost.clientWidth/sceneHost.clientHeight; camera.updateProjectionMatrix(); renderer.setSize(sceneHost.clientWidth,sceneHost.clientHeight); });

const stage = document.querySelector('#inspection-stage');
const inspectScene = new THREE.Scene();
const inspectCamera = new THREE.PerspectiveCamera(45,stage.clientWidth/stage.clientHeight,.1,50);
inspectCamera.position.z=5;
const inspectRenderer = new THREE.WebGLRenderer({antialias:true,alpha:true});
inspectRenderer.setPixelRatio(devicePixelRatio);
inspectRenderer.setSize(stage.clientWidth,stage.clientHeight);
stage.append(inspectRenderer.domElement);
const lamp = new THREE.DirectionalLight('#fff1d2',2); lamp.position.set(2,3,5); inspectScene.add(lamp);
inspectScene.add(new THREE.AmbientLight('#ccdfd4',1.5));
const textureLoader = new THREE.TextureLoader();
const materials = {};
for (const button of document.querySelectorAll('[data-object]')) {
  const id = button.dataset.object;
  materials[id]=new THREE.MeshStandardMaterial({map:textureLoader.load(`../../assets/scans/${id}.webp`),roughness:.7});
}
const shapes = {
 lead:new THREE.CylinderGeometry(.3,.6,2,64),
 ledger:new THREE.BoxGeometry(2,1.52,.15),
 chart:new THREE.PlaneGeometry(2.4,1.824,40,40),
 oilskin:new THREE.BoxGeometry(2,1.52,.06),
 shutter:new THREE.BoxGeometry(2,1.52,.25)
};
let object = new THREE.Mesh(shapes.lead,materials.lead); inspectScene.add(object);
for (const button of document.querySelectorAll('[data-object]')) button.addEventListener('click',()=>{
  inspectScene.remove(object);
  object = new THREE.Mesh(shapes[button.dataset.object],materials[button.dataset.object]); inspectScene.add(object);
  document.querySelectorAll('[data-object]').forEach(b=>b.setAttribute('aria-pressed',String(b===button)));
  document.querySelector('#inspection-status').textContent=button.textContent+' · schematic view';
});
let dragging=false,lastX=0;
stage.addEventListener('pointerdown',e=>{ dragging=true;lastX=e.clientX;stage.setPointerCapture(e.pointerId); });
stage.addEventListener('pointermove',e=>{ if(dragging){object.rotation.y+=(e.clientX-lastX)*.015;lastX=e.clientX;} });
stage.addEventListener('pointerup',()=>dragging=false);
document.querySelector('#inspection-light').addEventListener('input',e=>lamp.intensity=Number(e.target.value));
document.querySelector('#zoom-in').onclick=()=>inspectCamera.position.z=Math.max(2,inspectCamera.position.z-.5);
document.querySelector('#zoom-out').onclick=()=>inspectCamera.position.z=Math.min(9,inspectCamera.position.z+.5);
function renderInspection(){inspectRenderer.render(inspectScene,inspectCamera);requestAnimationFrame(renderInspection);}
requestAnimationFrame(renderInspection);
window.addEventListener('resize',()=>{inspectCamera.aspect=stage.clientWidth/stage.clientHeight;inspectCamera.updateProjectionMatrix();inspectRenderer.setSize(stage.clientWidth,stage.clientHeight);});

const captions = [...document.querySelectorAll('.drifting-caption')];
window.addEventListener('scroll',()=>{
  const offset=scrollY*.22;
  captions.forEach(caption=>caption.style.transform=`translate3d(0,${offset}px,0)`);
},{passive:true});
