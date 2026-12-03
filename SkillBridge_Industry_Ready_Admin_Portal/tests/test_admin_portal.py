"""Focused regression tests for the SkillBridge Admin Portal.

Run from the project root with: .venv/Scripts/python.exe -m unittest discover -s tests
(Windows path uses backslashes.)
"""
import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
_TEST_DIR = tempfile.mkdtemp(prefix="skillbridge-admin-tests-")
os.environ["SKILLBRIDGE_DB"] = str(Path(_TEST_DIR) / "skillbridge-test.db")
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-never-use-in-production")

import app as skillbridge_app  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402


class AdminPortalTests(unittest.TestCase):
    def setUp(self):
        skillbridge_app.app.config.update(TESTING=True, SECRET_KEY="test-only-secret-key")
        self.client = skillbridge_app.app.test_client()
        self.email_suffix = uuid.uuid4().hex[:10]
        self.admin_id = self._create_user("Admin Tester", f"admin-{self.email_suffix}@example.test", "admin")
        self.admin = skillbridge_app.app.test_client()
        response = self.admin.post("/api/auth/login", json={"email": f"admin-{self.email_suffix}@example.test", "password": "test-password-123"})
        self.assertEqual(response.status_code, 200, response.get_json())

    def _create_user(self, name, email, role="student", active=1, password="test-password-123"):
        with skillbridge_app.app.app_context():
            conn = skillbridge_app.db()
            cur = conn.execute(
                "INSERT INTO users(name,email,password_hash,role,career_track,created_at,is_active) VALUES(?,?,?,?,?,?,?)",
                (name, email, generate_password_hash(password), role, "analyst", "2026-01-01T00:00:00Z", active),
            )
            conn.commit()
            return cur.lastrowid

    def test_admin_endpoints_are_role_protected(self):
        student_email = f"student-{self.email_suffix}@example.test"
        self._create_user("Student Tester", student_email)
        response = self.client.post("/api/auth/login", json={"email": student_email, "password": "test-password-123"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/admin/summary").status_code, 403)
        self.assertEqual(self.client.get("/api/admin/users").status_code, 403)

    def test_public_signup_cannot_choose_privileged_role(self):
        response = self.client.post("/api/auth/signup", json={
            "name": "Fake Admin", "email": f"fakeadmin-{self.email_suffix}@example.test",
            "password": "test-password-123", "role": "admin", "career_track": "analyst"
        })
        self.assertEqual(response.status_code, 400)

    def test_admin_can_create_staff_and_filter_users(self):
        response = self.admin.post("/api/admin/users", json={
            "name": "Mentor Tester", "email": f"mentor-{self.email_suffix}@example.test",
            "password": "staff-password-1234", "role": "mentor", "career_track": "python"
        })
        self.assertEqual(response.status_code, 201, response.get_json())
        listed = self.admin.get("/api/admin/users?role=mentor&status=active")
        self.assertEqual(listed.status_code, 200)
        self.assertTrue(any(u["email"] == f"mentor-{self.email_suffix}@example.test" for u in listed.get_json()["users"]))

    def test_admin_cannot_edit_self_or_another_admin(self):
        self_response = self.admin.patch(f"/api/admin/users/{self.admin_id}", json={"is_active": False})
        self.assertEqual(self_response.status_code, 400)
        other_admin_id = self._create_user("Other Admin", f"other-admin-{self.email_suffix}@example.test", "admin")
        other_response = self.admin.patch(f"/api/admin/users/{other_admin_id}", json={"role": "student"})
        self.assertEqual(other_response.status_code, 403)

    def test_deactivated_account_cannot_use_protected_api_or_log_in(self):
        target_email = f"inactive-target-{self.email_suffix}@example.test"
        target_id = self._create_user("Target Student", target_email)
        target_client = skillbridge_app.app.test_client()
        self.assertEqual(target_client.post("/api/auth/login", json={"email": target_email, "password": "test-password-123"}).status_code, 200)
        changed = self.admin.patch(f"/api/admin/users/{target_id}", json={"is_active": False})
        self.assertEqual(changed.status_code, 200, changed.get_json())
        self.assertEqual(target_client.get("/api/dashboard").status_code, 401)
        new_login = skillbridge_app.app.test_client().post("/api/auth/login", json={"email": target_email, "password": "test-password-123"})
        self.assertEqual(new_login.status_code, 401)


if __name__ == "__main__":
    unittest.main()
