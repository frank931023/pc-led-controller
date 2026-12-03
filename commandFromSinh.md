

# Camera lift cart
Note:  Slider calibration must be performed first before any slider movements can be performed.

Available Commands for Elevator:
- EGP - Elevator Get Position
- ESP, position(int) -  Elevator set position.  Min value = 82 cm, max value = 182 cm. Movements are in 1 centimeter increments.

Available Commands for Slider:
- SXH - slider x-axis home
- SXC - Slider x-axis calibrate.  Already calibrated, no action required.
- SXML - Slider x-axis move left cameras to center
- SXMR - Slider x-axis move right cameras to center
- SXP - Slider x-axis position.  Either 0 or max, no in-between.

# Ceiling Carts
- There are 2 ceiling carts, a front cart, which is near the camera cart, and a rear cart, which is near Dixie cart.
- Note:  Ceiling carts have x, y, and z axes for movements.  There is also a tilt and rotation function.
- Homing must be done on the x,y,z axes before you can move them.  During power up or Serial Port reset, the Arduino loses its position and must be home before any movements can be made.  Only relative move can be used if homing is not performed yet, and must be done with a person present, to observe the movement and not make the cart bump into other carts.

Available Commands for EEPROM Read/Write:
- Note: You do not need to do these commands, it's already done when I uploaded the FW and tested the carts.
- ERC - EEPROM read cart type, 'R' = rear cart, 'F' = front cart
- EWC, cart_type - EEPROM write cart_type, 'R' = rear cart, 'F' = front cart

Available Commands for x-axis controls:
- SXC - Slider X Calibrate. It’s already calibrated, no action is needed.
- SXH - Slider X Home.  Homing position, which is set to zero.
- SXP - Slider X Position, Get slider X current position
- SXMA, distance - Slider X-axis move absolute.  Distance is in mm
- SXMR, distance - Slider X-axis move relative.  
 
Available Commands for y-axis controls:
- SYC - Slider Y Calibrate. It’s already calibrated, no action is needed.
- SYH - Slider Y Home.  Homing position, which is set to zero.
- SYP - Slider Y Position, Get slider Y current position
- SYMA, distance - Slider Y-axis move absolute.  Distance is in mm
- SYMR, distance - Slider Y-axis move relative.  

Available Commands for z-axis controls:
- SZC - Slider Z Calibrate. It’s already calibrated, no action is needed. 
- SZH - Slider Z Home.  Homing position, which is set to zero.
- SZP - Slider Z Position, Get slider Z current position
- SZMA, distance - Slider Z axis move absolute.  Distance is in mm
- SZMR, distance - Slider Z move relative.  

Available Commands for rotation controls:
- RH - rotation home
- RM, angle - rotation move, angle in degrees (-180 to 180 degrees)
- RP - rotation position

# Dixie Rotation Cart
Note:  Rotation calibration and slider calibration must be performed first before any rotation or slider movements.

Available Commands for Rotation:
RP - Rotation position.  It's either 'T' for camera on top or 'B' for camera on bottom
RT -  Rotate Top.  Dixie camera rotated to the top.
RB -  Rotate Bottom.  Dixie camera rotated to the bottom.
RH -  Rotate Home.  Homing, going at a very slow speed, as we don't know where we are.
RC -  Rotation Calibration, already calibrated,no action is required

Available Commands for Y-Axis Slider:
SYH - slider y-axis home
SYC - Slider y-axis calibrate. Already calibrated,no action is required
SYP - Slider y-axis position
SYMA, position - Slider y-axis move absolute.
SYMR, position - Slider y-axis move relative position.
 

# HAT Cart commands
? - querry rig name, return a string containing the rig name

X-Axis slide, move from side to side of the room
SXC - slider calibrate, no action is needed, already calibrated.
SXH - slider home
SXP - slider position, will return an integer of the current slider position in millimeters
SXMA, distance - slider move absolute, distance is the distance the slider will move to, in millimeters
SXMR, distance - slider move relative, distance is the distance the slider will move to, in millimeters

Y-Axis slide, move from front to back of the room
SYC - slider calibrate, no action is needed, already calibrated.
SYH - slider home
SYP - slider position, will return an integer of the current slider position in millimeters
SYMA, distance - slider move absolute, distance is the distance the slider will move to, in millimeters
SYMR, distance - slider move relative, distance is the distance the slider will move to, in millimeters

Z-Axis slide, move artificial HAT up and down
SZC - slider calibrate, no action is needed, already calibrated.
SZH - slider home
SZP - slider position, will return an integer of the current slider position in millimeters
SZMA, distance - slider move, distance is the distance the slider will move to, in millimeters
SZMR, distance - slider move relative, distance is the distance the slider will move to, in millimeters

Rotation - rotate the HAT from -180 to 180 degrees, 0 degrees is directly facing the front of the room.
RC - rotation calibrate, no action is needed, already calibrated.
RH - rotation home, zero degrees.
RP - rotation position, will return an integer of the current rotation position, angle in degrees.
RM, angle - rotation move, angle is the angle that the rotation mechanism will rotate to, in degrees.


# Table Cart
There are 2 table carts, a front cart, which is near the camera cart, and a rear cart, which is near Dixie cart.
Note:  table calibration and slider calibration must be perform first before any table or slider movements.

Available Commands for EEPROM Read/Write:
ERC - EEPROM read cart type, returns a char, 'R' = rear cart, 'F' = front cart
EWC, cart_type - EEPROM write cart_type (char). valid value for cart_type are 'R' = rear cart, 'F' = front cart

Available Commands for table:
TP - table position
TO, height -  Table open, height is in mm. Min height for table open is 725mm and max height is 775mm
TF -  Table Fold
TH -  Table Homing
TC -  table Calibration - Determine how many motor steps it takes to move the table all the way up.

Available Commands for Slider Y-Axis:
SYH - slider home
SYC - Slider calibrate
SYP - Slider position
SYMA, position - Slider move absolute, position = long asolute position
SYMR, position - Slider move relative, position = long asolute position




