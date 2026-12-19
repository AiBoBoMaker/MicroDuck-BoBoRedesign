#!/bin/sh
# Install THIS firmware tree onto the board it is copied to. Nothing is downloaded.
#
# On the board, after the tree is at /opt/microduck/firmware:
#
#   sudo sh /opt/microduck/firmware/scripts/install-local.sh
#
# It asks which board, then the servo port, the IMU and the Wi-Fi provision
# button, and writes those choices into /etc/robot/robotd.toml.
#
# Radxa ZERO 3W: uart2-m0 + deploy/audio aic3104 I2C overlays.
# Orange Pi Zero 2W: free UART0 (pins 8/10) from serial console, apb2-300m
# for Feetech 1 Mbps, aic3104-h616 audio + mixer. Do not load
# sun50i-h616-disable-uart0.
# Orange Pi Zero 3W (A733): free UART0, sunxi_dump CCU 96 MHz + uart0-160m
# overlay. Do not load apb2-300m (that is H616). IMX219 capture comes from
# deploy/opi3w-camera: GStreamer 1.26, an ISP-aware v4l2src, and a mediad
# that asks the sensor for NV12.
#
# Also installs ONNX Runtime 1.28.0 so policies can load (vendor tarball or
# GitHub download). Service units are installed and enabled.
# Brings up the BlueZ controller (wait for hci0, bluetoothctl power on).
# A stuck "No default controller" is cleared by a reboot, not by restarting
# bluetooth.service.

set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "请用 root 运行：sudo sh /opt/microduck/firmware/scripts/install-local.sh" >&2
    exit 1
fi
if ! command -v systemctl >/dev/null 2>&1 || [ ! -d /run/systemd/system ]; then
    echo "这台系统没有正在运行的 systemd，服务无法设成开机自启。" >&2
    exit 1
fi

ROOT=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
DEPLOY="$ROOT/deploy"
SCRIPTS="$ROOT/scripts"
CONFIG=/etc/robot/robotd.toml
BIN_DST=/opt/robot/daemon/current/bin
NEED_REBOOT=0
BINS_INSTALLED=0
ONNX_VERSION="${ONNX_VERSION:-1.28.0}"
ONNX_LIB_DIR=/usr/local/lib
ORT_INSTALLED=0

say() { printf '==> %s\n' "$*"; }
warn() { printf '注意: %s\n' "$*" >&2; }

prompt() {
    # $1 question, $2 default. Answer in $REPLY.
    printf '%s [%s]: ' "$1" "$2"
    IFS= read -r REPLY || REPLY=""
    if [ -z "$REPLY" ]; then
        REPLY=$2
    fi
}

yes_no() {
    # $1 question, $2 default y or n. Returns 0 for yes.
    if [ "$2" = y ]; then
        prompt "$1（y/n）" "y"
    else
        prompt "$1（y/n）" "n"
    fi
    case "$REPLY" in
        y|Y|yes|YES) return 0 ;;
        *) return 1 ;;
    esac
}

list_nodes() {
    # $1 shell glob
    found=0
    for node in $1; do
        if [ -e "$node" ]; then
            echo "    $node"
            found=1
        fi
    done
    if [ "$found" = 0 ]; then
        echo "    （现在没看到设备，仍可以先填一个，插上后再重启）"
    fi
}

detect_board_default() {
    # 1 radxa, 2 OPi Zero 2W, 3 OPi Zero 3W A733, 4 generic
    c=""
    if [ -f /proc/device-tree/compatible ]; then
        c=$(tr '\0' ' ' < /proc/device-tree/compatible)
    fi
    case "$c" in
        *sun60iw2*|*orangepi-zero3w*|*orangepi-4-pro*) echo 3 ;;
        *sun50i-h618*|*sun50i-h616*|*orangepi-zero2w*) echo 2 ;;
        *radxa,zero*) echo 1 ;;
        *) echo 1 ;;
    esac
}

choose_board() {
    def=$(detect_board_default)
    echo
    echo "选择这块板子。回车等于 $def（按这台机的 compatible 猜的）。"
    echo "  1) Radxa ZERO 3W + Armbian（舵机 /dev/ttyS2，会改设备树）"
    echo "  2) Orange Pi Zero 2W（H618，舵机 /dev/ttyS0＝排针 8/10，apb2-300m）"
    echo "  3) Orange Pi Zero 3W（A733，舵机 /dev/ttyS0，固化 1 Mbps）"
    echo "  4) 通用 Ubuntu（不改设备树，串口和 IMU 由你填）"
    prompt "编号" "$def"
    case "$REPLY" in
        2) BOARD=orangepi ;;
        3) BOARD=orangepi3w ;;
        4) BOARD=ubuntu ;;
        1) BOARD=radxa ;;
        *)
            case "$def" in
                2) BOARD=orangepi ;;
                3) BOARD=orangepi3w ;;
                4) BOARD=ubuntu ;;
                *) BOARD=radxa ;;
            esac
            ;;
    esac
}

choose_port() {
    echo
    echo "舵机串口。当前系统里能看到的有："
    list_nodes "/dev/ttyUSB* /dev/ttyACM* /dev/ttyAMA* /dev/ttyS*"
    if [ "$BOARD" = radxa ]; then
        prompt "舵机串口" "/dev/ttyS2"
    elif [ "$BOARD" = orangepi ] || [ "$BOARD" = orangepi3w ]; then
        echo "Orange Pi：排针 8（TX）/10（RX）是 UART0 → /dev/ttyS0。"
        if [ "$BOARD" = orangepi ]; then
            echo "Zero 2W：不要选 ttyS5；也不要加载 sun50i-h616-disable-uart0。"
        else
            echo "Zero 3W：不要用 /dev/ttyS1（蓝牙）；不要装 apb2-300m。"
        fi
        prompt "舵机串口" "/dev/ttyS0"
    else
        prompt "舵机串口" "/dev/ttyUSB0"
    fi
    BUS_PORT=$REPLY
}

choose_imu() {
    echo
    echo "机身 IMU："
    echo "  1) 和舵机共用上面这条串口（imu_to_dxl）"
    echo "  2) 单独的 I2C（LSM6DSV16X，常见地址 0x6a / 0x6b）"
    if [ "$BOARD" = orangepi ] || [ "$BOARD" = orangepi3w ] || [ "$BOARD" = radxa ]; then
        prompt "编号" "2"
    else
        prompt "编号" "1"
    fi
    if [ "$REPLY" = 2 ]; then
        IMU=i2c
        echo "I2C 总线："
        list_nodes "/dev/i2c-*"
        if [ "$BOARD" = radxa ] || [ "$BOARD" = orangepi ] || [ "$BOARD" = orangepi3w ]; then
            prompt "I2C 设备" "/dev/i2c-3"
        else
            prompt "I2C 设备" "/dev/i2c-1"
        fi
        I2C_DEV=$REPLY
        prompt "I2C 地址，0 表示 0x6a 和 0x6b 都探测" "0"
        I2C_ADDR=$REPLY
    else
        IMU=dxl
        I2C_DEV=""
        I2C_ADDR=0
    fi
}

choose_button() {
    echo
    WANT_BUTTON=0
    GPIO_CHIP=""
    GPIO_LINE=""
    if yes_no "开机前 5 秒按键进入配网热点 Microduck" y; then
        WANT_BUTTON=1
        echo "按键接在哪条 GPIO。Radxa ZERO 3W 排针 7 是 gpiochip3 的第 20 线。"
        if command -v gpiodetect >/dev/null 2>&1; then
            gpiodetect || true
        fi
        if [ "$BOARD" = radxa ]; then
            prompt "GPIO 芯片（gpiodetect 第一列）" "gpiochip3"
            GPIO_CHIP=$REPLY
            prompt "线号" "20"
            GPIO_LINE=$REPLY
        else
            # Orange Pi Zero 2W 排针 7 = PI13 = gpiochip1 line 269
            prompt "GPIO 芯片（gpiodetect 第一列）" "gpiochip1"
            GPIO_CHIP=$REPLY
            prompt "线号" "269"
            GPIO_LINE=$REPLY
        fi
    fi
    echo
    echo "Wi-Fi 网卡："
    if command -v nmcli >/dev/null 2>&1; then
        nmcli -t -f DEVICE,TYPE,STATE device status 2>/dev/null | grep ':wifi' || true
    fi
    prompt "Wi-Fi 网卡名" "wlan0"
    WLAN=$REPLY
}

