from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from apps.accounts.models import Company, Membership, User


@admin.register(User)
class EmailUserAdmin(UserAdmin):
    # The stock admin expects a username, which this user model doesn't have.
    ordering = ["email"]
    list_display = ["email", "is_staff", "is_active"]
    search_fields = ["email"]
    fieldsets = [
        (None, {"fields": ["email", "password"]}),
        ("Permissions", {"fields": ["is_active", "is_staff", "is_superuser", "groups"]}),
    ]
    add_fieldsets = [(None, {"fields": ["email", "password1", "password2"]})]


admin.site.register(Company)
admin.site.register(Membership)
