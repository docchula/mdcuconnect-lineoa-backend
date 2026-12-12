from django.core import mail
from django.test import TestCase, override_settings

from website.tasks import send_verification_email_task


@override_settings(
    EMAIL_HOST_USER="resend",
    DEFAULT_FROM_EMAIL="MDCU Connect <noreply@mdcuconnect.docchula.com>",
)
class SendVerificationEmailTaskTestCase(TestCase):
    def test_send_from_default_from_email(self):
        """
        The email should be sent from DEFAULT_FROM_EMAIL, not from the
        SMTP login (EMAIL_HOST_USER is "resend" when using Resend).
        """
        # Act
        send_verification_email_task(
            recipient_email="test@docchula.com",
            subject="Verify",
            content="Click the link",
        )

        # Assert
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertEqual(
            email.from_email, "MDCU Connect <noreply@mdcuconnect.docchula.com>"
        )
        self.assertEqual(email.to, ["test@docchula.com"])
        self.assertEqual(email.subject, "Verify")
        self.assertEqual(email.body, "Click the link")
