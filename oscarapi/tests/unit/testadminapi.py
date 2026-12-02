from unittest import skipIf, skipUnless

from django.contrib.auth import get_user_model
from django.test import RequestFactory
from django.urls import reverse, NoReverseMatch

from oscarapi import settings
from oscarapi import urls
from oscarapi.tests.utils import APITest

from oscarapi.permissions import APIAdminPermission

User = get_user_model()


@skipUnless(settings.BLOCK_ADMIN_API_ACCESS, "Admin API is disabled")
class AdminAPIDisabledTest(APITest):
    def test_root_view(self):
        "The admin api views should not be in the root view"
        self.response = self.get(reverse("api-root"))
        self.response.assertStatusEqual(200)
        # so the admin api is not shown in the root view
        self.assertNotIn("admin", self.response.data)

        # even when we are logged in as admin
        self.login("admin", "admin")
        self.response = self.get(reverse("api-root"))
        self.response.assertStatusEqual(200)
        self.assertNotIn("admin", self.response.data)

    def test_deprecated_category_bulk_url_is_blocked(self):
        self.login("admin", "admin")
        self.response = self.get("category-bulk-deprecated")
        self.response.assertStatusEqual(403)

        self.client.logout()
        self.response = self.get("category-bulk-deprecated")
        self.assertIn(self.response.status_code, (401, 403))

    def test_urlconf(self):
        "The admin api urls should not be registered"
        # let's check that by reversing the first one
        first_admin_pattern = urls.admin_urlpatterns[0]
        with self.assertRaises(NoReverseMatch):
            reverse(first_admin_pattern.name)

    def test_api_admin_permission(self):
        permission = APIAdminPermission()
        request = RequestFactory()

        # nobody can't access the admin api
        request.user = User.objects.get(username="nobody")
        self.assertTrue(
            permission.disallowed_by_setting_and_request(request),
            "a non staff user can't access the admin api",
        )

        # and a staff user can't access it either when
        # OSCARAPI_BLOCK_ADMIN_API_ACCESS=True
        request.user = User.objects.get(username="admin")
        self.assertTrue(
            permission.disallowed_by_setting_and_request(request),
            "a staff user can't access the admin api with "
            "OSCARAPI_BLOCK_ADMIN_API_ACCESS=True",
        )


@skipIf(settings.BLOCK_ADMIN_API_ACCESS, "Admin API is enabled")
class AdminAPIEnabledTest(APITest):
    def test_root_view(self):
        "The admin api views should be available in the root view"
        self.response = self.get(reverse("api-root"))
        self.response.assertStatusEqual(200)
        # so the admin api is not shown in the root view as we are not logged in as staff user
        self.assertNotIn("admin", self.response.data)

        # now we are
        self.login("admin", "admin")
        self.response = self.get(reverse("api-root"))
        self.response.assertStatusEqual(200)
        self.assertIn("admin", self.response.data)

        # Make sure all admin api's are in the list
        admin_apis = [
            "productclasses",
            "products",
            "categories",
            "orders",
            "partners",
            "users",
            "attributeoptiongroups",
            "baskets",
        ]

        for api in admin_apis:
            self.assertIn(api, self.response.data["admin"])

    def test_urlconf(self):
        "The admin api urls should be reversable"
        # let's check that by reversing the first one
        first_admin_pattern = urls.admin_urlpatterns[0]
        reverse(first_admin_pattern.name)

    def test_api_admin_permission(self):
        permission = APIAdminPermission()
        request = RequestFactory()

        # nobody can't access the admin api
        request.user = User.objects.get(username="nobody")
        self.assertTrue(
            permission.disallowed_by_setting_and_request(request),
            "a non staff user can't access the admin api",
        )

        # but a staff user can
        request.user = User.objects.get(username="admin")
        self.assertFalse(
            permission.disallowed_by_setting_and_request(request),
            "a staff user can access the admin api",
        )
