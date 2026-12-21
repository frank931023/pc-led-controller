/**
 * Scene builders: each build* returns a THREE.Group; the model's own sizes come from CONFIG
 * (spec.js), the room and where things stand from the survey (carts.js places every cart).
 *
 * Draggable groups carry userData.draggable = '<cart id>'; interaction.js uses it to find them.
 * Moving parts are always child groups: adjusting changes position/rotation only, no geometry rebuild.
 */
import * as THREE from 'three';
import { CONFIG as C } from './config.js';

const metal = (color, rough = 0.45, metalness = 0.6) =>
  new THREE.MeshStandardMaterial({ color, roughness: rough, metalness });

const matte = (color, rough = 0.85) =>
  new THREE.MeshStandardMaterial({ color, roughness: rough, metalness: 0.05 });

/** One square tube */
function bar(len, size, color, axis = 'x') {
  const geo = axis === 'x' ? new THREE.BoxGeometry(len, size, size)
            : axis === 'y' ? new THREE.BoxGeometry(size, len, size)
            :                new THREE.BoxGeometry(size, size, len);
  return new THREE.Mesh(geo, metal(color));
}

// ════════════════════════════════════════════════
// Room
// ════════════════════════════════════════════════
/** The room, {x, y, z} in cm from the survey: x the width, y the length, z the height. */
export function buildRoom(room) {
  const g = new THREE.Group();
  const [W, D, H] = [room.x / 100, room.y / 100, room.z / 100];

  const floor = new THREE.Mesh(
    new THREE.PlaneGeometry(W, D),
    new THREE.MeshStandardMaterial({
      color: C.room.floorColor, transparent: true,
      opacity: C.room.floorOpacity, roughness: 0.95,
    })
  );
  floor.rotation.x = -Math.PI / 2;
  floor.receiveShadow = true;
  g.add(floor);

  const wall = new THREE.MeshStandardMaterial({
    color: C.room.color, transparent: true, opacity: C.room.opacity,
    side: THREE.DoubleSide, roughness: 0.9, depthWrite: false,
  });
  const panels = [
    [W, H, [0, H / 2, -D / 2], 0],
    [W, H, [0, H / 2, D / 2], 0],
    [D, H, [-W / 2, H / 2, 0], Math.PI / 2],
    [D, H, [W / 2, H / 2, 0], Math.PI / 2],
  ];
  for (const [w, h, pos, ry] of panels) {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), wall);
    m.position.set(...pos);
    m.rotation.y = ry;
    g.add(m);
  }
  const ceil = new THREE.Mesh(new THREE.PlaneGeometry(W, D), wall);
  ceil.rotation.x = Math.PI / 2;
  ceil.position.y = H;
  g.add(ceil);

  const edges = new THREE.LineSegments(
    new THREE.EdgesGeometry(new THREE.BoxGeometry(W, H, D)),
    new THREE.LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.32 })
  );
  edges.position.y = H / 2;
  g.add(edges);

  return g;
}

// ════════════════════════════════════════════════
// Floor: speaker array traverse rail (static)
//
// The speaker array stands on the floor, it does not hang from the ceiling: two parallel
// rails lie on the floor (the array has no motor along them). Built around z = 0: carts.js
// places it with the array.
// ════════════════════════════════════════════════
export function buildSpeakerRail() {
  const g = new THREE.Group();
  const R = C.speakerRail;

  // Two parallel rails
  for (const sz of [-1, 1]) {
    const rail = bar(R.length, R.barSize, R.color, 'x');
    rail.position.set(0, R.y, sz * R.gauge / 2);
    g.add(rail);
  }

  // Sleepers in between
  const ties = 5;
  for (let i = 0; i < ties; i++) {
    const t = bar(R.gauge + R.barSize, R.barSize * 0.7, R.color, 'z');
    t.position.set(-R.length / 2 + (i + 0.5) * (R.length / ties),
                   R.y - R.barSize * 0.35, 0);
    g.add(t);
  }

  // End blocks
  for (const sx of [-1, 1]) {
    const end = new THREE.Mesh(
      new THREE.BoxGeometry(R.barSize * 1.4, R.barSize * 1.6, R.gauge + R.barSize * 2),
      metal(R.endColor));
    end.position.set(sx * R.length / 2, R.y, 0);
    g.add(end);
  }
  return g;
}

