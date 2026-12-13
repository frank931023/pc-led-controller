/**
 * Dragging carts in the 3D view (setup mode only).
 *
 * A target (carts.js) is one cart:
 *   { key, group, planeY, axes: { x: {min, max}, z: {min, max} }, get(axis), set(axis, v) }
 *   in scene metres; only the scene axes it moves along are listed. get / set go through the
 *   cart, so a slider and a drag always agree on where it is.
 *
 * How dragging works:
 *   1. pointerdown uses a raycaster to find which draggable group was hit
 *   2. build a **horizontal** plane through the object (normal pointing up)
 *   3. pointermove intersects the ray with the plane, keeps only the allowed axes and clamps them
 *
 * Why a plane instead of mouse deltas: under perspective projection deltas convert inaccurately,
 * while a plane intersection follows the cursor exactly however the camera is turned.
 */
import * as THREE from 'three';
import { clamp, CONFIG as C } from './config.js';

export function createInteraction({ renderer, camera, controls, targets }) {
  const raycaster = new THREE.Raycaster();
  const pointer = new THREE.Vector2();
  const plane = new THREE.Plane();
  const hit = new THREE.Vector3();
  const offset = new THREE.Vector3();

  let dragging = null;
  let hovered = null;
  //: Live mode turns dragging off completely: the 3D view shows where the real rig is, so pushing it
  //  with the mouse would only fool you. OrbitControls keep working, so the view can still be rotated.
  let enabled = true;

  const byKey = Object.fromEntries(targets.map((t) => [t.key, t]));
  const value = (t, axis) => (t.axes[axis] ? t.get(axis) : t.group.position[axis]);

  function updatePointer(ev) {
    const r = renderer.domElement.getBoundingClientRect();
    pointer.x = ((ev.clientX - r.left) / r.width) * 2 - 1;
    pointer.y = -((ev.clientY - r.top) / r.height) * 2 + 1;
  }

  function pick() {
    raycaster.setFromCamera(pointer, camera);
    const hits = raycaster.intersectObjects(targets.map((t) => t.group), true);
    if (!hits.length) return null;
    let o = hits[0].object;
    while (o && !o.userData?.draggable) o = o.parent;
    return o ? byKey[o.userData.draggable] : null;
  }

  function setHighlight(t, on) {
    if (!t) return;
    t.group.traverse((o) => {
      if (!o.isMesh || !o.material?.emissive) return;
      if (on) {
        if (o.userData._emi === undefined) o.userData._emi = o.material.emissive.getHex();
        o.material.emissive.setHex(C.highlight);
      } else if (o.userData._emi !== undefined) {
        o.material.emissive.setHex(o.userData._emi);
      }
    });
  }

  function onDown(ev) {
    if (!enabled || ev.button !== 0) return;
    updatePointer(ev);
    const t = pick();
    if (!t) return;

    dragging = t;
    controls.enabled = false;                 // don't orbit the camera while dragging an object
    renderer.domElement.style.cursor = 'grabbing';

    const anchor = new THREE.Vector3(value(t, 'x'), t.planeY, value(t, 'z'));
    plane.setFromNormalAndCoplanarPoint(new THREE.Vector3(0, 1, 0), anchor);
    raycaster.setFromCamera(pointer, camera);
    if (raycaster.ray.intersectPlane(plane, hit)) offset.set(anchor.x - hit.x, 0, anchor.z - hit.z);
    else offset.set(0, 0, 0);
    ev.preventDefault();
  }

  function onMove(ev) {
    if (!enabled) return;
    updatePointer(ev);

    if (!dragging) {
      const t = pick();
      if (t !== hovered) {
        setHighlight(hovered, false);
        hovered = t;
        setHighlight(hovered, true);
        renderer.domElement.style.cursor = t ? 'grab' : 'default';
      }
      return;
    }

    raycaster.setFromCamera(pointer, camera);
    if (!raycaster.ray.intersectPlane(plane, hit)) return;
    for (const [axis, range] of Object.entries(dragging.axes)) {
      dragging.set(axis, clamp(hit[axis] + offset[axis], range.min, range.max));
    }
  }

  function onUp() {
    if (!dragging) return;
    controls.enabled = true;
    renderer.domElement.style.cursor = hovered ? 'grab' : 'default';
    dragging = null;
  }

  const el = renderer.domElement;
  el.addEventListener('pointerdown', onDown);
  window.addEventListener('pointermove', onMove);
  window.addEventListener('pointerup', onUp);
  window.addEventListener('pointercancel', onUp);

  return {
    /** Turn dragging on/off. Turning it off also clears the hover highlight and cursor. */
    setEnabled(v) {
      enabled = !!v;
      if (!enabled) {
        setHighlight(hovered, false);
        hovered = null;
        dragging = null;
        controls.enabled = true;
        renderer.domElement.style.cursor = 'default';
      }
    },
    dispose() {
      el.removeEventListener('pointerdown', onDown);
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onUp);
    },
  };
}
