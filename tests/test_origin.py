import unittest

from ssas_api.origin import mutation_origin_is_allowed


class MutationOriginTest(unittest.TestCase):
    def test_accepts_exact_local_origin(self):
        self.assertTrue(mutation_origin_is_allowed(
            "http://127.0.0.1",
            request_host="127.0.0.1",
            forwarded_proto="http",
            public_origin="http://127.0.0.1",
        ))

    def test_accepts_tls_termination_on_same_ngrok_host(self):
        self.assertTrue(mutation_origin_is_allowed(
            "https://example.ngrok-free.app",
            request_host="example.ngrok-free.app",
            forwarded_proto="http",
            public_origin="http://127.0.0.1",
        ))

    def test_accepts_configured_public_origin(self):
        self.assertTrue(mutation_origin_is_allowed(
            "https://public.example",
            request_host="127.0.0.1",
            forwarded_proto="http",
            public_origin="https://public.example",
        ))

    def test_rejects_different_origin_host(self):
        self.assertFalse(mutation_origin_is_allowed(
            "https://attacker.example",
            request_host="example.ngrok-free.app",
            forwarded_proto="http",
            public_origin="http://127.0.0.1",
        ))

    def test_rejects_host_suffix_confusion(self):
        self.assertFalse(mutation_origin_is_allowed(
            "https://example.ngrok-free.app.attacker.example",
            request_host="example.ngrok-free.app",
            forwarded_proto="http",
            public_origin="http://127.0.0.1",
        ))

    def test_rejects_non_http_origin(self):
        self.assertFalse(mutation_origin_is_allowed(
            "null",
            request_host="example.ngrok-free.app",
            forwarded_proto="http",
            public_origin="http://127.0.0.1",
        ))


if __name__ == "__main__":
    unittest.main()
