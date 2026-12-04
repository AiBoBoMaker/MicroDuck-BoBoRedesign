#!/bin/sh
# 改已刷好的镜像里的 /etc/robot/robotd.toml，不重装 R18。
# 写入：Feetech 标定路径、HD1910 策略、语音对话、LT/RT 叫声。
# 并打开板载声卡：overlays=i2c0，user overlay aic3104。
# 保留 uart0-160m。不启用 i2c1，不装 H616 的 aic3104 overlay。
# 声卡设备树有改动时会重启整机；否则只重启 robotd。舵机会先卸力。
#
# 在电脑上（把 IP 换成这只鸭子的）：
#   scp apply-r18-robotd-toml.sh root@192.168.1.152:/tmp/
#   ssh root@192.168.1.152 "sed -i 's/\r$//' /tmp/apply-r18-robotd-toml.sh && sh /tmp/apply-r18-robotd-toml.sh"
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "请用 root 运行：sudo sh /tmp/apply-r18-robotd-toml.sh" >&2
    exit 1
fi

CONFIG=/etc/robot/robotd.toml
if [ ! -f "$CONFIG" ]; then
    echo "没有 $CONFIG" >&2
    exit 1
fi
if ! command -v python3 >/dev/null 2>&1; then
    echo "没有 python3，改不了 $CONFIG" >&2
    exit 1
fi

if [ ! -f "${CONFIG}.bak" ]; then
    cp "$CONFIG" "${CONFIG}.bak"
    echo "已备份 ${CONFIG}.bak"
fi

python3 - "$CONFIG" <<'PY'
from pathlib import Path
import re, sys

path = Path(sys.argv[1])
text = path.read_text(encoding="utf-8")

def set_key(text, section, key, value):
    mark = re.search(r"(?m)^\[%s\]\s*$" % re.escape(section), text)
    if not mark:
        sys.exit("robotd.toml 里没有 [%s]" % section)
    start = mark.end()
    nxt = re.search(r"(?m)^\[(?!\[)", text[start:])
    end = start + nxt.start() if nxt else len(text)
    body = text[start:end]
    live = re.compile(r"(?m)^(\s*)" + re.escape(key) + r"\s*=\s*.*$")
    commented = re.compile(r"(?m)^(\s*)#\s*" + re.escape(key) + r"\s*=\s*.*$")
    line = r"\1%s = %s" % (key, value)
    if live.search(body):
        body = live.sub(line, body, count=1)
    elif commented.search(body):
        body = commented.sub(line, body, count=1)
    else:
        body = "\n%s = %s" % (key, value) + body
    return text[:start] + body + text[end:]

if re.search(r'(?m)^protocol\s*=', text):
    text, n = re.subn(r'(?m)^protocol\s*=\s*".*"$', 'protocol = "feetech"', text, count=1)
    if n != 1:
        sys.exit("robotd.toml 里 protocol 行改不了")
else:
    text, n = re.subn(r'(?m)^(port = ".*"\n)', r'\1protocol = "feetech"\n', text, count=1)
    if n != 1:
        sys.exit("robotd.toml 里插不进 protocol")

if not re.search(r'(?m)^feetech_calibration\s*=', text):
    text, n = re.subn(
        r'(?m)^(protocol = "feetech"\n)',
        '\\1feetech_calibration = "/etc/robot/feetech-ft5/hd1910-calibration.toml"\n',
        text,
        count=1,
    )
    if n != 1:
        sys.exit("robotd.toml 里插不进 feetech_calibration")

models = Path("/opt/robot/feetech-ft5-r5/models")
walk = models / "1cbf8730eadd75a5704332c9f3c10f60" / "policy.onnx"
if walk.is_file():
    kick_right = models / "67ad09d82f4865d222a7ae06f250cf9f" / "policy.onnx"
    pairs = {
        "custom_only": "true",
        "enabled": "true",
        "mode": '"walk"',
        "walk": '"%s"' % walk.as_posix(),
        "sitstand": '"%s"' % (models / "1c94934c6421ec72ed48079cea749668" / "policy.onnx").as_posix(),
        "stand": '"none"',
        "ground_pick": '"%s"' % (models / "b14e3a8b56ddbb8d2d831e727774a168" / "policy.onnx").as_posix(),
        "kick_left": '"%s"' % (models / "ee0376c927044cdece056ba1d3e6eac7" / "policy.onnx").as_posix(),
        "kick_right": '"%s"' % kick_right.as_posix() if kick_right.is_file() else '"none"',
        "roulade": '"%s"' % (models / "59e15d7b04d0c40e9b11b8a70bdecae6" / "policy.onnx").as_posix(),
    }
    for key, value in pairs.items():
        text = set_key(text, "policy", key, value)
    print("policy paths updated")
