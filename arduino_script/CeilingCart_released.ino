/* Ceiling Cart - There are 2 ceiling carts, a front cart, which is near the camera cart, and a rear cart, which is near Dixie cart.
 *  Note:  Ceiling cart have x, y, and z axes for movements.  There is also a tilt and rotation function.
 *         Homing must be done on the x,y,z axes and rotation before you can move them.  During power up or Serial Port reset, the Arduino loses it position and must 
 *         be home before any movements can be made.  Only relative move can be used if homing is not performed yet, and must be done with a
 *         person present, to observe the movement and not make the cart bump into other carts.
 *
 *  Available Commands for EEPROM Read/Wrie:
 *  Note: You do not need to do these commands, it's already done when I uploaded the FW and test the carts
 *  ERC - EEPROM read cart type, returns a char, 'R' = rear cart, 'F' = front cart
 *  EWC, cart_type - EEPROM write cart_type, 'R' = rear cart, 'F' = front cart

 *  Available Commands for x-axis controls:
 *  SXC - Slider X Calibrate, only need to do once.  It determin the max length for the x-axis. Calibration is already done, so you do not need to do this.
 *  SXH - Slider X Home.  Homing position, which is set to zero.
 *  SXP - Slider X Position, Get slider X current position
 *  SXMA, distance - Slider X axis move absolute.  Distance is in mm
 *  SXMR, distance - Slider X move relative.  
 *  
 *  Available Commands for y-axis controls:
 *  SYC - Slider Y Calibrate, only need to do once.  It determin the max length for the x-axis. Calibration is already done, so you do not need to do this.
 *  SYH - Slider Y Home.  Homing position, which is set to zero.
 *  SYP - Slider Y Position, Get slider Y current position
 *  SYMA, distance - Slider Y axis move absolute.  Distance is in mm
 *  SYMR, distance - Slider Y move relative.  
 *
 *  Available Commands for z-axis controls:
 *  SZC - Slider Z Calibrate, only need to do once.  It determin the max length for the z-axis. Calibration is already done, so you do not need to do this.
 *  SZH - Slider Z Home.  Homing position, which is set to zero.
 *  SZP - Slider Z Position, Get slider Z current position
 *  SZMA, distance - Slider Z axis move absolute.  Distance is in mm
 *  SZMR, distance - Slider Z move relative.  

 *  Available Commands for rotation controls:
 *  RH - rotation home
 *  RM, angle - rotation move, angle in degrees (-180 to 180 degrees)
 *  RP - rotation position
 */

#include <logilib.h>
#include <AccelStepper.h>
#include <Servo.h>
//#include <EEPROM.h>
#define DEBUG false
char cart_type;
long current_distance = 0;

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
#define SLIDER_X_MAX_SPEED 1400
#define SLIDER_X_MIN_SPEED 300
#define SLIDER_X_MAX_ACCEL 400
#define SLIDER_X_STEPS_PER_MM 10  // Pinion gear have 20 teeth.  GT2 belt is 2mm per teeth.  So 1 rev on the motor is 40mm.  
                                  //Stepper controller is set to 400 steps per rev.  So it takes 10 steps to move 1mm.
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
const int slider_z_enable = 20;
const int slider_z_dir = 19;
const int slider_z_pulse = 18;
const int slider_z_limit_home = 21; //back
const int slider_z_limit_end = 22; //front
int slider_z_distance = 0;
long slider_z_max = 0; //distance from the home position in millimeters
long slider_z_motor_steps = 0;
bool slider_z_homing_status = false;
#define SLIDER_Z_MAX_SPEED 3000
#define SLIDER_Z_MIN_SPEED 1000
#define SLIDER_Z_MAX_ACCEL 400
#define SLIDER_Z_STEPS_PER_MM 100  // Lead screw is 8mm lead per rev.  So 1 rev on the motor is 8mm.  
                                  //Stepper controller is set to 800 steps per rev.  So it takes 100 steps to move 1mm.
AccelStepper  slider_z_stepper(AccelStepper::DRIVER,slider_z_pulse,slider_z_dir,0,0,false);
//End Slider Z

