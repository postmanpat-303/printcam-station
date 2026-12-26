import unittest

from discover import anycubic, bambu, private


class Discovery(unittest.TestCase):
    def test_bambu(self):
        for key, kind in [("N1", "A1 mini"), ("N7", "P2S"), ("N2S", "A1"), ("unknown", None)]:
            self.assertEqual(bambu(f"DevModel.bambu.com: {key}\r\n".encode()), kind)

    def test_ignore_unrelated(self):
        self.assertIsNone(bambu(b"device: TV"))
        self.assertFalse(anycubic(b""))
        self.assertFalse(anycubic(b"20030"))
        self.assertTrue(anycubic(b"ST: ac:3dprinter:20030"))

    def test_addresses(self):
        for sample in [
            "127.0.0.1",
            "example.org",
            "::1",
            "203.0.113.1",
            "169.254.1.1",
            "172.32.0.1",
        ]:
            self.assertFalse(private(sample))
        for sample in ["10.0.0.1", "172.16.0.1", "192.168.1.1"]:
            self.assertTrue(private(sample))
