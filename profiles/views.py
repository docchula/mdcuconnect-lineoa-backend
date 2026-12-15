import json
import logging
import re
import urllib.request
import uuid
from urllib.error import HTTPError
from urllib.parse import urlencode

from django.conf import settings
from django.core.cache import cache
from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from website.tasks import send_verification_email_task

from .models import Profile

ALLOWED_EMAIL_DOMAIN = "docchula.com"

VERIFICATION_EMAIL_SUBJECT = "[MDCU Connect] ยืนยันอีเมลเพื่อเริ่มใช้งาน"
VERIFICATION_EMAIL_BODY = (
    "สวัสดีครับ\n\n"
    "กรุณากดลิงก์ด้านล่างนี้เพื่อยืนยันอีเมลสำหรับใช้งาน MDCU Connect[OA]\n\n"
    "{url}\n\n"
    "ลิงก์นี้สามารถกดได้ภายใน 24 ชั่วโมง\n"
    "หากคุณไม่ได้ลงทะเบียน สามารถเพิกเฉยต่ออีเมลฉบับนี้ได้\n\n"
)

# Each registration sends an email, so limit it per LINE account and per email
# address to protect the email quota and people's inboxes
REGISTER_RATE_LIMIT = 5
REGISTER_RATE_LIMIT_WINDOW = 60 * 60  # seconds


def is_rate_limited(key):
    """
    Count one attempt for this cache key and return True when the number of
    attempts within REGISTER_RATE_LIMIT_WINDOW is over REGISTER_RATE_LIMIT.
    """
    cache.add(key, 0, timeout=REGISTER_RATE_LIMIT_WINDOW)
    try:
        count = cache.incr(key)
    except ValueError:
        # The key expired between add() and incr()
        cache.set(key, 1, timeout=REGISTER_RATE_LIMIT_WINDOW)
        count = 1
    return count > REGISTER_RATE_LIMIT


ALREADY_REGISTERED_ERROR = (
    "Student ID or email is already registered with another LINE account."
)


def is_registered_by_other_line_account(line_user_id, student_id, email):
    """
    Check if the student ID or email is already VERIFIED by another LINE account.
    Pending registrations do not count, so nobody can block someone else's
    student ID without access to their email.
    """
    return (
        Profile.objects.filter(status=Profile.Status.VERIFIED)
        .filter(Q(student_id=student_id) | Q(email=email))
        .exclude(line_user_id=line_user_id)
        .exists()
    )


