/* HAT Cart commands
*
*  ? - querry rig name, return a string containing the rig name
*
* X-Axis slide, move from side to side of the room
*-------------------------------------------------
* SXC - slider calibrate, only do once, to determine the max travel distance between the 2 limit switches
* SXH - slider home
* SXP - slider position, will return an integer of the current slider position in millimeters
* SXMA, distance - slider move absolute, distance is the distance the slider will move to, in millimeters
* SXMR, distance - slider move relative, distance is the distance the slider will move to, in millimeters

* Y-Axis slide, move from front to back of the room
*-------------------------------------------------
* SYC - slider calibrate, only do once, to determine the max travel distance between the 2 limit switches
* SYH - slider home
* SYP - slider position, will return an integer of the current slider position in millimeters
* SYMA, distance - slider move absolute, distance is the distance the slider will move to, in millimeters
* SYMR, distance - slider move relative, distance is the distance the slider will move to, in millimeters
*
* Z-Axis slide, move artificial HAT up and down
*-------------------------------------------------
* SZC - slider calibrate, only do once, to determine the max travel distance between the 2 limit switches
* SZH - slider home
* SZP - slider position, will return an integer of the current slider position in millimeters
* SZMA, distance - slider move, distance is the distance the slider will move to, in millimeters
* SZMR, distance - slider move relative, distance is the distance the slider will move to, in millimeters
*
* Rotation - rotate the HAT from -180 to 180 degrees, 0 degrees is directly facing the front of the room.
*-------------------------------------------------
* RC - rotation calibrate, only do once, to determine the stepper motor steps to go from -180 to 180 degrees
* RH - rotation home, zero degrees
* RP - rotation position, will return an integer of the current rotation position, angle in degrees
* RM, angle - rotation move, angle is the angle that the rotation mechanism will rotate to, in degrees
*/

#include <logilib.h>
#include <AccelStepper.h>
#include <Servo.h>
#define DEBUG false
long current_distance = 0;

//*******************************************************************************************
//Position Sensor stuff, to determine the rotation position of the HAT 
//*******************************************************************************************
#include <Wire.h>
int AS5200_ADR = 0x40;
const int raw_ang_hi = 0x0c;
const int raw_ang_lo = 0x0d;
const int ang_hi = 0x0e;
const int ang_lo = 0x0f;
const int stat = 0x0b;
const int agc = 0x1a;
const int mag_hi = 0x1b;
const int mag_lo = 0x1c;

//Slider X section, move side to side of the room
const int slider_x_enable = 4;
const int slider_x_dir = 3;
const int slider_x_pulse = 2;
const int slider_x_limit_home = 5; //back
const int slider_x_limit_end = 6; //front
int slider_x_distance = 0;
long slider_x_max = 0; //distance from the home position in millimeters
long slider_x_motor_steps = 0;
bool slider_x_homing_status = false;
#define SLIDER_X_MAX_SPEED 3500
#define SLIDER_X_MIN_SPEED 800
#define SLIDER_X_MAX_ACCEL 500
#define SLIDER_X_STEPS_PER_MM 20  // Pinion gear have 20 teeth.  GT2 belt is 2mm per teeth.  So 1 rev on the motor is 40mm.  
                                  //Stepper controller is set to 800 steps per rev.  So it takes 20 steps to move 1mm.
AccelStepper  slider_x_stepper(AccelStepper::DRIVER,slider_x_pulse,slider_x_dir,0,0,false);
//End Slider X

