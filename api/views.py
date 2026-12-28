"""
The API. Every address is read-only, except the one for tokens.

Each list uses the same "visible_to" rule as the website, so operators and
customers only receive data of their assigned STPs.
"""

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, permissions, status
from rest_framework.authtoken.models import Token
from rest_framework.authtoken.serializers import AuthTokenSerializer
from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from alerts.models import Alert
from analytics.efficiency import efficiency_by_stp
from analytics.forms import EfficiencyForm, WindowField
from dashboard.forms import DashboardForm
from dashboard.services import build_dashboard
from readings.models import Reading
from stations.filters import STPFilter
from stations.models import STP, Site

from . import serializers
from .filters import AlertAPIFilter, ReadingAPIFilter, SiteAPIFilter


class VisibleQuerysetMixin:
    """Limit "queryset" to what the logged-in user may see."""

    def get_queryset(self):
        return super().get_queryset().visible_to(self.request.user)


# --- Lists and details -------------------------------------------------------


class STPListView(VisibleQuerysetMixin, generics.ListAPIView):
    """List STPs."""

    queryset = STP.objects.select_related("state")
    serializer_class = serializers.STPSerializer
    filterset_class = STPFilter


class STPDetailView(VisibleQuerysetMixin, generics.RetrieveAPIView):
    """Get one STP with its monitoring sites."""

    queryset = STP.objects.select_related("state").prefetch_related("sites__stp")
    serializer_class = serializers.STPDetailSerializer


class SiteListView(VisibleQuerysetMixin, generics.ListAPIView):
    """List monitoring sites. "expected_interval" is in minutes."""

    # "pk" at the end keeps the order fixed, so pages never overlap.
    queryset = Site.objects.select_related("stp").order_by("stp__name", "site_type", "pk")
    serializer_class = serializers.SiteSerializer
    filterset_class = SiteAPIFilter


class ReadingListView(VisibleQuerysetMixin, generics.ListAPIView):
    """List readings, newest first. "null" means the value was not measured."""

    queryset = Reading.objects.select_related("site__stp").order_by("-reading_at", "-pk")
    serializer_class = serializers.ReadingSerializer
    filterset_class = ReadingAPIFilter


class ReadingDetailView(VisibleQuerysetMixin, generics.RetrieveAPIView):
    """Get one reading."""

    queryset = Reading.objects.select_related("site__stp")
    serializer_class = serializers.ReadingSerializer


class AlertListView(VisibleQuerysetMixin, generics.ListAPIView):
    """List water quality alerts, newest reading first."""

    queryset = Alert.objects.select_related("reading__site__stp", "parameter")
    serializer_class = serializers.AlertSerializer
    filterset_class = AlertAPIFilter


# --- Calculated results ------------------------------------------------------


def query(name, description, type=OpenApiTypes.STR, **options):
    """Describe one filter on the documentation page."""
    return OpenApiParameter(name, type, description=description, **options)


PERIOD_FILTERS = [
    query("from_date", "First day. Default: 29 days ago.", OpenApiTypes.DATE),
    query("to_date", "Last day. Default: today.", OpenApiTypes.DATE),
    query("state", "State number.", OpenApiTypes.INT),
    query("stp", "STP number.", OpenApiTypes.INT),
]


def valid_form(form):
    """Return the form, or answer "400 Bad Request" with its error messages."""
    if not form.is_valid():
        raise ValidationError(form.errors)
    return form


class DashboardView(generics.GenericAPIView):
    """Get the dashboard's statistics and chart numbers."""

    serializer_class = serializers.DashboardSerializer
    pagination_class = None

    @extend_schema(
        parameters=[
            *PERIOD_FILTERS,
            query("site_type", "Type of site.", enum=Site.SiteType.values),
            query("category", "Category of STP.", enum=STP.Category.values),
            query("min_capacity", "Lowest capacity in MLD.", OpenApiTypes.NUMBER),
            query("max_capacity", "Highest capacity in MLD.", OpenApiTypes.NUMBER),
        ]
    )
    def get(self, request):
        form = valid_form(DashboardForm(request.query_params, user=request.user))
        chosen = form.cleaned_data
        dashboard = build_dashboard(
            form.chosen_stps(), form.start, form.end, chosen["site_type"]
        )
        result = {
            "from_date": chosen["from_date"],
            "to_date": chosen["to_date"],
            "statistics": dashboard["cards"],
            "charts": dashboard["charts"],
        }
        return Response(self.get_serializer(result).data)


class EfficiencyView(generics.GenericAPIView):
    """
    List treatment efficiency by STP.

    Each outlet reading is compared with the closest inlet reading of the same
    STP, at most "window" minutes apart. A negative reduction means the outlet
    was worse than the inlet.
    """

    queryset = STP.objects.none()  # The filter form chooses the STPs.
    serializer_class = serializers.EfficiencySerializer
    filter_backends = []

    @extend_schema(
        parameters=[
            *PERIOD_FILTERS,
            query(
                "window",
                f"Matching window in minutes. Default: {WindowField.DEFAULT}.",
                OpenApiTypes.INT,
                enum=[minutes for minutes, _ in WindowField.CHOICES],
            ),
            query("page", "Page number.", OpenApiTypes.INT),
            query("page_size", "Results per page.", OpenApiTypes.INT),
        ],
        responses=serializers.EfficiencySerializer(many=True),
    )
    def get(self, request):
        form = valid_form(EfficiencyForm(request.query_params, user=request.user))
        # Take one page of STPs first, so only those are calculated.
        stps = self.paginate_queryset(form.chosen_stps())
        rows = efficiency_by_stp(stps, form.start, form.end, form.cleaned_data["window"])
        results = [self.describe(row) for row in rows]
        return self.get_paginated_response(self.get_serializer(results, many=True).data)

    @staticmethod
    def describe(row):
        def rounded(number):
            return None if number is None else round(number, 2)

        return {
            "stp": row["stp"].pk,
            "stp_code": row["stp"].code,
            "stp_name": row["stp"].name,
            "average_reduction_percent": rounded(row["overall"]),
            "parameters": [
                {
                    "parameter": code,
                    "matched_readings": summary.count,
                    "inlet_average": rounded(summary.inlet),
                    "outlet_average": rounded(summary.outlet),
                    "reduction_percent": rounded(summary.efficiency),
                }
                for code, summary in row["summaries"].items()
            ],
        }


# --- Tokens ------------------------------------------------------------------


class TokenView(ObtainAuthToken):
    """A token replaces the username and password in a program's requests."""

    throttle_classes = [ScopedRateThrottle]  # Slows down password guessing.
    throttle_scope = "token"

    def get_permissions(self):
        if self.request.method == "POST":
            return [permissions.AllowAny()]
        return [permissions.IsAuthenticated()]

    @extend_schema(
        request=AuthTokenSerializer, responses=serializers.TokenSerializer, auth=[]
    )
    def post(self, request, *args, **kwargs):
        """Get your token by sending your username and password."""
        return super().post(request, *args, **kwargs)

    @extend_schema(request=None, responses={204: None})
    def delete(self, request):
        """Delete your token. Programs that use it stop working at once."""
        Token.objects.filter(user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
