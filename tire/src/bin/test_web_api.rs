use std::io::{Read, Write};
use std::net::TcpStream;
use std::process::{Child, Command};
use std::thread;
use std::time::Duration;

struct ServerProcess {
    child: Child,
}

impl Drop for ServerProcess {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
        println!("Server process terminated.");
    }
}

fn http_request(method: &str, path: &str, body: Option<&str>) -> (u16, String) {
    let mut stream = TcpStream::connect("127.0.0.1:8080").expect("Failed to connect to 127.0.0.1:8080");
    stream.set_read_timeout(Some(Duration::from_millis(1500))).unwrap();
    stream.set_write_timeout(Some(Duration::from_millis(1500))).unwrap();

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

fn test_endpoint(_name: &str, method: &str, path: &str, body: Option<&str>, expected_code: u16, expected_in_body: &str) -> bool {
    print!("Testing [HTTP {:<4} {:<15}] -> ", method, path);
    let (code, resp) = http_request(method, path, body);
    if code == expected_code && resp.contains(expected_in_body) {
        println!("PASS (Status: {}, Match: '{}')", code, expected_in_body);
        true
    } else {
        println!("FAIL (Expected: {} with '{}', Got: {} Body: {})", expected_code, expected_in_body, code, resp);
        false
    }
}

fn main() {
    println!("============================================================");
    println!("  RUST WEB SERVER & CONTROLLER API TEST SUITE");
    println!("============================================================");

    // Rebuild release binary to ensure latest static files are bundled
    println!("Launching tire_controller in background...");
    let child = Command::new("./target/release/tire_controller")
        .spawn()
        .expect("Failed to start ./target/release/tire_controller");

    let _server_guard = ServerProcess { child };

    // Wait for server to bind port 8080 and connect to serial
    println!("Waiting 2.5s for server initialization...");
    thread::sleep(Duration::from_millis(2500));

    let mut all_passed = true;

    // Test GET / (HTML UI)
    all_passed &= test_endpoint("Web UI HTML", "GET", "/", None, 200, "SMARTELEX TIRE CONTROLLER");
    all_passed &= test_endpoint("Web UI Controls F", "GET", "/", None, 200, "FORWARD [W]");
    all_passed &= test_endpoint("Web UI Controls B", "GET", "/", None, 200, "BACKWARD [S]");
    all_passed &= test_endpoint("Web UI Controls L", "GET", "/", None, 200, "LEFT [A]");
    all_passed &= test_endpoint("Web UI Controls R", "GET", "/", None, 200, "RIGHT [D]");

    // Test GET /api/status
    all_passed &= test_endpoint("API Status", "GET", "/api/status", None, 200, "\"connected\":true");

    // Test POST /api/cmd - FORWARD
    all_passed &= test_endpoint(
        "API Forward",
        "POST",
        "/api/cmd",
        Some("{\"cmd\":\"F\",\"speed\":180}"),
        200,
        "\"success\":true",
    );
    thread::sleep(Duration::from_millis(150));

    // Test POST /api/cmd - STOP
    all_passed &= test_endpoint(
        "API Stop",
        "POST",
        "/api/cmd",
        Some("{\"cmd\":\"S\"}"),
        200,
        "\"success\":true",
    );
    thread::sleep(Duration::from_millis(150));

    // Test POST /api/cmd - BACKWARD
    all_passed &= test_endpoint(
        "API Backward",
        "POST",
        "/api/cmd",
        Some("{\"cmd\":\"B\",\"speed\":180}"),
        200,
        "\"success\":true",
    );
    thread::sleep(Duration::from_millis(150));

    // Test POST /api/cmd - STOP
    all_passed &= test_endpoint(
        "API Stop",
        "POST",
        "/api/cmd",
        Some("{\"cmd\":\"S\"}"),
        200,
        "\"success\":true",
    );
    thread::sleep(Duration::from_millis(150));

    // Test POST /api/cmd - LEFT
    all_passed &= test_endpoint(
        "API Left",
        "POST",
        "/api/cmd",
        Some("{\"cmd\":\"L\",\"speed\":180}"),
        200,
        "\"success\":true",
    );
    thread::sleep(Duration::from_millis(150));

    // Test POST /api/cmd - STOP
    all_passed &= test_endpoint(
        "API Stop",
        "POST",
        "/api/cmd",
        Some("{\"cmd\":\"S\"}"),
        200,
        "\"success\":true",
    );
    thread::sleep(Duration::from_millis(150));

    // Test POST /api/cmd - RIGHT
    all_passed &= test_endpoint(
        "API Right",
        "POST",
        "/api/cmd",
        Some("{\"cmd\":\"R\",\"speed\":180}"),
        200,
        "\"success\":true",
    );
    thread::sleep(Duration::from_millis(150));

    // Test POST /api/cmd - STOP
    all_passed &= test_endpoint(
        "API Stop",
        "POST",
        "/api/cmd",
        Some("{\"cmd\":\"S\"}"),
        200,
        "\"success\":true",
    );
    thread::sleep(Duration::from_millis(150));

    // Test POST /api/heartbeat
    all_passed &= test_endpoint(
        "API Heartbeat",
        "POST",
        "/api/heartbeat",
        None,
        200,
        "\"heartbeat\":\"ok\"",
    );

    println!("\n============================================================");
    if all_passed {
        println!("  RESULT: ALL RUST WEB API ENDPOINTS & CONTROLS VERIFIED 100%!");
    } else {
        println!("  RESULT: ONE OR MORE TESTS FAILED!");
        std::process::exit(1);
    }
    println!("============================================================");
}
