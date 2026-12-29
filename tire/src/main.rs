use std::io::{Read, Write};
use std::sync::{
    atomic::{AtomicBool, Ordering},
    Arc, Mutex,
};
use std::thread;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use serial2::SerialPort;
use tiny_http::{Header, Response, Server, StatusCode};

#[derive(Debug, Deserialize)]
struct CommandPayload {
    cmd: String,
    speed: Option<u8>,
}

#[derive(Debug, Serialize, Clone)]
struct ControllerStatus {
    connected: bool,
    port: String,
    last_action: String,
    current_speed: u8,
    last_response: String,
    is_moving: bool,
    mode: u8,
    steer: u8,
    balance: i16,
    inverted: bool,
}

struct SerialManager {
    port_name: String,
    baud_rate: u32,
    port: Option<SerialPort>,
    status: ControllerStatus,
    last_heartbeat: Instant,
}

fn read_line_serial(port: &mut SerialPort) -> std::io::Result<String> {
    let mut buf = Vec::new();
    let mut byte = [0u8; 1];
    let start = Instant::now();
    while start.elapsed() < Duration::from_millis(300) {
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
            Err(e) if e.kind() == std::io::ErrorKind::TimedOut => thread::sleep(Duration::from_millis(5)),
            Err(e) => return Err(e),
        }
    }
    Ok(String::from_utf8_lossy(&buf).trim().to_string())
}

impl SerialManager {
    fn new(port_name: String, baud_rate: u32) -> Self {
        let status = ControllerStatus {
            connected: false,
            port: port_name.clone(),
            last_action: "S".to_string(),
            current_speed: 180,
            last_response: "Not connected".to_string(),
            is_moving: false,
            mode: 1,
            steer: 2,
            balance: 20,
            inverted: false,
        };

        Self {
            port_name,
            baud_rate,
            port: None,
            status,
            last_heartbeat: Instant::now(),
        }
    }

    fn try_connect(&mut self) -> bool {
        match SerialPort::open(&self.port_name, self.baud_rate) {
            Ok(mut p) => {
                let _ = p.set_read_timeout(Duration::from_millis(100));
                let _ = p.set_write_timeout(Duration::from_millis(100));
                println!("Successfully opened serial port: {} at {} baud", self.port_name, self.baud_rate);
                thread::sleep(Duration::from_millis(1500));
                let _ = p.discard_buffers();
                self.port = Some(p);
                self.status.connected = true;
                self.status.last_response = "Connected to Arduino".to_string();
                true
            }
            Err(e) => {
                self.port = None;
                self.status.connected = false;
                self.status.last_response = format!("Failed to open port: {}", e);
                false
            }
        }
    }

    fn send_command(&mut self, cmd: &str, speed: Option<u8>) -> Result<String, String> {
        let formatted_cmd = match speed {
            Some(s) => format!("{} {}\n", cmd.to_uppercase(), s),
            None => format!("{}\n", cmd.to_uppercase()),
        };

        if self.port.is_none() {
            if !self.try_connect() {
                return Err("Serial port disconnected and reconnection failed".to_string());
            }
        }

        if let Some(ref mut p) = self.port {
            let _ = p.discard_buffers();
            if let Err(e) = p.write_all(formatted_cmd.as_bytes()) {
                self.port = None;
                self.status.connected = false;
                return Err(format!("Serial write error: {}", e));
            }
            let _ = p.flush();

            let cmd_char = cmd.chars().next().unwrap_or('S').to_ascii_uppercase();
            self.status.last_action = cmd_char.to_string();
            if cmd_char == 'S' {
                self.status.is_moving = false;
            } else if ['F', 'B', 'L', 'R'].contains(&cmd_char) {
                self.status.is_moving = true;
            } else if cmd_char == 'M' {
                if let Some(m_str) = cmd.split_whitespace().nth(1) {
                    if let Ok(m) = m_str.parse::<u8>() {
                        self.status.mode = m;
                    }
                }
            } else if cmd_char == 'K' {
                if let Some(k_str) = cmd.split_whitespace().nth(1) {
                    if let Ok(k) = k_str.parse::<u8>() {
                        self.status.steer = k;
                    }
                }
            } else if cmd_char == 'T' {
                if let Some(t_str) = cmd.split_whitespace().nth(1) {
                    if let Ok(b) = t_str.parse::<i16>() {
                        self.status.balance = b.clamp(-50, 50);
                    }
                }
            } else if cmd_char == 'I' {
                self.status.inverted = !self.status.inverted;
            } else if cmd_char == 'V' {
                if let Some(v_str) = cmd.split_whitespace().nth(1) {
                    if let Ok(v) = v_str.parse::<u8>() {
                        self.status.current_speed = v;
                    }
                }
            }

            if let Some(s) = speed {
                self.status.current_speed = s;
            }

            self.last_heartbeat = Instant::now();

            if let Ok(line) = read_line_serial(p) {
                if !line.is_empty() {
                    self.status.last_response = line.clone();
                    if let Ok(val) = serde_json::from_str::<serde_json::Value>(&line) {
                        if let Some(st) = val.get("steer").and_then(|v| v.as_u64()) {
                            self.status.steer = st as u8;
                        }
                        if let Some(bal) = val.get("balance").and_then(|v| v.as_i64()) {
                            self.status.balance = bal as i16;
                        }
                    }
                    return Ok(line);
                }
            }

            Ok(format!("Command {} sent", cmd.trim()))
        } else {
            Err("Serial port unavailable".to_string())
        }
    }

