from django.contrib import admin
from rest_framework.authtoken.models import TokenProxy

# The library lists every user's token in /admin/. A token works like a
# password, so nobody else should be able to read it.
admin.site.unregister(TokenProxy)
