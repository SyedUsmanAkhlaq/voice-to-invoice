from django.contrib.auth.password_validation import validate_password
from django.db import IntegrityError, transaction
from rest_framework import serializers

from apps.accounts.models import Company, Membership, Role, User


class CompanySerializer(serializers.ModelSerializer):
    class Meta:
        model = Company
        fields = ["id", "name", "currency", "tax_rate_percent"]

    def validate_currency(self, value):
        value = value.upper()
        if len(value) != 3 or not value.isalpha():
            raise serializers.ValidationError("Use a 3 letter ISO code such as USD.")
        return value


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)
    company_name = serializers.CharField(max_length=200)

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return value.lower()

    def validate_password(self, value):
        validate_password(value)
        return value

    @transaction.atomic  # all three rows are created, or none of them
    def create(self, data):
        try:
            user = User.objects.create_user(data["email"], data["password"])
        except IntegrityError as exc:  # two sign-ups with the same email at once
            raise serializers.ValidationError({"email": "Already registered."}) from exc
        company = Company.objects.create(name=data["company_name"])
        return Membership.objects.create(user=user, company=company, role=Role.OWNER)


class MembershipSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)
    company = CompanySerializer(read_only=True)

    class Meta:
        model = Membership
        fields = ["id", "email", "company", "role", "is_active"]


class AddMemberSerializer(serializers.Serializer):
    """
    Owner adds a colleague. For a new email we need a temporary password.
    A production app would email an invite link instead.
    """

    email = serializers.EmailField()
    role = serializers.ChoiceField(choices=Role.choices)
    password = serializers.CharField(write_only=True, required=False)

    def validate_password(self, value):
        validate_password(value)  # must run here so a weak password is a 400, not a 500
        return value

    @transaction.atomic
    def create(self, data):
        company = self.context["request"].membership.company
        user = User.objects.filter(email__iexact=data["email"]).first()
        if user is None:
            password = data.get("password")
            if not password:
                raise serializers.ValidationError({"password": "Required for a new user."})
            user = User.objects.create_user(data["email"], password)
        # An existing user's password is never touched by another company's owner.
        membership, created = Membership.objects.get_or_create(
            user=user, company=company, defaults={"role": data["role"]}
        )
        if not created:
            raise serializers.ValidationError({"email": "Already a member of this company."})
        return membership


class UpdateMemberSerializer(serializers.ModelSerializer):
    class Meta:
        model = Membership
        fields = ["role", "is_active"]

    def validate(self, attrs):
        member = self.instance
        loses_owner = attrs.get("role", member.role) != Role.OWNER or not attrs.get(
            "is_active", member.is_active
        )
        if member.role == Role.OWNER and member.is_active and loses_owner:
            others = Membership.objects.filter(
                company=member.company, role=Role.OWNER, is_active=True
            ).exclude(pk=member.pk)
            if not others.exists():
                raise serializers.ValidationError("A company needs at least one active owner.")
        return attrs
