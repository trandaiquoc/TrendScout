import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from local_security_helpers import grant_authenticated_users, private_test_directory

from app.local_credentials import InvalidCredentialConfig, LocalCredentialProvider
from app.storage.local_file_security import verify_private_directory


class LocalCredentialProviderTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.parent = private_test_directory(self.directory.name)
        self.path = self.parent / "demo.env"
        self.provider = LocalCredentialProvider(self.path)

    def write(self, value, mode=0o600):
        self.path.unlink(missing_ok=True)
        self.path.write_text(value, encoding="utf-8")
        if os.name == "nt":
            if mode & 0o077:
                grant_authenticated_users(self.path, "R")
        else:
            self.path.chmod(mode)

    def test_missing_and_present_without_exposing_values_in_status(self):
        self.assertEqual(set(self.provider.status().values()), {"MISSING"})
        self.write("OTHER_SETTING=unrelated\nGOOGLE_BIGQUERY_PROJECT_ID=sample-project-123\nGOOGLE_BIGQUERY_CREDENTIALS_BASE64=encoded-value-123\n")
        self.assertEqual(self.provider.resolve("GOOGLE_BIGQUERY_PROJECT_ID"), "sample-project-123")
        self.assertIsNone(self.provider.resolve("OTHER"))
        self.assertEqual(self.provider.status(), {
            "GOOGLE_BIGQUERY_PROJECT_ID": "PRESENT",
            "GOOGLE_BIGQUERY_CREDENTIALS_BASE64": "PRESENT",
        })

    def test_accepts_bounded_bigquery_credentials_and_project(self):
        encoded = "a" * 2048
        self.write(
            f"GOOGLE_BIGQUERY_PROJECT_ID=trendscout-demo-123\n"
            f"GOOGLE_BIGQUERY_CREDENTIALS_BASE64={encoded}\n"
        )

        self.assertEqual(self.provider.resolve("GOOGLE_BIGQUERY_PROJECT_ID"),
                         "trendscout-demo-123")
        self.assertEqual(self.provider.resolve("GOOGLE_BIGQUERY_CREDENTIALS_BASE64"), encoded)

    def test_accepts_standard_quoted_env_values_and_utf8_bom(self):
        self.write('\ufeffGOOGLE_BIGQUERY_PROJECT_ID="sample-project-123"\n')
        self.assertEqual(self.provider.resolve("GOOGLE_BIGQUERY_PROJECT_ID"), "sample-project-123")
        self.assertEqual(self.provider.status()["GOOGLE_BIGQUERY_PROJECT_ID"], "PRESENT")

    def test_rejects_unmatched_quotes_and_does_not_expand_shell_syntax(self):
        self.write("GOOGLE_BIGQUERY_PROJECT_ID=\"sample-project-123'\n")
        with self.assertRaises(InvalidCredentialConfig):
            self.provider.resolve("GOOGLE_BIGQUERY_PROJECT_ID")
        self.write("GOOGLE_BIGQUERY_PROJECT_ID=$HOME/sample-project-123\n")
        self.assertEqual(self.provider.resolve("GOOGLE_BIGQUERY_PROJECT_ID"),
                         "$HOME/sample-project-123")

    def test_rejects_shared_permissions_symlink_and_malformed_input(self):
        for contents, mode in (("GOOGLE_BIGQUERY_PROJECT_ID=sample-key-123\n", 0o644),
                               ("GOOGLE_BIGQUERY_PROJECT_ID=abc def ghi\n", 0o600),
                               ("GOOGLE_BIGQUERY_PROJECT_ID=sample-key-123\nGOOGLE_BIGQUERY_PROJECT_ID=other-key-123\n", 0o600),
                               ("export GOOGLE_BIGQUERY_PROJECT_ID=sample-key-123\n", 0o600)):
            with self.subTest(mode=mode, length=len(contents)):
                self.write(contents, mode)
                self.assertEqual(set(self.provider.status().values()), {"INVALID_CONFIG"})
                with self.assertRaises(InvalidCredentialConfig):
                    self.provider.resolve("GOOGLE_BIGQUERY_PROJECT_ID")
        self.path.unlink()
        if os.name == "nt":
            self.path.write_text("GOOGLE_BIGQUERY_PROJECT_ID=sample-key-123\n", encoding="utf-8")
            junction = Path(self.directory.name) / "junction"
            subprocess.run(
                ["cmd.exe", "/d", "/c", "mklink", "/J",
                 str(junction), str(self.parent)],
                check=True,
                capture_output=True,
            )
            linked_provider = LocalCredentialProvider(junction / self.path.name)
            self.assertEqual(set(linked_provider.status().values()), {"INVALID_CONFIG"})
        else:
            target = self.parent / "target"
            target.write_text("GOOGLE_BIGQUERY_PROJECT_ID=sample-key-123\n", encoding="utf-8")
            self.path.symlink_to(target)
            self.assertEqual(set(self.provider.status().values()), {"INVALID_CONFIG"})

    def test_non_regular_file_is_rejected_without_blocking(self):
        if os.name == "nt":
            self.path.mkdir()
        else:
            os.mkfifo(self.path, 0o600)
        self.assertEqual(set(self.provider.status().values()), {"INVALID_CONFIG"})

    @unittest.skipUnless(os.name == "nt", "Windows ACL behavior")
    def test_windows_acl_rejects_ordinary_user_read_access(self):
        self.write("GOOGLE_BIGQUERY_PROJECT_ID=fixture-key-123\n")
        grant_authenticated_users(self.path, "R")
        self.assertEqual(set(self.provider.status().values()), {"INVALID_CONFIG"})

    @unittest.skipUnless(os.name == "nt", "Windows ACL behavior")
    def test_windows_parent_acl_must_not_grant_other_users_access(self):
        self.write("GOOGLE_BIGQUERY_PROJECT_ID=fixture-key-123\n")
        grant_authenticated_users(self.parent, "(OI)(CI)M")
        with self.assertRaises(ValueError):
            verify_private_directory(self.parent)
        self.assertEqual(set(self.provider.status().values()), {"INVALID_CONFIG"})


if __name__ == "__main__":
    unittest.main()
