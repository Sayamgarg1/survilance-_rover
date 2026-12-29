use std::io::{BufRead, BufReader};
use std::time::Duration;
use serial2::SerialPort;

fn main() {
    println!("Testing serial connection to /dev/ttyUSB0 using Rust...");
    let port_path = "/dev/ttyUSB0";
    let baud = 115200;

    let mut port = match SerialPort::open(port_path, baud) {
        Ok(p) => {
            println!("Successfully opened {} at {} baud.", port_path, baud);
            p
        }
        Err(e) => {
            eprintln!("Failed to open {}: {}", port_path, e);
            std::process::exit(1);
        }
    };

    let _ = port.set_read_timeout(Duration::from_millis(500));
    let _ = port.set_write_timeout(Duration::from_millis(500));

    // Allow Arduino to reset after serial port open
    println!("Waiting 2.0s for Arduino bootloader / reset...");
    std::thread::sleep(Duration::from_millis(2000));

    // Read any boot greeting
    let mut reader = BufReader::new(&mut port);
    let mut buffer = String::new();
    while let Ok(n) = reader.read_line(&mut buffer) {
        if n == 0 { break; }
        println!("Arduino Boot Output: {}", buffer.trim());
        buffer.clear();
    }

    // Send Ping 'P'
    println!("Sending Ping 'P' to Arduino...");
    if let Err(e) = port.write_all(b"P\n") {
        eprintln!("Write failed: {}", e);
        std::process::exit(1);
    }
    let _ = port.flush();

    std::thread::sleep(Duration::from_millis(100));
    buffer.clear();
    let mut reader = BufReader::new(&mut port);
    if let Ok(_) = reader.read_line(&mut buffer) {
        println!("Arduino Response to 'P': {}", buffer.trim());
    } else {
        println!("No response received for 'P'.");
    }
}
