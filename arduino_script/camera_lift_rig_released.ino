/* Camera lift rig 
 *  Note:  Slider calibration must be perform first before any slider movements can be performed.
 *  Available Commands for Elevator:
 *  EGP - Elevator Get Position
 *  ESP, position(int) -  Elevator set position.  Min value = 82 cm, max value = 182 cm. Movements are in 1 centimeter increments.
 *                         When the lift is all the way down, the lift controller will read 82.  When the lift is all the way up,
 *                         the lift controller will read 182.
 *  
 *  Available Commands for Slider:
 *  SXH - slider x-axis home
 *  SXC - Slider x-axis calibrate
 *  SXML - Slider x-axis move left cameras to center
 *  SXMR - Slider x-axis move right cameras to center
 *  SXP - Slider x-axis position.  Either 0 or max, no in-between.
 *        If the cart did not hit either endstop, you will need to issue the SXH command to home it first before
 *        you send SXML or SXMR.
 */

#include <logilib.h>
#include <AccelStepper.h>
#include <EEPROM.h>
#define DEBUG false

//Lifter section
const int seg_a = 10;       //PortB.2  Ardruino pin 10
const int seg_b = 9;        //PortB.1  Ardruino pin 9
const int seg_c = 8;        //PortB.0  Ardruino pin 8
const int seg_d = A3;       //PortC.3  Ardruino pin A3
const int seg_e = A2;       //PortC.2  Ardruino pin A2
const int seg_f = A1;       //PortC.1  Ardruino pin A1
const int seg_g = A0;       //PortC.0, Ardruino pin A0     
const int enable_digit_1 = 2;   //most significant digit enable
const int enable_digit_2 = 3;    //middle digit enable
const int enable_digit_3 = 4;   //least significant digit enable
const int up_button = 5;    //makes lift goes up when press
const int down_button = 6;  //makes lift goes down when press
#define ON 1
#define OFF 0
//End Lifter

//Slider X section, move side to side of the room
const int slider_x_enable = 11;
const int slider_x_dir = 13;
const int slider_x_pulse = 12;
const int slider_x_limit_home = A4; //back
const int slider_x_limit_end = A5; //front
int slider_x_distance = 0;
long slider_x_max = 0; //distance from the home position in millimeters
long slider_x_motor_steps = 0;
bool slider_x_homing_status = false;
#define SLIDER_X_MAX_SPEED 9000
#define SLIDER_X_MIN_SPEED 200
#define SLIDER_X_MAX_ACCEL 150
#define SLIDER_X_STEPS_PER_MM 10  // Pinion gear have 20 teeth.  GT2 belt is 2mm per teeth.  So 1 rev on the motor is 40mm.  
                                  //Stepper controller is set to 400 steps per rev.  So it takes 10 steps to move 1mm.
AccelStepper  slider_x_stepper(AccelStepper::DRIVER,slider_x_pulse,slider_x_dir,0,0,false);
//End Slider X

//EEPROM location
#define SLIDER_X_MAX 0
#define SLIDER_Y_MAX 4 

unsigned int set_position = 0; 
unsigned int curr_position = 0;
unsigned int lift_height = 0;
byte digit_1 = 0;     //most significant digit, 7 segment, not decoded
byte digit_2 = 0;      //middle digit, 7 segment, not decoded
byte digit_3 = 0;     //least significant digit, 7 segment, not decoded
byte low_nibble = 0;
byte high_nibble = 0;
byte number_1 = 0;  //decoded most significant digit
byte number_2 = 0;  //decoded middle digit
byte number_3 = 0;  //decoded least significant digit
int rig_support = 0;

RigType Rig;
//********************************************************************
void setup() {
  Rig.init("Camera Lift Rig", DEBUG);
  pinMode(seg_a, INPUT);
  pinMode(seg_b, INPUT);
  pinMode(seg_c, INPUT);
  pinMode(seg_d, INPUT);
  pinMode(seg_e, INPUT);
  pinMode(seg_f, INPUT);
  pinMode(seg_g, INPUT);
  pinMode(enable_digit_1 , INPUT);
  pinMode(enable_digit_2 , INPUT);
  pinMode(enable_digit_3 , INPUT);
  pinMode(up_button, OUTPUT);
  pinMode(down_button, OUTPUT);
  digitalWrite(up_button, HIGH); //button not pressed
  digitalWrite(down_button, HIGH); //button not pressed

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
}

//*******************************************************************
void loop() {
  // put your main code here, to run repeatedly:
  Rig.dissectInput(handleInput); //get command
}

