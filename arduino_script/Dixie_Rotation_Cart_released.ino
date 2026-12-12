/* Dixie Rotation Rig
 *  Note:  Rotation calibration and slider calibration must be perform first before any rotation or slider movements.
 *
 *  Available Commands for Rotation:
 *  RP - Rotation position.  It's either 'T' for camera on top or 'B' for camera on bottom
 *  RT -  Rotate Top.  Dixie camera rotated to the top.
 *  RB -  Rotate Bottom.  Dixie camera rotated to the bottom.
 *  RH -  Rotate Home.  Homing, going at a very slow speed, as we don't know where we are.
 *  RC -  Rotation Calibration - Determine how many motor steps it takes to rotate 180 degrees.
 *
 *  Available Commands for Y-Axis Slider:
 *  SYH - slider y-axis home
 *  SYC - Slider y-axis calibrate
 *  SYP - Slider y-axis position
 *  SYMA, position - Slider y-axis move absolute.
 *  SYMR, position - Slider y-axis move relative position.
 */

#include <logilib.h>
#include <AccelStepper.h>
#include <EEPROM.h>
#define DEBUG false
#define PARK_UNKNOWN 'U'
#define PARK_TOP 'T'
#define PARK_BOTTOM 'B'

//Slider Y section, move front to back of the room
const int slider_y_dir = 13;
const int slider_y_pulse = 12;
const int slider_y_enable = 11;
const int slider_y_limit_home = A0; //back
const int slider_y_limit_end = A1; //front
int slider_y_distance = 0;
long slider_y_max = 0; //distance from the home position in millimeters
long slider_y_motor_steps = 0;
bool slider_y_homing_status = false;
#define SLIDER_Y_MAX_SPEED 800
#define SLIDER_Y_MIN_SPEED 200
#define SLIDER_Y_MAX_ACCEL 200
#define SLIDER_Y_STEPS_PER_MM 10  // Pinion gear have 20 teeth.  GT2 belt is 2mm per teeth.  So 1 rev on the motor is 40mm.  
                                  //Stepper controller is set to 400 steps per rev.  So it takes 10 steps to move 1mm.
AccelStepper  slider_y_stepper(AccelStepper::DRIVER,slider_y_pulse,slider_y_dir,0,0,false);
//End Slider Y

//rotation section
const int rotation_enable = 2;
const int rotation_direction = 3;
const int rotation_pulse = 4;
const int rotation_limit_bottom = 6;
const int rotation_limit_top = 5;
byte rotation_high_byte = 0;
byte rotation_low_byte = 0;
char rotation_parking_status = 'U';
int rotation_motor_steps = 0;
int curr_position = 0;
int rotation_limit_count = 0;
bool rotate_top_failed = false;
bool rotate_bottom_failed = false;
bool rotate_homing_status = false;

#define ROTATION_MAX_SPEED 1200
#define ROTATION_MIN_SPEED 100
#define ROTATION_MAX_ACCEL 100
#define QUARTER_TURN 200 //200 steps for motor to turn a quarter turn
//end rotation

//EEPROM location
#define ROTATION_MAX 0 //high byte of Max rotation travel
#define SLIDER_Y_MAX 4 

AccelStepper rotation_stepper(AccelStepper::DRIVER,rotation_pulse,rotation_direction,0,0,false);

RigType Rig;
//********************************************************************
void setup() {
  Rig.init("Dixie Rotation Cart", DEBUG);

  //rotation pins
  pinMode(rotation_enable, OUTPUT);
  pinMode(rotation_direction , OUTPUT);
  pinMode(rotation_pulse , OUTPUT);
  pinMode(rotation_limit_bottom, INPUT_PULLUP);
  pinMode(rotation_limit_top, INPUT_PULLUP);
  rotation_stepper.setEnablePin(rotation_enable);
  rotation_stepper.setMaxSpeed(ROTATION_MAX_SPEED);
  rotation_stepper.setAcceleration(ROTATION_MAX_ACCEL);
  rotation_stepper.disableOutputs();
  if (digitalRead(rotation_limit_bottom) == LOW){
    rotation_stepper.setCurrentPosition(0);  
    rotate_homing_status = true;
  }
  else if (digitalRead(rotation_limit_top) == LOW) {
    rotation_motor_steps = rotation_get_max_travel();
    rotation_stepper.setCurrentPosition(rotation_motor_steps);
    rotate_homing_status = true;
  }
  else {
    rotate_homing_status = false;
  }

  //Slider Y section, move front to back of the room
  pinMode(slider_y_dir, OUTPUT);
  pinMode(slider_y_pulse, OUTPUT);
  pinMode(slider_y_enable, OUTPUT);
  pinMode(slider_y_limit_home, INPUT_PULLUP);
  pinMode(slider_y_limit_end, INPUT_PULLUP);
  slider_y_stepper.setEnablePin(slider_y_enable);
  slider_y_stepper.setMaxSpeed(SLIDER_Y_MAX_SPEED);
  slider_y_stepper.setAcceleration(SLIDER_Y_MAX_ACCEL);
  slider_y_stepper.disableOutputs();
  slider_y_stepper.setCurrentPosition(0);
  slider_y_homing_status = false;
}