    fn emergency_stop(&mut self) {
        if self.status.is_moving {
            let _ = self.send_command("S", None);
            self.status.is_moving = false;
        }
    }
}

fn forward_hardware_request(mut request: tiny_http::Request) {
    use std::io::{Read, Write};
    use std::net::TcpStream;

    let target_addr = "127.0.0.1:8088";
    let cors = Header::from_bytes(&b"Access-Control-Allow-Origin"[..], &b"*"[..]).unwrap();
    let no_cache = Header::from_bytes(&b"Cache-Control"[..], &b"no-cache, no-store, must-revalidate"[..]).unwrap();

    let mut body = Vec::new();
    let _ = request.as_reader().read_to_end(&mut body);

    match TcpStream::connect(target_addr) {
        Ok(mut stream) => {
            let _ = stream.set_read_timeout(Some(Duration::from_secs(5)));
            let _ = stream.set_write_timeout(Some(Duration::from_secs(5)));

            let http_method = request.method().as_str();
            let url = request.url();
            let mut req_str = format!("{} {} HTTP/1.0\r\nHost: {}\r\nConnection: close\r\n", http_method, url, target_addr);
            if !body.is_empty() {
                req_str.push_str(&format!("Content-Length: {}\r\nContent-Type: application/json\r\n", body.len()));
            }
            req_str.push_str("\r\n");

            if stream.write_all(req_str.as_bytes()).is_err() || (!body.is_empty() && stream.write_all(&body).is_err()) {
                let res = Response::from_string("{\"error\":\"Failed to send to hardware service\"}")
                    .with_status_code(StatusCode(502))
                    .with_header(cors);
                let _ = request.respond(res);
                return;
            }
            let _ = stream.flush();

            let mut resp_buf = Vec::new();
            if stream.read_to_end(&mut resp_buf).is_err() {
                let res = Response::from_string("{\"error\":\"Hardware service read failed\"}")
                    .with_status_code(StatusCode(502))
                    .with_header(cors);
                let _ = request.respond(res);
                return;
            }

            if let Some(pos) = resp_buf.windows(4).position(|w| w == b"\r\n\r\n") {
                let header_part = String::from_utf8_lossy(&resp_buf[..pos]);
                let body_part = &resp_buf[pos + 4..];

                let mut status_code = 200u16;
                let mut content_type = "application/json".to_string();

                for (idx, line) in header_part.lines().enumerate() {
                    if idx == 0 {
                        let parts: Vec<&str> = line.split_whitespace().collect();
                        if parts.len() >= 2 {
                            if let Ok(c) = parts[1].parse::<u16>() {
                                status_code = c;
                            }
                        }
                    } else if line.to_ascii_lowercase().starts_with("content-type:") {
                        content_type = line[13..].trim().to_string();
                    }
                }

                let ct_header = Header::from_bytes(&b"Content-Type"[..], content_type.as_bytes()).unwrap();
                let res = Response::from_data(body_part.to_vec())
                    .with_status_code(StatusCode(status_code))
                    .with_header(ct_header)
                    .with_header(cors)
                    .with_header(no_cache);
                let _ = request.respond(res);
            } else {
                let res = Response::from_string("{\"error\":\"Invalid HTTP response from hardware service\"}")
                    .with_status_code(StatusCode(502))
                    .with_header(cors);
                let _ = request.respond(res);
            }
        }
        Err(e) => {
            let res = Response::from_string(format!("{{\"error\":\"Hardware service offline: {}\"}}", e))
                .with_status_code(StatusCode(502))
                .with_header(cors);
            let _ = request.respond(res);
        }
    }
}

fn handle_request(mut request: tiny_http::Request, serial_arc: &Arc<Mutex<SerialManager>>) {
    let url = request.url().to_string();
    let method = request.method().clone();

    let cors_origin = Header::from_bytes(&b"Access-Control-Allow-Origin"[..], &b"*"[..]).unwrap();
    let cors_headers = Header::from_bytes(&b"Access-Control-Allow-Headers"[..], &b"Content-Type"[..]).unwrap();
    let cors_methods = Header::from_bytes(&b"Access-Control-Allow-Methods"[..], &b"GET, POST, OPTIONS"[..]).unwrap();
    let no_cache = Header::from_bytes(&b"Cache-Control"[..], &b"no-cache, no-store, must-revalidate"[..]).unwrap();

    if method == tiny_http::Method::Options {
        let res = Response::empty(200)
            .with_header(cors_origin)
            .with_header(cors_headers)
            .with_header(cors_methods);
        let _ = request.respond(res);
        return;
    }

    if url.starts_with("/api/camera")
        || url.starts_with("/api/siren")
        || url.starts_with("/api/ultrasonic")
        || url.starts_with("/api/hardware")
    {
        forward_hardware_request(request);
        return;
    }

    match (method, url.as_str()) {
        (tiny_http::Method::Get, "/") | (tiny_http::Method::Get, "/index.html") => {
            let html = include_str!("../static/index.html");
            let header = Header::from_bytes(&b"Content-Type"[..], &b"text/html; charset=utf-8"[..]).unwrap();
            let res = Response::from_string(html)
                .with_header(header)
                .with_header(cors_origin)
                .with_header(no_cache);
            let _ = request.respond(res);
        }
        (tiny_http::Method::Get, "/style.css") => {
            let css = include_str!("../static/style.css");
            let header = Header::from_bytes(&b"Content-Type"[..], &b"text/css; charset=utf-8"[..]).unwrap();
            let res = Response::from_string(css)
                .with_header(header)
                .with_header(cors_origin)
                .with_header(no_cache);
            let _ = request.respond(res);
        }
        (tiny_http::Method::Get, "/app.js") => {
            let js = include_str!("../static/app.js");
            let header = Header::from_bytes(&b"Content-Type"[..], &b"application/javascript; charset=utf-8"[..]).unwrap();
            let res = Response::from_string(js)
                .with_header(header)
                .with_header(cors_origin)
                .with_header(no_cache);
            let _ = request.respond(res);
        }
        (tiny_http::Method::Get, "/api/status") => {
            let status = {
                let mut mgr = serial_arc.lock().unwrap();
                if !mgr.status.connected {
                    let _ = mgr.try_connect();
                }
                mgr.status.clone()
            };
            let json = serde_json::to_string(&status).unwrap_or_default();
            let header = Header::from_bytes(&b"Content-Type"[..], &b"application/json"[..]).unwrap();
            let res = Response::from_string(json)
                .with_header(header)
                .with_header(cors_origin)
                .with_header(no_cache);
            let _ = request.respond(res);
        }
        (tiny_http::Method::Post, "/api/cmd") => {
            let reader = request.as_reader();
            let mut body = String::new();
            if let Err(_) = reader.read_to_string(&mut body) {
                let res = Response::from_string("{\"error\":\"Invalid body\"}")
                    .with_status_code(StatusCode(400))
                    .with_header(cors_origin);
                let _ = request.respond(res);
                return;
            }

            match serde_json::from_str::<CommandPayload>(&body) {
                Ok(payload) => {
                    println!("[Rust Core] /api/cmd received: cmd='{}' speed={:?}", payload.cmd, payload.speed);
                    let mut mgr = serial_arc.lock().unwrap();
                    let result = mgr.send_command(&payload.cmd, payload.speed);
                    let response_body = match result {
                        Ok(ack) => {
                            println!("[Rust Core] /api/cmd ack: {}", ack);
                            serde_json::json!({
                                "success": true,
                                "ack": ack,
                                "status": mgr.status.clone()
                            })
                        }
                        Err(err) => {
                            eprintln!("[Rust Core] /api/cmd error: {}", err);
                            serde_json::json!({
                                "success": false,
                                "error": err,
                                "status": mgr.status.clone()
                            })
                        }
                    };
                    let header = Header::from_bytes(&b"Content-Type"[..], &b"application/json"[..]).unwrap();
                    let res = Response::from_string(response_body.to_string())
                        .with_header(header)
                        .with_header(cors_origin)
                        .with_header(no_cache);
                    let _ = request.respond(res);
                }
                Err(e) => {
                    let res = Response::from_string(format!("{{\"error\":\"{}\"}}", e))
                        .with_status_code(StatusCode(400))
                        .with_header(cors_origin);
                    let _ = request.respond(res);
                }
            }
        }
        (tiny_http::Method::Post, "/api/heartbeat") => {
            {
                let mut mgr = serial_arc.lock().unwrap();
                mgr.last_heartbeat = Instant::now();
                if mgr.status.is_moving {
                    let _ = mgr.send_command("H", None);
                }
            }
            let header = Header::from_bytes(&b"Content-Type"[..], &b"application/json"[..]).unwrap();
            let res = Response::from_string("{\"heartbeat\":\"ok\"}")
                .with_header(header)
                .with_header(cors_origin);
            let _ = request.respond(res);
        }
        _ => {
            let res = Response::from_string("404 Not Found")
                .with_status_code(StatusCode(404))
                .with_header(cors_origin);
            let _ = request.respond(res);
        }
    }
}

fn main() {
    let serial_port = std::env::var("TIRE_SERIAL_PORT").unwrap_or_else(|_| "/dev/ttyUSB0".to_string());
    let bind_addr = std::env::var("TIRE_BIND_ADDR").unwrap_or_else(|_| "0.0.0.0:8080".to_string());
    let baud_rate: u32 = 115200;

    println!("==================================================");
    println!("  SmartElex Arduino Uno Tire Web Controller");
    println!("==================================================");
    println!("Serial Port : {}", serial_port);
    println!("Baud Rate   : {}", baud_rate);
    println!("Web Server  : http://{}", bind_addr);
    println!("==================================================");

    let mut manager = SerialManager::new(serial_port.clone(), baud_rate);
    let _ = manager.try_connect();
    let serial_arc = Arc::new(Mutex::new(manager));

    let watchdog_serial = Arc::clone(&serial_arc);
    let running = Arc::new(AtomicBool::new(true));
    let running_clone = Arc::clone(&running);

    thread::spawn(move || {
        while running_clone.load(Ordering::Relaxed) {
            thread::sleep(Duration::from_millis(300));
            let mut mgr = watchdog_serial.lock().unwrap();
            if mgr.status.is_moving && mgr.last_heartbeat.elapsed() > Duration::from_millis(3500) {
                println!("[Watchdog] Client inactive while moving. Stopping motors for safety.");
                mgr.emergency_stop();
            }
        }
    });

    let server_v4 = Arc::new(Server::http(&bind_addr).unwrap_or_else(|e| panic!("Failed to bind {}: {}", bind_addr, e)));
    let server_v6 = if bind_addr == "0.0.0.0:8080" {
        Server::http("[::1]:8080").ok().map(Arc::new)
    } else {
        None
    };

    let num_workers = 8;
    let mut handles = Vec::new();

    for _ in 0..num_workers {
        let v4_clone = Arc::clone(&server_v4);
        let serial_v4 = Arc::clone(&serial_arc);
        handles.push(thread::spawn(move || {
            for request in v4_clone.incoming_requests() {
                handle_request(request, &serial_v4);
            }
        }));
    }

    if let Some(srv_v6) = server_v6 {
        for _ in 0..2 {
            let serial_v6 = Arc::clone(&serial_arc);
            let srv_clone = Arc::clone(&srv_v6);
            handles.push(thread::spawn(move || {
                for request in srv_clone.incoming_requests() {
                    handle_request(request, &serial_v6);
                }
            }));
        }
        println!("Bound IPv6 [::1]:8080 successfully.");
    }
    println!("Bound IPv4 0.0.0.0:8080 successfully with {} concurrent worker threads.", num_workers);

    for h in handles {
        let _ = h.join();
    }
}
