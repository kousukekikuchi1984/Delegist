//! Version preflights are short, bounded, and run before admitting a turn.
use rustix::fs::{OFlags, fcntl_getfl, fcntl_setfl};
use std::{
    io::{self, Read},
    process::{Child, ChildStdout, Command},
    thread,
    time::{Duration, Instant},
};

const MAX_BYTES: usize = 256;
const DEADLINE: Duration = Duration::from_secs(3);

pub fn read(mut command: Command) -> io::Result<Option<Vec<u8>>> {
    let mut child = command.arg("--version").spawn()?;
    let stdout = child.stdout.take().expect("version stdout is piped");
    let output = collect(&mut child, stdout);
    if !matches!(output, Ok(Some(_))) {
        // This owns only the direct child. The probe never launches a turn.
        let _ = child.kill();
        let _ = child.wait();
    }
    output
}

fn collect(child: &mut Child, mut stdout: ChildStdout) -> io::Result<Option<Vec<u8>>> {
    fcntl_setfl(&stdout, fcntl_getfl(&stdout)? | OFlags::NONBLOCK)?;
    let deadline = Instant::now() + DEADLINE;
    let mut bytes = Vec::with_capacity(MAX_BYTES);
    let mut buffer = [0; MAX_BYTES + 1];
    let mut eof = false;
    while Instant::now() < deadline {
        if !eof {
            match stdout.read(&mut buffer) {
                Ok(0) => eof = true,
                Ok(n) if bytes.len() + n <= MAX_BYTES => bytes.extend_from_slice(&buffer[..n]),
                Ok(_) => return Ok(None),
                Err(e)
                    if matches!(
                        e.kind(),
                        io::ErrorKind::WouldBlock | io::ErrorKind::Interrupted
                    ) => {}
                Err(e) => return Err(e),
            }
        }
        if let Some(status) = child.try_wait()? {
            if !status.success() {
                return Ok(None);
            }
            if eof {
                return Ok(Some(bytes));
            }
        }
        thread::sleep(Duration::from_millis(5));
    }
    Ok(None)
}