write_robotd_toml() {
    if ! command -v python3 >/dev/null 2>&1; then
        warn "没有 python3，没改 $CONFIG。先安装 python3 再跑一次。"
        return 0
    fi
    if [ ! -f "$DEPLOY/robotd.toml" ]; then
        warn "本地没有 $DEPLOY/robotd.toml，不写 /etc/robot/robotd.toml"
        return 0
    fi
    mkdir -p /etc/robot
    if [ -f "$CONFIG" ]; then
        if ! yes_no "$CONFIG 已存在，用这次选择覆盖串口和 IMU" n; then
            say "保留已有的 $CONFIG"
            return 0
        fi
    fi
    say "写入 $CONFIG"
    cp "$DEPLOY/robotd.toml" "$CONFIG"
    python3 - "$CONFIG" "$BUS_PORT" "$IMU" "$I2C_DEV" "$I2C_ADDR" <<'PY'
import re, sys
path, port, imu, i2c_dev, i2c_addr = sys.argv[1:]
text = open(path, encoding="utf-8").read()
new, n = re.subn(r'(?m)^port = ".*"$', 'port = "%s"' % port, text, count=1)
if n != 1:
    sys.exit("robotd.toml 里没有 port = 这一行")
text = new
# R18 commissioning/motion 都要 Feetech；deploy/robotd.toml 默认仍是 Dynamixel。
if re.search(r'(?m)^protocol\s*=', text):
    text, n = re.subn(r'(?m)^protocol\s*=\s*".*"$', 'protocol = "feetech"', text, count=1)
    if n != 1:
        sys.exit("robotd.toml 里 protocol 行改不了")
else:
    text, n = re.subn(r'(?m)^(port = ".*"\n)', r'\1protocol = "feetech"\n', text, count=1)
    if n != 1:
        sys.exit("robotd.toml 里插不进 protocol")
cal = 'feetech_calibration = "/etc/robot/feetech-ft5/hd1910-calibration.toml"'
if not re.search(r'(?m)^feetech_calibration\s*=', text):
    text, n = re.subn(r'(?m)^(protocol = "feetech"\n)', r'\1%s\n' % cal, text, count=1)
    if n != 1:
        sys.exit("robotd.toml 里插不进 feetech_calibration")
if imu == "i2c":
    pairs = [
        ('# imu = "dxl"', 'imu = "i2c"'),
        ('# i2c = "/dev/i2c-3"', 'i2c = "%s"' % i2c_dev),
        ('# i2c_addr = 0', 'i2c_addr = %s' % i2c_addr),
        ('# imu_mount = "board"', 'imu_mount = "board"'),
    ]
    for old, repl in pairs:
        if old not in text:
            sys.exit("robotd.toml 里找不到：%s" % old)
        text = text.replace(old, repl, 1)
open(path, "w", encoding="utf-8").write(text)
PY
    chmod 644 "$CONFIG"
}

# serial-getty@ttyS0 is enabled on the Orange Pi image even after console=ttyS0
# is removed from the kernel command line. list-unit-files does not see that
# instance reliably, so the old guard skipped the mask and a reboot brought
# the login back onto the servo bus.
release_servo_tty() {
    tty=$1
    unit="serial-getty@${tty}.service"
    say "停掉并屏蔽 $unit，$tty 只留给舵机"
    systemctl disable --now "$unit" >/dev/null 2>&1 || true
    if ! systemctl mask "$unit" >/dev/null 2>&1; then
        ln -sfn /dev/null "/etc/systemd/system/$unit"
        warn "systemctl mask $unit 失败，已直接链到 /dev/null"
    fi
    for wants in \
        /etc/systemd/system/getty.target.wants \
        /lib/systemd/system/getty.target.wants \
        /usr/lib/systemd/system/getty.target.wants
    do
        rm -f "$wants/$unit"
    done
    if [ "$tty" = ttyS0 ]; then
        cat > /etc/systemd/system/microduck-free-ttys0.service <<'EOF'
[Unit]
Description=Keep /dev/ttyS0 for the Feetech bus
DefaultDependencies=no
Before=getty.target serial-getty@ttyS0.service
After=systemd-remount-fs.service

[Service]
Type=oneshot
ExecStart=/bin/ln -sfn /dev/null /etc/systemd/system/serial-getty@ttyS0.service
RemainAfterExit=yes

[Install]
WantedBy=sysinit.target
EOF
        systemctl daemon-reload >/dev/null 2>&1 || true
        systemctl enable microduck-free-ttys0.service >/dev/null 2>&1 \
            || warn "没能 enable microduck-free-ttys0"
    fi
    systemctl daemon-reload >/dev/null 2>&1 || true
    systemctl stop "$unit" >/dev/null 2>&1 || true
}

free_motor_port() {
    release_servo_tty "$(basename "$BUS_PORT")"
    if [ -f /boot/armbianEnv.txt ] && grep -Eq '^console=(both|serial)$' /boot/armbianEnv.txt; then
        say "内核控制台改到显示器，不再占用舵机串口"
        sed -i 's/^console=both$/console=display/' /boot/armbianEnv.txt
        sed -i 's/^console=serial$/console=display/' /boot/armbianEnv.txt
        NEED_REBOOT=1
    fi
    if [ -f /boot/orangepiEnv.txt ]; then
        if grep -Eq '^console=(both|serial)$' /boot/orangepiEnv.txt; then
            say "orangepiEnv：console=display，不再把 UART0 当调试口"
            sed -i 's/^console=both$/console=display/' /boot/orangepiEnv.txt
            sed -i 's/^console=serial$/console=display/' /boot/orangepiEnv.txt
            NEED_REBOOT=1
        elif ! grep -Eq '^console=' /boot/orangepiEnv.txt; then
            echo 'console=display' >> /boot/orangepiEnv.txt
            NEED_REBOOT=1
        fi
    fi
}

armbian_word() {
    # $1 word to ensure on the overlays= line
    env=/boot/armbianEnv.txt
    if ! grep -Eq '^overlays=' "$env"; then
        echo "overlays=$1" >> "$env"
    elif ! grep -E '^overlays=' "$env" | grep -qw "$1"; then
        sed -i "s/^overlays=\(.*\)\$/overlays=\1 $1/" "$env"
    fi
    NEED_REBOOT=1
}

radxa_overlays() {
    env=/boot/armbianEnv.txt
    if [ ! -f "$env" ]; then
        warn "没有 $env，跳过设备树。通用档不需要它；Radxa 的 Armbian 镜像才有这个文件。"
        return 0
    fi
    if ! yes_no "写入 Radxa 设备树（uart2-m0，以及本地的音频 I2C overlay）" y; then
        say "跳过设备树"
        return 0
    fi
    say "修正 overlay 前缀并启用 uart2-m0"
    if grep -Eq '^overlay_prefix=rk35xx$' "$env"; then
        sed -i 's/^overlay_prefix=rk35xx$/overlay_prefix=rk3568/' "$env"
    elif ! grep -Eq '^overlay_prefix=' "$env"; then
        echo 'overlay_prefix=rk3568' >> "$env"
    fi
    armbian_word uart2-m0

    dtbo_dir=$(find /boot -maxdepth 3 -type d -path '*/rockchip/overlay' 2>/dev/null | head -1)
    if [ -z "$dtbo_dir" ]; then
        warn "没有找到 /boot 下的 rockchip/overlay，音频设备树没放上去"
        return 0
    fi
    if ! command -v dtc >/dev/null 2>&1; then
        warn "没有 dtc，音频设备树没编译。可以稍后 apt-get install device-tree-compiler 再跑一次本脚本"
        return 0
    fi
    for name in i2c3-pihat aic3104-i2c3; do
        src="$DEPLOY/audio/${name}.dts"
        if [ ! -f "$src" ]; then
            warn "本地没有 $src"
            continue
        fi
        say "编译并安装 $name"
        dtc -@ -I dts -O dtb -o "$dtbo_dir/rk3568-${name}.dtbo" "$src"
        armbian_word "$name"
    done

    cam=radxa-zero3-rpi-camera-v2
    if [ -f "$dtbo_dir/${cam}.dtbo" ] && yes_no "启用头部摄像头 overlay（$cam）" y; then
        cp "$dtbo_dir/${cam}.dtbo" "$dtbo_dir/rk3568-${cam}.dtbo"
        armbian_word "$cam"
    fi
    install_aic3104_mixer
}