// ════════════════════════════════════════════════
// Speaker array 2 x 4 (floor standing, the camera lift cart)
//
// Base on the floor rail -> column -> array; the array height is set by the telescoping column.
//
// Each driver is a bar that is wider than it is tall: the cylinder axis is turned to point along X,
// then Z is scaled so depth is independent of height, so from the front it looks like a lying capsule.
// ════════════════════════════════════════════════
export function buildSpeakerArray() {
  const g = new THREE.Group();

  const S = C.speakerArray;
  const T = C.speakerStand;
  const R = C.speakerRail;

  // -- Cart base (rides on the rails) --
  const base = new THREE.Mesh(
    new THREE.BoxGeometry(T.base.width, T.base.height, T.base.depth),
    metal(T.base.color, 0.5, 0.5));
  base.position.y = R.y + T.base.height / 2;
  base.castShadow = true;
  g.add(base);

  // -- Column: height set by setArrayLift() --
  const post = new THREE.Mesh(
    new THREE.BoxGeometry(T.post.size, 1, T.post.size), metal(T.post.color, 0.5, 0.4));
  post.name = 'speakerPost';
  g.add(post);

  // -- Array body (moves up/down with the column) --
  const arrayGroup = new THREE.Group();
  arrayGroup.name = 'arrayGroup';
  g.add(arrayGroup);

  // evenly spaced until setArrayRows() gets the survey's rows
  const rows = Array.from({ length: S.rows }, (_, r) => ((S.rows - 1) / 2 - r) * S.spacingY);
  setArrayRows(g, S.speaker.height, rows, S.frame.thickness / 2 + S.frame.backOffset + S.speaker.depth);
  return g;
}

/**
 * The speaker rows (rig_survey.json: speaker_height and the rows bottom to bottom, speakerStack in
 * roomcoords.js): a driver's height and each row's centre from the array's centre, top first (m);
 * `front`: from the back of the back panel to the speakers' front (speaker_front, m), which sets
 * how deep the drivers are; `columns`: how far apart the two columns are (m, speakerColumns in
 * roomcoords.js: as far as the slider moves the array). Redraws the drivers and the back panel around them, and keeps in
 * group.userData.back how far the back of the panel is behind the group's origin (the drivers'
 * middle), for placing the cart by its reference point.
 */
export function setArrayRows(group, height, rows, front, columns) {
  const arrayGroup = group.getObjectByName('arrayGroup');
  if (!arrayGroup) return;
  for (const child of [...arrayGroup.children]) {
    child.geometry?.dispose();
    child.material?.dispose();
    arrayGroup.remove(child);
  }
  const S = C.speakerArray;
  const spacingX = columns || S.spacingX;
  const totalW = (S.cols - 1) * spacingX;
  const totalH = Math.max(...rows) - Math.min(...rows);
  const depth = Math.max(0.04, front - S.frame.thickness / 2 - S.frame.backOffset);
  const back = depth / 2 + S.frame.backOffset + S.frame.thickness / 2;
  group.userData.back = back;
  const post = group.getObjectByName('speakerPost');
  if (post) post.position.z = -(back + C.speakerStand.post.size / 2 - 0.025);   // behind the panel

  // Back panel: size derived from the driver grid outline, so changing spacing needs no manual panel resize
  const panel = new THREE.Mesh(
    new THREE.BoxGeometry(
      totalW + S.speaker.width + S.frame.marginX * 2,
      totalH + height + S.frame.marginY * 2,
      S.frame.thickness),
    metal(S.frame.color, 0.6, 0.35));
  panel.position.set(0, (Math.max(...rows) + Math.min(...rows)) / 2, -depth / 2 - S.frame.backOffset);
  arrayGroup.add(panel);

  // Drivers: cylinder axis turned to X -> wide; scale.z makes depth independent
  for (const y of rows) {
    for (let c = 0; c < S.cols; c++) {
      const x = -totalW / 2 + c * spacingX;

      const spk = new THREE.Mesh(
        new THREE.CylinderGeometry(height / 2, height / 2, S.speaker.width, 24),
        metal(S.speaker.color, 0.7, 0.2));
      spk.rotation.z = Math.PI / 2;                       // axis Y -> X, lying down
      spk.scale.z = depth / height;                       // depth independent of height
      spk.position.set(x, y, 0);
      spk.castShadow = true;
      arrayGroup.add(spk);

      // Front cone: becomes an ellipse following the bar proportions
      const cone = new THREE.Mesh(new THREE.CircleGeometry(0.5, 28), matte(S.speaker.coneColor, 0.95));
      cone.scale.set(S.speaker.width * S.speaker.coneRatio, height * S.speaker.coneRatio, 1);
      cone.position.set(x, y, depth / 2 + 0.002);
      arrayGroup.add(cone);
    }
  }
}

