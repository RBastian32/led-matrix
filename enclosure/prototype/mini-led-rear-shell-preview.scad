// Rear enclosure for the Adafruit #420. All dimensions are in mm.
use <mini-led-bezel-preview.scad>

part = "assembly"; // [assembly,shell,cover,insert_test,retention_test,clearance_test]
panel_width = 192;
panel_height = 96;
panel_depth = 12;
wall = 2.4;
clearance = 0.3;
bezel_depth = 6.4;
electronics_depth = 50;
cover_thickness = 2.4;

// Provisional panel-mount hardware. Update against the actual connectors.
usb_opening = [12, 7];
usb_mount_pitch = 0; // Screw centers across X. Zero omits the screw holes.
power_jack_diameter = 8;

// Pattern from the slotted mounting gauge, centered on the panel.
panel_mount_pitch = [166, 74];
panel_slot_travel = 3;
panel_tab_width = 12;
panel_tab_thickness = 3;

// Fit-tested breadboard and cover fasteners.
breadboard_span = 81.22;
rail_gap = breadboard_span + 0.6;
rail_length = 18;
insert_pilot = 4.2;
insert_bore_depth = 8.1;
boss_diameter = 8;
screw_clearance = 3.2;
epsilon = 0.01;
$fn = 48;

outer_width = panel_width + 2 * (wall + clearance);
outer_height = panel_height + 2 * (wall + clearance);
shell_height = 2.4 + panel_depth + electronics_depth - bezel_depth;
rail_x = (outer_width - rail_gap) / 2;
rail_y = outer_height / 2;
port_x = [36, outer_width - 36];
port_y = outer_height / 2;

module fasteners() {
    for (x = [wall + 3, outer_width - wall - 3])
        for (y = [12, outer_height - 12])
            translate([x, y, 0]) children();
}

module clip_profile(height, overlap, length, beam, head, gap) {
    translate([0, length / 2, 0])
        rotate([90, 0, 0])
            linear_extrude(height = length)
                polygon([
                    [-beam, 0], [0, 0], [0, height - overlap],
                    [overlap, height], [overlap, height + head],
                    [-gap, height + head + 0.6], [-beam, height + head + 0.6]
                ]);
}

module breadboard_rails() {
    clip_profile(10.5, 1.8, rail_length, 2.4, 1.2, 0.8);
    translate([rail_gap, 0, 0])
        mirror([1, 0, 0]) clip_profile(10.5, 1.8, rail_length, 2.4, 1.2, 0.8);
}

// The bezel screws enter from the rear. Each external ear blends into the
// side wall over a 45-degree ramp when the shell prints rear-rim down.
module bezel_mount_ears() {
    for (side = [-1, 1])
        for (y = [outer_height / 3, 2 * outer_height / 3]) {
            x = side < 0 ? 0 : outer_width;
            translate([x, y, 0]) scale([side, 1, 1])
                rotate([90, 0, 0])
                    translate([0, 0, -5])
                        linear_extrude(height = 10)
                            polygon([[-1, 0], [9, 0], [9, 3.2], [0, 12.2], [-1, 12.2]]);
        }
}

module bezel_screw_access() {
    bezel_fasteners(outer_width, outer_height) {
        translate([0, 0, -epsilon]) cylinder(d = screw_clearance, h = 3.2 + 2 * epsilon);
        translate([0, 0, 3.2]) cylinder(d = 6.4, h = 12);
    }
}

// The brass inserts meet these tabs at the back surface of the panel.
module panel_mounts() {
    for (y = [(outer_height - panel_mount_pitch[1]) / 2,
              (outer_height + panel_mount_pitch[1]) / 2]) {
        panel_mount_tab(y);
        translate([outer_width, 0, 0]) mirror([1, 0, 0]) panel_mount_tab(y);
    }
}