install_aic3104_mixer() {
    src="$DEPLOY/audio/aic3104-init.sh"
    if [ ! -f "$src" ]; then
        warn "没有 $src，跳过 mixer 开机脚本"
        return 0
    fi
    say "安装 aic3104-init（开机打开喇叭通路）"
    install -m 755 "$src" /usr/local/bin/aic3104-init.sh
    cat > /etc/systemd/system/aic3104-init.service <<'UNIT'
[Unit]
Description=TLV320AIC3104 mixer init
After=systemd-modules-load.service sound.target
Before=robotd.service

[Service]
Type=oneshot
ExecStart=/usr/local/bin/aic3104-init.sh
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
UNIT
    systemctl daemon-reload || true
    systemctl enable aic3104-init.service >/dev/null 2>&1 || true
}

orangepi_user_overlay_word() {
    env=/boot/orangepiEnv.txt
    if [ ! -f "$env" ]; then
        warn "没有 $env，跳过 user_overlays=$1"
        return 0
    fi
    if ! grep -Eq '^user_overlays=' "$env"; then
        echo "user_overlays=$1" >> "$env"
    elif ! grep -E '^user_overlays=' "$env" | grep -qw "$1"; then
        sed -i "s/^user_overlays=\(.*\)\$/user_overlays=\1 $1/" "$env"
    fi
    NEED_REBOOT=1
}

orangepi_official_overlay() {
    env=/boot/orangepiEnv.txt
    word=$1
    if [ ! -f "$env" ]; then
        warn "没有 $env，跳过 overlays=$word"
        return 0
    fi
    if ! grep -Eq '^overlays=' "$env"; then
        echo "overlays=$word" >> "$env"
    elif ! grep -E '^overlays=' "$env" | grep -qw "$word"; then
        sed -i "s/^overlays=\(.*\)\$/overlays=\1 $word/" "$env"
    fi
    NEED_REBOOT=1
}

orangepi_quiet_uboot_autoboot() {
    # U-Boot still listens on UART0 (pins 8/10). Feetech status packets look like
    # "any key" and abort autoboot — kernel console=display never runs.
    env=/boot/orangepiEnv.txt
    if [ -f "$env" ]; then
        if grep -Eq '^bootdelay=' "$env"; then
            sed -i 's/^bootdelay=.*/bootdelay=0/' "$env"
        else
            echo 'bootdelay=0' >> "$env"
        fi
        NEED_REBOOT=1
        say "orangepiEnv：bootdelay=0，避免舵机回包打断 U-Boot"
    fi
    if [ -f /boot/boot.cmd ] && ! grep -q 'setenv bootdelay 0' /boot/boot.cmd; then
        [ -f /boot/boot.cmd.bak-r18 ] || cp /boot/boot.cmd /boot/boot.cmd.bak-r18
        say "boot.cmd 开头强制 bootdelay=0"
        tmp=$(mktemp)
        printf '%s\n' 'setenv bootdelay 0' | cat - /boot/boot.cmd > "$tmp"
        mv "$tmp" /boot/boot.cmd
        if command -v mkimage >/dev/null 2>&1; then
            mkimage -C none -A arm64 -T script -d /boot/boot.cmd /boot/boot.scr >/dev/null \
                || warn "mkimage 写 boot.scr 失败"
        fi
    fi
}

orangepi_strip_uart0_console() {
    orangepi_quiet_uboot_autoboot
    if [ ! -f /boot/boot.cmd ]; then
        warn "没有 /boot/boot.cmd，无法从内核参数里去掉 ttyS0"
        return 0
    fi
    if grep -q 'console=ttyS0,115200 console=tty1' /boot/boot.cmd; then
        say "从 boot.cmd 的 display 分支去掉 console=ttyS0（保留 tty1 / ttyGS0）"
        [ -f /boot/boot.cmd.bak-r18 ] || cp /boot/boot.cmd /boot/boot.cmd.bak-r18
        if [ -f /boot/boot.scr ] && [ ! -f /boot/boot.scr.bak-r18 ]; then
            cp /boot/boot.scr /boot/boot.scr.bak-r18
        fi
        sed -i 's/setenv consoleargs "console=ttyS0,115200 console=tty1"/setenv consoleargs "console=tty1"/' /boot/boot.cmd
        if ! command -v mkimage >/dev/null 2>&1; then
            say "安装 u-boot-tools（mkimage）以重写 boot.scr"
            apt-get update -qq || true
            apt-get install -y -qq u-boot-tools || warn "没能安装 u-boot-tools"
        fi
        if command -v mkimage >/dev/null 2>&1; then
            mkimage -C none -A arm64 -T script -d /boot/boot.cmd /boot/boot.scr >/dev/null \
                || warn "mkimage 写 boot.scr 失败"
            NEED_REBOOT=1
        else
            warn "没有 mkimage，boot.cmd 已改但 boot.scr 未更新"
        fi
    fi
    if [ -f /boot/orangepiEnv.txt ]; then
        if grep -Eq '^extraargs=.*console=ttyS0' /boot/orangepiEnv.txt; then
            say "从 orangepiEnv extraargs 去掉 console=ttyS0"
            sed -i 's/ *console=ttyS0[^ ]*//g' /boot/orangepiEnv.txt
            NEED_REBOOT=1
        fi
        if ! grep -Eq '^extraargs=.*console=ttyGS0' /boot/orangepiEnv.txt; then
            if grep -Eq '^extraargs=' /boot/orangepiEnv.txt; then
                sed -i 's/^extraargs=\(.*\)$/extraargs=\1 console=ttyGS0,115200/' /boot/orangepiEnv.txt
            else
                echo 'extraargs=console=ttyGS0,115200' >> /boot/orangepiEnv.txt
            fi
            NEED_REBOOT=1
        fi
        # boot.cmd defaults earlycon=on, which puts earlyprintk on UART0
        # (0x02500000), the same wires as the Feetech bus. An IMU that drives
        # the line at power-on stalls that console: no SSH, and robotd never
        # reaches the greet. orangepiEnv is imported after the default.
        if ! grep -qx 'earlycon=off' /boot/orangepiEnv.txt; then
            if grep -q '^earlycon=' /boot/orangepiEnv.txt; then
                sed -i 's/^earlycon=.*/earlycon=off/' /boot/orangepiEnv.txt
            else
                echo 'earlycon=off' >> /boot/orangepiEnv.txt
            fi
            say "关闭 earlycon，启动日志不再打进舵机串口"
            NEED_REBOOT=1
        fi
    fi
}

orangepi_compile_user_overlay() {
    src=$1
    name=$2
    if [ ! -f "$src" ]; then
        warn "本地没有 $src"
        return 0
    fi
    if ! command -v dtc >/dev/null 2>&1; then
        say "安装 device-tree-compiler"
        apt-get update -qq || true
        apt-get install -y -qq device-tree-compiler || {
            warn "没有 dtc，跳过 $name"
            return 0
        }
    fi
    mkdir -p /boot/overlay-user
    say "编译并安装 user overlay $name"
    if ! dtc -@ -I dts -O dtb -o "/boot/overlay-user/${name}.dtbo" "$src"; then
        warn "dtc 编译 $name 失败"
        return 0
    fi
    cp "$src" "/boot/overlay-user/${name}.dts"
    orangepi_user_overlay_word "$name"
}

orangepi_overlays() {
    env=/boot/orangepiEnv.txt
    if [ ! -f "$env" ]; then
        warn "没有 $env，这不像 Orange Pi 官方镜像；跳过 UART/音频设备树"
        return 0
    fi
    if ! yes_no "写入 Orange Pi 设备树（UART0 去控制台、apb2-300m、aic3104 音频）" y; then
        say "跳过设备树"
        return 0
    fi
    orangepi_strip_uart0_console
    if grep -E '^(overlays|user_overlays)=' "$env" | grep -qw 'sun50i-h616-disable-uart0'; then
        say "从 overlays 去掉 sun50i-h616-disable-uart0（舵机口需要 UART0）"
        sed -i 's/ *sun50i-h616-disable-uart0//g' "$env"
        NEED_REBOOT=1
    fi
    orangepi_compile_user_overlay \
        "$DEPLOY/overlays/orangepi-h616-apb2-300m.dts" apb2-300m
    orangepi_compile_user_overlay \
        "$DEPLOY/audio/orangepi-h616-aic3104.dts" aic3104-h616
    if ! command -v aplay >/dev/null 2>&1; then
        say "安装 alsa-utils（aplay/amixer）"
        apt-get update -qq || true
        apt-get install -y -qq alsa-utils || warn "alsa-utils 没装上"
    fi
    install_aic3104_mixer
}

