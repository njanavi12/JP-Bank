from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('djangoapp.urls')),
]

if settings.DEBUG:
    # Only profile photos are public. Aadhaar documents are NOT served here;
    # they are only available through the permission-checked download view. Offer banners are public marketing images.
    urlpatterns += static(settings.MEDIA_URL + 'profile_photos/',
                          document_root=settings.MEDIA_ROOT / 'profile_photos')
    urlpatterns += static(settings.MEDIA_URL + 'offer_banners/',
                          document_root=settings.MEDIA_ROOT / 'offer_banners')
