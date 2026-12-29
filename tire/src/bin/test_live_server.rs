use std::io::{Read, Write};
use std::net::TcpStream;
use std::thread;
use std::time::Duration;

fn request(method: &str, path: &str, body: Option<&str>) -> (u16, String) {
    let mut stream = TcpStream::connect("127.0.0.1:8080").expect("Failed to connect to 127.0.0.1:8080");
    stream.set_read_timeout(Some(Duration::from_millis(2000))).unwrap();
    stream.set_write_timeout(Some(Duration::from_millis(2000))).unwrap();

    let req = match body {
        Some(b) => format!(
            "{} {} HTTP/1.1\r\nHost: 127.0.0.1:8080\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
            method, path, b.len(), b
        ),
        None => format!(
            "{} {} HTTP/1.1\r\nHost: 127.0.0.1:8080\r\nConnection: close\r\n\r\n",
            method, path
        ),
    };

    stream.write_all(req.as_bytes()).unwrap();
    stream.flush().unwrap();

    let mut resp = Vec::new();
    let mut buf = [0u8; 1024];
    loop {
        match stream.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => resp.extend_from_slice(&buf[..n]),
            Err(_) => break,
        }
    }

    let resp_str = String::from_utf8_lossy(&resp).to_string();
    let status_code = if resp_str.starts_with("HTTP/1.1 ") || resp_str.starts_with("HTTP/1.0 ") {
        resp_str[9..12].parse::<u16>().unwrap_or(0)
    } else {
        0
    };

    (status_code, resp_str)
}

fn assert_cmd(cmd_desc: &str, payload: &str, expected_ack_substring: &str) {
    print!("Testing [Live Control: {:<20}] -> ", cmd_desc);
    let (code, body) = request("POST", "/api/cmd", Some(payload));
    if code == 200 && body.contains(expected_ack_substring) {
        println!("PASS (ACK: {})", expected_ack_substring);
    } else {
        panic!("FAILED! Expected {} in body, got HTTP {}: {}", expected_ack_substring, code, body);
    }
}

fn main() {
    println!("============================================================");
    println!("  LIVE RUST CONTROLLER END-TO-END TEST");
    println!("============================================================");

    // 1. Telemetry / Status
    print!("Testing [Live Telemetry /api/status    ] -> ");
    let (code, body) = request("GET", "/api/status", None);
    assert_eq!(code, 200);
    assert!(body.contains("\"connected\":true"));
    println!("PASS (Serial connection ONLINE)");

    // 2. STOP
    assert_cmd("Stop (S)", "{\"cmd\":\"S\"}", "STOP");
    thread::sleep(Duration::from_millis(150));

    // 3. FORWARD
    assert_cmd("Forward (F 180)", "{\"cmd\":\"F\",\"speed\":180}", "FORWARD");
    thread::sleep(Duration::from_millis(300));
    assert_cmd("Stop after Forward", "{\"cmd\":\"S\"}", "STOP");
    thread::sleep(Duration::from_millis(150));

    // 4. BACKWARD
    assert_cmd("Backward (B 180)", "{\"cmd\":\"B\",\"speed\":180}", "BACKWARD");
    thread::sleep(Duration::from_millis(300));
    assert_cmd("Stop after Backward", "{\"cmd\":\"S\"}", "STOP");
    thread::sleep(Duration::from_millis(150));

    // 5. LEFT
    assert_cmd("Turn Left (L 180)", "{\"cmd\":\"L\",\"speed\":180}", "LEFT");
    thread::sleep(Duration::from_millis(300));
    assert_cmd("Stop after Left", "{\"cmd\":\"S\"}", "STOP");
    thread::sleep(Duration::from_millis(150));

    // 6. RIGHT
    assert_cmd("Turn Right (R 180)", "{\"cmd\":\"R\",\"speed\":180}", "RIGHT");
    thread::sleep(Duration::from_millis(300));
    assert_cmd("Stop after Right", "{\"cmd\":\"S\"}", "STOP");
    thread::sleep(Duration::from_millis(150));

    // 7. Dynamic Speeds
    assert_cmd("Speed (V 100 Crawl)", "{\"cmd\":\"V 100\"}", "SET_SPEED");
    thread::sleep(Duration::from_millis(50));
    assert_cmd("Speed (V 255 Turbo)", "{\"cmd\":\"V 255\"}", "SET_SPEED");
    thread::sleep(Duration::from_millis(50));
    assert_cmd("Speed (V 180 Cruise)", "{\"cmd\":\"V 180\"}", "SET_SPEED");
    thread::sleep(Duration::from_millis(50));

    // 8. Steering Modes
    assert_cmd("Steering Mode 1", "{\"cmd\":\"K 1\"}", "SET_STEER");
    thread::sleep(Duration::from_millis(50));
    assert_cmd("Steering Mode 2", "{\"cmd\":\"K 2\"}", "SET_STEER");
    thread::sleep(Duration::from_millis(50));
    assert_cmd("Steering Mode 3", "{\"cmd\":\"K 3\"}", "SET_STEER");
    thread::sleep(Duration::from_millis(50));
    assert_cmd("Steering Mode 1", "{\"cmd\":\"K 1\"}", "SET_STEER");
    thread::sleep(Duration::from_millis(50));

    // 9. Direction Invert Polarity
    assert_cmd("Invert Direction (I)", "{\"cmd\":\"I\"}", "SET_INVERT");
    thread::sleep(Duration::from_millis(50));
    assert_cmd("Restore Direction (I)", "{\"cmd\":\"I\"}", "SET_INVERT");
    thread::sleep(Duration::from_millis(50));

    // 10. Heartbeat
    print!("Testing [Heartbeat /api/heartbeat     ] -> ");
    let (code, body) = request("POST", "/api/heartbeat", None);
    assert_eq!(code, 200);
    assert!(body.contains("\"heartbeat\":\"ok\""));
    println!("PASS");

    // 11. Final Stop
    assert_cmd("Final Safe Stop (S)", "{\"cmd\":\"S\"}", "STOP");

    println!("\n============================================================");
    println!("  ALL LIVE CONTROLS RESET & 100% OPERATIONAL IN RUST!");
    println!("============================================================");
}