orangepi_a733_uart1m() {
    release_servo_tty ttyS0
    install_aic3104_mixer
    env=/boot/orangepiEnv.txt
    if [ -f "$env" ]; then
        # Header I2C is TWI0. Do not enable i2c1: pins 38/40 are the I2S data pair.
        orangepi_official_overlay i2c0
        orangepi_compile_user_overlay \
            "$DEPLOY/overlays/orangepi-a733-aic3104.dts" aic3104
    fi
    if [ ! -f "$env" ]; then
        warn "没有 $env，跳过 Zero 3W UART 设置"
        return 0
    fi
    if ! yes_no "写入 Orange Pi Zero 3W UART（去控制台、开机固化 1 Mbps）" y; then
        say "跳过 UART 时钟"
        return 0
    fi
    orangepi_strip_uart0_console
    if grep -E '^(overlays|user_overlays)=' "$env" | grep -qw 'apb2-300m'; then
        say "从 user_overlays 去掉 apb2-300m（那是 H618 的，A733 无效）"
        sed -i 's/ *apb2-300m//g' "$env"
        NEED_REBOOT=1
    fi
    if ! command -v setserial >/dev/null 2>&1; then
        say "安装 setserial（uart-ng 必须靠 baud_base=6000000 才能同时分出 1 Mbps 和 1.5 Mbps）"
        apt-get update -qq || true
        apt-get install -y -qq setserial || warn "没能安装 setserial"
    fi
    orangepi_compile_user_overlay \
        "$DEPLOY/overlays/orangepi-a733-uart0-160m.dts" uart0-160m
    src="$DEPLOY/orangepi-a733-apb-uart-160m.sh"
    unit="$DEPLOY/orangepi-a733-apb-uart-160m.service"
    if [ ! -f "$src" ] || [ ! -f "$unit" ]; then
        warn "本地没有 A733 UART 160 MHz 脚本，跳过开机写 CCU"
        return 0
    fi
    say "安装开机写 CCU apb-uart=96 MHz（舵机 1 Mbps 与蓝牙 1.5 Mbps 同时精确）"
    install -m 755 "$src" /usr/local/sbin/orangepi-a733-apb-uart-160m.sh
    install -m 644 "$unit" /etc/systemd/system/orangepi-a733-apb-uart-160m.service
    preload_line=""
    if [ -f "$DEPLOY/a733-uart96-preload.c" ]; then
        mkdir -p /usr/local/lib
        if gcc -shared -fPIC -O2 -o /usr/local/lib/liba733-uart96.so "$DEPLOY/a733-uart96-preload.c" -ldl; then
            preload_line="Environment=LD_PRELOAD=/usr/local/lib/liba733-uart96.so"
        else
            warn "没能编译 96 MHz 兼容库。现有 robotd 仍会把时钟写回 160 MHz，蓝牙控制器会消失"
        fi
    fi
    mkdir -p /etc/systemd/system/robotd.service.d
    cat > /etc/systemd/system/robotd.service.d/20-a733-uart1m.conf <<EOF
[Unit]
After=orangepi-a733-apb-uart-160m.service
Wants=orangepi-a733-apb-uart-160m.service

[Service]
# 单元文件里 ProtectKernelTunables=yes 会把 /sys 做成只读，CCU 写不进去。
ProtectKernelTunables=no
# 已发布的 robotd 仍写 160 MHz / baud_base 10 MHz。兼容库把它改成 96 MHz / 6 MHz。
${preload_line}
# serialport 设波特率可能把 baud_base 改回 1.5M；开机先 setserial，与手动修复同一顺序。
ExecStartPre=-/bin/sh -c 'command -v setserial >/dev/null && [ -c /dev/ttyS0 ] && setserial /dev/ttyS0 baud_base 6000000'
EOF
    systemctl daemon-reload || true
    systemctl enable orangepi-a733-apb-uart-160m.service >/dev/null 2>&1 || \
        warn "没能 enable orangepi-a733-apb-uart-160m"
    if /usr/local/sbin/orangepi-a733-apb-uart-160m.sh; then
        say "当前会话已把 apb-uart 写到 96 MHz"
    else
        warn "当场写 CCU 失败，重启后由服务再试"
    fi
}

install_binaries() {
    src=""
    for dir in \
        "$ROOT/target/aarch64-unknown-linux-gnu/release" \
        "$ROOT/target/release"
    do
        # -f 不是 -x：zip 解压在 /tmp 时分区常是 noexec，robotd 在但 -x 为假，会跳过拷贝。
        if [ -f "$dir/robotd" ]; then
            src=$dir
            break
        fi
    done
    mkdir -p "$BIN_DST"
    if [ -z "$src" ]; then
        echo "这份目录里没有 robotd（应在 $ROOT/target/aarch64-unknown-linux-gnu/release/）。" >&2
        echo "服务文件装上也会 203/EXEC。请确认 zip 解压完整后再跑本脚本。" >&2
        exit 1
    fi
    say "从 $src 安装程序到 $BIN_DST"
    for name in robotd configd btd mediad padd netpadd tofd updaterd robotctl sounds pet-detect pet-features; do
        if [ -f "$src/$name" ]; then
            install -m 755 "$src/$name" "$BIN_DST/$name"
            BINS_INSTALLED=1
        fi
    done
    if [ ! -f "$BIN_DST/robotd" ]; then
        echo "没能把 robotd 装到 $BIN_DST" >&2
        exit 1
    fi
}

install_cli_path() {
    # robotctl lives under /opt/.../bin; operators type `robotctl` after pairing docs.
    mkdir -p /usr/local/bin
    for name in robotctl robotd; do
        if [ -x "$BIN_DST/$name" ]; then
            ln -sfn "$BIN_DST/$name" "/usr/local/bin/$name"
            say "命令链接 /usr/local/bin/$name → $BIN_DST/$name"
        fi
    done
}

install_sysusers() {
    if ! getent group robot >/dev/null 2>&1; then
        say "建立 robot 组"
        groupadd --system robot || true
    fi
    for conf in \
        "updater/systemd/sysusers.d/robot.conf" \
        "btd/systemd/sysusers.d/btd.conf" \
        "mediad/systemd/sysusers.d/mediad.conf" \
        "padd/systemd/sysusers.d/padd.conf" \
        "netpadd/systemd/sysusers.d/netpadd.conf" \
        "tof/systemd/sysusers.d/tofd.conf"
    do
        src="$ROOT/$conf"
        if [ ! -f "$src" ]; then
            continue
        fi
        dest="/usr/lib/sysusers.d/$(basename "$conf")"
        say "安装 sysusers $(basename "$conf")"
        install -m 644 "$src" "$dest"
    done
    if command -v systemd-sysusers >/dev/null 2>&1; then
        systemd-sysusers || warn "systemd-sysusers 未完全成功"
    else
        warn "没有 systemd-sysusers；padd/btd 等用户可能缺失"
    fi
}

remove_r17_startup_gates() {
    # Console R17 wrapped padd / gamesir-xboxd in startup_gate.py --timeout 60
    # with RestartPreventExitStatus=78. If robotd's four-step check missed that
    # window, padd stayed failed forever (手柄开机连不上的主因之一).
    # R18 padd.service already retries the socket with Restart=always.
    removed=0
    for dropin in \
        /etc/systemd/system/padd.service.d/zzzz-r17-0151.conf \
        /etc/systemd/system/gamesir-xboxd.service.d/zzzz-r17-ready.conf
    do
        if [ -e "$dropin" ]; then
            rm -f "$dropin"
            say "删除 R17 启动门控 $dropin"
            removed=1
        fi
    done
    for dir in \
        /etc/systemd/system/padd.service.d \
        /etc/systemd/system/gamesir-xboxd.service.d
    do
        if [ -d "$dir" ] && [ -z "$(ls -A "$dir" 2>/dev/null || true)" ]; then
            rmdir "$dir" 2>/dev/null || true
        fi
    done
    if [ "$removed" != 1 ]; then
        return 0
    fi
    systemctl daemon-reload || true
    for unit in padd.service gamesir-xboxd.service; do
        systemctl reset-failed "$unit" 2>/dev/null || true
        if systemctl is-enabled "$unit" >/dev/null 2>&1; then
            systemctl restart "$unit" 2>/dev/null || systemctl start "$unit" 2>/dev/null || \
                warn "$unit 卸掉门控后未能立即拉起"
        fi
    done
}

