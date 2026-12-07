/**
 * Interaction: mouse dragging + sidebar sliders, kept in sync both ways.
 *
 * Supports one-axis and two-axis dragging:
 *   axes: { x: {min,max} }              -> left/right only
 *   axes: { z: {min,max} }              -> front/back only
 *   axes: { x: {...}, z: {...} }        -> free on both axes, each clamped to its range
 *
 * How dragging works:
 *   1. mousedown uses a raycaster to find which draggable group was hit
 *   2. build a **horizontal** plane (through the object, normal pointing up)
 *      -- most intuitive for things on the floor; vertical-only objects use a camera-facing plane
 *   3. mousemove intersects the ray with the plane, keeps only the allowed axes and clamps them
 *
 * Why a plane instead of mouse deltas: under perspective projection deltas convert inaccurately,
 * while a plane intersection follows the cursor exactly however the camera is turned.
 */
import * as THREE from 'three';
import { clamp, CONFIG as C } from './config.js';

export function createInteraction({ renderer, camera, controls, targets, onChange }) {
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

  /** Current logical position of each target (not always group.position, e.g. the HATS X is a child level) */
  const values = {};
  for (const t of targets) {
    values[t.key] = {};
    for (const ax of Object.keys(t.axes)) values[t.key][ax] = t.axes[ax].default ?? 0;
  }

  function applyValue(t, axis, v) {
    values[t.key][axis] = v;
    // For some targets one axis applies to a child object (e.g. the HATS cross travel is the upper slider)
    if (t.apply?.[axis]) t.apply[axis](t.group, v);
    else t.group.position[axis] = v;
  }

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

  /** Build the drag plane: horizontal for floor objects, camera-facing for Y-only objects */
  function makePlane(t) {
    const anchor = new THREE.Vector3(
      values[t.key].x ?? t.group.position.x,
      t.planeY ?? t.group.position.y,
      values[t.key].z ?? t.group.position.z
    );
    plane.setFromNormalAndCoplanarPoint(new THREE.Vector3(0, 1, 0), anchor);
  }

  function onDown(ev) {
    if (!enabled || ev.button !== 0) return;
    updatePointer(ev);
    const t = pick();
    if (!t) return;

    dragging = t;
    controls.enabled = false;                 // don't orbit the camera while dragging an object
    renderer.domElement.style.cursor = 'grabbing';

    makePlane(t);
    raycaster.setFromCamera(pointer, camera);
    if (raycaster.ray.intersectPlane(plane, hit)) {
      offset.set(
        (values[t.key].x ?? 0) - hit.x,
        0,
        (values[t.key].z ?? 0) - hit.z
      );
    } else {
      offset.set(0, 0, 0);
    }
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

    for (const axis of Object.keys(dragging.axes)) {
      if (axis !== 'x' && axis !== 'z') continue;      // Y is not dragged, the slider sets it
      const range = dragging.axes[axis];
      const raw = hit[axis] + offset[axis];
      const v = clamp(raw, range.min, range.max);
      applyValue(dragging, axis, v);
      onChange?.(dragging.key, axis, v, 'drag');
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

  // Start at the defaults
  for (const t of targets) {
    for (const ax of Object.keys(t.axes)) applyValue(t, ax, values[t.key][ax]);
  }

  return {
    /** Set from a slider */
    set(key, axis, value) {
      const t = byKey[key];
      if (!t || !t.axes[axis]) return;
      const v = clamp(value, t.axes[axis].min, t.axes[axis].max);
      applyValue(t, axis, v);
      onChange?.(key, axis, v, 'slider');
    },
    get(key, axis) { return values[key]?.[axis]; },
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
