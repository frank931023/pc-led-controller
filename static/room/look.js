/**
 * Acoustic test room: appearance
 *
 * Colours, opacity, lights, camera. **Unrelated to physical dimensions**: changes here never affect
 * what a measurement means. To change sizes, go to spec.js.
 *
 * The structure deliberately mirrors spec.js; config.js deep-merges both into one CONFIG.
 */

export const LOOK = {
  room: {
    color: 0x9aa3ad, opacity: 0.16,
    floorColor: 0x7d858e, floorOpacity: 0.55,
  },

  speakerRail: { color: 0xd8dde3, endColor: 0xaeb5bd },
  speakerStand: {
    base: { color: 0x9aa1a9 },
    post: { color: 0xc0c6cd },
  },

  speakerArray: {
    speaker: { color: 0x24282e, coneColor: 0x15181c },
    frame: { color: 0x3a4048 },
  },

  screen: {
    panelColor: 0x14171b,
    frameColor: 0x3a4048,
    standColor: 0xc0c6cd,
    baseColor: 0x9aa1a9,
    footColor: 0x8a9199,
    mountColor: 0x6f767e,
    emissive: 0x0a1622,          // a little emissive glow so it looks switched on
    emissiveIntensity: 0.55,
    cameraColor: 0x1d2126,
    lensColor: 0x0b0d10,
    lightColor: 0x3fb950,        // the camera's lit dot: where the camera is, top or bottom
  },

  floorRailZ: { color: 0xd8dde3, tieColor: 0xc8ced5 },
  floorRailX: { color: 0xc8ced5, capColor: 0xaeb5bd },

  hats: {
    torso: { color: 0xe8e4de },
    head: { color: 0xf0ece6 },
    ear: { color: 0x3a3f46 },
    mouth: { color: 0x8a9099 },
    mrpMarker: { color: 0xf85149 },
    stand: { color: 0xd0d6dc },
    holder: { color: 0xb6bdc4 },
    bogie: { color: 0x9aa1a9 },
    platform: { color: 0xe4e8ec },
    turntable: { color: 0xb9c0c8 },
  },

  tables: { color: 0xeceff2, columnColor: 0xc0c6cd, baseColor: 0xb0b7be },

  micRig: {
    bridge: { color: 0xd8dde3, capColor: 0xaeb5bd },
    trolley: { color: 0x8f979f },
    rod: { color: 0xbfc6cd },
    mic: { color: 0xd8dde0, capsuleColor: 0x2f343b },
    ring: { color: 0xbfc6cd, zeroColor: 0xf2cc60 },
  },


  /** Highlight colour on mouse hover */
  highlight: 0x009b85,

  /** Scene background */
  background: 0x11151a,

  /** Floor grid */
  grid: { divisions: 20, color1: 0x3a424c, color2: 0x252b32, opacity: 0.42 },

  camera: {
    fov: 50, near: 0.05, far: 100,
    position: [4.2, 3.0, 5.4],
    target: [0, 1.0, 0],
    minDistance: 1.0, maxDistance: 24,
  },

  lights: {
    hemi: { sky: 0xffffff, ground: 0x60666e, intensity: 0.85 },
    key: { color: 0xffffff, intensity: 1.1, position: [3.5, 4.5, 3.0],
           shadowMapSize: 1024, shadowSpan: 4 },
    fill: { color: 0xffffff, intensity: 0.35, position: [-3, 2.5, -2.5] },
  },
};
