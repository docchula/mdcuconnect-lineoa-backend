from datetime import timedelta
from unittest.mock import patch, MagicMock
import json
import urllib.error

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from profiles.models import Profile
from profiles.views import REGISTER_RATE_LIMIT


class VerifyProfileViewTestCase(TestCase):
    def setUp(self):
        self.verify_url = reverse("verify-profile")

    def test_verify_profile_missing_token(self):
        """
        When token is missing from the query parameters,
        the endpoint should return 400 Bad Request.
        """
        # Act
        response = self.client.get(self.verify_url)

        # Assert
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"error": "Token is required."})

    def test_verify_profile_invalid_token(self):
        """
        When token does not exist in the database,
        the endpoint should return 404 Not Found.
        """
        # Act
        response = self.client.get(f"{self.verify_url}?token=non_existent_token")

        # Assert
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(response.json(), {"error": "Invalid token."})

    def test_verify_profile_expired_token(self):
        """
        When token is expired (expiry time in the past),
        the endpoint should return 400 Bad Request and not verify the profile.
        """
        # Arrange
        profile = Profile.objects.create(
            line_user_id="U123456789",
            student_id="6422781234",
            email="test@example.com",
            verification_token="expired_token_123",
            verification_token_expires_at=timezone.now() - timedelta(seconds=1),
        )

        # Act
        response = self.client.get(f"{self.verify_url}?token=expired_token_123")

        # Assert
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"error": "Token has expired."})

        # Verify status did not change and token remains active
        profile.refresh_from_db()
        self.assertEqual(profile.status, Profile.Status.PENDING_VERIFICATION)
        self.assertEqual(profile.verification_token, "expired_token_123")

    def test_verify_profile_success(self):
        """
        When token is valid and not expired,
        the profile should be marked as VERIFIED and token fields cleared.
        """
        # Arrange
        profile = Profile.objects.create(
            line_user_id="U987654321",
            student_id="6422789999",
            email="success@example.com",
            verification_token="valid_token_abc",
            verification_token_expires_at=timezone.now()
            + timedelta(hours=1),  # Expires in 1 hour
        )

        # Act
        response = self.client.get(f"{self.verify_url}?token=valid_token_abc")

        # Assert
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json(), {"message": "Profile verified successfully."})

        # Verify status is VERIFIED and token is cleared
        profile.refresh_from_db()
        self.assertEqual(profile.status, Profile.Status.VERIFIED)
        self.assertIsNone(profile.verification_token)
        self.assertIsNone(profile.verification_token_expires_at)

    def test_verify_profile_from_browser(self):
        """
        When the verification link is opened in a browser (Accept: text/html),
        the endpoint should render the page instead of failing with 500.
        """
        # Arrange
        Profile.objects.create(
            line_user_id="U111222333",
            verification_token="browser_token",
            verification_token_expires_at=timezone.now() + timedelta(hours=1),
        )

        # Act
        response = self.client.get(
            f"{self.verify_url}?token=browser_token", HTTP_ACCEPT="text/html"
        )

        # Assert
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertContains(response, "Profile verified successfully.")

    def test_verify_profile_already_verified_by_other_line_account(self):
        """
        When another LINE account has verified the same student ID first,
        the endpoint should return 409 and keep this profile pending.
        """
        # Arrange
        Profile.objects.create(
            line_user_id="U_first_account",
            student_id="6422781234",
            email="first@docchula.com",
            status=Profile.Status.VERIFIED,
        )
        profile = Profile.objects.create(
            line_user_id="U_second_account",
            student_id="6422781234",
            email="second@docchula.com",
            verification_token="second_token",
            verification_token_expires_at=timezone.now() + timedelta(hours=1),
        )

        # Act
        response = self.client.get(f"{self.verify_url}?token=second_token")

        # Assert
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(
            response.json(),
            {
                "error": "Student ID or email is already registered "
                "with another LINE account."
            },
        )
        profile.refresh_from_db()
        self.assertEqual(profile.status, Profile.Status.PENDING_VERIFICATION)


LINE_LOGIN_CHANNEL_ID = "1234567890"
VALID_TOKEN_INFO = {"client_id": LINE_LOGIN_CHANNEL_ID, "expires_in": 2591659}


def line_response(body):
    """
    Mock the context manager returned by urllib.request.urlopen
    for a LINE API call that responds with the given JSON body.
    """
    response = MagicMock()
    response.read.return_value = json.dumps(body).encode("utf-8")
    context = MagicMock()
    context.__enter__.return_value = response
    return context


