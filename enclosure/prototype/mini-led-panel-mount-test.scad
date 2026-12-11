// Four-corner drilling pattern for the actual LED panel.
// Fit against the brass inserts with the LED panel disconnected.
horizontal_pitch = 166;
vertical_pitch = 74;
horizontal_adjustment = 3; // Each hole can move ±3 mm along the long axis.
screw_clearance = 3.4;
thickness = 2;
arm = 8;
end_pad = 15;
$fn = 32;

difference() {
    union() {
        for (y = [-vertical_pitch / 2, vertical_pitch / 2]) {
            translate([-horizontal_pitch / 2, y - arm / 2, 0])
                cube([horizontal_pitch, arm, thickness]);
            for (x = [-horizontal_pitch / 2, horizontal_pitch / 2])
                translate([x - end_pad / 2, y - arm / 2, 0])
                    cube([end_pad, arm, thickness]);
        }
        for (x = [-horizontal_pitch / 2, horizontal_pitch / 2])
            translate([x - end_pad / 2, -vertical_pitch / 2, 0])
                cube([3, vertical_pitch, thickness]);
    }
    for (y = [-vertical_pitch / 2, vertical_pitch / 2])
        for (x = [-horizontal_pitch / 2, horizontal_pitch / 2])
            translate([x, y, -0.01])
                hull() {
                    for (dx = [-horizontal_adjustment, horizontal_adjustment])
                        translate([dx, 0, 0])
                            cylinder(d = screw_clearance, h = thickness + 0.02);
                }
}
