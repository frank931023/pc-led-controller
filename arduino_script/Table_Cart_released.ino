/* Table Cart - There are 2 table carts, a front cart, which is near the camera cart, and a rear cart, which is near Dixie cart.
 *  Note:  table calibration and slider calibration must be perform first before any table or slider movements.
 *
 *  Available Commands for EEPROM Read/Wrie: 
 *  ERC - EEPROM read cart type, returns a char, 'R' = rear cart, 'F' = front cart
 *  EWC, cart_type - EEPROM write cart_type (char). valid value for cart_type are 'R' = rear cart, 'F' = front cart

 *  Available Commands for table:
 *  TP - table position
 *  TO, height -  Table open, height is in mm. Min height for table open is 725mm and max height is 775mm 
 *  TF -  Table Fold
 *  TH -  Table Homing 
 *  TC -  table Calibration - Determine how many motor steps it takes to move the table all the way up.
 *
 *  Available Commands for Slider Y-Axis:
 *  SYH - slider home
 *  SYC - Slider calibrate
 *  SYP - Slider position
 *  SYMA, position - Slider move absolute, position = long asolute position
 *  SYMR, position - Slider move relative, position = long asolute position
 */

#include <logilib.h>
#include <AccelStepper.h>
#include <EEPROM.h>
#define DEBUG false
char table_type;

int rig_support = 0;
bool major_error = false;
long current_distance = 0;

//Slider section
const int slider_enable = 2;
const int slider_dir = 3;
const int slider_pulse = 4;
const int slider_limit_collision = 5; //collision
const int slider_limit_home = 6; //back
const int slider_limit_end = 7; //front
long slider_position = 0; //distance from the home position in millimeters
long slider_motor_steps = 0;
bool slider_homing_status = false;
bool table_collision = false;

#define SLIDER_MAX_SPEED 800
#define SLIDER_MIN_SPEED 200
#define SLIDER_MAX_ACCEL 200
#define SLIDER_STEPS_PER_MM 10  // Pinion gear have 20 teeth.  GT2 belt is 2mm per teeth.  So 1 rev on the motor is 40mm.  
                   //Stepper controller is set to 400 steps per rev.  So it takes 10 steps to move 1mm.
AccelStepper  slider_stepper(AccelStepper::DRIVER,slider_pulse,slider_dir,0,0,false);
//End Slider

//table section
// the table is use for folding and unfolding the table top
// Stepper Driver settings: 2.38 Amps rms, half current, 200 steps per rev
//15 to 1 gear reduction stepper motor for lifting heavy table top
const int table_enable = 11; 
const int table_direction = 13; 
const int table_pulse = 12; 
const int table_limit_bottom = A0; 
const int table_limit_top = A1; 
long table_position = 0;
long table_motor_steps = 0;
long set_position = 0;
bool table_homing_status = false;

#define TABLE_MAX_SPEED 4000
#define TABLE_MIN_SPEED 3800
#define TABLE_MAX_ACCEL 1000
#define TABLE_STEPS_PER_MM 586 //It takes 586 motor step to move 1mm

//EEPROM location
#define TABLE_ADDRESS 0 //starting address for table max travel
#define SLIDER_ADDRESS 4 //starting address for slider max travel
#define TABLE_TYPE 16 //'F' = front table, 'R' = rear table

AccelStepper table_stepper(AccelStepper::DRIVER,table_pulse,table_direction,0,0,false);