/** Array centre height above floor; the column telescopes to match */
export function setArrayLift(group, h) {
  const post = group.getObjectByName('speakerPost');
  const arr = group.getObjectByName('arrayGroup');
  if (!post || !arr) return;
  const postH = Math.max(0.1, h);
  post.scale.y = postH;
  post.position.y = postH / 2;
  arr.position.y = h;
}

// ════════════════════════════════════════════════
// Floor two-level rails (static): lower Z, upper X
// ════════════════════════════════════════════════
export function buildFloorRails() {
  const g = new THREE.Group();
  const Z = C.floorRailZ;
  const X = C.floorRailX;

  // Lower level: two lengthwise rails
  for (const sx of [-1, 1]) {
    const r = bar(Z.length, Z.barSize, Z.color, 'z');
    r.position.set(sx * Z.gauge / 2, Z.y, 0);
    g.add(r);
  }
  const ties = Z.ties;
  for (let i = 0; i < ties; i++) {
    const t = bar(Z.gauge + Z.barSize, Z.barSize * 0.7, Z.tieColor, 'x');
    t.position.set(0, Z.y - Z.barSize * 0.35, -Z.length / 2 + (i + 0.5) * (Z.length / ties));
    g.add(t);
  }

  // The upper cross rail travels front/back with the HATS cart, so it is built in buildHats();
  // it is not drawn again here. X is only used to line up the height.
  void X;

  return g;
}

