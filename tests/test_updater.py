import unittest

from core.updater import _find_setup_asset


class FindSetupAssetTests(unittest.TestCase):
    def test_skips_launcher_executable_and_selects_setup_installer(self):
        assets = [
            {
                "name": "MinecraftLauncher.exe",
                "browser_download_url": "https://example.com/MinecraftLauncher.exe",
            },
            {
                "name": "MinecraftLauncher_Setup_v1.0.2.exe",
                "browser_download_url": "https://example.com/setup.exe",
            },
        ]

        self.assertEqual(
            _find_setup_asset(assets),
            ("https://example.com/setup.exe", "MinecraftLauncher_Setup_v1.0.2.exe"),
        )

    def test_returns_none_when_release_has_no_setup_installer(self):
        assets = [
            {
                "name": "MinecraftLauncher.exe",
                "browser_download_url": "https://example.com/MinecraftLauncher.exe",
            },
        ]

        self.assertIsNone(_find_setup_asset(assets))


if __name__ == "__main__":
    unittest.main()