else:
    print("未发现 %s ，策略路径不改" % walk, file=sys.stderr)

text = set_key(text, "bobo", "enabled", "true")
text = set_key(text, "bobo", "url", '"http://music.ota.bobomaker.com/xiaozhi/ota/"')
text = set_key(text, "audio", "enabled", "true")
text = set_key(text, "audio", "device", '"plughw:aic3104"')
text = set_key(text, "audio", "capture_pcm", '"duckmix_cap"')
text = set_key(text, "audio", "bank", '"/var/lib/robot/sounds"')
path.write_text(text, encoding="utf-8")
print("voice config updated")
PY

sounds=/opt/robot/daemon/current/bin/sounds
if [ -x "$sounds" ]; then
    echo "生成叫声库 /var/lib/robot/sounds"
    "$sounds" ensure-bank
else
    echo "注意: 没有 $sounds ，LT/RT 叫声库没生成" >&2
fi

# Zero 3W 板载喇叭和麦克风。官方 i2c0 打开排针 3/5，aic3104 overlay 接上 I2S。
# 引脚 38/40 是 I2S 数据线，不能同时开 i2c1。
enable_board_audio() {
    env=/boot/orangepiEnv.txt
    if [ ! -f "$env" ]; then
        echo "注意: 没有 $env，声卡设备树没写" >&2
        return 1
    fi
    if ! command -v dtc >/dev/null 2>&1; then
        echo "安装 device-tree-compiler"
        apt-get update -qq || true
        apt-get install -y -qq device-tree-compiler || {
            echo "注意: 没有 dtc，声卡设备树没编译" >&2
            return 1
        }
    fi
    mkdir -p /boot/overlay-user
    cat > /boot/overlay-user/aic3104.dts <<'DTS'
/dts-v1/;
/plugin/;

/ {
	compatible = "xunlong,orangepi-zero3w", "xunlong,orangepi-4-pro", "arm,sun60iw2p1";

	fragment@0 {
		target-path = "/";
		__overlay__ {
			reg_aic_3v3: regulator-aic-3v3 {
				compatible = "regulator-fixed";
				regulator-name = "aic3104-3v3";
				regulator-min-microvolt = <3300000>;
				regulator-max-microvolt = <3300000>;
				regulator-always-on;
			};

			reg_aic_1v8: regulator-aic-1v8 {
				compatible = "regulator-fixed";
				regulator-name = "aic3104-1v8";
				regulator-min-microvolt = <1800000>;
				regulator-max-microvolt = <1800000>;
				regulator-always-on;
			};

			aic3104_mclk: aic3104-mclk {
				compatible = "fixed-clock";
				#clock-cells = <0>;
				clock-frequency = <12288000>;
			};
		};
	};

	fragment@1 {
		target = <&twi0>;
		__overlay__ {
			#address-cells = <1>;
			#size-cells = <0>;

			aic3104_codec: codec@18 {
				compatible = "ti,tlv320aic3104";
				reg = <0x18>;
				#sound-dai-cells = <0>;
				AVDD-supply = <&reg_aic_3v3>;
				DRVDD-supply = <&reg_aic_3v3>;
				IOVDD-supply = <&reg_aic_3v3>;
				DVDD-supply = <&reg_aic_1v8>;
				clocks = <&aic3104_mclk>;
				clock-names = "mclk";
				ai3x-micbias-vg = <1>;
				status = "okay";
			};
		};
	};

	fragment@2 {
		target = <&pio>;
		__overlay__ {
			aic3104_i2s0_mclk: aic3104-i2s0-mclk {
				pins = "PB4";
				function = "i2s0_mclk";
				drive-strength = <0x14>;
				bias-disable;
			};

			aic3104_i2s0_bclk: aic3104-i2s0-bclk {
				pins = "PB5";
				function = "i2s0_bclk";
				drive-strength = <0x14>;
				bias-disable;
			};

			aic3104_i2s0_lrck: aic3104-i2s0-lrck {
				pins = "PB6";
				function = "i2s0_lrck";
				drive-strength = <0x14>;
				bias-disable;
			};

			aic3104_i2s0_dout: aic3104-i2s0-dout {
				pins = "PB7";
				function = "i2s0_dout0";
				drive-strength = <0x14>;
				bias-disable;
			};

			aic3104_i2s0_din: aic3104-i2s0-din {
				pins = "PB8";
				function = "i2s0_din0";
				drive-strength = <0x14>;
				bias-pull-down;
			};

			aic3104_i2s0_sleep: aic3104-i2s0-sleep {
				pins = "PB4", "PB5", "PB6", "PB7", "PB8";
				function = "io_disabled";
				drive-strength = <0x14>;
				bias-disable;
			};
		};
	};

	fragment@3 {
		target = <&i2s0_plat>;
		__overlay__ {
			tdm-num = <0>;
			tx-pin = <0>;
			rx-pin = <0>;
			tx-hub-en;
			rx-sync-en;
			pinctrl-used;
			pinctrl-names = "default", "sleep";
			pinctrl-0 = <&aic3104_i2s0_mclk
				     &aic3104_i2s0_bclk
				     &aic3104_i2s0_lrck
				     &aic3104_i2s0_dout
				     &aic3104_i2s0_din>;
			pinctrl-1 = <&aic3104_i2s0_sleep>;
			status = "okay";
		};
	};

	fragment@4 {
		target = <&i2s0_mach>;
		__overlay__ {
			status = "disabled";
		};
	};

	fragment@5 {
		target-path = "/soc@3000000";
		__overlay__ {
			aic3104_mach: aic3104-mach {
				compatible = "allwinner,sunxi-snd-mach";
				soundcard-mach,name = "aic3104";
				soundcard-mach,format = "i2s";
				soundcard-mach,frame-master = <&aic3104_cpu>;
				soundcard-mach,bitclock-master = <&aic3104_cpu>;
				soundcard-mach,slot-num = <2>;
				soundcard-mach,slot-width = <32>;
				status = "okay";

				aic3104_cpu: soundcard-mach,cpu {
					sound-dai = <&i2s0_plat>;
					soundcard-mach,pll-fs = <4>;
					soundcard-mach,mclk-fs = <256>;
				};

				soundcard-mach,codec {
					sound-dai = <&aic3104_codec>;
				};
			};
		};
	};
};
DTS
    if ! dtc -@ -I dts -O dtb -o /boot/overlay-user/aic3104.dtbo.new /boot/overlay-user/aic3104.dts; then
        echo "注意: aic3104 设备树编译失败" >&2
        rm -f /boot/overlay-user/aic3104.dtbo.new
        return 1
    fi
    python3 - "$env" <<'PY'
from pathlib import Path
import sys
env = Path(sys.argv[1])
dtbo = Path("/boot/overlay-user/aic3104.dtbo")
fresh = Path("/boot/overlay-user/aic3104.dtbo.new")
changed = not dtbo.is_file() or dtbo.read_bytes() != fresh.read_bytes()
dtbo.write_bytes(fresh.read_bytes())
fresh.unlink()

def words(line):
    body = line.split("=", 1)[1].split()
    # 38/40 是 I2S，不能留着 i2c1。H616 的声卡 overlay 在 A733 上不能用。
    drop = {"i2c1", "aic3104-h616"}
    kept = [w for w in body if w not in drop]
    return kept

lines = env.read_text(encoding="utf-8").splitlines()
out = []
seen_overlays = False
seen_user = False
for line in lines:
    if line.startswith("overlays="):
        seen_overlays = True
        kept = words(line)
        if "i2c0" not in kept:
            kept.append("i2c0")
        new = "overlays=" + " ".join(kept)
        changed = changed or new != line
        line = new
    elif line.startswith("user_overlays="):
        seen_user = True
        kept = words(line)
        if "uart0-160m" not in kept:
            kept.insert(0, "uart0-160m")
        if "aic3104" not in kept:
            kept.append("aic3104")
        new = "user_overlays=" + " ".join(kept)
        changed = changed or new != line
        line = new
    out.append(line)
if not seen_overlays:
    out.append("overlays=i2c0")
    changed = True
if not seen_user:
    out.append("user_overlays=uart0-160m aic3104")
    changed = True
env.write_text("\n".join(out) + "\n", encoding="utf-8")
print("CHANGED" if changed else "SAME")
PY
}

audio_state=$(enable_board_audio | tail -n 1 || true)

if [ "$audio_state" = CHANGED ]; then
    echo "声卡设备树已写入。正在重启，SSH 会断开。起来后 aplay -l 应能看到 aic3104。"
    reboot
    exit 0
fi

systemctl restart robotd
echo "已写 $CONFIG 。声卡配置没有新改动，只重启了 robotd。舵机会先卸力，摆稳后再让它站起来。"
