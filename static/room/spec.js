/**
 * ⭐ Acoustic test room: dimensions
 * ══════════════════════════════════════════════════════════
 *
 *   **To change a size, change only this file.** There are no colours, materials, lights or logic here,
 *   just "the numbers you would get with a tape measure".
 *
 *   All lengths in metres, all angles in degrees.
 *
 *   Coordinates (three.js convention, Y up), origin on the floor at the room centre:
 *      X = width 3.41  ·  Y = height 2.35  ·  Z = depth 5.20
 *      speaker array at the -Z end, large display at the +Z end (facing each other)
 *
 *   Tag after each number:
 *      [spec]   stated in the vendor datasheet / test specification
 *      [drawing] marked on the room drawing
 *      [guess]  ⚠️ not on the drawing, scaled by eye; adjust against the real room
 *      [model]  model structure (bases, carriages, holders), estimated from photos
 *
 *   Relative proportions (e.g. "end blocks are 2.2x the rail thickness") stay in builders.js on purpose:
 *   they scale with the sizes here, so moving them out would mean two places to edit.
 */


/**
 * My own notes
 * Artificial mouth: GRAS 44AA x1
 * Head and torso simulator HATS: B&K 4128 x1
 * Speakers: KEF LS50 Meta
 * Microphones: GRAS 40AC x1, 40AF x1
**/

