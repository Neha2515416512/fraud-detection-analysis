from django.urls import path

from dashboard import views

urlpatterns = [
    path("", views.home, name="home"),
    path("jobs/<uuid:job_id>/", views.job_page, name="job_page"),
    path("jobs/<uuid:job_id>/status/", views.job_status, name="job_status"),
    path("results/<uuid:result_id>/", views.results, name="results"),
    path("results/<uuid:result_id>/download/", views.download_results, name="download_results"),
    path("template.csv", views.download_template, name="download_template"),
    path("example-input.xlsx", views.download_example_input, name="download_example_input"),
]