install_gamesir_bridge() {
    # padd ignores the raw GameSir-Nova 2 Lite node; it drives the uinput Xbox clone.
    bridge_bin=""
    for candidate in \
        "$ROOT/gamepad-r7/gamesir-xboxd" \
        "$ROOT/packaging/gamepad-r7/gamesir-xboxd"
    do
        if [ -f "$candidate" ]; then
            bridge_bin=$candidate
            break
        fi
    done
    unit_src=""
    for candidate in \
        "$ROOT/gamepad-r7/gamesir-xboxd.service" \
        "$ROOT/packaging/gamepad-r7/gamesir-xboxd.service"
    do
        if [ -f "$candidate" ]; then
            unit_src=$candidate
            break
        fi
    done
    rules_src=""
    for candidate in \
        "$ROOT/gamepad-r7/70-gamesir-xbox-bridge.rules" \
        "$ROOT/packaging/gamepad-r7/70-gamesir-xbox-bridge.rules"
    do
        if [ -f "$candidate" ]; then
            rules_src=$candidate
            break
        fi
    done
    if [ -z "$bridge_bin" ] || [ -z "$unit_src" ]; then
        warn "包内没有 gamesir-xboxd，跳过 GameSir→Xbox 输入桥（盖世小鸡实体键将无法被 padd 识别）"
        return 0
    fi
    say "安装 GameSir Xbox 输入桥"
    if ! modprobe uinput 2>/dev/null; then
        warn "modprobe uinput 失败；桥接需要 uinput"
    fi
    mkdir -p /etc/modules-load.d
    echo uinput > /etc/modules-load.d/gamesir-xbox.conf
    chmod 644 /etc/modules-load.d/gamesir-xbox.conf
    ko="$DEPLOY/uinput-5.15.147-sun60iw2.ko"
    if [ -s "$ko" ] && [ "$(uname -r)" = "5.15.147-sun60iw2" ]; then
        mkdir -p "/lib/modules/$(uname -r)/kernel/drivers/input/misc"
        install -m 644 "$ko" "/lib/modules/$(uname -r)/kernel/drivers/input/misc/uinput.ko"
        depmod -a || warn "depmod 失败，开机可能找不到 uinput"
    fi
    if [ -f "$DEPLOY/ensure-uinput.sh" ]; then
        install -m 755 "$DEPLOY/ensure-uinput.sh" /usr/local/sbin/ensure-uinput.sh
    fi
    install -m 755 "$bridge_bin" /usr/local/sbin/gamesir-xboxd
    if [ -f "$ROOT/gamepad-r7/gamesir-xbox-status" ]; then
        install -m 755 "$ROOT/gamepad-r7/gamesir-xbox-status" /usr/local/sbin/gamesir-xbox-status
    elif [ -f "$ROOT/packaging/gamepad-r7/gamesir-xbox-status" ]; then
        install -m 755 "$ROOT/packaging/gamepad-r7/gamesir-xbox-status" /usr/local/sbin/gamesir-xbox-status
    fi
    install -m 644 "$unit_src" /etc/systemd/system/gamesir-xboxd.service
    if [ -f "$DEPLOY/gamesir-xboxd-uinput.conf" ]; then
        mkdir -p /etc/systemd/system/gamesir-xboxd.service.d
        install -m 644 "$DEPLOY/gamesir-xboxd-uinput.conf" \
            /etc/systemd/system/gamesir-xboxd.service.d/uinput.conf
    fi
    if [ -n "$rules_src" ]; then
        install -m 644 "$rules_src" /etc/udev/rules.d/70-gamesir-xbox-bridge.rules
        udevadm control --reload-rules 2>/dev/null || true
        udevadm trigger --subsystem-match=input --action=change 2>/dev/null || true
    fi
    systemctl daemon-reload || true
    systemctl enable gamesir-xboxd.service >/dev/null 2>&1 || warn "没能 enable gamesir-xboxd"
    systemctl restart gamesir-xboxd.service 2>/dev/null || systemctl start gamesir-xboxd.service 2>/dev/null || \
        warn "gamesir-xboxd 未能立即启动（可在手柄连上后再 systemctl start）"
}

# bluetoothd has no controller until hci0 exists. aic-bluetooth.service opens
# the UART only after the AIC8800 BT core is powered. Restarting
# bluetooth.service while the kernel still holds hci0 leaves
# "No default controller available" until a full reboot, so this only starts
# the units and then uses `bluetoothctl power on`.
install_aic_bluetooth_boot() {
    if [ ! -x /usr/bin/hciattach_opi ] && [ ! -x /usr/bin/hciattach_opi.real ]; then
        warn "没有 hciattach_opi，跳过开机挂蓝牙"
        return 0
    fi
    if [ ! -e /usr/bin/hciattach_opi.real ]; then
        if ! dpkg-divert --local --rename --divert /usr/bin/hciattach_opi.real --add /usr/bin/hciattach_opi; then
            mv /usr/bin/hciattach_opi /usr/bin/hciattach_opi.real || {
                warn "没法挪开原来的 hciattach_opi"
                return 0
            }
        fi
    fi
    if [ ! -f "$DEPLOY/aic-bluetooth-attach.sh" ] || [ ! -f "$DEPLOY/aic-bluetooth.service" ] || [ ! -f "$DEPLOY/hciattach_opi-defer-aic.sh" ]; then
        warn "本地没有 deploy/aic-bluetooth*，跳过开机挂蓝牙"
        return 0
    fi
    install -m 755 "$DEPLOY/hciattach_opi-defer-aic.sh" /usr/bin/hciattach_opi
    install -m 755 "$DEPLOY/aic-bluetooth-attach.sh" /usr/local/sbin/aic-bluetooth-attach.sh
    install -m 644 "$DEPLOY/aic-bluetooth.service" /etc/systemd/system/aic-bluetooth.service
    systemctl daemon-reload || true
    systemctl enable aic-bluetooth.service >/dev/null 2>&1 || warn "没能 enable aic-bluetooth"
    say "蓝牙改为等控制器上电后再挂 ttyS1"
}

ensure_bluetooth_controller() {
    if ! command -v bluetoothctl >/dev/null 2>&1; then
        warn "没有 bluetoothctl，跳过蓝牙控制器"
        return 0
    fi
    install_aic_bluetooth_boot
    if systemctl list-unit-files --no-legend aic-bluetooth.service 2>/dev/null | grep -q '^aic-bluetooth.service'; then
        systemctl start aic-bluetooth.service >/dev/null 2>&1 || true
    fi
    if ! systemctl is-active --quiet bluetooth.service 2>/dev/null; then
        systemctl start bluetooth.service >/dev/null 2>&1 || warn "bluetooth.service 没能启动"
    fi
    if [ ! -e /sys/class/bluetooth/hci0 ]; then
        say "等待 hci0（无线电常在开机约 73 秒后出现，最多再等 90 秒）"
        i=0
        while [ "$i" -lt 90 ]; do
            if [ -e /sys/class/bluetooth/hci0 ]; then
                break
            fi
            i=$((i + 1))
            sleep 1
        done
    fi
    if [ ! -e /sys/class/bluetooth/hci0 ]; then
        warn "90 秒内没有 hci0。不要 systemctl restart bluetooth。整机重启后再 bluetoothctl power on。"
        NEED_REBOOT=1
        return 0
    fi
    show=$(bluetoothctl show 2>&1 || true)
    case "$show" in
        *"No default controller"*)
            warn "内核已有 hci0，但 bluetoothd 没有控制器。不要 systemctl restart bluetooth，整机重启才能清掉。"
            NEED_REBOOT=1
            return 0
            ;;
    esac
    if printf '%s\n' "$show" | grep -q 'Powered: yes'; then
        say "蓝牙控制器已打开"
        return 0
    fi
    if bluetoothctl power on >/dev/null 2>&1; then
        say "蓝牙控制器已 power on"
        return 0
    fi
    warn "bluetoothctl power on 失败。若仍是 No default controller available，整机重启，不要重启 bluetooth 服务。"
    NEED_REBOOT=1
}

