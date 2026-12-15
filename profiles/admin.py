from django.contrib import admin

from .models import Profile


# Register your models here.
@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("student_id", "email", "status", "line_user_id")
    list_filter = ("status",)
    search_fields = ("student_id", "email", "line_user_id")
    # Tokens are only set by the register flow, not edited by hand
    readonly_fields = ("verification_token", "verification_token_expires_at")