module panel_mount_tab(y) {
    x = (outer_width - panel_mount_pitch[0]) / 2;
    z = 2.4 + panel_depth - bezel_depth;
    reach = x + panel_slot_travel + screw_clearance / 2 + 2;
    difference() {
        union() {
            translate([wall - epsilon, y - panel_tab_width / 2, z])
                cube([reach - wall + epsilon, panel_tab_width, panel_tab_thickness]);
            // Two 45-degree braces leave a clear path for the screw and driver.
            for (dy = [-panel_tab_width / 2, panel_tab_width / 2 - 2])
                translate([wall - epsilon, y + dy + 2, z + panel_tab_thickness - epsilon])
                    rotate([90, 0, 0])
                        linear_extrude(height = 2)
                            polygon([[0, 0], [reach - wall + epsilon, 0], [0, reach - wall]]);
        }
        translate([x, y, z - epsilon])
            hull() {
                for (dx = [-panel_slot_travel, panel_slot_travel])
                    translate([dx, 0, 0])
                        cylinder(d = screw_clearance + 0.2, h = panel_tab_thickness + 2 * epsilon);
            }
    }
}

module rear_shell() {
    boss_height = insert_bore_depth + 1.6;
    difference() {
        union() {
            difference() {
                cube([outer_width, outer_height, shell_height]);
                translate([wall, wall, -epsilon])
                    cube([outer_width - 2 * wall, outer_height - 2 * wall, shell_height + 2 * epsilon]);
            }
            bezel_mount_ears();
            panel_mounts();
            fasteners()
                translate([0, 0, shell_height - boss_height])
                    cylinder(d = boss_diameter, h = boss_height);
        }
        bezel_screw_access();
        fasteners()
            translate([0, 0, shell_height - insert_bore_depth])
                cylinder(d = insert_pilot, h = insert_bore_depth + epsilon);
    }
}

module rear_ports() {
    translate([port_x[0] - usb_opening[0] / 2, port_y - usb_opening[1] / 2, -epsilon])
        cube([usb_opening[0], usb_opening[1], cover_thickness + 2 * epsilon]);
    if (usb_mount_pitch > 0)
        for (dx = [-usb_mount_pitch / 2, usb_mount_pitch / 2])
            translate([port_x[0] + dx, port_y, -epsilon])
                cylinder(d = screw_clearance, h = cover_thickness + 2 * epsilon);
    translate([port_x[1], port_y, -epsilon])
        cylinder(d = power_jack_diameter, h = cover_thickness + 2 * epsilon);
}

module rear_cover() {
    difference() {
        cube([outer_width, outer_height, cover_thickness]);
        fasteners()
            translate([0, 0, -epsilon])
                cylinder(d = screw_clearance, h = cover_thickness + 2 * epsilon);
        for (y = [10, outer_height - 13])
            for (x = [30:24:150])
                translate([x, y, -epsilon])
                    cube([16, 3, cover_thickness + 2 * epsilon]);
        rear_ports();
    }
    translate([rail_x, rail_y, cover_thickness - epsilon]) breadboard_rails();
}

module retention_test() {
    cube([rail_gap + 6, rail_length, cover_thickness]);
    translate([3, rail_length / 2, cover_thickness - epsilon]) breadboard_rails();
}

module insert_test() {
    difference() {
        union() {
            translate([-5, -5, 0]) cube([34, 10, 1.6]);
            translate([-8, -2, 0]) cube([4, 4, 1.6]);
            for (i = [0:2]) translate([12 * i, 0, 0])
                cylinder(d = boss_diameter, h = insert_bore_depth + 1.6);
        }
        for (i = [0:2]) translate([12 * i, 0, 1.6])
            cylinder(d = [3.8, 4, 4.2][i], h = insert_bore_depth + epsilon);
    }
}

if (part == "shell") {
    translate([0, outer_height, shell_height]) rotate([180, 0, 0]) rear_shell();
} else if (part == "cover") {
    rear_cover();
} else if (part == "retention_test") {
    retention_test();
} else if (part == "insert_test") {
    insert_test();
} else if (part == "clearance_test") {
    intersection() {
        rear_cover();
        translate([20, rail_y - 15, 0])
            cube([outer_width - 40, 30, 20]);
    }
} else {
    color("lightgray") bezel();
    color("royalblue", 0.35)
        translate([wall + clearance, wall + clearance, 2.4])
            cube([panel_width, panel_height, panel_depth]);
    color("lightgray", 0.65)
        translate([0, 0, bezel_depth]) rear_shell();
    color("gainsboro", 0.65)
        translate([0, outer_height, bezel_depth + shell_height + cover_thickness + 18])
            rotate([180, 0, 0]) rear_cover();
}