// ════════════════════════════════════════════════
// HATS (draggable: X + Z)
// ════════════════════════════════════════════════
export function buildHats(key) {
  const g = new THREE.Group();
  g.userData.draggable = key;

  const H = C.hats;
  const X = C.floorRailX;

  // -- Lower bogie (runs on the lengthwise rails) + upper cross rail --
  const bogie = new THREE.Mesh(
    new THREE.BoxGeometry(C.floorRailZ.gauge + H.bogie.overhang, H.bogie.height, H.bogie.depth),
    metal(H.bogie.color, 0.4, 0.7));
  bogie.position.y = C.floorRailZ.y + H.bogie.height - 0.01;
  g.add(bogie);

  // Cross rail (upper level): travels front/back with the bogie; its length is set by setHatsRail()
  const xr = bar(1, X.barSize, X.color, 'x');
  xr.name = 'crossRail';
  xr.position.y = X.y;
  g.add(xr);
  for (const sx of [-1, 1]) {
    const cap = new THREE.Mesh(
      new THREE.BoxGeometry(X.barSize * 1.4, X.barSize * 1.8, X.barSize * 1.8), metal(X.capColor));
    cap.name = `crossCap${sx}`;
    cap.position.y = X.y;
    g.add(cap);
  }

  // -- Everything above the cross slider is inside carriage --
  // Dragging X moves only this level; the lower rails stay put
  const carriage = new THREE.Group();
  carriage.name = 'xCarriage';
  g.add(carriage);

  // Turntable
  const plat = new THREE.Mesh(
    new THREE.BoxGeometry(H.platform.size, H.platform.height, H.platform.size),
    matte(H.platform.color, 0.75));
  plat.position.y = X.y + H.platform.height / 2 + H.platform.lift;
  plat.castShadow = true;
  carriage.add(plat);

  const turn = new THREE.Group();
  turn.name = 'turntable';
  turn.position.y = plat.position.y + H.platform.height / 2;
  carriage.add(turn);

  const disc = new THREE.Mesh(
    new THREE.CylinderGeometry(H.turntable.radius, H.turntable.radius, H.turntable.height, 32),
    metal(H.turntable.color, 0.5, 0.5));
  disc.position.y = H.turntable.height / 2;
  turn.add(disc);

  // -- HMS II.3 stand (adjustable height) --
  const stand = new THREE.Group();
  stand.name = 'stand';
  stand.position.y = H.turntable.height;
  turn.add(stand);

  const sbase = new THREE.Mesh(
    new THREE.BoxGeometry(H.stand.baseSize, H.stand.baseThickness, H.stand.baseSize),
    metal(H.stand.color, 0.6, 0.3));
  sbase.position.y = H.stand.baseThickness / 2;
  stand.add(sbase);

  // Column: scale.y is set by setHatsHeight()
  const column = new THREE.Mesh(
    new THREE.CylinderGeometry(H.stand.columnRadius, H.stand.columnRadius * 1.15, 1, 20),
    metal(H.stand.color, 0.5, 0.35));
  column.name = 'standColumn';
  stand.add(column);

  // Holder + mannequin, moves up/down with the height
  const body = new THREE.Group();
  body.name = 'hatsBody';
  stand.add(body);

  const holder = new THREE.Mesh(
    new THREE.BoxGeometry(H.holder.width, H.holder.height, H.holder.depth),
    metal(H.holder.color, 0.5, 0.4));
  body.add(holder);

  const skin = matte(H.torso.color, 0.85);

  // Torso 460(H) x 410(W) x 183(D) mm
  const torso = new THREE.Mesh(
    new THREE.BoxGeometry(H.torso.width, H.torso.height, H.torso.depth), skin);
  torso.position.y = H.torso.gap + H.torso.height / 2;
  torso.castShadow = true;
  body.add(torso);

  // Rounded shoulders
  const shoulder = new THREE.Mesh(new THREE.SphereGeometry(H.torso.width / 2, 20, 12), skin);
  shoulder.scale.set(1, 0.34, H.torso.depth / H.torso.width);
  shoulder.position.y = torso.position.y + H.torso.height / 2;
  body.add(shoulder);

  // Neck Ø112 mm
  const neck = new THREE.Mesh(
    new THREE.CylinderGeometry(H.neck.diameter / 2, H.neck.diameter / 2, H.neck.length, 18),
    matte(H.head.color, 0.85));
  neck.position.y = shoulder.position.y + H.neck.length / 2;
  body.add(neck);

  // -- Head (0° / 17° forward tilt) --
  // Pivot at the top of the neck so the rotation looks like a real nod
  const headPivot = new THREE.Group();
  headPivot.name = 'headPivot';
  headPivot.position.y = neck.position.y + H.neck.length / 2;
  body.add(headPivot);

  const head = new THREE.Mesh(
    new THREE.SphereGeometry(H.head.radius, 24, 18), matte(H.head.color, 0.8));
  head.scale.set(1, H.head.scaleY, H.head.scaleZ);
  head.position.y = H.head.radius * 1.05;
  head.castShadow = true;
  headPivot.add(head);

  const dark = matte(H.ear.color, 0.6);

  // Ears (measurement microphone positions)
  for (const sx of [-1, 1]) {
    const ear = new THREE.Mesh(
      new THREE.CylinderGeometry(H.ear.radius, H.ear.radius, H.ear.thickness, 16), dark);
    ear.rotation.z = Math.PI / 2;
    ear.position.set(sx * H.head.radius * 1.0, head.position.y, 0);
    headPivot.add(ear);
  }

  // GRAS 44AA artificial mouth: the MRP (mouth reference point) is here
  const mouth = new THREE.Mesh(
    new THREE.CylinderGeometry(H.mouth.radius, H.mouth.radius * 1.1, H.mouth.depth, 20),
    metal(H.mouth.color, 0.5, 0.4));
  mouth.rotation.x = Math.PI / 2;
  mouth.position.set(0, head.position.y - H.head.radius * 0.42,
                     H.head.radius * 1.02 + H.mouth.depth / 2);
  mouth.name = 'mouth';
  headPivot.add(mouth);

  // MRP marker (small red dot for alignment)
  const mrp = new THREE.Mesh(
    new THREE.SphereGeometry(H.mrpMarker.radius, 12, 8),
    new THREE.MeshBasicMaterial({ color: H.mrpMarker.color }));
  mrp.name = 'mrp';
  mrp.position.set(0, mouth.position.y, mouth.position.z + H.mouth.depth / 2);
  headPivot.add(mrp);

  return g;
}