class VerifyProfileView(APIView):
    def get(self, request):
        token = request.query_params.get("token")
        if not token:
            return Response(
                {"error": "Token is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        profile = Profile.objects.filter(verification_token=token).first()
        if not profile:
            return Response(
                {"error": "Invalid token."}, status=status.HTTP_404_NOT_FOUND
            )

        # Check if the token has expired
        if (
            profile.verification_token_expires_at
            and timezone.now() > profile.verification_token_expires_at
        ):
            return Response(
                {"error": "Token has expired."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Another LINE account may have verified the same student ID or email
        # after this profile registered
        if is_registered_by_other_line_account(
            profile.line_user_id, profile.student_id, profile.email
        ):
            return Response(
                {"error": ALREADY_REGISTERED_ERROR},
                status=status.HTTP_409_CONFLICT,
            )

        # Update profile status to VERIFIED and clear verification token
        profile.status = Profile.Status.VERIFIED
        profile.verification_token = None
        profile.verification_token_expires_at = None
        profile.save()

        return Response(
            {"message": "Profile verified successfully."},
            status=status.HTTP_200_OK,
        )


logger = logging.getLogger(__name__)


class RegisterProfileView(APIView):
    def post(self, request):
        access_token = request.data.get("accessToken")
        student_id = request.data.get("studentId")
        email = request.data.get("email")

        # Validate fields
        if not access_token or not student_id or not email:
            return Response(
                {"error": "accessToken, studentId, and email are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        student_id = str(student_id).strip()
        email = str(email).strip().lower()

        # Validate student ID (10-digit number)
        if not re.fullmatch(r"[0-9]{10}", student_id):
            return Response(
                {"error": "Student ID must be a 10-digit number."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validate email belongs to the organization domain
        local_part, _, domain = email.rpartition("@")
        if not local_part or "@" in local_part or domain != ALLOWED_EMAIL_DOMAIN:
            return Response(
                {"error": f"Email must be a @{ALLOWED_EMAIL_DOMAIN} address."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Verify the accessToken was issued for our LIFF app (LINE Login channel).
        # /v2/profile below accepts tokens from any channel, so check this first.
        verify_url = "https://api.line.me/oauth2/v2.1/verify?" + urlencode(
            {"access_token": access_token}
        )
        try:
            with urllib.request.urlopen(verify_url) as response:
                token_info = json.loads(response.read().decode("utf-8"))
        except HTTPError as e:
            logger.error(f"LINE API Error verifying access token: {e}")
            return Response(
                {"error": "Invalid LINE access token."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            logger.exception(f"Unexpected error calling LINE API: {e}")
            return Response(
                {"error": "Failed to connect to LINE service."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        if (
            token_info.get("client_id") != settings.LINE_LOGIN_CHANNEL_ID
            or token_info.get("expires_in", 0) <= 0
        ):
            logger.warning(
                f"Access token is for channel {token_info.get('client_id')}, "
                f"expected LINE_LOGIN_CHANNEL_ID={settings.LINE_LOGIN_CHANNEL_ID!r}"
            )
            return Response(
                {"error": "Invalid LINE access token."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Call LINE API to verify accessToken and retrieve profile
        url = "https://api.line.me/v2/profile"
        req = urllib.request.Request(url)
        req.add_header("Authorization", f"Bearer {access_token}")

        try:
            with urllib.request.urlopen(req) as response:
                line_data = json.loads(response.read().decode("utf-8"))
                line_user_id = line_data.get("userId")
        except HTTPError as e:
            logger.error(f"LINE API Error verifying access token: {e}")
            return Response(
                {"error": "Invalid LINE access token."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception as e:
            logger.exception(f"Unexpected error calling LINE API: {e}")
            return Response(
                {"error": "Failed to connect to LINE service."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        if not line_user_id:
            return Response(
                {"error": "Could not retrieve user ID from LINE."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # One student ID / email can be verified by only one LINE account.
        # Moving to a new LINE account needs an admin to remove the old profile.
        if is_registered_by_other_line_account(line_user_id, student_id, email):
            return Response(
                {"error": ALREADY_REGISTERED_ERROR},
                status=status.HTTP_409_CONFLICT,
            )

        # Both counters are always increased, so one cannot be bypassed
        # by switching the other (e.g. many LINE accounts with one email)
        line_limited = is_rate_limited(f"register:line:{line_user_id}")
        email_limited = is_rate_limited(f"register:email:{email}")
        if line_limited or email_limited:
            return Response(
                {"error": "Too many registration attempts. Please try again later."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        # Create or update profile
        profile, created = Profile.objects.get_or_create(line_user_id=line_user_id)
        profile.student_id = student_id
        profile.email = email
        profile.status = Profile.Status.PENDING_VERIFICATION
        profile.verification_token = uuid.uuid4().hex
        profile.verification_token_expires_at = timezone.now() + timezone.timedelta(
            hours=24
        )
        profile.save()

        # Send verification email in the background
        verify_url = (
            f"{settings.BASE_URL.rstrip('/')}/api/profile/verify"
            f"?token={profile.verification_token}"
        )
        send_verification_email_task.delay(
            recipient_email=profile.email,
            subject=VERIFICATION_EMAIL_SUBJECT,
            content=VERIFICATION_EMAIL_BODY.format(url=verify_url),
        )

        return Response(
            {"message": "Registration successful. Please verify your email."},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )
