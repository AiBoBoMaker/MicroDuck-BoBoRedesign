//! Orange Pi Zero 3W (A733) Feetech 1 Mbps on UART0, sharing the clock with UART1.
//!
//! uart-ng caches uartclk at probe. Stock apb-uart is 24 MHz → Baud_base 1.5 MHz,
//! which cannot divide 1 Mbps. CCU 0x02002538 muxes pll-peri0-480m; bits [4:0] are
//! M and the divider is M+1. 0x04000004 is /5 = 96 MHz. Baud_base 6_000_000 then
//! divides both 1 Mbps (divisor 6, servos) and 1.5 Mbps (divisor 4, AIC Bluetooth).
//! 160 MHz (/3, 0x04000002) makes 1 Mbps exact but 1.5 Mbps is off by ~4.8%, and
//! uart-ng rejects that clock, so `bluetoothctl power on` never sees a controller.
//!
//! Do not unbind/bind uart-ng here: bind returns I/O error on this kernel and can
//! leave /dev/ttyS0 gone. setserial-equivalent ioctl is enough after the CCU poke.

use std::fs;
use std::io::Write;
use std::os::unix::io::RawFd;
use std::path::Path;

const TTY_S0: &str = "/dev/ttyS0";
const CCU_ADDR: &str = "0x02002538";
const CCU_VAL: &str = "0x04000004";
const DUMP: &str = "/sys/class/sunxi_dump";
const A733_FEETECH_BAUD_BASE: i32 = 6_000_000;
const TIOCGSERIAL: libc::c_ulong = 0x541E;
const TIOCSSERIAL: libc::c_ulong = 0x541F;

/// `include/uapi/linux/serial.h` — libc 0.2 does not always export `serial_struct`.
#[repr(C)]
struct SerialStruct {
    type_: libc::c_int,
    line: libc::c_int,
    port: libc::c_uint,
    irq: libc::c_int,
    flags: libc::c_int,
    xmit_fifo_size: libc::c_int,
    custom_divisor: libc::c_int,
    baud_base: libc::c_int,
    close_delay: libc::c_ushort,
    io_type: libc::c_char,
    reserved_char: [libc::c_char; 1],
    hub6: libc::c_int,
    closing_wait: libc::c_ushort,
    closing_wait2: libc::c_ushort,
    iomem_base: *mut libc::c_uchar,
    iomem_reg_shift: libc::c_ushort,
    port_high: libc::c_uint,
    iomap_base: libc::c_ulong,
}

/// Raise apb-uart to 96 MHz when sunxi_dump is present (A733). No-op elsewhere.
pub fn poke_a733_apb_uart_96m() {
    let dump = Path::new(DUMP);
    if !dump.join("write").is_file() {
        return;
    }
    let _ = fs::write(dump.join("dump"), CCU_ADDR);
    if let Ok(before) = fs::read_to_string(dump.join("dump")) {
        tracing::info!(ccu = %before.trim(), "A733 apb-uart CCU before");
    }
    if let Ok(mut w) = fs::OpenOptions::new().write(true).open(dump.join("write")) {
        let _ = write!(w, "{CCU_ADDR} {CCU_VAL}");
    }
    let _ = fs::write(dump.join("dump"), CCU_ADDR);
    match fs::read_to_string(dump.join("dump")) {
        Ok(after) if after.contains("04000004") || after.contains("4000004") => {
            tracing::info!(ccu = %after.trim(), "A733 apb-uart CCU 96 MHz");
        }
        Ok(after) => tracing::warn!(ccu = %after.trim(), "A733 apb-uart CCU write did not stick"),
        Err(e) => tracing::warn!(error = %e, "A733 apb-uart CCU readback failed"),
    }
}

/// Match `setserial /dev/ttyS0 baud_base 6000000` so termios 1 Mbps divides.
///
/// Call this **after** `set_baud_rate`: serialport's termios setup can restore the
/// driver's 1.5 MHz baud_base and undo an earlier ioctl.
pub fn apply_a733_baud_base(path: &str, fd: RawFd) {
    if path != TTY_S0 {
        return;
    }
    unsafe {
        let mut serial: SerialStruct = std::mem::zeroed();
        if libc::ioctl(fd, TIOCGSERIAL, &mut serial) != 0 {
            tracing::warn!(
                error = %std::io::Error::last_os_error(),
                "TIOCGSERIAL failed; Feetech 1 Mbps may not divide"
            );
            return;
        }
        let before = serial.baud_base;
        // H618 apb2-300m is ~18.75 MHz — leave that alone. A733 stock is 1.5 MHz.
        if before >= 18_000_000 {
            tracing::info!(baud_base = before, "leaving UART baud_base unchanged");
            return;
        }
        if before == A733_FEETECH_BAUD_BASE {
            tracing::info!(baud_base = before, "UART baud_base already 6 MHz");
            return;
        }
        serial.baud_base = A733_FEETECH_BAUD_BASE;
        if libc::ioctl(fd, TIOCSSERIAL, &serial) != 0 {
            tracing::warn!(
                error = %std::io::Error::last_os_error(),
                from = before,
                "TIOCSSERIAL baud_base 6000000 failed"
            );
            return;
        }
        tracing::info!(
            from = before,
            baud_base = A733_FEETECH_BAUD_BASE,
            "UART baud_base set for Feetech 1 Mbps"
        );
    }
}

/// CCU + baud_base on a throwaway fd **before** serialport opens, matching the
/// working manual sequence: setserial, then start robotd.
pub fn prepare_feetech_tty_s0_before_open(path: &str) {
    if path != TTY_S0 {
        return;
    }
    poke_a733_apb_uart_96m();
    let c_path = match std::ffi::CString::new(path) {
        Ok(s) => s,
        Err(_) => return,
    };
    unsafe {
        let fd = libc::open(c_path.as_ptr(), libc::O_RDWR | libc::O_NOCTTY);
        if fd < 0 {
            tracing::warn!(
                error = %std::io::Error::last_os_error(),
                path,
                "open tty for baud_base failed"
            );
            return;
        }
        apply_a733_baud_base(path, fd);
        libc::close(fd);
    }
}

/// Re-apply baud_base on the live serialport fd after termios is configured.
pub fn prepare_feetech_tty_s0(path: &str, fd: RawFd) {
    if path != TTY_S0 {
        return;
    }
    apply_a733_baud_base(path, fd);
}

#[cfg(test)]
mod tests {
    #[test]
    fn non_uart0_is_a_no_op() {
        super::apply_a733_baud_base("/dev/ttyS2", -1);
        super::prepare_feetech_tty_s0_before_open("/tmp/not-a-uart");
        super::prepare_feetech_tty_s0("/tmp/not-a-uart", -1);
    }
}