//*******************************************************************
void loop() {
  Rig.dissectInput(handleInput); //Wait for command from Serial Port
}

//******************************************************************
boolean handleInput(char *buffertext) {
  boolean goodcommand = true;
  if (DEBUG) {
    Serial.print(F("Debug: command received: "));
    Serial.println(buffertext);
  }
  switch (buffertext[0]) {
    //******************************************************************
    

    case 'S':  //Slider commands
      switch (buffertext[1]){
        case 'Y':
          switch (buffertext[2]) {
            case 'H': //Home
              home_y();
              break;
            case 'C': //Calibrate
              calibrate_y();
              break;
            case 'P': //Get position slider
              if(slider_y_homing_status == false){
                Serial.println("Slider_Y needs homing");
              }
              else{
                slider_y_distance = slider_y_get_position();
                Serial.println(slider_y_distance);
              }
              break;
            case 'M': //Move
              slider_y_distance = Rig.commaDelimitedInt(buffertext, 1); //distance is in mm
              if(buffertext[3] == 'A'){
                move_y_absolute(slider_y_distance);
              }
              else if(buffertext[3] == 'R'){
                move_y_relative(slider_y_distance);
              }
              else{
                goodcommand = false;
              }
              break;
            default:
              goodcommand = false;
              break;
          }
          break;
        default:
          goodcommand = false;
          break;
      }
      break;

    case 'R':  //Rotation commands
      switch (buffertext[1]) {
        case 'P': //Parking status
          rotation_parking_status = rotation_get_parking_status();
          Serial.print("Rotation: ");
          Serial.println(rotation_parking_status);
          break;
        case 'E': //Energized the motor.  Usful for debugging and testing.
          rotation_stepper.enableOutputs();
          break;
        case 'D': //De-energized the motor.  Usful for debugging and testing.
          rotation_stepper.disableOutputs();
          break;
        case 'T': //rotate Dixie camera to the top
          if (rotate_homing_status == false){
            Serial.println("Need to home rotation");
          }
          else{
            rotation_top();
          }
          break;
        case 'B': //rotate Dixie camera to the bottom
          if (rotate_homing_status == false){
            Serial.println("Need to home rotation");
          }
          else{
            rotation_bottom();
          }  
          break;
        case 'H': //homing, slowly rotate Dixie camera to the bottom
          rotation_home();
          break;
        case 'C': //Calibrate, determine max travel to rotate from bottom to top
          rotation_calibrate();
          break;
        default:
          goodcommand = false;
          break;
      }
      break;

    default:
      goodcommand = false;
      break;
  }
    return goodcommand;
}

//**************************************************************************
//If the position is unknown, not hitting the top or bottom limit switches,
//then homing is needed. Homing rotates slowly
//to turn the camera to the bottom.
//If we exceed max travel and still do not hit the limit switch, we quit,
//don't want to run forever.
//***************************************************************************
void rotation_home() {
  int max_travel = 0;
  const int homing_speed = 300;
  max_travel = rotation_get_max_travel();
  rotation_stepper.setCurrentPosition(max_travel + QUARTER_TURN);
  rotation_stepper.enableOutputs();
  delay(500);  //slight delay for motor to energized
  rotation_stepper.moveTo(0);
  rotation_stepper.setSpeed(homing_speed);
  while(rotation_get_parking_status() != PARK_BOTTOM && abs(rotation_stepper.distanceToGo()) > 0) {
    rotation_stepper.runSpeedToPosition();
  }
  delay(1000); //wait for move momentum to stop
    //rotation_stepper.disableOutputs();
  if (rotation_get_parking_status() != PARK_BOTTOM) {
    Serial.println("Failed: rotate to bottom");
  }
  else{
    rotation_stepper.setCurrentPosition(0);
    Serial.println("Rotation: bottom");
  }
  rotation_stepper.disableOutputs();
  rotate_homing_status = true;
}