@override_settings(
    BASE_URL="https://connect.example.com/",
    LINE_LOGIN_CHANNEL_ID=LINE_LOGIN_CHANNEL_ID,
    # Rate limiting uses the cache; use memory so tests do not need Redis
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class RegisterProfileViewTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.register_url = reverse("register-profile")
        self.payload = {
            "accessToken": "valid_token",
            "studentId": "6422781234",
            "email": "test@docchula.com",
        }

    def assert_verification_email_sent(self, mock_send_email, email, token):
        """
        Check the email task was queued once, to the given address,
        with the verification link in the content.
        """
        mock_send_email.delay.assert_called_once()
        kwargs = mock_send_email.delay.call_args.kwargs
        self.assertEqual(kwargs["recipient_email"], email)
        self.assertIn(
            f"https://connect.example.com/api/profile/verify?token={token}",
            kwargs["content"],
        )

    def test_register_profile_missing_fields(self):
        """
        When required fields are missing from the body,
        the endpoint should return 400 Bad Request.
        """
        response = self.client.post(
            self.register_url, {}, content_type="application/json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(
            response.json(),
            {"error": "accessToken, studentId, and email are required."},
        )

    @patch("urllib.request.urlopen")
    def test_register_profile_invalid_line_token(self, mock_urlopen):
        """
        When LINE API returns an error for the access token,
        the endpoint should return 400 Bad Request.
        """
        # Mock HTTPError
        mock_urlopen.side_effect = urllib.error.HTTPError(
            url="https://api.line.me/v2/profile",
            code=401,
            msg="Unauthorized",
            hdrs=None,
            fp=None,
        )

        payload = {
            "accessToken": "invalid_token",
            "studentId": "6422781234",
            "email": "test@docchula.com",
        }
        response = self.client.post(
            self.register_url, payload, content_type="application/json"
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"error": "Invalid LINE access token."})

    @patch("profiles.views.send_verification_email_task")
    @patch("urllib.request.urlopen")
    def test_register_profile_token_from_other_channel(
        self, mock_urlopen, mock_send_email
    ):
        """
        When the access token was issued for another LINE channel
        (or the token has expired), the endpoint should return 400
        without fetching the profile, saving anything or sending an email.
        """
        for token_info in [
            {"client_id": "9999999999", "expires_in": 2591659},
            {"client_id": LINE_LOGIN_CHANNEL_ID, "expires_in": 0},
            {},
        ]:
            with self.subTest(token_info=token_info):
                mock_urlopen.reset_mock()
                mock_urlopen.side_effect = [line_response(token_info)]

                response = self.client.post(
                    self.register_url, self.payload, content_type="application/json"
                )

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(
                    response.json(), {"error": "Invalid LINE access token."}
                )
                # Only the verify call was made, not /v2/profile
                self.assertEqual(mock_urlopen.call_count, 1)
                self.assertIn("/oauth2/v2.1/verify", mock_urlopen.call_args.args[0])

        self.assertFalse(Profile.objects.exists())
        mock_send_email.delay.assert_not_called()

    @patch("urllib.request.urlopen")
    def test_register_profile_line_unreachable(self, mock_urlopen):
        """
        When LINE API cannot be reached, the endpoint should return 500.
        """
        mock_urlopen.side_effect = urllib.error.URLError("connection refused")

        response = self.client.post(
            self.register_url, self.payload, content_type="application/json"
        )

        self.assertEqual(response.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)
        self.assertEqual(
            response.json(), {"error": "Failed to connect to LINE service."}
        )

    @patch("profiles.views.send_verification_email_task")
    @patch("urllib.request.urlopen")
    def test_register_profile_success_new_profile(self, mock_urlopen, mock_send_email):
        """
        When the access token is valid and fields are complete,
        a new profile should be created in PENDING_VERIFICATION status
        and a verification email should be sent.
        """
        # Mock successful LINE responses: token verification, then profile
        mock_urlopen.side_effect = [
            line_response(VALID_TOKEN_INFO),
            line_response({"userId": "U_test_user_123", "displayName": "Test User"}),
        ]

        payload = {
            "accessToken": "valid_token",
            "studentId": "6422781234",
            "email": "test@docchula.com",
        }
        response = self.client.post(
            self.register_url, payload, content_type="application/json"
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            response.json()["message"],
            "Registration successful. Please verify your email.",
        )

        # Check database
        profile = Profile.objects.get(line_user_id="U_test_user_123")
        self.assertEqual(profile.student_id, "6422781234")
        self.assertEqual(profile.email, "test@docchula.com")
        self.assertEqual(profile.status, Profile.Status.PENDING_VERIFICATION)
        self.assertIsNotNone(profile.verification_token)
        self.assertIsNotNone(profile.verification_token_expires_at)

        # Check verification email was sent with the new token
        self.assert_verification_email_sent(
            mock_send_email, "test@docchula.com", profile.verification_token
        )

    @patch("profiles.views.send_verification_email_task")
    @patch("urllib.request.urlopen")
    def test_register_profile_success_existing_profile(
        self, mock_urlopen, mock_send_email
    ):
        """
        When the profile already exists, registration should update the details and return 200 OK.
        """
        # Arrange: create an existing profile
        existing_profile = Profile.objects.create(
            line_user_id="U_existing_user",
            student_id="old_id",
            email="old@example.com",
            status=Profile.Status.VERIFIED,
        )

        # Mock successful LINE responses: token verification, then profile
        mock_urlopen.side_effect = [
            line_response(VALID_TOKEN_INFO),
            line_response(
                {"userId": "U_existing_user", "displayName": "Existing User"}
            ),
        ]

        payload = {
            "accessToken": "valid_token",
            "studentId": "6422785678",
            "email": "new@docchula.com",
        }
        response = self.client.post(
            self.register_url, payload, content_type="application/json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        # Check database
        existing_profile.refresh_from_db()
        self.assertEqual(existing_profile.student_id, "6422785678")
        self.assertEqual(existing_profile.email, "new@docchula.com")
        self.assertEqual(existing_profile.status, Profile.Status.PENDING_VERIFICATION)
        self.assertIsNotNone(existing_profile.verification_token)

        # Check verification email was sent to the new address
        self.assert_verification_email_sent(
            mock_send_email, "new@docchula.com", existing_profile.verification_token
        )

    @patch("profiles.views.send_verification_email_task")
    @patch("urllib.request.urlopen")
    def test_register_profile_normalizes_email(self, mock_urlopen, mock_send_email):
        """
        Email should be stored trimmed and lowercased.
        """
        # Mock successful LINE responses: token verification, then profile
        mock_urlopen.side_effect = [
            line_response(VALID_TOKEN_INFO),
            line_response({"userId": "U_case_user"}),
        ]

        payload = {
            "accessToken": "valid_token",
            "studentId": "6422781234",
            "email": "  Test.User@DocChula.com ",
        }
        response = self.client.post(
            self.register_url, payload, content_type="application/json"
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        profile = Profile.objects.get(line_user_id="U_case_user")
        self.assertEqual(profile.email, "test.user@docchula.com")

    @patch("profiles.views.send_verification_email_task")
    @patch("urllib.request.urlopen")
    def test_register_profile_invalid_student_id(self, mock_urlopen, mock_send_email):
        """
        When studentId is not a 10-digit number, the endpoint should return
        400 Bad Request without calling LINE API or sending an email.
        """
        for student_id in [
            "642278123",
            "64227812345",
            "64227812ab",
            "６４２２７８１２３４",
        ]:
            with self.subTest(student_id=student_id):
                payload = {
                    "accessToken": "valid_token",
                    "studentId": student_id,
                    "email": "test@docchula.com",
                }
                response = self.client.post(
                    self.register_url, payload, content_type="application/json"
                )
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(
                    response.json(),
                    {"error": "Student ID must be a 10-digit number."},
                )

        mock_urlopen.assert_not_called()
        mock_send_email.delay.assert_not_called()

    @patch("profiles.views.send_verification_email_task")
    @patch("urllib.request.urlopen")
    def test_register_profile_invalid_email_domain(self, mock_urlopen, mock_send_email):
        """
        When email is not a @docchula.com address, the endpoint should return
        400 Bad Request without calling LINE API or sending an email.
        """
        for email in [
            "test@example.com",
            "test@student.chula.ac.th",
            "test@evil.docchula.com",
            "test@docchula.com.evil",
            "a@b@docchula.com",
            "@docchula.com",
            "docchula.com",
        ]:
            with self.subTest(email=email):
                payload = {
                    "accessToken": "valid_token",
                    "studentId": "6422781234",
                    "email": email,
                }
                response = self.client.post(
                    self.register_url, payload, content_type="application/json"
                )
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(
                    response.json(),
                    {"error": "Email must be a @docchula.com address."},
                )

        mock_urlopen.assert_not_called()
        mock_send_email.delay.assert_not_called()

    @patch("profiles.views.send_verification_email_task")
    @patch("urllib.request.urlopen")
    def test_register_profile_already_verified_by_other_line_account(
        self, mock_urlopen, mock_send_email
    ):
        """
        When the student ID or email is already verified by another LINE account,
        the endpoint should return 409 without saving or sending an email.
        """
        Profile.objects.create(
            line_user_id="U_first_account",
            student_id="6422781234",
            email="first@docchula.com",
            status=Profile.Status.VERIFIED,
        )

        for student_id, email in [
            ("6422781234", "second@docchula.com"),  # same student ID
            ("6422789999", "first@docchula.com"),  # same email
        ]:
            with self.subTest(student_id=student_id, email=email):
                mock_urlopen.side_effect = [
                    line_response(VALID_TOKEN_INFO),
                    line_response({"userId": "U_second_account"}),
                ]
                payload = {
                    "accessToken": "valid_token",
                    "studentId": student_id,
                    "email": email,
                }
                response = self.client.post(
                    self.register_url, payload, content_type="application/json"
                )

                self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
                self.assertEqual(
                    response.json(),
                    {
                        "error": "Student ID or email is already registered "
                        "with another LINE account."
                    },
                )

        self.assertFalse(
            Profile.objects.filter(line_user_id="U_second_account").exists()
        )
        mock_send_email.delay.assert_not_called()

    @patch("profiles.views.send_verification_email_task")
    @patch("urllib.request.urlopen")
    def test_register_profile_pending_by_other_line_account(
        self, mock_urlopen, mock_send_email
    ):
        """
        A pending (unverified) registration by another LINE account does not
        reserve the student ID, so the real owner can still register.
        """
        Profile.objects.create(
            line_user_id="U_other_account",
            student_id="6422781234",
            email="test@docchula.com",
            status=Profile.Status.PENDING_VERIFICATION,
        )
        mock_urlopen.side_effect = [
            line_response(VALID_TOKEN_INFO),
            line_response({"userId": "U_real_owner"}),
        ]

        response = self.client.post(
            self.register_url, self.payload, content_type="application/json"
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        mock_send_email.delay.assert_called_once()

    def register_as(self, mock_urlopen, line_user_id, email):
        """
        Call the register endpoint as the given LINE account with the given email.
        """
        mock_urlopen.side_effect = [
            line_response(VALID_TOKEN_INFO),
            line_response({"userId": line_user_id}),
        ]
        payload = {**self.payload, "email": email}
        return self.client.post(
            self.register_url, payload, content_type="application/json"
        )

    @patch("profiles.views.send_verification_email_task")
    @patch("urllib.request.urlopen")
    def test_register_profile_rate_limited_per_line_account(
        self, mock_urlopen, mock_send_email
    ):
        """
        After REGISTER_RATE_LIMIT registrations within an hour, the same LINE account
        should get 429 and no more emails should be sent.
        """
        for i in range(REGISTER_RATE_LIMIT):
            response = self.register_as(
                mock_urlopen, "U_spammer", f"user{i}@docchula.com"
            )
            self.assertIn(
                response.status_code, (status.HTTP_200_OK, status.HTTP_201_CREATED)
            )

        response = self.register_as(mock_urlopen, "U_spammer", "one_more@docchula.com")

        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(
            response.json(),
            {"error": "Too many registration attempts. Please try again later."},
        )
        self.assertEqual(mock_send_email.delay.call_count, REGISTER_RATE_LIMIT)

    @patch("profiles.views.send_verification_email_task")
    @patch("urllib.request.urlopen")
    def test_register_profile_rate_limited_per_email(
        self, mock_urlopen, mock_send_email
    ):
        """
        Different LINE accounts sending to the same email address
        should also be limited, so one inbox cannot be spammed.
        """
        for i in range(REGISTER_RATE_LIMIT):
            self.register_as(mock_urlopen, f"U_account_{i}", "victim@docchula.com")

        response = self.register_as(
            mock_urlopen, "U_one_more_account", "victim@docchula.com"
        )

        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(mock_send_email.delay.call_count, REGISTER_RATE_LIMIT)

    @patch("profiles.views.send_verification_email_task")
    @patch("urllib.request.urlopen")
    def test_register_profile_rate_limit_does_not_affect_others(
        self, mock_urlopen, mock_send_email
    ):
        """
        One LINE account hitting the limit should not block other users.
        """
        for i in range(REGISTER_RATE_LIMIT + 1):
            self.register_as(mock_urlopen, "U_spammer", f"user{i}@docchula.com")

        response = self.register_as(
            mock_urlopen, "U_normal_user", "normal@docchula.com"
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