/** Set the HATS stand height (MRP height above floor, spec 0.75 to 1.50 m) */
export function setHatsHeight(group, mrpHeight) {
  const H = C.hats;
  const stand = group.getObjectByName('stand');
  const column = group.getObjectByName('standColumn');
  const body = group.getObjectByName('hatsBody');
  if (!stand || !column || !body) return;

  // Stand world height = turntable top; holder height = MRP height - (holder to MRP offset)
  const standWorldY = stand.getWorldPosition(new THREE.Vector3()).y;
  const holderLocalY = Math.max(0.05, mrpHeight - C.hats.mrpOffset - standWorldY);

  column.scale.y = holderLocalY;
  column.position.y = holderLocalY / 2;
  body.position.y = holderLocalY;
}

/** Turntable angle (degrees) */
export function setHatsAngle(group, deg) {
  const t = group.getObjectByName('turntable');
  if (t) t.rotation.y = THREE.MathUtils.degToRad(deg);
}

/** Head forward tilt (continuous) */
export function setHeadAngle(group, deg) {
  const p = group.getObjectByName('headPivot');
  if (p) p.rotation.x = THREE.MathUtils.degToRad(deg);
}

/** Cross travel (upper rail): the carriage's x in the HATS group */
export function setHatsCross(group, x) {
  const c = group.getObjectByName('xCarriage');
  if (c) c.position.x = x;
}

/** The cross rail from x = a to x = b (in the HATS group): as long as the travel it carries */
export function setHatsRail(group, a, b) {
  const rail = group.getObjectByName('crossRail');
  if (!rail) return;
  rail.scale.x = Math.max(0.1, b - a);
  rail.position.x = (a + b) / 2;
  group.getObjectByName('crossCap-1').position.x = a;
  group.getObjectByName('crossCap1').position.x = b;
}

// ════════════════════════════════════════════════
// Table carts (lift tables that fold)
//
// The top is cut in two halves across the middle (the cut runs from the left wall side to the right
// wall side), hinged on the column. Folded, both halves hang down, one towards each end of the
// room (an upside-down V seen from the side); open, they lie flat as one top.
// ════════════════════════════════════════════════
export function buildTable(key) {
  const g = new THREE.Group();
  const T = C.tables;

  const col = new THREE.Mesh(
    new THREE.CylinderGeometry(T.column.topRadius, T.column.bottomRadius, 1, 18),
    metal(T.columnColor, 0.5, 0.35));
  col.name = 'column';
  g.add(col);

  const base = new THREE.Mesh(
    new THREE.BoxGeometry(T.base.size, T.base.thickness, T.base.size),
    metal(T.baseColor, 0.6, 0.3));
  base.position.y = T.base.thickness / 2;
  g.add(base);

  const top = new THREE.Group();
  top.name = 'top';
  const halfGeo = new THREE.BoxGeometry(T.size, T.thickness, T.size / 2);
  const halfMat = matte(T.color, 0.7);
  for (const side of [-1, 1]) {
    const hinge = new THREE.Group();          // on the middle line, at the top's underside
    hinge.name = `topHinge${side}`;
    hinge.userData.side = side;
    const half = new THREE.Mesh(halfGeo, halfMat);
    half.position.set(0, T.thickness / 2, side * T.size / 4);
    half.castShadow = true;
    half.receiveShadow = true;
    hinge.add(half);
    top.add(hinge);
  }
  g.add(top);

  g.userData.draggable = key;
  g.userData.table = { h: 0.7, folded: false };
  placeTable(g);
  return g;
}

/** Column and top from userData.table: folded, each half hangs down from the middle hinge */
function placeTable(group) {
  const col = group.getObjectByName('column');
  const top = group.getObjectByName('top');
  if (!col || !top) return;
  const { h, folded } = group.userData.table;
  col.scale.y = h;
  col.position.y = h / 2;
  top.position.y = h;
  const angle = folded ? THREE.MathUtils.degToRad(C.tables.foldDeg) : 0;
  for (const hinge of top.children) hinge.rotation.x = hinge.userData.side * angle;
}

