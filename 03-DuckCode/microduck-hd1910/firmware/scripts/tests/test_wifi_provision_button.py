"""Button-window decisions. No GPIO, NetworkManager, or sound device."""

import importlib.util
import unittest
from unittest.mock import patch
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "wifi_provision_button",
    Path(__file__).resolve().parents[1] / "wifi-provision-button.py",
)
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


class WindowTests(unittest.TestCase):
    def test_a_tap_inside_the_window_enters(self):
        action, streak, samples = MOD.next_action(1.0, False, 0, 0)
        self.assertEqual(action, "poll")
        action, streak, samples = MOD.next_action(1.2, True, streak, samples)
        self.assertEqual(action, "poll")
        action, _, _ = MOD.next_action(1.22, True, streak, samples)
        self.assertEqual(action, "enter")

    def test_one_low_sample_is_not_a_press(self):
        action, streak, samples = MOD.next_action(1.0, True, 0, 0)
        self.assertEqual(action, "poll")
        action, _, _ = MOD.next_action(1.1, False, streak, samples)
        self.assertEqual(action, "poll")

    def test_released_after_the_window_stops(self):
        action, _, _ = MOD.next_action(6.0, False, 0, 0)
        self.assertEqual(action, "stop")

    def test_a_button_still_held_after_a_late_start_enters(self):
        action, streak, samples = MOD.next_action(8.0, True, 0, 0)
        self.assertEqual(action, "poll")
        action, _, _ = MOD.next_action(8.02, True, streak, samples)
        self.assertEqual(action, "enter")

    def test_the_window_boundary_is_inclusive(self):
        action, _, _ = MOD.next_action(5.0, False, 0, 0)
        self.assertEqual(action, "poll")


class PageTests(unittest.TestCase):
    def test_page_uses_the_console_sticker_and_the_microduck_hotspot(self):
        body = MOD.page([("家里的网", "80", "WPA2")], "")
        self.assertIn("MicroDuck", body)
        self.assertIn("Microduck", body)
        self.assertNotIn("kissqy", body.lower())
        self.assertIn("#e8ff47", body)
        self.assertIn("家里的网", body)
        self.assertIn('action="/rescan"', body)
        self.assertIn('action="/connect"', body)
        # Nested forms break the Connect button on phones.
        self.assertEqual(body.count("<form"), 2)
        self.assertNotIn("<script", body.lower())

    def test_empty_scan_still_offers_rescan_and_manual_name(self):
        body = MOD.page([], "")
        self.assertIn("重新扫描", body)
        self.assertIn('action="/rescan"', body)
        self.assertIn("ssid_manual", body)
        self.assertEqual(body.count("<form"), 2)

    def test_a_failure_and_a_success_look_different(self):
        failed = MOD.page([], "没有连上")
        joined = MOD.page([], "已连上 家里的网。热点会关闭。")
        self.assertIn('class="banner warn"', failed)
        self.assertIn('class="banner ok"', joined)


class ParseTests(unittest.TestCase):
    def test_libgpiod_v1_prints_the_level(self):
        self.assertEqual(MOD.parse_gpioget("0\n"), 0)
        self.assertEqual(MOD.parse_gpioget("1\n"), 1)

    def test_inactive_is_not_read_as_active(self):
        self.assertEqual(MOD.parse_gpioget('"20"=inactive\n'), 0)
        self.assertEqual(MOD.parse_gpioget('"20"=active\n'), 1)

    def test_chip_label(self):
        text = "gpiochip0 [gpio0] (32 lines)\ngpiochip3 [gpio3] (32 lines)\n"
        self.assertEqual(MOD.chip_from_detect(text), "gpiochip3")
        self.assertIsNone(MOD.chip_from_detect("gpiochip0 [gpio0] (32 lines)\n"))


class HomeWifiTests(unittest.TestCase):
    def test_empty_means_no_home_wifi(self):
        self.assertFalse(MOD.has_home_wifi(""))

    def test_ap_profile_is_not_home_wifi(self):
        text = "microduck-provision:802-11-wireless:ap\n"
        self.assertFalse(MOD.has_home_wifi(text))

    def test_infrastructure_counts(self):
        text = (
            "microduck-provision:802-11-wireless:ap\n"
            "Home:802-11-wireless:infrastructure\n"
        )
        self.assertTrue(MOD.has_home_wifi(text))

    def test_ethernet_alone_is_not_home_wifi(self):
        self.assertFalse(MOD.has_home_wifi("Wired:802-3-ethernet:\n"))


class IwScanTests(unittest.TestCase):
    def test_parse_iw_scan_keeps_ssid_and_signal(self):
        text = (
            "BSS aa:bb:cc:dd:ee:ff(on wlan0)\n"
            "\tsignal: -48.00 dBm\n"
            "\tcapability: ESS Privacy\n"
            "\tSSID: 家里的网\n"
            "\tRSN:\t * Version: 1\n"
            "BSS 11:22:33:44:55:66(on wlan0)\n"
            "\tsignal: -70.00 dBm\n"
            "\tSSID: Microduck\n"
        )
        rows = MOD.parse_iw_scan(text)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], "家里的网")
        self.assertIn("dBm", rows[0][1])


class BootWifiTests(unittest.TestCase):
    def setUp(self):
        for name in ("auto_provision_enabled", "station_online", "list_saved_home_networks",
                     "no_home_wifi", "bring_up_saved_home", "wait_home_online", "provision"):
            mock = patch.object(MOD, name, return_value=False)
            setattr(self, name, mock.start())
            self.addCleanup(mock.stop)
        self.auto_provision_enabled.return_value = True

    def test_keyfile_before_nm_import(self):
        self.list_saved_home_networks.return_value = [{"ssid": "home"}]
        self.no_home_wifi.return_value = True
        self.bring_up_saved_home.return_value = True
        MOD.boot_wifi()
        self.no_home_wifi.assert_not_called()
        self.bring_up_saved_home.assert_called_once()
        self.provision.assert_not_called()

    def test_existing_station_is_preserved(self):
        self.station_online.return_value = True
        MOD.boot_wifi()
        self.bring_up_saved_home.assert_not_called()
        self.provision.assert_not_called()

    def test_nm_only_profile_gets_time_to_connect(self):
        self.station_online.side_effect = [False, True]
        self.wait_home_online.return_value = True
        MOD.boot_wifi()
        self.wait_home_online.assert_called_once()
        self.provision.assert_not_called()

    def test_failed_join_keeps_setup_available(self):
        self.list_saved_home_networks.return_value = [{"ssid": "home"}]
        MOD.boot_wifi()
        self.provision.assert_called_once()

    def test_factory_boot(self):
        self.no_home_wifi.return_value = True
        MOD.boot_wifi()
        self.provision.assert_called_once()


if __name__ == "__main__":
    unittest.main()
