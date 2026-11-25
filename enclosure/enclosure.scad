// Parametric enclosure for the RP2350 HUB75 stats display (see ../SPEC.md §6).
// M0 stub: the parameter block is final; the geometry arrives with M7.

pitch = 4;              // [MEASURE] mm; panel_w = 64*pitch, panel_h = 32*pitch unless overridden
panel_w = 64*pitch; panel_h = 32*pitch; panel_t = 14;   // [MEASURE] thickness incl. rear plastic
panel_hole_pattern = [];                                  // [MEASURE]
wall = 2.4; lip = 3; clearance = 0.3;
diffuser_grid = true; grid_depth = 6; grid_wall = 0.6; acrylic_slot = 0; // 0 = none
board_w = 51; board_h = 21;                    // RP2350 board, for positioning the USB-C cutout
perf_w = 70; perf_h = 50; perf_t = 1.6;        // [MEASURE] perfboard carrier
perf_holes = [[2,2],[68,2],[2,48],[68,48]];    // [MEASURE] or [] to use edge clips
standoff_h = 6;
board_on_perf = [10,15];                       // where the board's socket sits on the carrier
socket_h = 8.5;                                // female header height (board sits this high above the perfboard)
usb_cutout = [12,7]; jack_d = 8;
tilt_deg = 12; bed_size = 256;
// Heat-set inserts: owner's hardware. [OWNER] confirm from the insert packaging/datasheet.
insert_d = 4.0;         // hole diameter for the owner's inserts (typical M3: 4.0–4.2)
insert_depth = 5.5;     // insert length + 0.5 mm
insert_boss_d = 8;      // boss OD, so there's ≥2 mm of plastic around the insert
screw_d = 3.2;          // clearance hole for the screw
screw_len = 10;         // [OWNER] available screw length; joints are designed to fit it
part = "all";           // "bezel_left","bezel_right","shell_left","shell_right","grid_*","preview"

// Placeholder: the panel outline as a thin plate.
module placeholder() {
    cube([panel_w, panel_h, 1]);
}

if (part == "all" || part == "preview") {
    placeholder();
} else {
    echo(str("part \"", part, "\": not implemented"));
}
