from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from rest_framework import status

from profiles.models import Profile


class ProfileAdminTestCase(TestCase):
    def setUp(self):
        self.changelist_url = reverse("admin:profiles_profile_changelist")
        self.profile = Profile.objects.create(
            line_user_id="U_admin_test",
            student_id="6422781234",
            email="test@docchula.com",
            status=Profile.Status.VERIFIED,
        )
        Profile.objects.create(
            line_user_id="U_other",
            student_id="6422789999",
            email="other@docchula.com",
        )

    def login_as_superuser(self):
        admin_user = get_user_model().objects.create_superuser(
            username="admin", email="admin@docchula.com", password="not-a-real-password"
        )
        self.client.force_login(admin_user)

    def test_changelist_requires_login(self):
        """
        Anonymous users should be redirected to the admin login page.
        """
        response = self.client.get(self.changelist_url)

        self.assertEqual(response.status_code, status.HTTP_302_FOUND)
        self.assertIn(reverse("admin:login"), response.url)

    def test_changelist_shows_profiles(self):
        """
        A superuser should see the profile list.
        """
        self.login_as_superuser()

        response = self.client.get(self.changelist_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertContains(response, "6422781234")
        self.assertContains(response, "6422789999")

    def test_search_by_student_id(self):
        """
        Searching by student ID should return only the matching profile.
        """
        self.login_as_superuser()

        response = self.client.get(self.changelist_url, {"q": "6422781234"})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertContains(response, "6422781234")
        self.assertNotContains(response, "6422789999")

    def test_delete_profile(self):
        """
        A superuser should be able to delete a profile,
        e.g. when a student moves to a new LINE account.
        """
        self.login_as_superuser()
        delete_url = reverse("admin:profiles_profile_delete", args=[self.profile.pk])

        response = self.client.post(delete_url, {"post": "yes"})

        self.assertEqual(response.status_code, status.HTTP_302_FOUND)
        self.assertFalse(Profile.objects.filter(pk=self.profile.pk).exists())