//Rotation section, rotate the speaker from -180 to 180 degrees
const int rotation_enable = 15;
const int rotation_dir = 14;
const int rotation_pulse = 13;
const int rotation_limit_home = 16; //back
int rotation_position = 0; //distance from the home position in millimeters
int rotation_motor_steps = 0;
const int r_padding = 20;
bool rotation_homing_status = false;
#define ROTATION_MAX_SPEED 800
#define ROTATION_MIN_SPEED 150
#define ROTATION_MAX_ACCEL 200
#define ROTATION_STEPS_PER_DEGREE 17.78  // Stepper controller is set to 6400 steps per rev.  So, it takes 6400 steps to turn 360 degrees. 
                                      // Zero degrees is facing the front of the room.  Negative degrees turn counter clockwise and positive turns clockwise.
AccelStepper  rotation_stepper(AccelStepper::DRIVER,rotation_pulse,rotation_dir,0,0,false);
//End Rotation

//Tilt section
Servo tilt_servo;
const int servo_pin = 23;
const int min_pulse = 500;
const int max_pulse = 2500;
int tilt_angle = 0;
int new_angle = 0;

//EEPROM location
#define SLIDER_X_MAX 0
#define SLIDER_Y_MAX 4 
#define SLIDER_Z_MAX 8 
#define ROTATION_MAX 12 
#define CART_TYPE 16
#define ROTATION_L_PADDING 18
#define ROTATION_R_PADDING 20