//**************************************************************************
//Rotation Calibration will determine how many motor steps it takes to move
//from bottom to top, 180 degrees rotation.  Then, it stored that value in EEPROM
//This is a one time thing and must be performed before any other test can be run
//No check will be necessary, since this requires a person to be there to perform
//this test.
//**************************************************************************
void rotation_calibrate() {
 // rotation_clearance_check();
  const int cal_speed = 500;
  rotation_motor_steps = 0;
  rotation_stepper.enableOutputs();
  rotation_stepper.setSpeed(-cal_speed);
  delay(1000);
  while(rotation_get_parking_status() != PARK_BOTTOM) {
    rotation_stepper.runSpeed();
  }
  delay(2000);  //Wait for move momentum to stop
  rotation_stepper.setCurrentPosition(0);  //reached the bottom limit switch, set position to zero
  rotation_stepper.setSpeed(cal_speed);
  while(rotation_get_parking_status() != PARK_TOP) {
    rotation_stepper.runSpeed();
  }
  rotation_motor_steps = rotation_stepper.currentPosition();
  Serial.print("Debug: Steps it tooks to reach top limit switch = ");
  Serial.println(rotation_motor_steps);
  delay(2000); //slight delay to hold current position because of move momentum.
  //rotation_stepper.disableOutputs();
  EEPROM.put(ROTATION_MAX, rotation_motor_steps);
  Serial.println("Debug: Rotation calibrated");
  rotation_stepper.disableOutputs();
}

//**************************************************************************
//See where the camera is parked at.
//**************************************************************************
char rotation_get_parking_status() {
  if (digitalRead(rotation_limit_top) == LOW) {
    return PARK_TOP;
  }

  if (digitalRead(rotation_limit_bottom) == LOW) {
    return PARK_BOTTOM;
  }
  return PARK_UNKNOWN;
}

//**************************************************************************
//Rotate Dixie with camera at the top
//**************************************************************************
void rotation_top() {
  int max_travel = 0;
  max_travel = rotation_get_max_travel();

  //if we are already at top, nothing to do.
  if (rotation_get_parking_status() == PARK_TOP) {
    Serial.println("Rotation: top");
    return;
  }

  //move slowly if we don't know where we are, don't want to slam into the limit end stop
  else if (rotation_get_parking_status() == PARK_UNKNOWN) {
    rotation_stepper.setCurrentPosition(0);
    rotation_stepper.enableOutputs();
    delay(1000);
    rotation_stepper.moveTo(max_travel + QUARTER_TURN);
    rotation_stepper.setSpeed(ROTATION_MIN_SPEED);
    while(rotation_get_parking_status() != PARK_TOP && abs(rotation_stepper.distanceToGo()) > 0) {
      rotation_stepper.runSpeedToPosition();
    }
  }
  //move at full speed with acceleration and deceleration
  else{
    rotation_motor_steps = rotation_get_max_travel();
    rotation_stepper.enableOutputs();
    delay(1000);
    rotation_stepper.moveTo(rotation_motor_steps);
    while (rotation_get_parking_status() != PARK_TOP && abs(rotation_stepper.distanceToGo()) > 0) {
      //keep on running until either we hit the limit switch or we reach max travel
      rotation_stepper.run();
    }
    //If limit switch is not reached, give it another quarter turn on the motor, because of slippage
    delay(300); // switch debounce
    if (rotation_get_parking_status() != PARK_TOP) {
      max_travel = rotation_get_max_travel() + QUARTER_TURN;
      rotation_stepper.moveTo(max_travel);
      rotation_stepper.setSpeed(ROTATION_MIN_SPEED);
      while(rotation_get_parking_status() != PARK_TOP && abs(rotation_stepper.distanceToGo()) > 0) {
        rotation_stepper.runSpeedToPosition();
      }
    }
  }
  //slight additional movement to engage the limit switch, so it don't bounce
  rotation_stepper.setSpeed(ROTATION_MIN_SPEED);
  rotation_stepper.move(200); //move 50 steps
  rotation_stepper.runSpeedToPosition();

  delay(1000); //wait for move momentum to stop
  if (rotation_get_parking_status() == PARK_TOP) {
    //rotation_motor_steps = rotation_get_max_travel();
    rotation_stepper.setCurrentPosition(max_travel);
    Serial.println("Rotation: top");
  }
  else{
    rotate_top_failed = true;
    Serial.println("Failed: rotate to top");
  }
  rotation_stepper.disableOutputs();
}