//Slider Y section, move front to back of the room
const int slider_y_enable = 10;
const int slider_y_dir = 9;
const int slider_y_pulse = 8;
const int slider_y_limit_home = 11; //back
const int slider_y_limit_end = 12; //front
int slider_y_distance = 0;
long slider_y_max = 0; //distance from the home position in millimeters
long slider_y_motor_steps = 0;
bool slider_y_homing_status = false;
#define SLIDER_Y_MAX_SPEED 1400
#define SLIDER_Y_MIN_SPEED 300
#define SLIDER_Y_MAX_ACCEL 400
#define SLIDER_Y_STEPS_PER_MM 10  // Pinion gear have 20 teeth.  GT2 belt is 2mm per teeth.  So 1 rev on the motor is 40mm.  
                                  //Stepper controller is set to 400 steps per rev.  So it takes 10 steps to move 1mm.
AccelStepper  slider_y_stepper(AccelStepper::DRIVER,slider_y_pulse,slider_y_dir,0,0,false);
//End Slider Y

//Slider Z section, move speaker up and down
const int slider_z_enable = 24;
const int slider_z_dir = 23;
const int slider_z_pulse = 22;
const int slider_z_limit_home = 25; 
const int slider_z_limit_end = 26; 
int slider_z_distance = 0;
long slider_z_max = 0; //distance from the home position in millimeters
long slider_z_motor_steps = 0;
bool slider_z_homing_status = false;
#define SLIDER_Z_MAX_SPEED 3000
#define SLIDER_Z_MIN_SPEED 1000
#define SLIDER_Z_MAX_ACCEL 400
#define SLIDER_Z_STEPS_PER_MM 200  // Lead screw is 5mm lead per rev.  So 1 rev on the motor is 5mm.  
                                  //Stepper controller is set to 200 steps per rev.  Stepper motor is 5:1 gear reduction, so it takes 1000 steps to turn 1 rev, or 200 steps to move 1mm.
                                  //Max travel is 879 mm.
AccelStepper  slider_z_stepper(AccelStepper::DRIVER,slider_z_pulse,slider_z_dir,0,0,false);
//End Slider Z

//Rotation section, rotate the speaker from -180 to 180 degrees
const int rotation_enable = 15;
const int rotation_dir = 14;
const int rotation_pulse = 13;
const int rotation_limit_home = 16; //back
const int rotation_sensor_sda = 20;
const int rotation_sensor_scl = 21;
int rotation_position = 0; 
int rotation_motor_steps = 0;
int rot_steps_per_degree = 0;
const int r_padding = 20;
bool rotation_homing_status = false;
#define ROTATION_MAX_SPEED 1000
#define ROTATION_MIN_SPEED 400
#define ROTATION_MAX_ACCEL 200
//#define ROTATION_STEPS_PER_DEGREE 17.78  // Stepper controller is set to 6400 steps per rev.  So, it takes 6400 steps to turn 360 degrees. 
                                      // Zero degrees is facing the front of the room.  Negative degrees turn clockwise and positive turns counter clockwise.
AccelStepper  rotation_stepper(AccelStepper::DRIVER,rotation_pulse,rotation_dir,0,0,false);
//End Rotation

//EEPROM location
#define SLIDER_X_MAX 0
#define SLIDER_Y_MAX 4 
#define SLIDER_Z_MAX 8 
#define ROTATION_MAX 12 
#define ROTATION_L_PADDING 18
#define ROTATION_R_PADDING 20
#define ROT_STEPS_CCW 22
#define ROT_STEPS_CW 24
#define ROT_ANGLE_CW 26
#define ROT_ANGLE_CCW 28
#define ROT_STEPS_PER_DEGREES 30
#define CALIBINDEX_ROTATIONHOME 32
#define ROTATION_LEFT_LIMIT 34
#define ROTATION_RIGHT_LIMIT 36