RigType Rig;
//********************************************************************
void setup() {
  EEPROM.get(CART_TYPE, cart_type);
  if (cart_type == 'R'){
    Rig.init("Ceiling Cart Rear", DEBUG);  
  }
  else{
    Rig.init("Ceiling Cart Front", DEBUG);
  }

  //Tilt Speaker section
  tilt_servo.attach(servo_pin, min_pulse, max_pulse);
  tilt_speaker(0);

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
  if(digitalRead(slider_x_limit_home) == LOW){
    slider_x_homing_status = true;
  }
  if(digitalRead(slider_x_limit_end) == LOW){
    slider_x_homing_status = true;
    slider_x_motor_steps = slider_x_get_max();
    slider_x_stepper.setCurrentPosition(slider_x_motor_steps);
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
  if(digitalRead(slider_y_limit_home) == LOW){
    slider_y_homing_status = true;
  }
  if(digitalRead(slider_y_limit_end) == LOW){
    slider_y_homing_status = true;
    slider_y_motor_steps = slider_y_get_max();
    slider_y_stepper.setCurrentPosition(slider_y_motor_steps);
  }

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
  if(digitalRead(slider_z_limit_home) == LOW){
    slider_z_homing_status = true;
  }
  if(digitalRead(slider_z_limit_end) == LOW){
    slider_z_homing_status = true;
    slider_z_motor_steps = slider_z_get_max();
    slider_z_stepper.setCurrentPosition(slider_z_motor_steps);
  }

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
  home_r();
  if(digitalRead(rotation_limit_home) == HIGH){
    rotation_homing_status = true;
  }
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
    case 'E':  //EEPROM commands
      switch (buffertext[1]) {
        case 'R': //Read
          switch (buffertext[2]) {
            case 'C': // Cart type, 'R' = rear cart, 'F' = front cart
              cart_type = ' ';
              EEPROM.get(CART_TYPE, cart_type);
              Serial.println(cart_type);
              break;
            default:
              goodcommand = false;
              break;
          }
          break;
        case 'W': //Write
          switch (buffertext[2]) {
            case 'C': //table_type, 'F' = front, 'R' = rear
              cart_type = ' ';
              cart_type = Rig.commaDelimitedChar(buffertext, 1);
              EEPROM.put(CART_TYPE, cart_type);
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

    //***********************buffertext[0]******************************
    case 'S':  //Slider commands
      switch (buffertext[1]) {
        //***********************buffertext[1]**************************
        case 'X':
          switch (buffertext[2]) {
            case 'C':
              calibrate_x();
              break;

            case 'H':
              home_x();
              break;

            case 'P':
              if(buffertext[3] == 'M'){  //get max travel
                slider_x_max = slider_x_get_max() / SLIDER_X_STEPS_PER_MM;
                Serial.println(slider_x_max);
              }
              else if(slider_x_homing_status == false){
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
              calibrate_y();
              break;

            case 'H':
              home_y();
              break;

            case 'P':
              if(buffertext[3] == 'M'){  //get max travel
                slider_y_max = slider_y_get_max() / SLIDER_Y_STEPS_PER_MM;
                Serial.println(slider_y_max);
              }
              else if(slider_y_homing_status == false){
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
              calibrate_z();
              break;

            case 'H':
              home_z();
              break;

            case 'P':
              if(buffertext[3] == 'M'){  //get max travel
                slider_z_max = slider_z_get_max() / SLIDER_Z_STEPS_PER_MM;
                Serial.println(slider_z_max);
              }
              else if(slider_z_homing_status == false){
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
        case 'H':
          home_r();
          break;

        //***********************buffertext[1]**************************
        case 'P':
          if(rotation_homing_status == false){
            Serial.println("Rotation needs homing");
          }
          else{
            rotation_motor_steps = rotation_stepper.currentPosition();
            rotation_position = map(rotation_motor_steps, 0, 6400, 180, -180);
            Serial.println(rotation_position);
          }
          break;

        //***********************buffertext[1]**************************
        case 'M':
          rotation_position = Rig.commaDelimitedInt(buffertext, 1);
          if (rotation_position < -180 || rotation_position > 180){
            Serial.println("rotation out of range");
          }
          else{
            rotation_motor_steps = map(rotation_position, 180, -180, 0, 6400);
            move_r(rotation_motor_steps);
          }
          break;

        //***********************buffertext[1]**************************      
        default:
          goodcommand = false;
          break;
      }
      break;

    //***********************buffertext[0]******************************
    case 'T':  //tilt command 
      //code
      

      switch (buffertext[1]) {
        //***********************buffertext[1]**************************
        case 'P':
          Serial.println(tilt_angle);
          break;

        //***********************buffertext[1]**************************
        case 'M':
          new_angle = Rig.commaDelimitedInt(buffertext, 1);
          if(new_angle == tilt_angle){
            Serial.print("At ");
            Serial.println(tilt_angle);
          }
          else{
            tilt_speaker(new_angle);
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
  slider_x_stepper.enableOutputs();
  delay(500);  //slight delay for motor to energized
  slider_x_stepper.setSpeed(-SLIDER_X_MIN_SPEED);
  while(digitalRead(slider_x_limit_home) != LOW) {
    slider_x_stepper.runSpeed();
  } 
  slider_x_stepper.setCurrentPosition(0);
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
  if (cart_type == 'R'){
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
  else {
    slider_y_stepper.enableOutputs();
    delay(500);  //slight delay for motor to energized
    slider_y_stepper.setSpeed(SLIDER_Y_MIN_SPEED);
    while(digitalRead(slider_y_limit_end) != LOW) {
      slider_y_stepper.runSpeed();
    } 
    slider_y_motor_steps = slider_y_get_max();
    slider_y_stepper.setCurrentPosition(slider_y_motor_steps);
    slider_y_stepper.disableOutputs();
    slider_y_homing_status = true; 
  }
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

//****************************************************************************************************
//Calibrating Rotation
//****************************************************************************************************
void calibrate_r() {
  Serial.println("Calibrating rotation");
}

//***************************
//Homing Rotation
//***************************
void home_r() {
  rotation_stepper.enableOutputs();
  delay(500);  //slight delay for motor to energized
  rotation_stepper.setSpeed(-ROTATION_MIN_SPEED);
  while(digitalRead(rotation_limit_home) != HIGH) {
    rotation_stepper.runSpeed();
  } 
  rotation_stepper.setCurrentPosition(r_padding);
  rotation_stepper.moveTo(0);
  while  (abs(rotation_stepper.distanceToGo()) > 0) {
    rotation_stepper.runSpeed();
  }
  rotation_homing_status = true;
}

//***************************
//Rotation movements
//***************************
void move_r(int position) {
  rotation_stepper.enableOutputs();
  delay(500); //wait for motor to energize
  rotation_stepper.moveTo(position);
  while  (abs(rotation_stepper.distanceToGo()) > 0) {
    rotation_stepper.run();
  }
}

//****************************************************************************************************
//Tilt speaker
//****************************************************************************************************
//*******************************************************************
void tilt_speaker(int angle){
  int angle_to_pulse = 0; 
  angle_to_pulse = map(angle, 0, 270, min_pulse, max_pulse);
  tilt_servo.writeMicroseconds(angle_to_pulse);
  tilt_angle = angle;
  delay(10);
}


