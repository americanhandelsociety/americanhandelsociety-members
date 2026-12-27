import logging
from datetime import datetime, timezone

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers, status
from rest_framework.authentication import TokenAuthentication
from rest_framework.generics import GenericAPIView
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

from americanhandelsociety_app.models import Member

logger = logging.getLogger(__name__)


class MemberRenewalSerializer(serializers.ModelSerializer):
    confirmed_member_email = serializers.EmailField(required=False)

    class Meta:
        model = Member
        fields = [
            "email",
            "membership_type",
            "first_name",
            "last_name",
            "confirmed_member_email",
        ]
        # overwrite model constraints: (1) "membership_type" MUST BE included, and (2) do not apply email unique constraint
        extra_kwargs = {
            "membership_type": {"required": True, "allow_blank": False},
            "email": {"validators": []},
        }

    def to_internal_value(self, data):
        data_copy = data.copy()
        raw_membership_type = data.get("membership_type")

        if isinstance(raw_membership_type, str):
            parsed = Member.MembershipType.parse_from_string(raw_membership_type)
            if not parsed:
                raise serializers.ValidationError(
                    {
                        "membership_type": [
                            f"Unrecognized membership type: '{raw_membership_type}'"
                        ]
                    }
                )
            data_copy["membership_type"] = parsed

        return super().to_internal_value(data_copy)


class MembershipRenewalWebhook(GenericAPIView):
    authentication_classes = [TokenAuthentication]
    permission_classes = [IsAdminUser]
    serializer_class = MemberRenewalSerializer

    def handle_error(self, error: dict, status_code: int = status.HTTP_400_BAD_REQUEST):
        logger.error(error)
        return Response(error, status=status_code)

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        email = data.get("confirmed_member_email") or data["email"]

        try:
            member = Member.objects.get(email=email)
        except Member.DoesNotExist:
            msg = f"ObjectDoesNotExist: Cannot find a Member with email '{email}'"
            return self.handle_error({"error": {"message": msg}})

        member.is_active = True
        member.date_of_last_membership_payment = datetime.now(timezone.utc)
        member.membership_type = data["membership_type"]

        if "first_name" in data:
            member.first_name = data["first_name"]
        if "last_name" in data:
            member.last_name = data["last_name"]

        try:
            member.full_clean()
        except DjangoValidationError as e:
            return self.handle_error({"error": {"message": e.messages}})

        member.save()

        logger.info(f"Successful renewal! Member id starts with: {str(member.id)[0:8]}")

        return Response(
            {
                "member_email": email,
                "date_of_last_membership_payment": member.date_of_last_membership_payment,
                "is_active": True,
            },
            status=status.HTTP_200_OK,
        )
