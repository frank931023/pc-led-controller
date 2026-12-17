/**
 * ⭐ Acoustic test room: the model's own sizes
 * ══════════════════════════════════════════════════════════
 *
 *   What each object looks like: sizes of rails, carts, the HATS, tables, microphones. There are no
 *   colours, materials, lights or logic here.
 *
 *   Where things are and how far they move is NOT here: the room size, every axis's travel and the
 *   reference points come from mcc/rig_survey.json (GET /api/room/survey; carts.js places the model).
 *
 *   All lengths in metres, all angles in degrees.
 *
 *   Coordinates (three.js convention, Y up), origin on the floor at the room centre:
 *      speaker array (camera lift cart) at the -Z end (camera elevator), the Dixie cart at the +Z end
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

  // ══ Floor: speaker array rail ═════════════════════════════════
  // The speaker array is **floor standing**, not hung from the ceiling.
  speakerRail: {
    length: 2.00,         // [drawing]
    y: 0.04,              // [model] rail top above floor
    barSize: 0.05,        // [model]
    gauge: 0.40,          // [model] centre distance of the two rails
  },

  // Floor cart + column
  speakerStand: {
    base: { width: 0.50, height: 0.06, depth: 0.46 },  // [model] cart base
    post: { size: 0.09 },                              // [model] column tube size
  },

  // ══ Speaker array 2 x 4 ═══════════════════════════════════════
  speakerArray: {
    cols: 2,              // [drawing]
    rows: 4,              // [drawing]
    spacingX: 0.46,       // [guess] column centre distance until the survey says (the slider's left / right places)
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

    base: { width: 0.62, height: 0.04, depth: 0.42 },   // [model] base
    foot: { width: 0.07, height: 0.05, depth: 0.40,
            spacing: 0.24 },                            // [model] two feet, spacing = from centre
    column: { size: 0.10 },                             // [model] column tube size
    mount: { size: 0.22, thickness: 0.05, offset: 0.024 },  // [model] rear mount (the turntable)
    camera: { width: 0.12, height: 0.035, depth: 0.04,  // [model] camera on the display's edge
              forward: 0.01, lens: 0.011, light: 0.006 },
  },

  // ══ Floor: HATS two-level rails ══════════════════════════════════
  floorRailZ: {           // lower level, lengthwise
    length: 4.61,         // [drawing]
    gauge: 0.54,          // [drawing] rail centre distance
    barSize: 0.05,        // [model]
    y: 0.05,              // [model] rail top above floor
    ties: 9,              // [model] number of sleepers
  },
  floorRailX: {           // upper level, crosswise (rides on the lower bogie); as long as the X travel
    barSize: 0.045,       // [model]
    y: 0.115,             // [model]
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

    stand: {              // HMS II.3 stand (the HAT cart's Z lifts it: carts.js puts the MRP where the survey says)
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

  // ══ Table carts (lift + fold) ═════════════════════════════
  tables: {
    size: 0.80,           // [spec] table top 0.80 x 0.80
    thickness: 0.05,      // [model]
    foldDeg: 65,          // [photo] folded: each half hangs this far down from flat (towards the room's ends)
    column: { topRadius: 0.075, bottomRadius: 0.095 },  // [model] lift column
    base: { size: 0.46, thickness: 0.035 },             // [model] base
  },

  // ══ Ceiling carts x 2 (the bridge spans the room, wall to wall) ══════════════════════════════
  micRig: {
    bridge: {
      barSize: 0.05,      // [model]
      y: 2.28,            // [guess] beam height
    },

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
    ring: { tube: 0.006 },    // [model] microphone ring tube (its radius: rotation_radius in the survey)
  },

};
