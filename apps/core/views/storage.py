"""Document library and protected legacy media URLs."""
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.views.decorators.http import require_safe
from apps.core.storage import resolve_file, file_response, library_rows

@require_safe
def protected_media(request, name):
    obj, file, public, field = resolve_file(request.user, name)
    return file_response(request, obj, file, public, field)

@login_required
@require_safe
def document_library(request):
    return render(request, "core/documents.html", {"documents": library_rows(request.user)})
