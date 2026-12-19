/* Keep the already-shipped robotd on the 96 MHz apb-uart clock.
 *
 * That binary still writes CCU 0x04000002 and baud_base 10000000. Those values
 * make UART0 1 Mbps, but UART1 cannot do the 1.5 Mbps the AIC Bluetooth
 * firmware expects, so bluetoothctl reports no controller. A rebuilt robotd
 * writes the 96 MHz values itself; this library then matches nothing and
 * leaves those calls alone.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdarg.h>
#include <stddef.h>
#include <string.h>
#include <unistd.h>

#define TIOCSSERIAL 0x541FUL
#define BAUDBASE_OFF 28
#define OLD_BAUD 10000000
#define NEW_BAUD 6000000

static const char OLD_CCU[] = "0x02002538 0x04000002";
static const char NEW_CCU[] = "0x02002538 0x04000004";

ssize_t write(int fd, const void *buf, size_t count) {
    static ssize_t (*real_write)(int, const void *, size_t);
    if (!real_write) {
        real_write = dlsym(RTLD_NEXT, "write");
    }
    if (buf && count >= sizeof OLD_CCU - 1 && count <= 256) {
        const char *hit = memmem(buf, count, OLD_CCU, sizeof OLD_CCU - 1);
        if (hit) {
            char tmp[256];
            memcpy(tmp, buf, count);
            memcpy(tmp + (hit - (const char *)buf), NEW_CCU, sizeof NEW_CCU - 1);
            return real_write(fd, tmp, count);
        }
    }
    return real_write(fd, buf, count);
}

int ioctl(int fd, unsigned long request, ...) {
    static int (*real_ioctl)(int, unsigned long, void *);
    va_list ap;
    void *arg;
    if (!real_ioctl) {
        real_ioctl = dlsym(RTLD_NEXT, "ioctl");
    }
    va_start(ap, request);
    arg = va_arg(ap, void *);
    va_end(ap);
    if (request == TIOCSSERIAL && arg) {
        int *baud_base = (int *)((char *)arg + BAUDBASE_OFF);
        if (*baud_base == OLD_BAUD) {
            *baud_base = NEW_BAUD;
        }
    }
    return real_ioctl(fd, request, arg);
}
