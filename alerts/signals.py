"""
A signal is Django's way of saying "tell me when this happens".

Here: whenever a single reading is saved, compare it with the limits. File
uploads save many readings at once, which skips signals, so
readings/importer.py calls create_alerts itself.
"""

from django.db.models.signals import post_save
from django.dispatch import receiver

from readings.models import Reading

from .services import update_alerts_for


@receiver(post_save, sender=Reading)
def check_saved_reading(sender, instance, raw, **kwargs):
    # "raw" means Django is restoring a backup, which has its own alerts.
    if not raw:
        update_alerts_for(instance)
