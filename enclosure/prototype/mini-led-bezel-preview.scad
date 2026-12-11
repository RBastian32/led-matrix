// Adafruit #420 bezel study. Dimensions in mm.
part = "bezel"; // [bezel, corner]
panel_width = 192;
panel_height = 96;
clearance_per_side = 0.3;
side_wall = 2.4;
front_lip = 1; // Reduced after the 3 mm corner test masked the edge LEDs.
face_thickness = 2.4;
seat_depth = 4;
coupon_size = 30;

pocket_width = panel_width + 2 * clearance_per_side;
pocket_height = panel_height + 2 * clearance_per_side;
outside_width = pocket_width + 2 * side_wall;
outside_height = pocket_height + 2 * side_wall;
opening_width = panel_width - 2 * front_lip;
opening_height = panel_height - 2 * front_lip;
total_depth = face_thickness + seat_depth;
epsilon = 0.01;

// Positions shared with the rear shell. The tabs sit outside the LED opening.
module bezel_fasteners(width, height) {
    for (x = [-4.5, width + 4.5])
        for (y = [height / 3, 2 * height / 3])
            translate([x, y, 0]) children();
}

module bezel_mount_ears() {
    for (side = [-1, 1])
        for (y = [outside_height / 3, 2 * outside_height / 3]) {
            x = side < 0 ? -4.5 : outside_width + 4.5;
            translate([x, y, 0]) difference() {
                hull() {
                    cylinder(d = 9, h = total_depth, $fn = 48);
                    translate([-side * 5.4 - 0.5, -4.5, 0])
                        cube([1, 9, total_depth]);
                }
                translate([0, 0, total_depth - 5.3])
                    cylinder(d = 4.2, h = 5.3 + epsilon, $fn = 48);
            }
        }
}

module bezel() {
    union() {
        bezel_frame();
        bezel_mount_ears();
    }
}

module bezel_frame() {
    difference() {
        cube([outside_width, outside_height, total_depth]);
        // Rear recess receives the panel. Its front face rests on the lip.
        translate([side_wall, side_wall, face_thickness])
            cube([pocket_width, pocket_height, seat_depth + epsilon]);
        // Front opening passes through the lip into the recess.
        translate([(outside_width - opening_width) / 2,
                   (outside_height - opening_height) / 2, -epsilon])
            cube([opening_width, opening_height, face_thickness + 2 * epsilon]);
    }
}

if (part == "corner") {
    intersection() {
        bezel();
        cube([coupon_size, coupon_size, total_depth + epsilon]);
    }
} else {
    bezel();
}