/** Height of the column top (the table top's underside), m */
export function setTableHeight(group, h) {
  group.userData.table.h = h;
  placeTable(group);
}

export function setTableFolded(group, folded) {
  group.userData.table.folded = !!folded;
  placeTable(group);
}

// ════════════════════════════════════════════════
// Ceiling carts: a bridge across the room, a trolley on it, a fixed vertical rod hanging from the
// trolley, and the microphone ring (with its microphone) sliding up and down the rod
// (draggable: X + Z, height and rotation via slider)
// ════════════════════════════════════════════════
export function buildMicRig(key) {
  const g = new THREE.Group();
  g.userData.draggable = key;

  const R = C.micRig;

  // -- Bridge: beam along X (the whole set moves along Z); its length is set by setMicBridge() --
  const beam = bar(1, R.bridge.barSize, R.bridge.color, 'x');
  beam.name = 'beam';
  beam.position.y = R.bridge.y;
  g.add(beam);
  for (const sx of [-1, 1]) {
    const cap = new THREE.Mesh(
      new THREE.BoxGeometry(R.bridge.barSize * 1.5, R.bridge.barSize * 2, R.bridge.barSize * 2),
      metal(R.bridge.capColor));
    cap.name = `beamCap${sx}`;
    cap.position.y = R.bridge.y;
    g.add(cap);
  }

  // -- Trolley: the level that moves along X --
  const trolley = new THREE.Group();
  trolley.name = 'trolley';
  g.add(trolley);

  const tBody = new THREE.Mesh(
    new THREE.BoxGeometry(R.trolley.width, R.trolley.height, R.trolley.depth),
    metal(R.trolley.color, 0.4, 0.75));
  tBody.position.y = R.bridge.y - R.trolley.drop;
  trolley.add(tBody);

  // The vertical rod: its length never changes (setMicRod); the ring slides along it
  const rod = new THREE.Mesh(
    new THREE.CylinderGeometry(R.rod.radius, R.rod.radius, 1, 12), metal(R.rod.color));
  rod.name = 'rod';
  trolley.add(rod);

  // Microphone body (GRAS 1/2" measurement mic + preamp)
  const mic = new THREE.Group();
  mic.name = 'mic';
  trolley.add(mic);

  const pre = new THREE.Mesh(
    new THREE.CylinderGeometry(R.mic.preampRadius, R.mic.preampRadius, R.mic.preampLength, 16),
    metal(R.mic.color, 0.5, 0.35));
  pre.position.y = -R.mic.preampLength / 2;
  mic.add(pre);

  const body = new THREE.Mesh(
    new THREE.CylinderGeometry(R.mic.bodyRadius, R.mic.bodyRadius, R.mic.bodyLength, 16),
    metal(R.mic.color, 0.45, 0.4));
  body.position.y = -R.mic.preampLength - R.mic.bodyLength / 2;
  mic.add(body);

  // Diaphragm end (facing down)
  const cap = new THREE.Mesh(
    new THREE.CylinderGeometry(R.mic.bodyRadius, R.mic.bodyRadius * 0.94, 0.008, 16),
    matte(R.mic.capsuleColor, 0.5));
  cap.position.y = -R.mic.preampLength - R.mic.bodyLength - 0.004;
  mic.add(cap);

  // Microphone ring around the diaphragm: turns with the rotation axis; the dot marks 0°
  const ring = new THREE.Group();
  ring.name = 'micRing';
  trolley.add(ring);
  const hoop = new THREE.Mesh(new THREE.TorusGeometry(1, R.ring.tube, 8, 48), metal(R.ring.color));
  hoop.name = 'hoop';
  hoop.rotation.x = Math.PI / 2;
  ring.add(hoop);
  const zero = new THREE.Mesh(new THREE.SphereGeometry(R.ring.tube * 2.5, 12, 8), matte(R.ring.zeroColor, 0.5));
  zero.name = 'zero';
  ring.add(zero);

  return g;
}

