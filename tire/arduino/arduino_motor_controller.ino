/*
 * SmartElex Arduino Uno Tire Motor Controller Firmware
 * Multi-Mode Bidirectional Control with Dual Steering & Diagnostics
 */

// ==========================================
// PIN DEFINITIONS (Zero Pin Overlaps!)
// ==========================================
// Standalone SmartElex (External Wires)
const int PIN_M1_PWM = 9;   // Motor 1 Speed (PWM)
const int PIN_M1_DIR = 8;   // Motor 1 Direction (DIR)
const int PIN_M2_PWM = 10;  // Motor 2 Speed (PWM)
const int PIN_M2_DIR = 11;  // Motor 2 Direction (DIR)

// SmartElex 10D Shield (Stacked on Arduino Uno)
const int PIN_SHIELD_DIR1 = 4; // Shield Motor 1 Direction
const int PIN_SHIELD_PWM1 = 5; // Shield Motor 1 Speed (PWM)
const int PIN_SHIELD_PWM2 = 6; // Shield Motor 2 Speed (PWM)
const int PIN_SHIELD_DIR2 = 7; // Shield Motor 2 Direction

const int LED_STATUS = 13;

// ==========================================
// RUNTIME SETTINGS
// ==========================================
// Steering Mode:
// 1: Single Tire / Single Motor (L = CCW, R = CW)
// 2: 2-Wheel Differential / Spin Turn (L: M1 back, M2 fwd / R: M1 fwd, M2 back)
// 3: 2-Wheel Pivot Turn (L: M1 stop, M2 fwd / R: M1 fwd, M2 stop)
int steeringMode = 2; // Default to 2-Wheel Differential Drive

// Motor Power Balance / Trim (-50 to +50):
//  0: Equal power
// >0: Right Motor boost / Left Motor trim (Compensates for Right motor friction / driver drop)
// <0: Left Motor boost / Right Motor trim
int motorBalance = 20; // Default +20% power boost to Right Motor to drive perfectly straight

int activeMode = 7;                  // Default to Mode 7 (Universal Output: Drives 8/9 AND 4/5/6/7)
bool invertDir = false;              // Flip forward/backward polarity
int currentSpeed = 190;              // Default speed (0 - 255)
unsigned long lastCommandTime = 0;   // Watchdog timer
const unsigned long TIMEOUT_MS = 3000; // Watchdog: 3.0 seconds safe timeout
bool isMoving = false;
char currentAction = 'S';

void setup() {
  Serial.begin(115200);

  // Standalone pins
  pinMode(PIN_M1_DIR, OUTPUT);
  pinMode(PIN_M1_PWM, OUTPUT);
  pinMode(PIN_M2_DIR, OUTPUT);
  pinMode(PIN_M2_PWM, OUTPUT);

  // Shield pins
  pinMode(PIN_SHIELD_DIR1, OUTPUT);
  pinMode(PIN_SHIELD_PWM1, OUTPUT);
  pinMode(PIN_SHIELD_PWM2, OUTPUT);
  pinMode(PIN_SHIELD_DIR2, OUTPUT);

  pinMode(LED_STATUS, OUTPUT);
  stopMotors();

  Serial.println(F("{\"status\":\"READY\",\"board\":\"SmartElex Uno\",\"baud\":115200,\"steer\":2,\"balance\":20}"));
  lastCommandTime = millis();
}

// Low-level channel output
void setMotor1(int speed, bool forward) {
  speed = constrain(speed, 0, 255);
  bool dirState = invertDir ? !forward : forward;

  // Standalone Wiring (Pins 8 & 9)
  digitalWrite(PIN_M1_DIR, dirState ? HIGH : LOW);
  analogWrite(PIN_M1_PWM, speed);

  // Shield Wiring (Pins 4 & 5)
  digitalWrite(PIN_SHIELD_DIR1, dirState ? HIGH : LOW);
  analogWrite(PIN_SHIELD_PWM1, speed);
}

void setMotor2(int speed, bool forward) {
  speed = constrain(speed, 0, 255);
  bool dirState = invertDir ? !forward : forward;

  // Standalone Wiring (Pins 10 & 11)
  digitalWrite(PIN_M2_DIR, dirState ? HIGH : LOW);
  analogWrite(PIN_M2_PWM, speed);

  // Shield Wiring (Pins 6 & 7)
  digitalWrite(PIN_SHIELD_DIR2, dirState ? HIGH : LOW);
  analogWrite(PIN_SHIELD_PWM2, speed);
}

void stopMotors() {
  analogWrite(PIN_M1_PWM, 0);
  analogWrite(PIN_M2_PWM, 0);
  analogWrite(PIN_SHIELD_PWM1, 0);
  analogWrite(PIN_SHIELD_PWM2, 0);

  digitalWrite(PIN_M1_DIR, LOW);
  digitalWrite(PIN_M2_DIR, LOW);
  digitalWrite(PIN_SHIELD_DIR1, LOW);
  digitalWrite(PIN_SHIELD_DIR2, LOW);

  digitalWrite(LED_STATUS, LOW);
  isMoving = false;
  currentAction = 'S';
}

void executeMotion(char action, int speed) {
  currentAction = action;
  speed = constrain(speed, 0, 255);

  // Compute balanced power for Left (Motor 1) and Right (Motor 2)
  int m1Speed = speed;
  int m2Speed = speed;
  if (motorBalance > 0) {
    // Right boost / Left trim
    m1Speed = (int)((long)speed * (100 - motorBalance) / 100);
    m2Speed = constrain((int)((long)speed * (100 + (long)motorBalance / 2) / 100), 0, 255);
  } else if (motorBalance < 0) {
    // Left boost / Right trim
    int b = -motorBalance;
    m2Speed = (int)((long)speed * (100 - b) / 100);
    m1Speed = constrain((int)((long)speed * (100 + (long)b / 2) / 100), 0, 255);
  }

  switch (action) {
    case 'F': // FORWARD - all motors move forward with power balance
      setMotor1(m1Speed, true);
      setMotor2(m2Speed, true);
      break;

    case 'B': // BACKWARD - all motors move backward with power balance
      setMotor1(m1Speed, false);
      setMotor2(m2Speed, false);
      break;

    case 'L': // LEFT - turn left
      if (steeringMode == 3) {
        // Mode 3: Pivot Turn (Motor 1 stop, Motor 2 forward)
        setMotor1(0, false);
        setMotor2(m2Speed, true);
      } else {
        // Mode 1 & 2: Differential Spin Turn (Motor 1 reverse, Motor 2 forward)
        setMotor1(m1Speed, false);
        setMotor2(m2Speed, true);
      }
      break;

    case 'R': // RIGHT - turn right
      if (steeringMode == 3) {
        // Mode 3: Pivot Turn (Motor 1 forward, Motor 2 stop)
        setMotor1(m1Speed, true);
        setMotor2(0, false);
      } else {
        // Mode 1 & 2: Differential Spin Turn (Motor 1 forward, Motor 2 reverse)
        setMotor1(m1Speed, true);
        setMotor2(m2Speed, false);
      }
      break;

    case 'S':
    default:
      stopMotors();
      return;
  }

  digitalWrite(LED_STATUS, HIGH);
  isMoving = true;
  lastCommandTime = millis();
}

void loop() {
  if (Serial.available() > 0) {
    String line = Serial.readStringUntil('\n');
    line.trim();

    if (line.length() > 0) {
      char cmd = toupper(line.charAt(0));
      int spd = currentSpeed;

      int spaceIdx = line.indexOf(' ');
      if (spaceIdx > 0) {
        int parsed = line.substring(spaceIdx + 1).toInt();
        if (parsed > 0) spd = constrain(parsed, 0, 255);
      }

      switch (cmd) {
        case 'F': // Forward
          executeMotion('F', spd);
          Serial.print(F("{\"ack\":\"FORWARD\",\"speed\":"));
          Serial.print(spd);
          Serial.println(F("}"));
          break;

        case 'B': // Backward
          executeMotion('B', spd);
          Serial.print(F("{\"ack\":\"BACKWARD\",\"speed\":"));
          Serial.print(spd);
          Serial.println(F("}"));
          break;

        case 'L': // Turn Left
          executeMotion('L', spd);
          Serial.print(F("{\"ack\":\"LEFT\",\"speed\":"));
          Serial.print(spd);
          Serial.println(F("}"));
          break;

        case 'R': // Turn Right
          executeMotion('R', spd);
          Serial.print(F("{\"ack\":\"RIGHT\",\"speed\":"));
          Serial.print(spd);
          Serial.println(F("}"));
          break;

        case 'S': // Stop
          stopMotors();
          Serial.println(F("{\"ack\":\"STOP\"}"));
          break;

        case 'H': // Heartbeat
          lastCommandTime = millis();
          Serial.println(F("{\"ack\":\"HEARTBEAT\"}"));
          break;

        case 'V': // Set speed
          currentSpeed = spd;
          if (isMoving) {
            executeMotion(currentAction, currentSpeed);
          }
          Serial.print(F("{\"ack\":\"SET_SPEED\",\"speed\":"));
          Serial.print(currentSpeed);
          Serial.println(F("}"));
          break;

        case 'K': // Set Steering Mode: "K <1-3>"
          if (spaceIdx > 0) {
            int newSteer = line.substring(spaceIdx + 1).toInt();
            if (newSteer >= 1 && newSteer <= 3) {
              steeringMode = newSteer;
              if (isMoving) executeMotion(currentAction, currentSpeed);
            }
          }
          Serial.print(F("{\"ack\":\"SET_STEER\",\"steer\":"));
          Serial.print(steeringMode);
          Serial.println(F("}"));
          break;

        case 'T': // Set Power Balance / Trim: "T <int -50 to 50>"
          if (spaceIdx > 0) {
            int newBal = line.substring(spaceIdx + 1).toInt();
            motorBalance = constrain(newBal, -50, 50);
            if (isMoving) executeMotion(currentAction, currentSpeed);
          }
          Serial.print(F("{\"ack\":\"SET_BALANCE\",\"balance\":"));
          Serial.print(motorBalance);
          Serial.println(F("}"));
          break;

        case 'I': // Invert Direction Toggle
          invertDir = !invertDir;
          if (isMoving) executeMotion(currentAction, currentSpeed);
          Serial.print(F("{\"ack\":\"SET_INVERT\",\"inverted\":"));
          Serial.print(invertDir ? "true" : "false");
          Serial.println(F("}"));
          break;

        case 'P': // Ping / Status
          lastCommandTime = millis();
          Serial.print(F("{\"ack\":\"PONG\",\"steer\":"));
          Serial.print(steeringMode);
          Serial.print(F(",\"balance\":"));
          Serial.print(motorBalance);
          Serial.print(F(",\"inverted\":"));
          Serial.print(invertDir ? "true" : "false");
          Serial.print(F(",\"moving\":"));
          Serial.print(isMoving ? "true" : "false");
          Serial.print(F(",\"action\":\""));
          Serial.print(currentAction);
          Serial.print(F("\",\"speed\":"));
          Serial.print(currentSpeed);
          Serial.println(F("}"));
          break;

        default:
          Serial.println(F("{\"error\":\"UNKNOWN_COMMAND\"}"));
          break;
      }
    }
  }

  // Safety Watchdog
  if (isMoving && (millis() - lastCommandTime > TIMEOUT_MS)) {
    stopMotors();
    Serial.println(F("{\"alert\":\"WATCHDOG_STOP\",\"reason\":\"TIMEOUT\"}"));
  }

  delay(5);
}