# mediad links libgstwebrtc-1.0.so.0. Ubuntu/Debian do not install that library
# with the base image, so the unit crash-loops with status 127 and nothing
# listens on 8443.
install_gstreamer_runtime() {
    if ldconfig -p 2>/dev/null | grep -q 'libgstwebrtc-1.0.so.0'; then
        say "libgstwebrtc 已在"
        return 0
    fi
    say "安装 GStreamer（mediad 需要 libgstwebrtc，信令端口 8443）"
    apt-get update -qq || true
    apt-get install -y -qq \
        gstreamer1.0-tools \
        gstreamer1.0-plugins-base \
        gstreamer1.0-plugins-good \
        gstreamer1.0-plugins-bad \
        gstreamer1.0-nice \
        libnice10 \
        gstreamer1.0-plugins-ugly \
        v4l-utils \
        || warn "GStreamer 没装全，mediad 仍可能因缺 libgstwebrtc 起不来"
}

# Stock jammy GStreamer cannot run this mediad's webrtcsink, and its v4l2src
# neither sets V4L2_MODE_VIDEO nor starts the Allwinner ISP, so a session ends
# as soon as the camera is asked for UYVY. The pack is built for this board.
install_opi3w_camera() {
    pack=""
    for cand in \
        "$DEPLOY/opi3w-camera/opi3w-camera.tar.gz" \
        /tmp/opi3w-camera.tar.gz
    do
        if [ -f "$cand" ]; then
            pack=$cand
            break
        fi
    done
    if [ -z "$pack" ]; then
        warn "没有 opi3w-camera.tar.gz。8443 能听，但连接摄像头仍会马上结束会话。"
        return 0
    fi
    say "安装全志 IMX219 采集（GStreamer 1.26、ISP、NV12）"
    stage=$(mktemp -d)
    tar -C "$stage" -xzf "$pack"
    if [ ! -d "$stage/gst-1.26" ] || [ ! -f "$stage/mediad" ]; then
        warn "$pack 里没有 gst-1.26 和 mediad"
        rm -rf "$stage"
        return 0
    fi
    rm -rf /opt/gst-1.26
    mv "$stage/gst-1.26" /opt/gst-1.26
    chmod -R a+rX /opt/gst-1.26
    if [ -x "$BIN_DST/mediad" ] && [ ! -e "$BIN_DST/mediad.bak-uyvy" ]; then
        cp -a "$BIN_DST/mediad" "$BIN_DST/mediad.bak-uyvy"
    fi
    install -m 755 "$stage/mediad" "$BIN_DST/mediad"
    rm -rf "$stage"
    mkdir -p /etc/systemd/system/mediad.service.d
    cat > /etc/systemd/system/mediad.service.d/gst-1.26.conf <<'EOF'
[Service]
Environment=LD_LIBRARY_PATH=/opt/gst-1.26/lib
Environment=GST_PLUGIN_PATH=/opt/gst-1.26/lib/gstreamer-1.0
Environment=GST_PLUGIN_SYSTEM_PATH_1_0=/opt/gst-1.26/lib/gstreamer-1.0
Environment=GST_PLUGIN_SCANNER=/opt/gst-1.26/libexec/gstreamer-1.0/gst-plugin-scanner
Environment=XDG_CACHE_HOME=/tmp
EOF
    chmod 644 /etc/systemd/system/mediad.service.d/gst-1.26.conf
    systemctl daemon-reload
    say "已安装 /opt/gst-1.26 ，mediad 采集 NV12 并在出流前启动全志 ISP"
}

# PB2/PB3 are TWI0 and show up as /dev/i2c-0. tofd looks for /dev/i2c-pihat,
# then the Radxa node /dev/i2c-3, so without this name it never opens the sensor.
install_opi3w_tof_bus() {
    rule=/etc/udev/rules.d/99-robot-i2c-pihat.rules
    cat > "$rule" <<'EOF'
SUBSYSTEM=="i2c-dev", KERNELS=="fe5c0000.i2c", SYMLINK+="i2c-pihat"
SUBSYSTEM=="i2c-dev", ATTR{name}=="i2c-gpio-pihat", SYMLINK+="i2c-pihat"
SUBSYSTEM=="i2c-dev", KERNELS=="2510000.twi", SYMLINK+="i2c-pihat"
EOF
    chmod 644 "$rule"
    udevadm control --reload-rules 2>/dev/null || true
    udevadm trigger --subsystem-match=i2c-dev 2>/dev/null || true
    if [ -e /dev/i2c-pihat ]; then
        say "测距总线 /dev/i2c-pihat → $(readlink -f /dev/i2c-pihat)"
        systemctl try-restart tofd >/dev/null 2>&1 || true
    else
        warn "规则已写入，但还没有 /dev/i2c-pihat。确认 overlays=i2c0 并重启后再看。"
    fi
}

# Orange Pi Zero 3W's stock DTB already marks sensor0 (imx219) okay. The
# driver is vin_v4l2.ko + imx219.ko and nothing autoloads them, so /dev/video0
# stays missing until these modules are requested.
enable_opi3w_imx219() {
    say "开机加载 IMX219（vin_v4l2、imx219）"
    mkdir -p /etc/modules-load.d
    cat > /etc/modules-load.d/microduck-imx219.conf <<'EOF'
vin_v4l2
imx219
EOF
    chmod 644 /etc/modules-load.d/microduck-imx219.conf
    modprobe vin_v4l2 2>/dev/null || warn "现在没能加载 vin_v4l2，重启后再看 /dev/video0"
    modprobe imx219 2>/dev/null || true
    if [ -e /dev/video0 ]; then
        say "摄像头节点 /dev/video0 已出现"
    else
        warn "模块已写入开机加载，但当前还没有 /dev/video0"
    fi
}

install_pad_pairing_support() {
    # Every board: a missing controller is not fixed by restarting bluetoothd.
    ensure_bluetooth_controller
    # aic8800 (Radxa / Orange Pi Wi-Fi): a new bond fails while btd advertises.
    # Marker makes `robotctl pad pair` stop btd for the pairing window. Do not
    # force Privacy=device here — that breaks reconnect on boards that only need the pause.
    case "$BOARD" in
        orangepi|orangepi3w|radxa) ;;
        *)
            say "通用板：不写 btd 配对暂停标记（需要时可 sudo touch /var/lib/robot/weird-ble）"
            return 0
            ;;
    esac
    marker=/var/lib/robot/weird-ble
    mkdir -p /var/lib/robot
    if [ -f "$marker" ]; then
        say "已有 $marker（pad pair 会暂停 btd）"
    else
        cat > "$marker" <<'EOF'
# R18: pause btd while a gamepad bonds (aic8800).
# robotctl pad pair stops btd, power-cycles the adapter, then starts btd again.
EOF
        chmod 644 "$marker"
        say "写入 $marker，使 robotctl pad pair 配对时暂停 btd"
    fi
    # Classic pads through kernel HID, not bluetoothd userspace HID.
    bt_input=/etc/bluetooth/input.conf
    if [ -f "$bt_input" ] || mkdir -p /etc/bluetooth 2>/dev/null; then
        if [ ! -f "$bt_input" ]; then
            printf '[General]\nUserspaceHID=false\n' > "$bt_input"
            say "写入 $bt_input UserspaceHID=false"
            NEED_REBOOT=1
        elif grep -Eq '^[[:space:]]*UserspaceHID[[:space:]]*=[[:space:]]*false' "$bt_input"; then
            say "UserspaceHID 已是 false"
        else
            if grep -Eq '^[[:space:]]*#?[[:space:]]*UserspaceHID[[:space:]]*=' "$bt_input"; then
                sed -i -E 's|^[[:space:]]*#?[[:space:]]*UserspaceHID[[:space:]]*=.*|UserspaceHID=false|' "$bt_input"
            elif grep -q '^\[General\]' "$bt_input"; then
                sed -i '/^\[General\]/a UserspaceHID=false' "$bt_input"
            else
                printf '\n[General]\nUserspaceHID=false\n' >> "$bt_input"
            fi
            say "设置 UserspaceHID=false（经典手柄走内核 HID）"
            NEED_REBOOT=1
        fi
    fi
}