/** The bridge from x = a to x = b, m */
export function setMicBridge(group, a, b) {
  const beam = group.getObjectByName('beam');
  if (!beam) return;
  beam.scale.x = Math.max(0.1, b - a);
  beam.position.x = (a + b) / 2;
  group.getObjectByName('beamCap-1').position.x = a;
  group.getObjectByName('beamCap1').position.x = b;
}

/** The fixed rod: from the trolley down to `bottom` (m above the floor; set once, from the survey) */
export function setMicRod(group, bottom) {
  const rod = group.getObjectByName('rod');
  if (!rod) return;
  const top = C.micRig.bridge.y - C.micRig.rod.topOffset;
  const len = Math.max(0.05, top - bottom);
  rod.scale.y = len;
  rod.position.y = top - len / 2;
}

/** Radius of the microphone ring, m (set once, from the survey) */
export function setMicRing(group, r) {
  const hoop = group.getObjectByName('hoop');
  const zero = group.getObjectByName('zero');
  if (!hoop || !zero) return;
  hoop.geometry.dispose();
  hoop.geometry = new THREE.TorusGeometry(r, C.micRig.ring.tube, 8, 48);
  zero.position.set(0, 0, r);
}

/** Rotation of the microphone ring, degrees */
export function setMicAngle(group, deg) {
  const ring = group.getObjectByName('micRing');
  if (ring) ring.rotation.y = THREE.MathUtils.degToRad(deg);
}

/** Height of the ring's centre above the floor, m: the ring and its microphone slide on the rod */
export function setMicHeight(group, h) {
  const R = C.micRig;
  const mic = group.getObjectByName('mic');
  const ring = group.getObjectByName('micRing');
  if (!mic || !ring) return;
  ring.position.y = h;
  mic.position.y = h + R.mic.preampLength + R.mic.bodyLength + 0.008;    // diaphragm at the ring
}

/** Trolley cross travel */
export function setMicCross(group, x) {
  const t = group.getObjectByName('trolley');
  if (t) t.position.x = x;
}

// ════════════════════════════════════════════════
// Large display (the Dixie cart)
//
// Sits opposite the speaker array: the device under test faces it, the speakers are behind.
// The display turns on its turntable (the back plate) about the axis through its face: a camera
// with a lit lens on one edge is on top at 0° and at the bottom at 180° (setScreenTurn).
// ════════════════════════════════════════════════
export function buildScreen(key) {
  const g = new THREE.Group();
  g.userData.draggable = key;

  const S = C.screen;

  // Base + column (column height set by setScreenLift)
  const base = new THREE.Mesh(
    new THREE.BoxGeometry(S.base.width, S.base.height, S.base.depth),
    metal(S.baseColor, 0.6, 0.35));
  base.position.y = S.base.height / 2;
  g.add(base);

  for (const sx of [-1, 1]) {
    const foot = new THREE.Mesh(
      new THREE.BoxGeometry(S.foot.width, S.foot.height, S.foot.depth),
      metal(S.footColor, 0.6, 0.3));
    foot.position.set(sx * S.foot.spacing, S.foot.height / 2, 0);
    g.add(foot);
  }

  const col = new THREE.Mesh(
    new THREE.BoxGeometry(S.column.size, 1, S.column.size), metal(S.standColor, 0.5, 0.35));
  col.name = 'screenColumn';
  g.add(col);

  // Display body (moves up/down with the column); the turntable turns it about its face's normal
  const lift = new THREE.Group();
  lift.name = 'screenPanel';
  g.add(lift);
  const panelGroup = new THREE.Group();
  panelGroup.name = 'screenTurn';
  lift.add(panelGroup);

  // Bezel (its outer size: setScreenSize)
  const frame = new THREE.Mesh(new THREE.BoxGeometry(1, 1, S.thickness), matte(S.frameColor, 0.55));
  frame.name = 'screenFrame';
  frame.castShadow = true;
  panelGroup.add(frame);

  // Screen face (towards -Z, i.e. facing the room centre and the speaker array)
  const panel = new THREE.Mesh(
    new THREE.PlaneGeometry(1, 1),
    new THREE.MeshStandardMaterial({
      color: S.panelColor, roughness: 0.28, metalness: 0.1,
      emissive: S.emissive, emissiveIntensity: S.emissiveIntensity,
    }));
  panel.name = 'screenFace';
  panel.position.z = -S.thickness / 2 - 0.002;
  panel.rotation.y = Math.PI;
  panelGroup.add(panel);

  // Rear mount
  const mount = new THREE.Mesh(
    new THREE.BoxGeometry(S.mount.size, S.mount.size, S.mount.thickness),
    metal(S.mountColor, 0.6, 0.4));
  mount.position.z = S.thickness / 2 + S.mount.offset;
  lift.add(mount);                           // the back plate stays; the display turns on it

  // Camera on the top edge (at 0°), looking into the room, with a lit lens (its height: setScreenSize)
  const K = S.camera;
  const cam = new THREE.Group();
  cam.name = 'screenCamera';
  cam.position.set(0, 0, -S.thickness / 2 + K.depth / 2 - K.forward);
  const camBody = new THREE.Mesh(new THREE.BoxGeometry(K.width, K.height, K.depth), matte(S.cameraColor, 0.5));
  cam.add(camBody);
  const lens = new THREE.Mesh(new THREE.CylinderGeometry(K.lens, K.lens, 0.006, 20), metal(S.lensColor, 0.2, 0.6));
  lens.rotation.x = Math.PI / 2;
  lens.position.z = -K.depth / 2 - 0.003;
  cam.add(lens);
  const light = new THREE.Mesh(new THREE.SphereGeometry(K.light, 12, 8),
    new THREE.MeshBasicMaterial({ color: S.lightColor }));
  light.name = 'cameraLight';
  light.position.set(K.width / 2 - K.light * 3, 0, -K.depth / 2 - K.light);
  cam.add(light);
  const glow = new THREE.PointLight(S.lightColor, 0.4, 0.6);
  glow.position.copy(light.position);
  cam.add(glow);
  panelGroup.add(cam);

  return g;
}

