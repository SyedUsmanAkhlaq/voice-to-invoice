from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.permissions import IsCompanyMember
from apps.sync import services


class ChangesQuery(serializers.Serializer):
    since = serializers.IntegerField(min_value=0, default=0)
    limit = serializers.IntegerField(min_value=1, max_value=500, default=200)


class OperationSerializer(serializers.Serializer):
    op_id = serializers.UUIDField()
    entity = serializers.ChoiceField(choices=list(services.PUSH))
    action = serializers.ChoiceField(choices=["create", "update"])
    id = serializers.UUIDField()
    base_version = serializers.IntegerField(required=False)
    data = serializers.DictField()

    def validate(self, attrs):
        if attrs["action"] == "update" and "base_version" not in attrs:
            raise serializers.ValidationError({"base_version": "Required for an update."})
        return attrs


class PushSerializer(serializers.Serializer):
    operations = OperationSerializer(many=True, max_length=100)


class ChangesView(APIView):
    permission_classes = [IsCompanyMember]

    @extend_schema(
        parameters=[OpenApiParameter("since", int), OpenApiParameter("limit", int)],
        responses={200: None},
    )
    def get(self, request):
        query = ChangesQuery(data=request.query_params)
        query.is_valid(raise_exception=True)
        return Response(
            services.changes_since(
                request.membership, context={"request": request}, **query.validated_data
            )
        )


class PushView(APIView):
    permission_classes = [IsCompanyMember]

    @extend_schema(request=PushSerializer, responses={200: None})
    def post(self, request):
        serializer = PushSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        context = {"request": request}
        # Each operation succeeds or fails on its own, in the order the device made them.
        results = [
            services.apply_operation(op, context) for op in serializer.validated_data["operations"]
        ]
        return Response({"results": results})