//**************************************************************************
//Walker Calibration measures the length of the rail that the walker can
//travel.  If user input parameter that is greater than the Max Travel, then
//firmware will prevent it.  It's a one time thing and the value is stored in
//EEPROM.
//**************************************************************************
void rotation_bottom() {
  int max_travel = 0;
  max_travel = rotation_get_max_travel();
  
  //at bottom, nothing else to do
  if (rotation_get_parking_status() == PARK_BOTTOM) {
    Serial.println("Rotation: bottom");
    return;
  }
  //if the position is unknown, slow rotation is required to prevent banging at the endstop
  else if (rotation_get_parking_status() == PARK_UNKNOWN) {
    rotation_stepper.setCurrentPosition(max_travel + QUARTER_TURN);
    rotation_stepper.setSpeed(ROTATION_MIN_SPEED);
    rotation_stepper.enableOutputs();
    delay(1000);
    rotation_stepper.moveTo(0);
    while(rotation_get_parking_status() != PARK_BOTTOM && abs(rotation_stepper.distanceToGo()) > 0) {
      rotation_stepper.runSpeedToPosition();
    }
  }
  else{
    rotation_motor_steps = 0;
    rotation_stepper.enableOutputs();
    delay(1000);
    rotation_stepper.moveTo(rotation_motor_steps);
    while (rotation_get_parking_status() != PARK_BOTTOM && abs(rotation_stepper.distanceToGo()) > 0) {
      //keep on running until either we hit the limit switch or we reach max travel
      rotation_stepper.run();
    }
    //If limit switch is not reached, give it another quarter turn on the motor, because of slippage
    if (rotation_get_parking_status() != PARK_BOTTOM) {
      rotation_stepper.setCurrentPosition(QUARTER_TURN);
      rotation_stepper.moveTo(0);
      rotation_stepper.setSpeed(ROTATION_MIN_SPEED);
      while(rotation_get_parking_status() != PARK_BOTTOM && abs(rotation_stepper.distanceToGo()) > 0) {
        rotation_stepper.runSpeedToPosition();
      }
    }
  }
  //slight additional movement to engage the limit switch, so it don't bounce
  rotation_stepper.setSpeed(-ROTATION_MIN_SPEED);
  rotation_stepper.move(200); //move 50 steps
  rotation_stepper.runSpeedToPosition();

  delay(1000);  //wait for move momentum to stop
  if (rotation_get_parking_status() == PARK_BOTTOM) {
    rotation_stepper.setCurrentPosition(0);
    Serial.println("Rotation: bottom");
  }
  else{
    rotate_bottom_failed = true;
    Serial.println("Failed: rotate to bottom");
  }
  rotation_stepper.disableOutputs();
}

//**************************************************************************
//Return the max travel distance, in motor steps, that was stored during calibration.
//**************************************************************************
int rotation_get_max_travel() {
  rotation_motor_steps = 0;
  EEPROM.get(ROTATION_MAX, rotation_motor_steps); 
  return rotation_motor_steps;
}