/** Turntable angle, degrees: 0 = camera on top, 180 = camera at the bottom */
export function setScreenTurn(group, deg) {
  const t = group.getObjectByName('screenTurn');
  if (t) t.rotation.z = THREE.MathUtils.degToRad(deg);
}

/** The display's outer size (bezel included), m: width, height. */
export function setScreenSize(group, w, h) {
  const S = C.screen;
  const frame = group.getObjectByName('screenFrame');
  const face = group.getObjectByName('screenFace');
  const cam = group.getObjectByName('screenCamera');
  if (!frame || !face || !cam) return;
  frame.scale.set(w, h, 1);
  face.scale.set(Math.max(0.01, w - S.bezel * 2), Math.max(0.01, h - S.bezel * 2), 1);
  cam.position.y = h / 2 + S.camera.height / 2;
  group.userData.screenHeight = h;
}

/** Display centre height above floor, m (after setScreenSize: the column ends under the display) */
export function setScreenLift(group, h) {
  const col = group.getObjectByName('screenColumn');
  const panel = group.getObjectByName('screenPanel');
  if (!col || !panel) return;
  const colH = Math.max(0.1, h - (group.userData.screenHeight || 0) / 2 + 0.05);
  col.scale.y = colH;
  col.position.y = colH / 2;
  panel.position.y = h;
}

// ════════════════════════════════════════════════
// Lights
// ════════════════════════════════════════════════
export function buildLights() {
  const g = new THREE.Group();
  const L = C.lights;

  g.add(new THREE.HemisphereLight(L.hemi.sky, L.hemi.ground, L.hemi.intensity));

  const key = new THREE.DirectionalLight(L.key.color, L.key.intensity);
  key.position.set(...L.key.position);
  key.castShadow = true;
  key.shadow.mapSize.set(L.key.shadowMapSize, L.key.shadowMapSize);
  key.shadow.camera.near = 0.5;
  key.shadow.camera.far = 20;
  const s = L.key.shadowSpan;
  Object.assign(key.shadow.camera, { left: -s, right: s, top: s, bottom: -s });
  g.add(key);

  const fill = new THREE.DirectionalLight(L.fill.color, L.fill.intensity);
  fill.position.set(...L.fill.position);
  g.add(fill);
  return g;
}
