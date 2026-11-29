import unittest
from unittest.mock import patch

import harmony_devices


class HarmonyDevicesTest(unittest.TestCase):
    def test_parse_targets_handles_usb_tcp_and_offline_issues(self):
        raw = "\n".join([
            "9CN0224A17033937\tUSB\tConnected\tlocalhost",
            "100.74.58.208:5555\tTCP\tConnected\tlocalhost",
            "OFFLINE123\tUSB\tOffline\tlocalhost",
            "UNAUTH456\tUSB\tUnauthorized\tlocalhost",
        ])
        connected, issues = harmony_devices._parse_targets(raw)
        self.assertEqual(connected, [
            ("9CN0224A17033937", "USB"),
            ("100.74.58.208:5555", "无线"),
        ])
        self.assertEqual(issues, [
            {"serial": "OFFLINE123", "state": "offline", "kind": "HarmonyOS USB"},
            {"serial": "UNAUTH456", "state": "unauthorized", "kind": "HarmonyOS USB"},
        ])

    @patch.object(harmony_devices, "_save_json")
    @patch.object(harmony_devices, "_load_json", return_value={})
    @patch.object(harmony_devices, "_port_open", return_value=False)
    @patch.object(harmony_devices, "find_hdc", return_value="/mock/hdc")
    @patch.object(harmony_devices, "_run_hdc")
    def test_scan_merges_usb_and_wireless_by_serial(self, mock_run, _mock_find, _mock_port, _mock_load, _mock_save):
        def fake_run(_hdc, args, timeout=5.0):
            if args[:2] == ["list", "targets"]:
                return 0, (
                    "100.74.58.208:8710\tTCP\tConnected\tlocalhost\n"
                    "9CN0224A17033937\tUSB\tConnected\tlocalhost\n"
                )
            return 0, "\n".join([
                "S=9CN0224A17033937",
                "M=HUAWEI",
                "D=BRA-AL00",
                "N=BRA-AL00",
                "K=HUAWEI Mate 60",
                "T=phone",
                "__WLAN__",
                "inet addr:100.74.58.208  Bcast:100.74.63.255",
            ])

        mock_run.side_effect = fake_run
        devices, issues = harmony_devices.scan()
        self.assertEqual(issues, [])
        self.assertEqual(len(devices), 1)
        dev = devices[0]
        self.assertEqual(dev["identity"], "9CN0224A17033937")
        self.assertEqual(dev["platform"], "harmony")
        self.assertEqual(dev["market_name"], "HUAWEI Mate 60")
        self.assertTrue(dev["wireless"])
        self.assertEqual([t["type"] for t in dev["transports"]], ["USB", "无线"])
        self.assertEqual(dev["transports"][0]["endpoint"], "9CN0224A17033937")
        self.assertEqual(dev["transports"][1]["endpoint"], "100.74.58.208:8710")

    @patch.object(harmony_devices, "_active_harmony_work", return_value=False)
    @patch.object(harmony_devices, "_save_json")
    @patch.object(harmony_devices, "_load_json", return_value={})
    @patch.object(harmony_devices, "find_hdc", return_value="/mock/hdc")
    @patch.object(harmony_devices, "_port_open")
    @patch.object(harmony_devices, "_run_hdc")
    def test_scan_auto_enables_wireless_over_usb_even_when_const_serial_denied(
        self, mock_run, mock_port, _mock_find, _mock_load, _mock_save, _mock_busy
    ):
        tmode_called = []
        tconn_called = []

        def fake_port(ep, timeout=0.45):
            return bool(tmode_called) and ep == "100.74.58.208:8710"

        def fake_run(_hdc, args, timeout=5.0):
            if args[:2] == ["list", "targets"]:
                if tconn_called:
                    return 0, (
                        "100.74.58.208:8710\tTCP\tConnected\tlocalhost\n"
                        "9CN0224A17033937\tUSB\tConnected\tlocalhost\n"
                    )
                return 0, "9CN0224A17033937\tUSB\tConnected\tlocalhost\n"
            if args[:4] == ["-t", "9CN0224A17033937", "tmode", "port"]:
                tmode_called.append(args[4])
                return 0, "Set device run mode successful."
            if args[:1] == ["tconn"] and len(args) == 2:
                tconn_called.append(args[1])
                return 0, "Connect OK"
            if args[:2] == ["-t", "9CN0224A17033937"]:
                return 0, "\n".join([
                    "S=Get parameter \"const.serial\" fail! errNum is:1002!",
                    "P=9CN0224A17033937",
                    "M=HUAWEI",
                    "D=BRA-AL00",
                    "N=HUAWEI Mate 60",
                    "K=Get parameter \"const.product.marketname\" fail! errNum is:106!",
                    "T=phone",
                    "__WLAN__",
                    "inet addr:100.74.58.208  Bcast:100.74.63.255",
                ])
            if args[:2] == ["-t", "100.74.58.208:8710"]:
                return 0, "\n".join([
                    "S=Get parameter \"const.serial\" fail! errNum is:1002!",
                    "P=9CN0224A17033937",
                    "M=HUAWEI",
                    "D=BRA-AL00",
                    "N=HUAWEI Mate 60",
                    "K=Get parameter \"const.product.marketname\" fail! errNum is:106!",
                    "T=phone",
                ])
            return 0, ""

        mock_port.side_effect = fake_port
        mock_run.side_effect = fake_run
        devices, issues = harmony_devices.scan(usb_check=True)
        self.assertEqual(issues, [])
        self.assertEqual(tmode_called, ["8710"])
        self.assertEqual(tconn_called, ["100.74.58.208:8710"])
        self.assertEqual(len(devices), 1)
        self.assertEqual(devices[0]["identity"], "9CN0224A17033937")
        self.assertEqual(devices[0]["market_name"], "HUAWEI Mate 60")
        self.assertTrue(devices[0]["wireless"])
        self.assertEqual([t["type"] for t in devices[0]["transports"]], ["USB", "无线"])

    @patch.object(harmony_devices, "find_hdc", return_value="/mock/hdc")
    @patch.object(harmony_devices, "_run_hdc")
    def test_info_formats_storage_and_sections_for_native_ui(self, mock_run, _mock_find):
        mock_run.return_value = (0, "\n".join([
            "__KV__",
            "serial=9CN0224A17033937",
            "brand=HUAWEI",
            "model=BRA-AL00",
            "market=HUAWEI Mate 60",
            "os_full=OpenHarmony-6.0.2.130",
            "sw_ver=BRA-AL00 6.0.0.130(SP16)",
            "api_ver=20",
            "abi=arm64-v8a",
            "arch=aarch64",
            "__BAT__",
            "capacity: 98",
            "chargingStatus: 1",
            "pluggedType: 2",
            "temperature: 315",
            "__MEM__",
            "MemTotal: 11680616 kB",
            "MemAvailable: 5089280 kB",
            "__DISK__",
            "Filesystem 1K-blocks Used Available Use% Mounted on",
            "/dev/block/dm-5 487901184 46661632 441239552 10% /data",
            "__DISP__",
            "Display 0: Width: 1216, Height: 2688, RefreshRate: 120",
            "__NET__",
            "inet addr:100.74.58.208  Bcast:100.74.63.255",
        ]))
        sections = harmony_devices.info("9CN0224A17033937")
        titles = [s["title"] for s in sections]
        self.assertEqual(titles, ["设备", "系统", "电池", "硬件与存储", "屏幕与网络"])
        flat = {k: v for s in sections for k, v in s["items"]}
        self.assertEqual(flat["名称"], "HUAWEI Mate 60")
        self.assertEqual(flat["电量"], "98%")
        self.assertEqual(flat["状态"], "正在充电")
        self.assertEqual(flat["温度"], "31.5 °C")
        self.assertTrue(flat["存储"].startswith("已用 ") and " / 共 " in flat["存储"])
        self.assertEqual(flat["分辨率"], "1216 × 2688")
        self.assertEqual(flat["局域网 IP"], "100.74.58.208")

    @patch.object(harmony_devices, "_run_hdc", return_value=(0, "tcp:51234 localabstract:scrcpy_grpc_socket"))
    def test_active_harmony_work_detects_live_mirror_forward(self, _mock_run):
        self.assertTrue(harmony_devices._active_harmony_work(hdc_path="/mock/hdc"))

    @patch.object(harmony_devices, "find_hdc", return_value="/mock/hdc")
    @patch.object(harmony_devices, "_run_hdc")
    def test_info_accepts_plain_inet_and_skips_public_or_link_local_ips(self, mock_run, _mock_find):
        mock_run.return_value = (0, "\n".join([
            "__KV__",
            "serial=9CN0224A17033937",
            "__NET__",
            "inet 169.254.1.2 netmask 255.255.0.0",
            "inet 8.8.8.8 netmask 255.255.255.0",
            "inet 192.168.31.42 netmask 255.255.255.0",
        ]))
        sections = harmony_devices.info("9CN0224A17033937")
        flat = {k: v for s in sections for k, v in s["items"]}
        self.assertEqual(flat["局域网 IP"], "192.168.31.42")

    @patch.object(harmony_devices, "_save_json")
    @patch.object(harmony_devices, "_load_json", return_value={"192.168.1.9:8710": "OLD_SERIAL"})
    @patch.object(harmony_devices, "_port_open", return_value=False)
    @patch.object(harmony_devices, "find_hdc", return_value="/mock/hdc")
    @patch.object(harmony_devices, "_run_hdc")
    def test_wireless_without_verified_serial_does_not_assume_stale_map_identity(
        self, mock_run, _mock_find, _mock_port, _mock_load, _mock_save
    ):
        def fake_run(_hdc, args, timeout=5.0):
            if args[:2] == ["list", "targets"]:
                return 0, "192.168.1.9:8710\tTCP\tConnected\tlocalhost\n"
            return 0, "S=fail!\nP=\nM=HUAWEI\nD=BRA-AL00\nN=Mate\nK=Mate\nT=phone\n"

        mock_run.side_effect = fake_run
        devices, _ = harmony_devices.scan()
        self.assertEqual(len(devices), 1)
        self.assertEqual(devices[0]["identity"], "192.168.1.9:8710")


if __name__ == "__main__":
    unittest.main()
