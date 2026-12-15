from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
import logging


logger = logging.getLogger(__name__)


VERIFICATION_EMAIL_SUBJECT = "[MDCU Connect] ยืนยันอีเมลเพื่อเริ่มใช้งาน"
VERIFICATION_EMAIL_BODY = (
    "สวัสดีครับ\n\n"
    "กรุณากดลิงก์ด้านล่างนี้เพื่อยืนยันอีเมลสำหรับเข้าใช้งาน MDCU Connect[OA]\n\n"
    "{url}\n\n"
    "ลิงก์นี้สามารถกดได้ภายใน 24 ชั่วโมง\n"
    "หากคุณไม่ได้ลงทะเบียน สามารถเพิกเฉยต่ออีเมลฉบับนี้ได้\n\n"
)


@shared_task
def send_verification_email(email, token):
    url = f"{settings.BASE_URL.rstrip('/')}/api/profile/verify?token={token}"

    send_mail(
        subject=VERIFICATION_EMAIL_SUBJECT,
        message=VERIFICATION_EMAIL_BODY.format(url=url),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[email],
    )
    logger.info("verification email sent")
