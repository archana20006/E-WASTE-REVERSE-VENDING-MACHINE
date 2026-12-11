// '1' = forward until item reaches the sensor, '0' = reverse for 3 seconds
const int TRIG = 5, ECHO = 18, IN1 = 26, IN2 = 27;  // change to match your wiring

void motor(int a, int b) { digitalWrite(IN1, a); digitalWrite(IN2, b); }

long distanceCm() {
  digitalWrite(TRIG, LOW);  delayMicroseconds(2);
  digitalWrite(TRIG, HIGH); delayMicroseconds(10);
  digitalWrite(TRIG, LOW);
  long t = pulseIn(ECHO, HIGH, 30000);
  return t ? t / 58 : 999;
}

void setup() {
  Serial.begin(115200);
  pinMode(TRIG, OUTPUT); pinMode(ECHO, INPUT);  // ECHO needs a 5V to 3.3V divider
  pinMode(IN1, OUTPUT);  pinMode(IN2, OUTPUT);
  motor(LOW, LOW);
}

void loop() {
  if (!Serial.available()) return;
  char c = Serial.read();
  if (c == '1') {
    unsigned long start = millis();
    motor(HIGH, LOW);
    while (distanceCm() > 10 && millis() - start < 5000) delay(50);
    motor(LOW, LOW);
  } else if (c == '0') {
    motor(LOW, HIGH); delay(3000); motor(LOW, LOW);
  }
}