//****************************************************************************************************
//Calibrating Y-Axis
//****************************************************************************************************
void calibrate_y() {
  Serial.println("Calibrating Y-Axis");
  slider_y_motor_steps = 0;
  slider_y_stepper.enableOutputs();
  delay(500);  //slight delay for motor to energized
  slider_y_stepper.setSpeed(-SLIDER_Y_MIN_SPEED); //set moving direction toward the home limit switch
  while(digitalRead(slider_y_limit_home) != LOW) { //Keep on moving until the home limit switch is reached
    slider_y_stepper.runSpeed();
  }
  delay(1000);
  slider_y_stepper.setCurrentPosition(0);  //Home position is reached, set to 0
  slider_y_stepper.setSpeed(SLIDER_Y_MIN_SPEED); //set moving direction toward the end limit switch
  while(digitalRead(slider_y_limit_end) != LOW) { //Keep on moving until the end limit switch is reached
    slider_y_stepper.runSpeed();
  }
  slider_y_motor_steps = slider_y_stepper.currentPosition(); //end limit switch is reached, get current position
  Serial.print("Debug: Slider_y max travel in motor steps = "); //display the steps needed to travel from home to end limit
  Serial.println(slider_y_motor_steps);
  EEPROM.put(SLIDER_Y_MAX, slider_y_motor_steps);
  slider_y_stepper.disableOutputs();
}

//***************************
//Homing Y-Axis
//***************************
void home_y() {
  Serial.println("Homing Y-Axis");
  Serial.println("Homing in progress.");
  slider_y_stepper.enableOutputs();
  delay(500);  //slight delay for motor to energized
  slider_y_stepper.setSpeed(-SLIDER_Y_MIN_SPEED);
  while(digitalRead(slider_y_limit_home) != LOW) {
    slider_y_stepper.runSpeed();
  } 
  slider_y_stepper.setCurrentPosition(0);
  slider_y_stepper.disableOutputs();
  slider_y_homing_status = true;
}

//***************************
//Y-Axis movements absolute
//***************************
void move_y_absolute(int distance) {
  long max_travel = 0;
  long current_distance = 0;
  current_distance = slider_y_stepper.currentPosition();
  max_travel = slider_y_get_max();
  slider_y_motor_steps = long(distance) * SLIDER_Y_STEPS_PER_MM;
  if(slider_y_homing_status == false){
    Serial.println("slider_y needs homing");
  }
  else if(slider_y_motor_steps > max_travel){
    Serial.println ("Exceeded Max travel.");
  }
  else{
    slider_y_stepper.enableOutputs();
    delay(500); //wait for motor to energize
    slider_y_stepper.moveTo(slider_y_motor_steps);
    while  (abs(slider_y_stepper.distanceToGo()) > 0) {
      slider_y_stepper.run();
      if (slider_y_motor_steps < current_distance){
        if (digitalRead(slider_y_limit_home) == LOW){
          slider_y_stepper.disableOutputs();  
          break;
        }
      }
      else {
        if (digitalRead(slider_y_limit_end) == LOW){
          slider_y_stepper.disableOutputs();  
          break;
        }
      }
    }
    delay(1000);
    slider_y_stepper.disableOutputs();
  }
}

//***************************
//Y-Axis movements relative
//***************************
void move_y_relative(int distance) {
  long max_travel = 0;
  long current_distance = 0;
  current_distance = slider_y_stepper.currentPosition();
  max_travel = slider_y_get_max();
  slider_y_motor_steps = long(distance) * SLIDER_Y_STEPS_PER_MM;
  if (abs(slider_y_motor_steps) > max_travel){
    Serial.println ("Exceeded Max travel.");
  }
  else{
    slider_y_stepper.enableOutputs();
    delay(500); //wait for motor to energize
    slider_y_stepper.move(slider_y_motor_steps);
    while  (abs(slider_y_stepper.distanceToGo()) > 0) {
      slider_y_stepper.run();
      if (slider_y_motor_steps < current_distance){
        if (digitalRead(slider_y_limit_home) == LOW){
          slider_y_stepper.disableOutputs();  
          break;
        }
      }
      else {
        if (digitalRead(slider_y_limit_end) == LOW){
          slider_y_stepper.disableOutputs();  
          break;
        }
      }
    }
    delay(1000);
    slider_y_stepper.disableOutputs();
  }
}

//**************************************************************************
//Return the max travel distance, in motor steps, that was stored during calibration.
//**************************************************************************
long slider_y_get_max() {
  slider_y_max = 0;
  EEPROM.get(SLIDER_Y_MAX, slider_y_max);
  return slider_y_max;
}

//**************************************************************************
//Return the max travel distance, in motor steps, that was stored during calibration.
//**************************************************************************
long slider_y_get_position() {
  long current_position = 0;
  slider_y_motor_steps = slider_y_stepper.currentPosition();
  current_position = slider_y_motor_steps/SLIDER_Y_STEPS_PER_MM;
  return current_position;
}