install_units() {
    install_sysusers
    installed=""
    for pair in \
        "robotd/systemd/robotd.service:robotd" \
        "configd/systemd/configd.service:configd" \
        "btd/systemd/btd.service:btd" \
        "mediad/systemd/mediad.service:mediad" \
        "padd/systemd/padd.service:padd" \
        "netpadd/systemd/netpadd.service:netpadd" \
        "tof/systemd/tofd.service:tofd" \
        "updater/systemd/updaterd.service:updaterd"
    do
        rel=${pair%%:*}
        bin=${pair#*:}
        unit_src="$ROOT/$rel"
        unit_name=$(basename "$rel")
        if [ ! -f "$unit_src" ]; then
            continue
        fi
        say "安装 $unit_name"
        install -m 644 "$unit_src" "/etc/systemd/system/$unit_name"
        if [ -x "$BIN_DST/$bin" ]; then
            systemctl enable "$unit_name" >/dev/null 2>&1 || warn "没能 enable $unit_name"
            installed="$installed $unit_name"
        else
            warn "$unit_name 已放到 /etc/systemd/system，但没有 $BIN_DST/$bin，所以没有设成开机自启"
        fi
    done
    systemctl daemon-reload || true
    if [ -n "$installed" ]; then
        say "已设为开机自启:$installed"
    fi
}

install_button() {
    if [ "$WANT_BUTTON" != 1 ]; then
        say "不安装配网键"
        return 0
    fi
    if [ ! -f "$SCRIPTS/install-wifi-provision.sh" ]; then
        warn "没有 install-wifi-provision.sh"
        return 0
    fi
    cat > /etc/wifi-provision.env <<EOF
WIFI_PROVISION_GPIO_CHIP=$GPIO_CHIP
WIFI_PROVISION_GPIO_LINE=$GPIO_LINE
WIFI_PROVISION_WLAN=$WLAN
EOF
    chmod 644 /etc/wifi-provision.env
    sh "$SCRIPTS/install-wifi-provision.sh" || warn "配网键安装没有完成"
}

ort_ldconfig() {
    if command -v ldconfig >/dev/null 2>&1; then
        ldconfig
    elif [ -x /usr/sbin/ldconfig ]; then
        /usr/sbin/ldconfig
    else
        warn "没有 ldconfig；已写 ORT_DYLIB_PATH 给 robotd"
    fi
}

ort_robotd_dropin() {
    so="${ONNX_LIB_DIR}/libonnxruntime.so.${ONNX_VERSION}"
    if [ ! -e "$so" ]; then
        so="${ONNX_LIB_DIR}/libonnxruntime.so"
    fi
    if [ ! -e "$so" ]; then
        return 0
    fi
    mkdir -p /etc/systemd/system/robotd.service.d
    cat > /etc/systemd/system/robotd.service.d/10-onnxruntime.conf <<EOF
[Service]
Environment=ORT_DYLIB_PATH=$so
EOF
    systemctl daemon-reload || true
}

install_onnxruntime_from_dir() {
    src=$1
    found=$(find "$src" -name 'libonnxruntime.so*' -type f | head -1)
    if [ -z "$found" ]; then
        return 1
    fi
    mkdir -p "$ONNX_LIB_DIR"
    install -m 0644 "$found" "${ONNX_LIB_DIR}/$(basename "$found")"
    ln -sfn "$(basename "$found")" "${ONNX_LIB_DIR}/libonnxruntime.so"
    shared=$(find "$src" -name 'libonnxruntime_providers_shared.so*' -type f | head -1)
    if [ -n "$shared" ]; then
        install -m 0644 "$shared" "${ONNX_LIB_DIR}/$(basename "$shared")"
        case "$(basename "$shared")" in
            libonnxruntime_providers_shared.so) ;;
            *) ln -sfn "$(basename "$shared")" "${ONNX_LIB_DIR}/libonnxruntime_providers_shared.so" ;;
        esac
    fi
    ort_ldconfig
    ort_robotd_dropin
    ORT_INSTALLED=1
    say "已安装 ONNX Runtime → ${ONNX_LIB_DIR}/$(basename "$found")"
    return 0
}

install_onnxruntime() {
    # robotd loads policies via ort. Without libonnxruntime, custom_only boards
    # silently disable policy after walk validation fails.
    existing=""
    if [ -e "${ONNX_LIB_DIR}/libonnxruntime.so" ]; then
        resolved=$(readlink -f "${ONNX_LIB_DIR}/libonnxruntime.so" 2>/dev/null || true)
        case "$resolved" in
            */libonnxruntime.so.*) existing=${resolved##*/libonnxruntime.so.} ;;
            *) existing=unknown ;;
        esac
    fi
    if [ "$existing" = "$ONNX_VERSION" ]; then
        say "ONNX Runtime ${ONNX_VERSION} 已在 ${ONNX_LIB_DIR}"
        ort_robotd_dropin
        ORT_INSTALLED=1
        return 0
    fi
    if [ -n "$existing" ]; then
        say "替换 ONNX Runtime ${existing} → ${ONNX_VERSION}"
    else
        say "安装 ONNX Runtime ${ONNX_VERSION}（策略推理需要）"
    fi

    for dir in \
        "$ROOT/packaging/onnxruntime" \
        "$ROOT/onnxruntime" \
        "$ROOT/vendor/onnxruntime-linux-aarch64-${ONNX_VERSION}"
    do
        if [ -d "$dir" ] && install_onnxruntime_from_dir "$dir"; then
            return 0
        fi
    done

    for tgz in \
        "$ROOT/vendor/onnxruntime-linux-aarch64-${ONNX_VERSION}.tgz" \
        "$ROOT/onnxruntime-linux-aarch64-${ONNX_VERSION}.tgz" \
        "/tmp/onnxruntime-linux-aarch64-${ONNX_VERSION}.tgz"
    do
        if [ -f "$tgz" ]; then
            tmp=$(mktemp -d)
            if tar -xzf "$tgz" -C "$tmp" && install_onnxruntime_from_dir "$tmp"; then
                rm -rf "$tmp"
                return 0
            fi
            rm -rf "$tmp"
        fi
    done

    if ! command -v curl >/dev/null 2>&1 && ! command -v wget >/dev/null 2>&1; then
        warn "没有 curl/wget，无法下载 ONNX Runtime。把 aarch64 ${ONNX_VERSION} 的 .tgz 放到 $ROOT/vendor/ 后再跑一次。"
        return 0
    fi
    url="https://github.com/microsoft/onnxruntime/releases/download/v${ONNX_VERSION}/onnxruntime-linux-aarch64-${ONNX_VERSION}.tgz"
    tmp=$(mktemp -d)
    say "下载 $url"
    dl_ok=0
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL -o "${tmp}/ort.tgz" "$url" && dl_ok=1
    else
        wget -q -O "${tmp}/ort.tgz" "$url" && dl_ok=1
    fi
    if [ "$dl_ok" != 1 ]; then
        rm -rf "$tmp"
        warn "下载 ONNX Runtime 失败（常见于访问不了 GitHub）。"
        warn "在电脑上下载后 scp 到 /tmp/onnxruntime-linux-aarch64-${ONNX_VERSION}.tgz，再执行本安装。"
        return 0
    fi
    if tar -xzf "${tmp}/ort.tgz" -C "$tmp" && install_onnxruntime_from_dir "$tmp"; then
        rm -rf "$tmp"
        return 0
    fi
    rm -rf "$tmp"
    warn "ONNX Runtime 解压/安装失败"
}

