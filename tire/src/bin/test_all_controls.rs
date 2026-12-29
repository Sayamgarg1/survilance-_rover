use std::io::{Read, Write};
use std::thread;
use std::time::{Duration, Instant};
use serial2::SerialPort;

fn read_line(port: &mut SerialPort, timeout: Duration) -> Option<String> {
    let mut buf = Vec::new();
    let mut byte = [0u8; 1];
    let start = Instant::now();

    while start.elapsed() < timeout {
        match port.read(&mut byte) {
            Ok(1) => {
                if byte[0] == b'\n' {
                    break;
                }
                if byte[0] != b'\r' {
                    buf.push(byte[0]);
                }
            }
            Ok(_) => thread::sleep(Duration::from_millis(5)),
            Err(e) if e.kind() == std::io::ErrorKind::TimedOut => {
                thread::sleep(Duration::from_millis(5));
            }
            Err(_) => return None,
        }
    }

    let s = String::from_utf8_lossy(&buf).trim().to_string();
    if s.is_empty() {
        None
    } else {
        Some(s)
    }
}

fn send_and_expect(port: &mut SerialPort, cmd: &str, expected_substring: &str) -> bool {
    let formatted = format!("{}\n", cmd);
    print!("Testing [Cmd: {:<8}] -> ", cmd);
    if let Err(e) = port.write_all(formatted.as_bytes()) {
        println!("FAIL: Write error: {}", e);
        return false;
    }
    let _ = port.flush();

    match read_line(port, Duration::from_millis(600)) {
        Some(resp) => {
            if resp.contains(expected_substring) {
                println!("PASS (Received: {})", resp);
                true
            } else {
                println!("FAIL (Expected substring '{}', received: {})", expected_substring, resp);
                false
            }
        }
        None => {
            println!("FAIL (No response within timeout)");
            false
        }
    }
}

fn main() {
    println!("============================================================");
    println!("  SMARTELEX TIRE MOTOR CONTROLLER - RUST HARDWARE TEST SUITE");
    println!("============================================================");

    let port_path = "/dev/ttyUSB0";
    let baud = 115200;

    println!("Opening serial port {} at {} baud...", port_path, baud);
    let mut port = match SerialPort::open(port_path, baud) {
        Ok(p) => p,
        Err(e) => {
            eprintln!("FATAL: Failed to open {}: {}", port_path, e);
            std::process::exit(1);
        }
    };

    let _ = port.set_read_timeout(Duration::from_millis(100));
    let _ = port.set_write_timeout(Duration::from_millis(100));

    println!("Waiting 2.0s for Arduino reset & bootloader initialization...");
    thread::sleep(Duration::from_millis(2000));
    let _ = port.discard_buffers();

    // Drain any boot banner
    while let Some(line) = read_line(&mut port, Duration::from_millis(200)) {
        println!("Arduino Boot Greeting: {}", line);
    }

    println!("\n--- Beginning Control Signal Tests ---\n");

    let mut all_passed = true;

    // Test Ping
    all_passed &= send_and_expect(&mut port, "P", "\"ack\":\"PONG\"");
    thread::sleep(Duration::from_millis(100));

    // Test Stop
    all_passed &= send_and_expect(&mut port, "S", "\"ack\":\"STOP\"");
    thread::sleep(Duration::from_millis(100));

    // Test Forward
    all_passed &= send_and_expect(&mut port, "F 180", "\"ack\":\"FORWARD\"");
    thread::sleep(Duration::from_millis(300));

    // Stop after Forward
    all_passed &= send_and_expect(&mut port, "S", "\"ack\":\"STOP\"");
    thread::sleep(Duration::from_millis(100));

    // Test Backward
    all_passed &= send_and_expect(&mut port, "B 180", "\"ack\":\"BACKWARD\"");
    thread::sleep(Duration::from_millis(300));

    // Stop after Backward
    all_passed &= send_and_expect(&mut port, "S", "\"ack\":\"STOP\"");
    thread::sleep(Duration::from_millis(100));

    // Test Left
    all_passed &= send_and_expect(&mut port, "L 180", "\"ack\":\"LEFT\"");
    thread::sleep(Duration::from_millis(300));

    // Stop after Left
    all_passed &= send_and_expect(&mut port, "S", "\"ack\":\"STOP\"");
    thread::sleep(Duration::from_millis(100));

    // Test Right
    all_passed &= send_and_expect(&mut port, "R 180", "\"ack\":\"RIGHT\"");
    thread::sleep(Duration::from_millis(300));

    // Stop after Right
    all_passed &= send_and_expect(&mut port, "S", "\"ack\":\"STOP\"");
    thread::sleep(Duration::from_millis(100));

    // Test Speed adjustments
    all_passed &= send_and_expect(&mut port, "V 120", "\"ack\":\"SET_SPEED\"");
    thread::sleep(Duration::from_millis(50));
    all_passed &= send_and_expect(&mut port, "V 255", "\"ack\":\"SET_SPEED\"");
    thread::sleep(Duration::from_millis(50));
    all_passed &= send_and_expect(&mut port, "V 180", "\"ack\":\"SET_SPEED\"");
    thread::sleep(Duration::from_millis(50));

    // Test Steering Modes
    all_passed &= send_and_expect(&mut port, "K 1", "\"steer\":1");
    thread::sleep(Duration::from_millis(50));
    all_passed &= send_and_expect(&mut port, "K 2", "\"steer\":2");
    thread::sleep(Duration::from_millis(50));
    all_passed &= send_and_expect(&mut port, "K 3", "\"steer\":3");
    thread::sleep(Duration::from_millis(50));
    all_passed &= send_and_expect(&mut port, "K 2", "\"steer\":2");
    thread::sleep(Duration::from_millis(50));

    // Test Motor Power Balance / Trim
    all_passed &= send_and_expect(&mut port, "T 20", "\"balance\":20");
    thread::sleep(Duration::from_millis(50));
    all_passed &= send_and_expect(&mut port, "T 0", "\"balance\":0");
    thread::sleep(Duration::from_millis(50));
    all_passed &= send_and_expect(&mut port, "T 20", "\"balance\":20");
    thread::sleep(Duration::from_millis(50));

    // Test Invert Direction Polarity toggle
    all_passed &= send_and_expect(&mut port, "I", "\"inverted\":true");
    thread::sleep(Duration::from_millis(50));
    all_passed &= send_and_expect(&mut port, "I", "\"inverted\":false");
    thread::sleep(Duration::from_millis(50));

    // Test Heartbeat
    all_passed &= send_and_expect(&mut port, "H", "\"ack\":\"HEARTBEAT\"");
    thread::sleep(Duration::from_millis(50));

    // Final Stop verification
    all_passed &= send_and_expect(&mut port, "S", "\"ack\":\"STOP\"");

    println!("\n============================================================");
    if all_passed {
        println!("  RESULT: ALL CONTROLS VERIFIED AND WORKING 100%!");
    } else {
        println!("  RESULT: ONE OR MORE TESTS FAILED!");
        std::process::exit(1);
    }
    println!("============================================================");
}