export const SPEC = {

  // ══ Room ═════════════════════════════════════════════════
  room: {
    width: 3.41,          // [spec]
    depth: 5.20,          // [spec]
    height: 2.35,         // [spec]
  },

  // ══ Floor: speaker array traverse rail ═════════════════════════════════
  // The speaker array is **floor standing**, not hung from the ceiling: the cart rides left/right on these rails.
  speakerRail: {
    length: 2.00,         // [drawing]
    z: -2.30,             // [guess] against the -Z wall, 0.30 m from it
    y: 0.04,              // [model] rail top above floor
    barSize: 0.05,        // [model]
    gauge: 0.40,          // [model] centre distance of the two rails
    travel: { min: -0.75, max: 0.75, default: 0.0 },   // from (rail length 2.00 - cart width 0.50) / 2
  },

  // Floor cart + column
  speakerStand: {
    base: { width: 0.50, height: 0.06, depth: 0.46 },  // [model] cart base
    post: { size: 0.09 },                              // [model] column tube size
    /** Array centre height above floor (telescoping column) */
    lift: { min: 0.82, max: 1.80, default: 1.30 },     // [guess] min 0.82 = ESP firmware minimum 82 cm
  },

  // ══ Speaker array 2 x 4 ═══════════════════════════════════════
  speakerArray: {
    cols: 2,              // [drawing]
    rows: 4,              // [drawing]
    spacingX: 0.46,       // [guess] column centre distance <- controls how far apart left/right are
    spacingY: 0.24,       // [guess] row centre distance
    /** Each driver is a bar wider than it is tall, not round */
    speaker: {
      width: 0.30,        // [guess] width  <- sets how long the bar is
      height: 0.13,       // [guess] height
      depth: 0.16,        // [guess] depth
      coneRatio: 0.62,    // front cone size relative to the cabinet
    },
    /** Back panel size = driver grid outline + margin, computed, no manual sizing */
    frame: {
      marginX: 0.06,      // [model] panel margin left/right beyond the drivers
      marginY: 0.08,      // [model] panel margin top/bottom beyond the drivers
      thickness: 0.04,    // [model]
      backOffset: 0.03,   // [model] how far the panel sits behind the drivers
    },
  },

  // ══ Large display (opposite the speaker array) ═══════════════════════════════
  screen: {
    width: 1.22,          // [guess] about 55 inch
    height: 0.71,         // [guess]
    thickness: 0.055,     // [guess]
    bezel: 0.022,         // [guess] bezel width

    lift: { min: 0.70, max: 1.90, default: 1.25 },      // [guess] display centre above floor
    travelZ: { min: 1.20, max: 2.35, default: 2.05 },   // [guess] front/back travel

    base: { width: 0.62, height: 0.04, depth: 0.42 },   // [model] base
    foot: { width: 0.07, height: 0.05, depth: 0.40,
            spacing: 0.24 },                            // [model] two feet, spacing = from centre
    column: { size: 0.10 },                             // [model] column tube size
    mount: { size: 0.22, thickness: 0.05, offset: 0.024 },  // [model] rear mount
  },

  // ══ Floor: HATS two-level rails ══════════════════════════════════
  floorRailZ: {           // lower level, lengthwise
    length: 4.61,         // [drawing]
    gauge: 0.54,          // [drawing] rail centre distance
    barSize: 0.05,        // [model]
    y: 0.05,              // [model] rail top above floor
    ties: 9,              // [model] number of sleepers
    travel: { min: -1.85, max: 1.85, default: -0.30 },
  },
  floorRailX: {           // upper level, crosswise (rides on the lower bogie)
    length: 1.60,         // [guess] ⚠️ not on the drawing
    barSize: 0.045,       // [model]
    y: 0.115,             // [model]
    travel: { min: -0.55, max: 0.55, default: 0.0 },
  },

  // ══ HATS: B&K 4128 + HMS II.3 stand ═══════════════════════
  hats: {
    totalHeight: 0.695,   // [spec] total height incl. head

    torso: {
      width: 0.410,       // [spec] 410 mm
      height: 0.460,      // [spec] 460 mm
      depth: 0.183,       // [spec] 183 mm
      gap: 0.025,         // [model] torso bottom to holder
    },
    neck: {
      diameter: 0.112,    // [spec] Ø112 mm
      length: 0.07,       // [model]
    },
    head: {
      radius: 0.098,      // [guess] derived from the total height
      scaleY: 1.14,       // head proportion (shape, not a spec value)
      scaleZ: 1.08,
    },
    ear: {                // [model] ear measurement microphone position
      radius: 0.024, thickness: 0.018,
    },
    mouth: {              // GRAS 44AA artificial mouth
      radius: 0.032,      // [guess]
      depth: 0.05,        // [guess]
    },
    mrpMarker: { radius: 0.012 },   // MRP red dot, marker only

    /** Head forward tilt: the spec says "vertical or 17°"; here it is continuous */
    headAngle: { min: -15, max: 35, default: 0, presets: [0, 17] },

    stand: {              // HMS II.3 stand
      test: 1.20,         // [spec] nominal test height
      min: 0.75,          // [spec]
      max: 1.50,          // [spec]
      columnRadius: 0.055,    // [model]
      baseSize: 0.42,         // [model] base plate size
      baseThickness: 0.03,    // [model]
    },
    mrpOffset: 0.225,     // [spec] HMS II.3 holder -> MRP 22.5 cm
    holder: {             // [model] holder body
      width: 0.20, height: 0.05, depth: 0.16,
    },

    bogie: {              // [model] bogie on the lower lengthwise rails
      overhang: 0.14,     // width beyond the rail gauge
      height: 0.06,
      depth: 0.34,
    },
    platform: {
      size: 0.80,         // [guess] turntable size
      height: 0.10,       // [model]
      lift: 0.03,         // [model] turntable bottom above the cross rail
    },
    turntable: {
      radius: 0.30,       // [guess]
      height: 0.05,       // [model]
      defaultAngleDeg: 0,
    },
  },

  // ══ Tables (lift + front/back travel) ═════════════════════════════
  tables: {
    size: 0.80,           // [spec] table top 0.80 x 0.80
    thickness: 0.05,      // [model]
    column: { topRadius: 0.075, bottomRadius: 0.095 },  // [model] lift column
    base: { size: 0.46, thickness: 0.035 },             // [model] base

    items: [
      {
        key: 'tableFront', label: 'Front DUT table',
        lift: { test: 0.90, min: 0.40, max: 2.30 },     // [spec] test 0.9, max 2.3
        travelZ: { min: 0.55, max: 2.00, default: 1.35 },   // [guess]
      },
      {
        key: 'tableBack', label: 'Back Dixie table',
        lift: { test: 1.20, min: 0.40, max: 2.30 },     // [spec] test 1.2, max 2.3
        travelZ: { min: -2.00, max: -0.55, default: -0.95 },  // [guess]
      },
    ],
  },

  // ══ Ceiling microphone gantries x 2 ══════════════════════════════
  micRig: {
    bridge: {
      length: 2.60,       // [guess] beam length
      barSize: 0.05,      // [model]
      y: 2.28,            // [guess] beam height
    },
    /** Diaphragm height above floor. [spec] test 0.95 / 1.25 m, range 0.70 to 1.50 m */
    height: { min: 0.70, max: 1.50, presets: [0.95, 1.25] },

    trolley: {            // [model] trolley running along the beam
      width: 0.16, height: 0.08, depth: 0.13,
      drop: 0.055,        // how far the trolley hangs below the beam
    },
    rod: {
      radius: 0.014,      // [model] telescoping drop rod
      topOffset: 0.095,   // rod top from the beam centre
    },
    mic: {                // GRAS 40AC / 40AF 1/2" measurement mic
      bodyRadius: 0.0135,     // [spec] 1/2 inch
      bodyLength: 0.10,       // [guess]
      preampRadius: 0.0125,   // [guess]
      preampLength: 0.12,     // [guess]
    },

    items: [
      {
        key: 'micRig1', label: 'Mic boom 1',
        travelX: { min: -1.10, max: 1.10, default: -0.35 },   // [guess]
        travelZ: { min: -1.30, max: 1.70, default: 0.55 },    // [guess]
        heightDefault: 0.95,      // [spec]
      },
      {
        key: 'micRig2', label: 'Mic boom 2',
        travelX: { min: -1.10, max: 1.10, default: 0.40 },    // [guess]
        travelZ: { min: -1.30, max: 1.70, default: -0.35 },   // [guess]
        heightDefault: 1.25,      // [spec]
      },
    ],
  },

};