apply_policy_paths_if_models_present() {
    walk=/opt/robot/feetech-ft5-r5/models/1cbf8730eadd75a5704332c9f3c10f60/policy.onnx
    if [ ! -f "$walk" ]; then
        say "未发现 $walk — 策略路径不改。装好模型后可对照 config/robotd-selftrained.toml"
        return 0
    fi
    if [ ! -f "$CONFIG" ]; then
        return 0
    fi
    if ! yes_no "已有 HD1910 模型目录，把 /etc/robot/robotd.toml 的 [policy] 指过去并 enabled=true" y; then
        return 0
    fi
    say "按自训练合同写入 [policy] 路径"
    python3 - "$CONFIG" <<'PY' || warn "改 [policy] 失败，请手工对照 config/robotd-selftrained.toml"
from pathlib import Path
import re, sys
path = Path(sys.argv[1])
text = path.read_text(encoding="utf-8")
pairs = {
    "custom_only": "true",
    "enabled": "true",
    "mode": '"walk"',
    "walk": '"/opt/robot/feetech-ft5-r5/models/1cbf8730eadd75a5704332c9f3c10f60/policy.onnx"',
    "sitstand": '"/opt/robot/feetech-ft5-r5/models/1c94934c6421ec72ed48079cea749668/policy.onnx"',
    "stand": '"none"',
    "ground_pick": '"/opt/robot/feetech-ft5-r5/models/b14e3a8b56ddbb8d2d831e727774a168/policy.onnx"',
    "kick_left": '"/opt/robot/feetech-ft5-r5/models/ee0376c927044cdece056ba1d3e6eac7/policy.onnx"',
    "kick_right": (
        '"/opt/robot/feetech-ft5-r5/models/67ad09d82f4865d222a7ae06f250cf9f/policy.onnx"'
        if Path("/opt/robot/feetech-ft5-r5/models/67ad09d82f4865d222a7ae06f250cf9f/policy.onnx").is_file()
        else '"none"'
    ),
    "roulade": '"/opt/robot/feetech-ft5-r5/models/59e15d7b04d0c40e9b11b8a70bdecae6/policy.onnx"',
}
for key, value in pairs.items():
    pat = re.compile(r"(?m)^(\s*)" + re.escape(key) + r"\s*=\s*.*$")
    if pat.search(text):
        text = pat.sub(r"\1%s = %s" % (key, value), text, count=1)
    elif re.search(r"(?m)^\[policy\]", text):
        text = re.sub(r"(?m)^\[policy\]\s*$", "[policy]\n%s = %s" % (key, value), text, count=1)
path.write_text(text, encoding="utf-8")
print("policy paths updated")
PY
}

# HD1910 ships with the voice call and the trigger sounds on. The commented
# defaults in deploy/robotd.toml leave [bobo] off and never render the bank,
# so R3 says "语音对话没开" and LT/RT stay silent.
apply_r18_voice() {
    if [ ! -f "$CONFIG" ]; then
        return 0
    fi
    say "写入语音对话和 LT/RT 叫声"
    python3 - "$CONFIG" <<'PY' || warn "语音配置没写上，请手工打开 [bobo] enabled"
from pathlib import Path
import re, sys
path = Path(sys.argv[1])
text = path.read_text(encoding="utf-8")

def set_key(text, section, key, value):
    mark = re.search(r'(?m)^\[%s\]\s*$' % re.escape(section), text)
    if not mark:
        sys.exit("robotd.toml 里没有 [%s]" % section)
    start = mark.end()
    nxt = re.search(r'(?m)^\[(?!\[)', text[start:])
    end = start + nxt.start() if nxt else len(text)
    body = text[start:end]
    live = re.compile(r'(?m)^(\s*)' + re.escape(key) + r'\s*=\s*.*$')
    commented = re.compile(r'(?m)^(\s*)#\s*' + re.escape(key) + r'\s*=\s*.*$')
    line = r'\1%s = %s' % (key, value)
    if live.search(body):
        body = live.sub(line, body, count=1)
    elif commented.search(body):
        body = commented.sub(line, body, count=1)
    else:
        body = '\n%s = %s' % (key, value) + body
    return text[:start] + body + text[end:]

text = set_key(text, "bobo", "enabled", "true")
text = set_key(text, "bobo", "url", '"http://music.ota.bobomaker.com/xiaozhi/ota/"')
text = set_key(text, "audio", "enabled", "true")
text = set_key(text, "audio", "device", '"plughw:aic3104"')
text = set_key(text, "audio", "capture_pcm", '"duckmix_cap"')
text = set_key(text, "audio", "bank", '"/var/lib/robot/sounds"')
if not re.search(r'(?m)^feetech_calibration\s*=', text):
    text, n = re.subn(
        r'(?m)^(protocol = "feetech"\n)',
        '\\1feetech_calibration = "/etc/robot/feetech-ft5/hd1910-calibration.toml"\n',
        text,
        count=1,
    )
    if n != 1:
        sys.exit("robotd.toml 里插不进 feetech_calibration")
path.write_text(text, encoding="utf-8")
print("voice config updated")
PY
}

ensure_voice_bank() {
    sounds="$BIN_DST/sounds"
    if [ ! -x "$sounds" ]; then
        warn "没有 $sounds，LT/RT 叫声库没生成"
        return 0
    fi
    say "生成叫声库 /var/lib/robot/sounds"
    "$sounds" ensure-bank || warn "叫声库没有生成，LT/RT 暂时没有声音"
}

echo "本地固件目录：$ROOT"
echo "除 ONNX Runtime（策略推理库）外，不从网上拉程序本体。"
choose_board
choose_port
choose_imu
choose_button

echo
echo "将要写入："
echo "  舵机串口  $BUS_PORT"
echo "  IMU       $IMU"
if [ "$IMU" = i2c ]; then
    echo "  I2C       $I2C_DEV  地址 $I2C_ADDR"
fi
if [ "$WANT_BUTTON" = 1 ]; then
    echo "  配网键    $GPIO_CHIP 线 $GPIO_LINE ，网卡 $WLAN"
else
    echo "  配网键    不装"
fi
echo "  ONNX      ${ONNX_VERSION} → ${ONNX_LIB_DIR}"
if ! yes_no "按上面这些写进系统" y; then
    echo "已取消，没有改系统。"
    exit 0
fi

write_robotd_toml
free_motor_port
case "$BOARD" in
    radxa)
        radxa_overlays
        ;;
    orangepi)
        orangepi_overlays
        ;;
    orangepi3w)
        orangepi_a733_uart1m
        ;;
    *)
        say "通用 Ubuntu：不改设备树"
        ;;
esac
install_binaries
install_cli_path
install_units
install_gstreamer_runtime
if [ "$BOARD" = orangepi3w ]; then
    enable_opi3w_imx219
    install_opi3w_camera
    install_opi3w_tof_bus
fi
if [ -x "$BIN_DST/mediad" ]; then
    systemctl restart mediad >/dev/null 2>&1 || warn "mediad 没能立即拉起，看 journalctl -u mediad"
fi
install_gamesir_bridge
remove_r17_startup_gates
install_pad_pairing_support
install_onnxruntime
apply_policy_paths_if_models_present
apply_r18_voice
ensure_voice_bank
install_button

echo
echo "配置已经落到板上："
echo "  $CONFIG"
echo "  /etc/systemd/system/ 里的服务，能启动的已 enable"
echo "  程序目录 $BIN_DST"
echo "  命令      /usr/local/bin/robotctl （以及 robotd 链接）"
if [ -x /usr/local/sbin/gamesir-xboxd ]; then
    echo "  手柄桥    gamesir-xboxd.service（盖世小鸡 → 虚拟 Xbox）"
fi
if [ -f /var/lib/robot/weird-ble ]; then
    echo "  配对      /var/lib/robot/weird-ble（pad pair 时暂停 btd）"
fi
if [ "$ORT_INSTALLED" = 1 ]; then
    echo "  ONNX Runtime ${ONNX_VERSION} → ${ONNX_LIB_DIR}（robotd drop-in ORT_DYLIB_PATH）"
else
    echo "  ONNX Runtime 未装上 — 走路策略无法推理。见上方警告。"
fi
echo "  语音对话  [bobo] enabled = true ，OTA http://music.ota.bobomaker.com/xiaozhi/ota/"
echo "  叫声      [audio] 打开，库 /var/lib/robot/sounds （LT 滑音，RT 短叫）"
if [ "$BOARD" = orangepi ]; then
    echo "  Orange Pi Zero 2W：UART0=/dev/ttyS0，user_overlays 含 apb2-300m aic3104-h616"
fi
if [ "$BOARD" = orangepi3w ]; then
    echo "  Orange Pi Zero 3W：UART0=/dev/ttyS0，CCU 96 MHz，overlays=i2c0，user_overlays 含 uart0-160m aic3104"
fi
echo
echo "手柄配对（盖世小鸡 Nova 2 Lite：Home+X 后 Home+截图快闪）："
echo "  sudo robotctl pad pair"
echo "  sudo robotctl pad status"
if [ "$NEED_REBOOT" = 1 ]; then
    echo "设备树、内核控制台、蓝牙 input.conf 或蓝牙控制器改过，需要整机重启后才生效： sudo reboot"
    echo "若 bluetoothctl 仍是 No default controller available：不要 systemctl restart bluetooth。"
fi

