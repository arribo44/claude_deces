from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),
    path('accounts/login/', auth_views.LoginView.as_view(template_name='registration/login.html'), name='login'),
    path('accounts/logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('backoffice/import/', include('imports.urls')),
    path('backoffice/donnees/', include('databrowse.urls')),
    path('backoffice/donnees-prod/', include('donnees_prod.urls')),
    path('backoffice/diagnostic/', include('diagnostics.urls')),
    path('backoffice/preparation/', include('preparation.urls')),
    path('backoffice/prenoms/', include('prenoms.urls')),
    path('backoffice/export/', include('export.urls')),
    path('backoffice/referentiel/', include('referentiel.urls')),
    path('backoffice/logs/', include('logs.urls')),
    path('deces/', include('deces.urls')),
    path('', include('stats.urls')),
]