//******************************************************************
boolean handleInput(char *buffertext) {
  boolean goodcommand = true;
  if (DEBUG) {
    Serial.print(F("command received: "));
    Serial.println(buffertext);
  }

  switch (buffertext[0]) {
    //******************************************************************
    case 'E':  //Elevator commands and EEPROM commands
      switch (buffertext[1]) {
        case 'G': //Elevator Get
          switch (buffertext[2]){
            case 'P':  //Position of lift
              lift_height = get_lift_position();
              Serial.println(lift_height);
              break;
            default:
              goodcommand = false;
              break;
          }
          break;                              
        case 'S': //Elevator Set
          switch (buffertext[2]){
            case 'P': //position
              set_position = Rig.commaDelimitedInt(buffertext, 1);
              elevator_move(set_position);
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
              //Serial.println("Calling calibrate x");
              calibrate_x();
              break;

            case 'H':
              //Serial.println("Calling home x");
              home_x();
              break;

            case 'P':
              //Serial.println("Calling slider x get position");
              if(buffertext[3] == 'M'){
                Serial.println(slider_x_get_max()/SLIDER_X_STEPS_PER_MM);
                break;
              }
              else{
                slider_x_distance = slider_x_get_position();
                Serial.println(slider_x_distance);
                break;
              }
              

            case 'M':
              if(buffertext[3] == 'R'){ //move left camera to center
                slider_x_distance = 0;
              }
              else if(buffertext[3] == 'L'){ //move right camera to center
                slider_x_distance = slider_x_get_max() / SLIDER_X_STEPS_PER_MM;
              }
              else{
                goodcommand = false;
                break;
              }
              move_x(slider_x_distance);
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

    default:
      goodcommand = false;
      break;
  }
    return goodcommand;
}

//**********************************************************************
byte read_digit_1(){
  byte low_nibble_1 = 0;
  byte high_nibble_1 = 0;
  byte decoded_value = 0;
  if(check_sleep_status() == true){
    wake_up_from_sleep();
  }

  for(int i=0; i<4; i++){
    while(digitalRead(enable_digit_1) == LOW){
    }
    
    while(digitalRead(enable_digit_1) == HIGH){
    }
    low_nibble_1 = PINC & 0x0F; 
    high_nibble_1 = (PINB & 0x0F) << 4;
    digit_1 = high_nibble_1 | low_nibble_1;
    bitClear(digit_1,7);  //clear the unused bit, only 7 segments, so 7 bits.
    if(digit_1 !=0){
      break;
    }
    //delay(1);
  }
  decoded_value = lookup_table(digit_1); 
  return(decoded_value);
}

//**********************************************************************
byte read_digit_2(){
  byte low_nibble_2 = 0;
  byte high_nibble_2 = 0;
  byte decoded_value = 0;
  if(check_sleep_status() == true){
    wake_up_from_sleep();
  }

  for(int i=0; i<4; i++){
    while(digitalRead(enable_digit_2) == LOW){
      //waiting for edge transition from low to high
    }
    
    while(digitalRead(enable_digit_2) == HIGH){
      //waiting for high to low edge transition to take the read.
    }
    low_nibble_2 = PINC & 0x0F; 
    high_nibble_2 = (PINB & 0x0F) << 4;
    digit_2 = high_nibble_2 | low_nibble_2;
    bitClear(digit_2,7);  //clear the unused bit, only 7 segments, so 7 bits.
    if(digit_2 !=0){
      break;
    }
    //delay(1);
  }
  decoded_value = lookup_table(digit_2); 
  return(decoded_value);
}

//**********************************************************************
byte read_digit_3(){
  byte low_nibble_3 = 0;
  byte high_nibble_3 = 0;
  byte decoded_value = 0;
  if(check_sleep_status() == true){
    wake_up_from_sleep();
  }

  for(int i=0; i<4; i++){
    while(digitalRead(enable_digit_3) == LOW){
      //waiting for edge transition from low to high
    }
    
    while(digitalRead(enable_digit_3) == HIGH){
      //waiting for high to low edge transition to take the read.
    }
    low_nibble_3 = PINC & 0x0F; 
    high_nibble_3 = (PINB & 0x0F) << 4;
    digit_3 = high_nibble_3 | low_nibble_3;
    bitClear(digit_3,7);  //clear the unused bit, only 7 segments, so 7 bits.
    if(digit_3 !=0){
      break;
    }
  }
  decoded_value = lookup_table(digit_3); 
  return(decoded_value);
}

//**********************************************************************
void push_up_button(int control){
  if(control == OFF){
    digitalWrite(up_button, HIGH); //Relay Off
  }
  else{
    digitalWrite(up_button, LOW);  //Relay On
  }
}

//**********************************************************************
void push_down_button(int control){
  if(control == OFF){
    digitalWrite(down_button, HIGH); //Relay Off
  }
  else{
    digitalWrite(down_button, LOW);  //Relay On
  }
}

//**********************************************************************
int get_lift_position(){
  bool num1_stat = false;
  bool num2_stat = false;
  bool num3_stat = false;
  byte num1 = 0;
  byte num2 = 0;
  byte num3 = 0;
  while(num1_stat == false){
    num1 = read_digit_1();
    if(num1 > 0 && num1 < 10){
      num1_stat == true;
      break;
    }
  }
  while(num2_stat == false){
    num2 = read_digit_2();
      if(num2 >= 0 && num2 < 10){
        num2_stat == true;
        break;
      }
  }
  while(num3_stat == false){
      num3 = read_digit_3();
      if(num3 >= 0 && num3 < 10){
        num3_stat == true;
        break;
      }
  }
  //num1 = read_digit_1();
  //num2 = read_digit_2();
  //num3 = read_digit_3();
  if (num1 == 1){
    lift_height = int(num1*100 + num2*10 + num3);  
  }
  else {
    lift_height = int(num1*10 + num2);
  }
  return(lift_height);
}

//**********************************************************************
void wake_up_from_sleep(){
  digitalWrite(down_button, LOW);  //Relay On
  delay(500);
  digitalWrite(down_button, HIGH); //Relay Off
  delay(500);
}

//**********************************************************************
bool check_sleep_status(){
  bool sleep_status = false;
  low_nibble = 0;
  high_nibble = 0;
  byte read_io = 0;
  for(int i=0; i<8; i++){
    low_nibble = PINC & 0x0F; 
    high_nibble = (PINB & 0x0F) << 4;
    read_io = high_nibble | low_nibble;
    bitClear(read_io,7);  //clear the unused bit, only 7 segments, so 7 bits.
    delay(1);
    if(read_io != 0){
      sleep_status = false;
      break;
    }
    else{
      sleep_status = true;
    }
  }
  return(sleep_status);
}

//***************************************************************
//Convert the seven segment led display to number
//***************************************************************
byte lookup_table(byte lookup_data){
  byte converted_to_number = 255;  //if no match, 255 to indicate error in decoding
  byte array_size = 10;
  byte array_table[array_size] = {0x7E, 0x30, 0x6D, 0x79, 0x33, 0x5B, 0x5F, 0x70, 0x7F, 0x7B};
  //convert 7 segment to number
  for (byte i=0; i<array_size; i++){
    if(lookup_data == array_table[i]){
      converted_to_number = i;
      break;
    }      
  }
  return(converted_to_number);
}

//**************************************************************************
//
//**************************************************************************
void elevator_move(int set_position){
    curr_position = get_lift_position();
    if (set_position < 82 or set_position > 182){
      Serial.println("Range must be between 82cm to 182cm");
    }
    else if (set_position == curr_position){
      Serial.print("At current position ");
      Serial.println(curr_position);
    }
    else if (set_position > curr_position){
      push_up_button(ON); //push the up button
      while(set_position > curr_position){
        curr_position = get_lift_position();  
        //Serial.println(curr_position);  
      }
      Serial.println(curr_position);
      push_up_button(OFF); //release the up button
    }
    else{
      push_down_button(ON); //push the down button
      while(set_position < curr_position){
        curr_position = get_lift_position();    
      }
      Serial.println(curr_position);
      push_down_button(OFF); //release the down button
      //break;
    }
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
  EEPROM.put(SLIDER_X_MAX, slider_x_motor_steps + 20); //add 2mm of additional travel, so limit switch is fully engage and not bounce
  slider_x_stepper.disableOutputs();
}

//***************************
//Homing X-Axis
//***************************
void home_x() {
  Serial.println("Homing X-Axis");
  Serial.println("Homing in progress.");
  slider_x_stepper.enableOutputs();
  delay(500);  //slight delay for motor to energized
  slider_x_stepper.setSpeed(-SLIDER_X_MIN_SPEED);
  while(digitalRead(slider_x_limit_home) != LOW) {
    slider_x_stepper.runSpeed();
  } 
  slider_x_stepper.setCurrentPosition(0);
  slider_x_stepper.disableOutputs();
}

//***************************
//X-Axis movements
//***************************
void move_x(int distance) {
  long max_travel = 0;
  long current_distance = 0;
  current_distance = slider_x_stepper.currentPosition();
  max_travel = slider_x_get_max();
  slider_x_motor_steps = long(distance) * SLIDER_X_STEPS_PER_MM;
  if (slider_x_motor_steps > max_travel){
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
          slider_x_stepper.setCurrentPosition(0);
          break;
        }
      }
      else {
        if (digitalRead(slider_x_limit_end) == LOW){
          slider_x_stepper.disableOutputs();  
          slider_x_stepper.setCurrentPosition(max_travel);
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
  return int(current_position);
}