RigType Rig;
//********************************************************************
void setup() {
  EEPROM.get(TABLE_TYPE, table_type);
  if (table_type == 'R'){
    Rig.init("Table Cart Rear", DEBUG);  
  }
  else{
    Rig.init("Table Cart Front", DEBUG);
  }
  major_error = false;
  //table pins
  pinMode(table_enable, OUTPUT);
  pinMode(table_direction , OUTPUT);
  pinMode(table_pulse , OUTPUT);
  pinMode(table_limit_bottom, INPUT_PULLUP);
  pinMode(table_limit_top, INPUT_PULLUP);
  table_stepper.setEnablePin(table_enable);
  table_stepper.setMaxSpeed(TABLE_MAX_SPEED);
  table_stepper.setAcceleration(TABLE_MAX_ACCEL);
  table_stepper.disableOutputs();
  if (digitalRead(table_limit_bottom) == LOW){
    table_stepper.setCurrentPosition(0);  
    table_homing_status = true;
    table_position = 0;
  }
  else if (digitalRead(table_limit_top) == LOW) {
    long max_travel = 0;
    max_travel = table_get_max_travel();
    table_stepper.setCurrentPosition(max_travel);
    table_homing_status = true;
    table_position = 775;
  }
  else {
    table_homing_status = false;
  }

  //Slider pins
  pinMode(slider_dir, OUTPUT);
  pinMode(slider_pulse, OUTPUT);
  pinMode(slider_enable, OUTPUT);
  pinMode(slider_limit_home, INPUT_PULLUP);
  pinMode(slider_limit_end, INPUT_PULLUP);
  pinMode(slider_limit_collision, INPUT_PULLUP); 
  slider_stepper.setEnablePin(slider_enable);
  slider_stepper.setMaxSpeed(SLIDER_MAX_SPEED);
  slider_stepper.setAcceleration(SLIDER_MAX_ACCEL);
  slider_stepper.disableOutputs();
  slider_stepper.setCurrentPosition(0);
  if (digitalRead(slider_limit_home) == LOW){
    slider_stepper.setCurrentPosition(0);  
    slider_homing_status = true;
  }
  else if (digitalRead(slider_limit_end) == LOW) {
    long max_travel = 0;
    max_travel = slider_get_max_travel();
    slider_stepper.setCurrentPosition(max_travel);
    slider_homing_status = true;
  }
  else {
    slider_homing_status = false;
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
    //******************************************************************
    case 'E':  //EEPROM commands
      switch (buffertext[1]) {
        case 'R': //Read
          switch (buffertext[2]) {
            case 'C': // Cart type, 'R' = rear cart, 'F' = front cart
              table_type = ' ';
              EEPROM.get(TABLE_TYPE, table_type);
              Serial.println(table_type);
              break;
            default:
              goodcommand = false;
              break;
          }
          break;
        case 'W': //Write
          switch (buffertext[2]) {
            case 'C': //table_type, 'F' = front, 'R' = rear
              table_type = ' ';
              table_type = Rig.commaDelimitedChar(buffertext, 1);
              EEPROM.put(TABLE_TYPE, table_type);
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

    case 'S':  //Slider commands
      switch (buffertext[1]) {
        case 'Y': //Y-Axis 
          switch(buffertext[2]){
            case 'H': //Home
              slider_home();
              break;
            case 'C': //Calibrate
              slider_calibrate();
              break;
            case 'P': //Slider position
              if (slider_homing_status == false){
                Serial.println("Slider needs homing");
              }
              else if (buffertext[3] == 'M'){  //get max travel stored in EEPROM during calibration
                Serial.print("Slider max travel in motor steps = ");
                Serial.println(slider_get_max_travel());
                Serial.print("Slider max travel in millimeters = ");
                Serial.println(slider_get_max_travel()/SLIDER_STEPS_PER_MM);
              }
              else{
                Serial.println(slider_get_position()); //slider position in millimeters away from home position
              }
              break;
            case 'M': //Move
              set_position = 0; //units in mm
              set_position = Rig.commaDelimitedLong(buffertext, 1);
              switch (buffertext[3]) {
                case 'A': //Move absolute
                  if (slider_homing_status == false){
                    Serial.println("Slider needs homing");
                  }
                  else{
                    set_position = set_position*SLIDER_STEPS_PER_MM ;
                    slider_move_absolute(set_position);
                  }
                  break;
                case 'R': //Move absolute                  
                  set_position = set_position*SLIDER_STEPS_PER_MM ;
                  slider_move_relative(set_position); 
                  break;
                default:
                  goodcommand = false;
                  break;
              }
              break;
          }
          break;

        default:
          goodcommand = false;
          break;
        }
      break;

    case 'T':  //table commands 
      switch (buffertext[1]) {
        case 'P': //position
          if (table_homing_status == false){
            Serial.println("Table needs homing");
          }
          else if (buffertext[2] == 'M'){  //get max travel stored in EEPROM during calibration
            Serial.print("Table max travel in motor steps = ");
            Serial.println(table_get_max_travel());
            Serial.print("Table max travel in millimeters = ");
            Serial.println(table_get_max_travel()/TABLE_STEPS_PER_MM);
          }
          else{
            Serial.println(table_get_position()/TABLE_STEPS_PER_MM); //slider position in millimeters away from home position
          }
          break; 
        case 'E': //Energized the motor.  Usful for debugging and testing.
          Serial.println("Energizing");
          table_stepper.enableOutputs();
          break;
        case 'D': //De-energized the motor.  Usful for debugging and testing.
          Serial.println("De-energizing");
          table_stepper.disableOutputs();
          break;
        case 'O': //table open
          Serial.println("Table Open");
          set_position = 0; //units in mm
          set_position = Rig.commaDelimitedLong(buffertext, 1);
          if(set_position < 725 || set_position > 775){
            Serial.println("Out of range.  Min table open is 725mm and Max table open is 775mm.");
            break;
          }
          if (table_homing_status == false){
            Serial.println("Need to home table");
            break;
          }
          else{        
            table_position = set_position;        
            table_motor_steps = (set_position - 725)*TABLE_STEPS_PER_MM + 133000;
            table_open(table_motor_steps);
            break;
          }
        case 'F': //table fold
          if (table_homing_status == false){
            Serial.println("Need to home table");
          }
          else{
            table_close();
          }  
          break;
        case 'H': //homing, slowly rotate Dixie camera to the bottom
          Serial.println("Homing in progress");
          table_home();
          break;
        case 'C': //Calibrate, determine max travel to rotate from bottom to top
          Serial.println("received TC");
          table_calibrate();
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
//Clearance is also check.  Obviously, we can't turn if we are near the wall, or
//we are right next to the center cart.
//***************************************************************************
void table_home() {
  //Serial.println("Inside table_home loop");
  long max_travel = 0;
  max_travel = table_get_max_travel();
  table_stepper.setCurrentPosition(max_travel);
  table_stepper.enableOutputs();
  delay(500);  //slight delay for motor to energized
  table_stepper.moveTo(0);
  table_stepper.setSpeed(TABLE_MIN_SPEED);
  while(abs(table_stepper.distanceToGo()) > 0 && digitalRead(table_limit_bottom) != LOW) {
    table_stepper.runSpeedToPosition();
  }
  delay(1000); //wait for move momentum to stop
  if (digitalRead(table_limit_bottom) != LOW) {
    Serial.println("Failed: table home");
  }
  else{
    table_stepper.setCurrentPosition(0);
    Serial.println("table: home");
  }
  table_stepper.disableOutputs();
  table_homing_status = true;
}

//**************************************************************************
//table Calibration will determine how many motor steps it takes to move
//from bottom to top, 180 degrees table.  Then, it stored that value in EEPROM
//This is a one time thing and must be performed before any other test can be run
//No check will be necessary, since this requires a person to be there to perform
//this test.
//**************************************************************************
void table_calibrate() {
  Serial.println("Calibrating table");
  table_motor_steps = 0;
  table_stepper.enableOutputs();
  table_stepper.setSpeed(-TABLE_MIN_SPEED);
  delay(1000);
  while(digitalRead(table_limit_bottom) != LOW) {
    //Serial.println("moving to 0");
    table_stepper.runSpeed();
  }
  delay(1000);  //Wait for move momentum to stop
  table_stepper.setCurrentPosition(0);  //reached the bottom limit switch, set position to zero
  table_stepper.setSpeed(TABLE_MIN_SPEED);
  while(digitalRead(table_limit_top) != LOW) {
    //Serial.println("moving to max");
    table_stepper.runSpeed();
  }
  table_motor_steps = table_stepper.currentPosition();
  Serial.print("Debug: Steps it tooks to reach top limit switch = ");
  Serial.println(table_motor_steps);
  delay(1000); //slight delay to hold current position because of move momentum.
  EEPROM.put(TABLE_ADDRESS, table_motor_steps);
  Serial.println("Debug: table calibrated");
  table_stepper.disableOutputs();
}

//**************************************************************************
//See where the camera is parked at.
//**************************************************************************
long table_get_position() {
  return table_position;
}

//**************************************************************************
//Rotate Dixie with camera at the top
//**************************************************************************
void table_open(long distance_to_go) {
  long max_travel = 0;
  long curr_position = 0;
  curr_position = table_stepper.currentPosition();
  max_travel = table_get_max_travel();
  //Check to see if we exceeds the max travel range
  if (distance_to_go > max_travel) {
    Serial.println("Exceeded range");
  }

  //move at full speed with acceleration and deceleration
  else if (distance_to_go > curr_position){
    table_stepper.enableOutputs();
    delay(1000);
    table_stepper.moveTo(distance_to_go);
    while (digitalRead(table_limit_top) != LOW && abs(table_stepper.distanceToGo()) > 0) {
      //keep on running until either we hit the limit switch or we reach max travel
      table_stepper.run();
    }
  }
  else{
    table_stepper.enableOutputs();
    delay(1000);
    table_stepper.moveTo(distance_to_go);
    while (digitalRead(table_limit_bottom) != LOW && abs(table_stepper.distanceToGo()) > 0) {
      //keep on running until either we hit the limit switch or we reach max travel
      table_stepper.run();
    }
  }
  delay(1000); //wait for move momentum to stop
  table_stepper.disableOutputs();
}

//**************************************************************************
//Walker Calibration measures the length of the rail that the walker can
//travel.  If user input parameter that is greater than the Max Travel, then
//firmware will prevent it.  It's a one time thing and the value is stored in
//EEPROM.
//**************************************************************************
void table_close() {
  table_stepper.enableOutputs();
  delay(1000);
  table_stepper.moveTo(0);
  while (digitalRead(table_limit_bottom) != LOW && abs(table_stepper.distanceToGo()) > 0) {
    //keep on running until either we hit the limit switch or we reach max travel
    table_stepper.run();
  }
  delay(1000); //wait for move momentum to stop
  if (digitalRead(table_limit_bottom) != LOW) {
    Serial.println("Failed: table home");
  }
  else{
    table_stepper.setCurrentPosition(0);
    table_position = 0;
  }
  table_stepper.disableOutputs();
}

//**************************************************************************
//Return the max travel distance, in motor steps, that was stored during calibration.
//**************************************************************************
long table_get_max_travel() {
  table_motor_steps = 0;
  EEPROM.get(TABLE_ADDRESS, table_motor_steps);
  return table_motor_steps;
}

//**************************************************************************
//Since we don't know the position of the slider position during boot up,
//it has to do homing.  Homing will run slowly to prevent sudden stop by the
//end stop.
//***************************************************************************
void slider_home() {
  long max_travel = 0;
  max_travel = slider_get_max_travel();
  slider_stepper.enableOutputs();
  delay(1000);  //slight delay for motor to energized
  if(table_type == 'R'){
    slider_stepper.setCurrentPosition(max_travel + 1*SLIDER_STEPS_PER_MM);
    slider_stepper.moveTo(0);
    slider_stepper.setSpeed(SLIDER_MIN_SPEED);
    while  (digitalRead(slider_limit_home) != LOW && abs(slider_stepper.distanceToGo()) > 0) {
      slider_stepper.runSpeedToPosition();
    }
    delay(1000); //slight delay to hold current position because of move momentum.
    if (digitalRead(slider_limit_home) == LOW) {
      slider_stepper.disableOutputs();
      slider_stepper.setCurrentPosition(0);
      Serial.println("Slider: Position = 0");
      slider_homing_status = true;
    }
    else{
      Serial.println("Failed: Homing");
      slider_homing_status = false;
    }  
  }
  else{
    slider_stepper.setCurrentPosition(0);
    slider_stepper.moveTo(max_travel + 1*SLIDER_STEPS_PER_MM);
    slider_stepper.setSpeed(SLIDER_MIN_SPEED);
    while  (digitalRead(slider_limit_end) != LOW && abs(slider_stepper.distanceToGo()) > 0) {
      slider_stepper.runSpeedToPosition();
    }
    delay(1000); //slight delay to hold current position because of move momentum.
    if(table_type == 'F'){
      if (digitalRead(slider_limit_end) == LOW) {
        slider_stepper.disableOutputs();
        slider_stepper.setCurrentPosition(max_travel);
        slider_homing_status = true;
      }
      else{
        Serial.println("Failed: Homing");
        slider_homing_status = false;
      } 
    }
   
  } 
}

//**************************************************************************
//Walker Calibration measures the length of the rail that the walker can
//travel.  If user input parameter that is greater than the Max Travel, then
//firmware will prevent it.  It's a one time thing and the value is stored in
//EEPROM.
//**************************************************************************
void slider_calibrate() {
  //long additional_steps = 0;
  slider_motor_steps = 0;
  slider_stepper.enableOutputs();
  delay(1000);  //slight delay for motor to energized
  slider_stepper.setSpeed(-SLIDER_MIN_SPEED);
  while(digitalRead(slider_limit_home) != LOW) {
    slider_stepper.runSpeed();
  }
  //additional_steps = -1*SLIDER_STEPS_PER_MM;  //additonal 1mm of movements pass the limit switch, to make sure switch is fully engage, to prevent bounce
  //slider_stepper.move(additional_steps);
  //slider_stepper.setSpeed(SLIDER_MIN_SPEED);
  //while  (abs(slider_stepper.distanceToGo()) > 0) {
  //  slider_stepper.runSpeedToPosition();
  //}
  delay(1000); //wait for momentum to stop
  slider_stepper.setCurrentPosition(0);
  slider_stepper.setSpeed(SLIDER_MIN_SPEED);
  while(digitalRead(slider_limit_end) != LOW) {
    slider_stepper.runSpeed();
  }
  //additional_steps = 1*ONE_MM;  //additonal 1mm of movements
  //slider_stepper.move(additional_steps);
  //slider_stepper.setSpeed(SLIDER_MIN_SPEED);
 // while  (abs(slider_stepper.distanceToGo()) > 0) {
  //  slider_stepper.runSpeedToPosition();
  //}
  slider_motor_steps = slider_stepper.currentPosition();
  //Serial.print("Debug: Slider max travel in mm = ");
  //Serial.println(slider_motor_steps/ONE_MM);
  EEPROM.put(SLIDER_ADDRESS, slider_motor_steps);
  //EEPROM.write(SLIDER_H, highByte(slider_motor_steps));
  //EEPROM.write(SLIDER_L, lowByte(slider_motor_steps));
  Serial.print("Max travel in motor steps = ");
  Serial.println(slider_get_max_travel());
  delay(1000); //slight delay to hold current position because of move momentum.
  slider_stepper.disableOutputs();
}

//**************************************************************************
//Return the max travel distance, in motor steps, that was stored during calibration.
//**************************************************************************
long slider_get_max_travel() {
  slider_motor_steps = 0;
  EEPROM.get(SLIDER_ADDRESS, slider_motor_steps);
  return slider_motor_steps;
}

//**************************************************************************
//See where the slider is at respective to the home position in mm
//**************************************************************************
long slider_get_position() {
  slider_position = 0;
  slider_position = slider_stepper.currentPosition()/SLIDER_STEPS_PER_MM; //motor steps to mm
  return slider_position; 
}

//**************************************************************************
//Move to absolute position in mm
//**************************************************************************
void slider_move_absolute(long distance) {
  long max_travel = 0;
  //long set_position = 0;
  current_distance = 0;
  max_travel = slider_get_max_travel();
  //set_position = distance*SLIDER_STEPS_PER_MM;
  current_distance = slider_stepper.currentPosition();
  if (distance > max_travel){
    Serial.println ("distance out of range");
  }
  else {
    slider_stepper.enableOutputs();
    delay(500); //wait for motor to energize
    slider_stepper.moveTo(distance);
    while  (abs(slider_stepper.distanceToGo()) > 0) {
      slider_stepper.run();
      if (distance < current_distance){
        if (digitalRead(slider_limit_home) == LOW){
          slider_stepper.disableOutputs();  
          //slider_stepper.setCurrentPosition(0);
          break;
        }
      }
      else {
        if (digitalRead(slider_limit_end) == LOW || digitalRead(slider_limit_collision) == LOW){
          slider_stepper.disableOutputs();  
          //slider_stepper.setCurrentPosition(max_travel);
          break;
        }
      }
    }
    delay(1000);
    slider_stepper.disableOutputs();
  } 
}

//**************************************************************************
//Move to relative position in mm
//**************************************************************************
void slider_move_relative(long distance) {
  long max_travel = 0;
  //long set_position = 0;
  current_distance = 0;
  max_travel = slider_get_max_travel();
  //set_position = distance*SLIDER_STEPS_PER_MM;
  current_distance = slider_stepper.currentPosition();
  if (distance > max_travel){
    Serial.println ("distance out of range");
  }
  else {
    slider_stepper.enableOutputs();
    delay(500); //wait for motor to energize
    slider_stepper.move(distance);
    while  (abs(slider_stepper.distanceToGo()) > 0) {
      slider_stepper.run();
      if (distance < current_distance){
        if (digitalRead(slider_limit_home) == LOW){
          slider_stepper.disableOutputs();  
          //slider_stepper.setCurrentPosition(0);
          break;
        }
      }
      else {
        if (digitalRead(slider_limit_end) == LOW || digitalRead(slider_limit_collision) == LOW){
          slider_stepper.disableOutputs();  
          //slider_stepper.setCurrentPosition(max_travel);
          break;
        }
      }
    }
    delay(1000);
    slider_stepper.disableOutputs();
  } 
}

