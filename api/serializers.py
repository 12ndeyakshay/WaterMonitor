"""Serializers turn database objects into JSON."""

from rest_framework import serializers

from alerts.models import Alert
from analytics.availability import site_status
from readings.models import Reading
from stations.models import STP, Site


class SiteSerializer(serializers.ModelSerializer):
    stp_name = serializers.CharField(source="stp.name")
    connection = serializers.SerializerMethodField()

    class Meta:
        model = Site
        fields = [
            "id",
            "stp",
            "stp_name",
            "name",
            "code",
            "site_type",
            "is_active",
            "connection",
            "expected_interval",
            "installation_date",
            "last_data_received",
        ]

    def get_connection(self, site) -> str:
        """Right now: online, offline, unscheduled or inactive."""
        return site_status(site) if site.is_active else "inactive"


class STPSerializer(serializers.ModelSerializer):
    state_name = serializers.CharField(source="state.name")

    class Meta:
        model = STP
        fields = [
            "id",
            "name",
            "code",
            "state",
            "state_name",
            "city",
            "address",
            "capacity_mld",
            "phase",
            "category",
            "status",
            "installation_date",
            "created_at",
            "updated_at",
        ]


class STPDetailSerializer(STPSerializer):
    sites = SiteSerializer(many=True)

    class Meta(STPSerializer.Meta):
        fields = [*STPSerializer.Meta.fields, "sites"]


class ReadingSerializer(serializers.ModelSerializer):
    site_code = serializers.CharField(source="site.code")
    site_type = serializers.CharField(source="site.site_type")
    stp = serializers.IntegerField(source="site.stp_id")
    stp_name = serializers.CharField(source="site.stp.name")

    class Meta:
        model = Reading
        fields = [
            "id",
            "site",
            "site_code",
            "site_type",
            "stp",
            "stp_name",
            "reading_at",
            *Reading.PARAMETER_FIELDS,
            "created_at",
            "updated_at",
        ]


class AlertSerializer(serializers.ModelSerializer):
    stp = serializers.IntegerField(source="reading.site.stp_id")
    stp_name = serializers.CharField(source="reading.site.stp.name")
    site = serializers.IntegerField(source="reading.site_id")
    site_code = serializers.CharField(source="reading.site.code")
    site_type = serializers.CharField(source="reading.site.site_type")
    reading_at = serializers.DateTimeField(source="reading.reading_at")
    parameter = serializers.CharField(source="parameter.code")
    unit = serializers.CharField(source="parameter.unit")

    class Meta:
        model = Alert
        fields = [
            "id",
            "stp",
            "stp_name",
            "site",
            "site_code",
            "site_type",
            "reading",
            "reading_at",
            "parameter",
            "unit",
            "observed_value",
            "min_allowed",
            "max_allowed",
            "status",
            "created_at",
        ]


# The serializers below describe calculated results, which are not in a table.


class ParameterEfficiencySerializer(serializers.Serializer):
    parameter = serializers.CharField()
    matched_readings = serializers.IntegerField()
    inlet_average = serializers.FloatField(allow_null=True)
    outlet_average = serializers.FloatField(allow_null=True)
    reduction_percent = serializers.FloatField(allow_null=True)


class EfficiencySerializer(serializers.Serializer):
    stp = serializers.IntegerField()
    stp_code = serializers.CharField()
    stp_name = serializers.CharField()
    average_reduction_percent = serializers.FloatField(allow_null=True)
    parameters = ParameterEfficiencySerializer(many=True)


class StatisticsSerializer(serializers.Serializer):
    stps = serializers.IntegerField()
    active_stps = serializers.IntegerField()
    sites = serializers.IntegerField()
    online_sites = serializers.IntegerField()
    offline_sites = serializers.IntegerField()
    readings = serializers.IntegerField()
    todays_readings = serializers.IntegerField()
    alerts = serializers.IntegerField(help_text="Unresolved alerts")


class SeriesSerializer(serializers.Serializer):
    key = serializers.CharField()
    name = serializers.CharField()
    values = serializers.ListField(child=serializers.FloatField(allow_null=True))


class ChartSerializer(serializers.Serializer):
    id = serializers.CharField()
    title = serializers.CharField()
    labels = serializers.ListField(child=serializers.CharField())
    series = SeriesSerializer(many=True)


class DashboardSerializer(serializers.Serializer):
    from_date = serializers.DateField()
    to_date = serializers.DateField()
    statistics = StatisticsSerializer()
    charts = ChartSerializer(many=True)


class TokenSerializer(serializers.Serializer):
    token = serializers.CharField()