RigType Rig;
//********************************************************************
void setup() {
  Rig.init("HAT Cart", DEBUG);
  Wire.begin(); //wire communication begins for the rotation sensor
  EEPROM.get(ROT_STEPS_PER_DEGREES, rot_steps_per_degree);

  //Slider X section, move side to side of the room
  pinMode(slider_x_dir, OUTPUT);
  pinMode(slider_x_pulse, OUTPUT);
  pinMode(slider_x_enable, OUTPUT);
  pinMode(slider_x_limit_home, INPUT_PULLUP);
  pinMode(slider_x_limit_end, INPUT_PULLUP);
  slider_x_stepper.setEnablePin(slider_x_enable);
  slider_x_stepper.setMaxSpeed(SLIDER_X_MAX_SPEED);
  slider_x_stepper.setAcceleration(SLIDER_X_MAX_ACCEL);
  slider_x_stepper.disableOutputs();
  slider_x_stepper.setCurrentPosition(0);
  slider_x_homing_status = false;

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

    //Slider Z section, move speaker up and down
  pinMode(slider_z_dir, OUTPUT);
  pinMode(slider_z_pulse, OUTPUT);
  pinMode(slider_z_enable, OUTPUT);
  pinMode(slider_z_limit_home, INPUT_PULLUP);
  pinMode(slider_z_limit_end, INPUT_PULLUP);
  slider_z_stepper.setEnablePin(slider_z_enable);
  slider_z_stepper.setMaxSpeed(SLIDER_Z_MAX_SPEED);
  slider_z_stepper.setAcceleration(SLIDER_Z_MAX_ACCEL);
  slider_z_stepper.disableOutputs();
  slider_z_stepper.setCurrentPosition(0);
  slider_z_homing_status = false;

  //Rotation section, rotate the speaker from -180 to 180 degrees
  pinMode(rotation_dir, OUTPUT);
  pinMode(rotation_pulse, OUTPUT);
  pinMode(rotation_enable, OUTPUT);
  pinMode(rotation_limit_home, INPUT);
  rotation_stepper.setEnablePin(rotation_enable);
  rotation_stepper.setMaxSpeed(ROTATION_MAX_SPEED);
  rotation_stepper.setAcceleration(ROTATION_MAX_ACCEL);
  rotation_stepper.disableOutputs();
  rotation_stepper.setCurrentPosition(0);
  rotation_homing_status = false;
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
    //***********************buffertext[0]******************************
    case 'S':  //Slider commands
      switch (buffertext[1]) {
        //***********************buffertext[1]**************************
        case 'X':
          switch (buffertext[2]) {
            case 'C':
              //Serial.println("Calling calibrate x");
              calibrate_x();
              break;

            case 'H':
              //Serial.println("Calling home x");
              home_x();
              break;

            case 'P':
              if(slider_x_homing_status == false){
                Serial.println("Slider_X needs homing");
              }
              else{
                slider_x_distance = slider_x_get_position();
                Serial.println(slider_x_distance);
              }
              break;

            case 'M':
              slider_x_distance = Rig.commaDelimitedInt(buffertext, 1); //distance is in mm
              if(buffertext[3] == 'A'){
                move_x_absolute(slider_x_distance);
              }
              else if(buffertext[3] == 'R'){
                move_x_relative(slider_x_distance);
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

        //***********************buffertext[1]**************************
        case 'Y':
          switch (buffertext[2]) {
            case 'C':
              //Serial.println("Calling calibrate y");
              calibrate_y();
              break;

            case 'H':
              //Serial.println("Calling home y");
              home_y();
              break;

            case 'P':
              if(slider_y_homing_status == false){
                Serial.println("Slider_Y needs homing");
              }
              else{
                slider_y_distance = slider_y_get_position();
                Serial.println(slider_y_distance);
              }
              break;

            case 'M':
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
        
        //***********************buffertext[1]**************************
        case 'Z':
          switch (buffertext[2]) {
            case 'C':
              Serial.println("Calling calibrate z");
              calibrate_z();
              break;

            case 'H':
              Serial.println("Calling home z");
              home_z();
              break;

            case 'P':
              if(slider_z_homing_status == false){
                Serial.println("Slider_Z needs homing");
              }
              else{
                slider_z_distance = slider_z_get_position();
                Serial.println(slider_z_distance);
              }
              break;

            case 'M':
              slider_z_distance = Rig.commaDelimitedInt(buffertext, 1); //distance is in mm
              if(buffertext[3] == 'A'){
                move_z_absolute(slider_z_distance);
              }
              else if(buffertext[3] == 'R'){
                move_z_relative(slider_z_distance);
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
        
        //***********************buffertext[1]**************************
        default:
          goodcommand = false;
          break;  
      }
      break;

    //***********************buffertext[0]******************************
    case 'R':  //rotate command 
      switch (buffertext[1]) {
        //***********************buffertext[1]**************************
        case 'C':
          Rig.writeCalibrationValue(CALIBINDEX_ROTATIONHOME, getRotationPosition());
          rotationCalibrate();
          //Serial.println(getRotationPosition());
          break;

        //***********************buffertext[1]**************************
        case 'H':
          rotate_to_angle(0);
          break;

        //***********************buffertext[1]**************************
        case 'P':
          rotation_position = getNormalizedAngle();
          Serial.println(rotation_position);
          break;

        //***********************buffertext[1]**************************
        case 'M':
          //Serial.println("Calling rotation move");
          rotation_position = Rig.commaDelimitedInt(buffertext, 1);
          if (rotation_position < -180 || rotation_position > 180){
            Serial.println("rotation out of range");
          }
          else{
            rotate_to_angle(rotation_position);          
            break;
          }
          break;

        //***********************buffertext[1]**************************      
        default:
          goodcommand = false;
          break;
      }
      break;

    //***********************buffertext[0]******************************
    default:
      goodcommand = false;
      break;
  }
  return goodcommand;
}


//****************************************************************************************************
//Calibrating X-Axis
//****************************************************************************************************
void calibrate_x() {
  Serial.println("Calibrating X-Axis");
  slider_x_motor_steps = 0;
  slider_x_stepper.enableOutputs();
  delay(500);  //slight delay for motor to energized
  slider_x_stepper.setSpeed(-SLIDER_X_MIN_SPEED); //set moving direction toward the home limit switch
  while(digitalRead(slider_x_limit_home) != LOW) { //Keep on moving until the home limit switch is reached
    slider_x_stepper.runSpeed();
  }
  delay(1000);
  slider_x_stepper.setCurrentPosition(0);  //Home position is reached, set to 0
  slider_x_stepper.setSpeed(SLIDER_X_MIN_SPEED); //set moving direction toward the end limit switch
  while(digitalRead(slider_x_limit_end) != LOW) { //Keep on moving until the end limit switch is reached
    slider_x_stepper.runSpeed();
  }
  slider_x_motor_steps = slider_x_stepper.currentPosition(); //end limit switch is reached, get current position
  Serial.print("Debug: Slider_x max travel in motor steps = "); //display the steps needed to travel from home to end limit
  Serial.println(slider_x_motor_steps);
  EEPROM.put(SLIDER_X_MAX, slider_x_motor_steps);
  slider_x_stepper.disableOutputs();
}

//***************************
//Homing X-Axis
//***************************
void home_x() {
  //Serial.println("Homing X-Axis");
  //Serial.println("Homing in progress.");
  slider_x_stepper.enableOutputs();
  delay(500);  //slight delay for motor to energized
  slider_x_stepper.setSpeed(SLIDER_X_MIN_SPEED);
  while(digitalRead(slider_x_limit_end) != LOW) {
    slider_x_stepper.runSpeed();
  } 
  slider_x_motor_steps = slider_x_get_max();
  slider_x_stepper.setCurrentPosition(slider_x_motor_steps);
  slider_x_stepper.disableOutputs();
  slider_x_homing_status = true;
}

//***************************
//X-Axis movements absolute
//***************************
void move_x_absolute(int distance) {
  long max_travel = 0;
  long current_distance = 0;
  current_distance = slider_x_stepper.currentPosition();
  max_travel = slider_x_get_max();
  slider_x_motor_steps = long(distance) * SLIDER_X_STEPS_PER_MM;
  if(slider_x_homing_status == false){
    Serial.println("slider_x needs homing");
  }
  else if (slider_x_motor_steps > max_travel){
    Serial.println ("Exceeded Max travel.");
  }
  else{
    slider_x_stepper.enableOutputs();
    delay(500); //wait for motor to energize
    slider_x_stepper.moveTo(slider_x_motor_steps);
    while  (abs(slider_x_stepper.distanceToGo()) > 0) {
      slider_x_stepper.run();
      if (slider_x_motor_steps < current_distance){
        if (digitalRead(slider_x_limit_home) == LOW){
          slider_x_stepper.disableOutputs();  
          break;
        }
      }
      else {
        if (digitalRead(slider_x_limit_end) == LOW){
          slider_x_stepper.disableOutputs();  
          break;
        }
      }
    }
    delay(1000);
    slider_x_stepper.disableOutputs();
  }
}

//***************************
//X-Axis movements relative
//***************************
void move_x_relative(int distance) {
  long max_travel = 0;
  long current_distance = 0;
  current_distance = slider_x_stepper.currentPosition();
  max_travel = slider_x_get_max();
  slider_x_motor_steps = long(distance) * SLIDER_X_STEPS_PER_MM;
  if (abs(slider_x_motor_steps) > max_travel){
    Serial.println ("Exceeded Max travel.");
  }
  else{
    slider_x_stepper.enableOutputs();
    delay(500); //wait for motor to energize
    slider_x_stepper.move(slider_x_motor_steps);
    while  (abs(slider_x_stepper.distanceToGo()) > 0) {
      slider_x_stepper.run();
      if (slider_x_motor_steps < current_distance){
        if (digitalRead(slider_x_limit_home) == LOW){
          slider_x_stepper.disableOutputs();  
          break;
        }
      }
      else {
        if (digitalRead(slider_x_limit_end) == LOW){
          slider_x_stepper.disableOutputs();  
          break;
        }
      }
    }
    delay(1000);
    slider_x_stepper.disableOutputs();
  }
}

//**************************************************************************
//Return the max travel distance, in motor steps, that was stored during calibration.
//**************************************************************************
long slider_x_get_max() {
  slider_x_max = 0;
  EEPROM.get(SLIDER_X_MAX, slider_x_max);
  return slider_x_max;
}

//**************************************************************************
//Return the max travel distance, in motor steps, that was stored during calibration.
//**************************************************************************
long slider_x_get_position() {
  long current_position = 0;
  slider_x_motor_steps = slider_x_stepper.currentPosition();
  current_position = slider_x_motor_steps/SLIDER_X_STEPS_PER_MM;
  return current_position;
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
//****************************************************************************************************
//Calibrating Z-Axis
//****************************************************************************************************
void calibrate_z() {
  Serial.println("Calibrating Z-Axis");
  slider_z_motor_steps = 0;
  slider_z_stepper.enableOutputs();
  delay(500);  //slight delay for motor to energized
  slider_z_stepper.setSpeed(-SLIDER_Z_MIN_SPEED); //set moving direction toward the home limit switch
  while(digitalRead(slider_z_limit_home) != LOW) { //Keep on moving until the home limit switch is reached
    slider_z_stepper.runSpeed();
  }
  slider_z_stepper.setCurrentPosition(0);  //Home position is reached, set to 0
  slider_z_stepper.setSpeed(SLIDER_Z_MIN_SPEED); //set moving direction toward the end limit switch
  while(digitalRead(slider_z_limit_end) != LOW) { //Keep on moving until the end limit switch is reached
    slider_z_stepper.runSpeed();
  }
  slider_z_motor_steps = slider_z_stepper.currentPosition(); //end limit switch is reached, get current position
  Serial.print("Debug: Slider_z max travel in motor steps = "); //display the steps needed to travel from home to end limit
  Serial.println(slider_z_motor_steps);
  EEPROM.put(SLIDER_Z_MAX, slider_z_motor_steps);
  slider_z_stepper.disableOutputs();
}

//***************************
//Homing Z-Axis
//***************************
void home_z() {
  Serial.println("Homing Z-Axis");
  Serial.println("Homing in progress.");
  slider_z_stepper.enableOutputs();
  delay(500);  //slight delay for motor to energized
  slider_z_stepper.setSpeed(-SLIDER_Z_MIN_SPEED);
  while(digitalRead(slider_z_limit_home) != LOW) {
    slider_z_stepper.runSpeed();
  } 
  slider_z_stepper.setCurrentPosition(0);
  slider_z_stepper.disableOutputs();
  slider_z_homing_status = true;
}

//***************************
//Z-Axis movements absolute, distance is in mm
//***************************
void move_z_absolute(int distance) {
  long max_travel = 0;
  long current_distance = 0;
  current_distance = slider_z_stepper.currentPosition();
  max_travel = slider_z_get_max();
  slider_z_motor_steps = long(distance) * SLIDER_Z_STEPS_PER_MM;
  if(slider_z_homing_status == false){
    Serial.println("slider_z needs homing");
  }
  else if(slider_z_motor_steps > max_travel){
    Serial.println ("Exceeded Max travel.");
  }
  else{
    slider_z_stepper.enableOutputs();
    delay(500); //wait for motor to energize
    slider_z_stepper.moveTo(slider_z_motor_steps);
    while  (abs(slider_z_stepper.distanceToGo()) > 0) {
      slider_z_stepper.run();
      if (slider_z_motor_steps < current_distance){
        if (digitalRead(slider_z_limit_home) == LOW){
          slider_z_stepper.disableOutputs();  
          slider_z_stepper.setCurrentPosition(0);
          break;
        }
      }
      else {
        if (digitalRead(slider_z_limit_end) == LOW){
          slider_z_stepper.disableOutputs();  
          slider_z_stepper.setCurrentPosition(max_travel);
          break;
        }
      }
    }
    delay(1000);
    slider_z_stepper.disableOutputs();
  }
}
//***************************
//Z-Axis movements relative
//***************************
void move_z_relative(int distance) {
  long max_travel = 0;
  long current_distance = 0;
  current_distance = slider_z_stepper.currentPosition();
  max_travel = slider_z_get_max();
  slider_z_motor_steps = long(distance) * SLIDER_Z_STEPS_PER_MM;
  if (abs(slider_z_motor_steps) > max_travel){
    Serial.println ("Exceeded Max travel.");
  }
  else{
    slider_z_stepper.enableOutputs();
    delay(500); //wait for motor to energize
    slider_z_stepper.move(slider_z_motor_steps);
    while  (abs(slider_z_stepper.distanceToGo()) > 0) {
      slider_z_stepper.run();
      if (slider_z_motor_steps < current_distance){
        if (digitalRead(slider_z_limit_home) == LOW){
          slider_z_stepper.disableOutputs();  
          break;
        }
      }
      else {
        if (digitalRead(slider_z_limit_end) == LOW){
          slider_z_stepper.disableOutputs();  
          break;
        }
      }
    }
    delay(1000);
    slider_z_stepper.disableOutputs();
  }
}
//**************************************************************************
//Return the max travel distance, in motor steps, that was stored during calibration.
//**************************************************************************
long slider_z_get_max() {
  slider_z_max = 0;
  EEPROM.get(SLIDER_Z_MAX, slider_z_max);
  return slider_z_max;
}

//**************************************************************************
//Return the max travel distance, in motor steps, that was stored during calibration.
//**************************************************************************
long slider_z_get_position() {
  long current_position = 0;
  slider_z_motor_steps = slider_z_stepper.currentPosition();
  current_position = slider_z_motor_steps/SLIDER_Z_STEPS_PER_MM;
  return current_position;
}

//********************************************************************************************************
//Get Normalize Angle
//********************************************************************************************************
int getNormalizedAngle() {
  int homeangle = 0;
  int currangle = 0;
  int rightLimit = 0;
  int leftLimit = 0;
  
  EEPROM.get(ROTATION_LEFT_LIMIT,leftLimit);
  EEPROM.get(ROTATION_RIGHT_LIMIT,rightLimit);

  homeangle = Rig.readCalibrationValue(CALIBINDEX_ROTATIONHOME);
  currangle = getRotationPosition() - homeangle;
  if (currangle > 180)
    currangle -= 360;
    
  if (currangle < -180)
    currangle += 360;
    
  /*if(currangle < rightLimit){
    currangle += 360;
  }
  if(currangle > leftLimit){
    currangle -= 360;
  }*/
  return(currangle);
}

//**************************************************************************
//Get Rotation
int getRotationPosition(void) {
  float Ang;
  int lo_ang;
  word hi_ang;

  // Read Angle Low Byte
  Wire.beginTransmission(AS5200_ADR);
  Wire.write(ang_lo);
  Wire.endTransmission();
  Wire.requestFrom(AS5200_ADR, 1);
  while (Wire.available() == 0);
  lo_ang = Wire.read();
  //Read Angle High Byte
  Wire.beginTransmission(AS5200_ADR);
  Wire.write(ang_hi);
  Wire.endTransmission();
  Wire.requestFrom(AS5200_ADR, 1);
  while (Wire.available() == 0);
  hi_ang = Wire.read();

  hi_ang = hi_ang << 8;
  hi_ang = hi_ang | lo_ang;
  Ang = (hi_ang * 0.0879) + 0.5;  //rounding to whole number
  return(int(Ang));
}

//**************************************************************************
//Rotate to new position
//**************************************************************************
void rotate_to_angle(int new_angle){
  //Serial.println("In rotate_to_angle");
  int current_angle = 0;
  int stepper_position = 0;
  current_angle = getNormalizedAngle();
  //Serial.print("Curent angle = "); Serial.println(current_angle);
  stepper_position = current_angle * -rot_steps_per_degree;
  //Serial.print("current stepper position in motor steps = "); Serial.println(stepper_position);
  rotation_stepper.setCurrentPosition(stepper_position);
  
  if(new_angle == current_angle){
    Serial.print("At ");
    Serial.println(new_angle);
  }
  else{
    stepper_position = new_angle * -rot_steps_per_degree;
    rotation_stepper.enableOutputs();
    delay(500); //slight delay to let motor energize
    rotation_stepper.moveTo(stepper_position);
    while (abs(rotation_stepper.distanceToGo()) > 0){
      rotation_stepper.run();
    }
    current_angle = getNormalizedAngle();
    //Check to see if we are withing range +/- 1 degrees after rotation
    if((new_angle - 1) <= current_angle && current_angle <= (new_angle +1)){
      Serial.print("At "); Serial.print(current_angle); Serial.println(" degrees");
    }
    else {
      rotation_adjustment(new_angle);  
    }
    delay(500); //slight delay to hold position  
    rotation_stepper.disableOutputs();
  }  
}

//**************************************************************************
//Rotation Calibrate
//Manually put rotation at 0 degree before starting the calibration scheme
//**************************************************************************
void rotationCalibrate(){
  int motor_steps = 0;
  int cal_angle = 0;
  int eeprom_value = 0;
  rotation_stepper.setCurrentPosition(0);
  rotation_stepper.enableOutputs();
  delay(500);  //slight delay for motor to energized
  rotation_stepper.setSpeed(-ROTATION_MIN_SPEED); 
  //Rotate clock wise direction until it hit the rotation limit switch
  while(digitalRead(rotation_limit_home) == LOW) {   
    rotation_stepper.runSpeed();
  } 
  cal_angle = getNormalizedAngle();
  motor_steps = rotation_stepper.currentPosition(); 
  Serial.print("ROT_STEPS_CW = ");
  Serial.println(motor_steps);
  EEPROM.put(ROT_STEPS_CW, motor_steps);
  Serial.print("ROT_ANGLE_CW = ");
  Serial.println(cal_angle);
  EEPROM.put(ROT_ANGLE_CW, cal_angle);
  //Back to 0 degrees, running with acceleration
  rotation_stepper.runToNewPosition(0);
  delay(500);  

  //Rotate counter clock wise direction until it hit the rotation limit switch
  rotation_stepper.setSpeed(ROTATION_MIN_SPEED); 
  while(digitalRead(rotation_limit_home) == LOW) {   
    rotation_stepper.runSpeed();
  } 
  cal_angle = getNormalizedAngle();
  motor_steps = rotation_stepper.currentPosition();  
  Serial.print("ROT_STEPS_CCW = ");
  Serial.println(motor_steps);
  EEPROM.put(ROT_STEPS_CCW, motor_steps);
  Serial.print("ROT_ANGLE_CCW = ");
  Serial.println(cal_angle);
  EEPROM.put(ROT_ANGLE_CCW, cal_angle);

  //Back to 0 degrees, running with acceleration
  rotation_stepper.runToNewPosition(0);
  delay(500); 
  rotation_stepper.disableOutputs();
  motor_steps = get_steps_per_degrees();
  EEPROM.put(ROT_STEPS_PER_DEGREES, motor_steps);
  EEPROM.get(ROT_STEPS_PER_DEGREES, eeprom_value);
  Serial.print("Motor steps per degrees = "); Serial.println(eeprom_value);  
}

//*********************************************************************************
//get_steps_per_degrees - calculate the number of steps it takes to rotate 1 degree
//*********************************************************************************
int get_steps_per_degrees(){
  int ccw_steps = 0;
  int cw_steps = 0;
  int cw_angle = 0;
  int ccw_angle = 0;
  int total_steps = 0;
  int total_angle = 0;
  float steps_per_degrees = 0;
  EEPROM.get(ROT_STEPS_CCW, ccw_steps);
  EEPROM.get(ROT_STEPS_CW, cw_steps);
  EEPROM.get(ROT_ANGLE_CW, cw_angle);
  EEPROM.get(ROT_ANGLE_CCW, ccw_angle); 
  total_steps = abs(ccw_steps) + abs(cw_steps);
  total_angle = abs(ccw_angle) + abs(cw_angle);
  steps_per_degrees = (total_steps / total_angle) + .5;  //rounding to number
  return (int(steps_per_degrees));  
}

//**************************************************************************
//Rotation adjustment because of overshoot or undershoot
//**************************************************************************
void rotation_adjustment(int new_angle){
  //Serial.println("In rotate_to_angle");
  int current_angle = 0;
  int stepper_position = 0;
  current_angle = getNormalizedAngle();
  stepper_position = current_angle * -rot_steps_per_degree;
  rotation_stepper.setCurrentPosition(stepper_position);
  
  stepper_position = new_angle * -rot_steps_per_degree;
  rotation_stepper.enableOutputs();
  delay(500); //slight delay to let motor energize
  rotation_stepper.moveTo(stepper_position);
  while (abs(rotation_stepper.distanceToGo()) > 0){
    //keep on running until either we hit the limit switch or we reach the travel distance
    rotation_stepper.run();
    if (digitalRead(rotation_limit_home) == HIGH){    
      Serial.println("Reach rotation limit switch");
      break;  
    }     
  }
  current_angle = getNormalizedAngle();
  Serial.print("At "); Serial.print(current_angle); Serial.println(" degrees");
  delay(500); //slight delay to hold position  
  rotation_stepper.disableOutputs();    
}

