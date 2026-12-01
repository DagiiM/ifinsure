"""Document library and protected legacy media URLs."""
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.apps import apps
from django.core.paginator import Paginator
from django.views.decorators.cache import never_cache
from apps.core.storage import REGISTRY
from django.views.decorators.http import require_safe
from apps.core.storage import resolve_file, file_response, library_rows

@require_safe
def protected_media(request, name):
    obj, file, public, field = resolve_file(request.user, name)
    return file_response(request, obj, file, public, field)

@login_required
@never_cache
@require_safe
def document_library(request):
    query = request.GET.get("q", "").strip()[:150]
    categories = sorted({apps.get_model(entry[0])._meta.verbose_name.title() for entry in REGISTRY if entry[4]})
    category = request.GET.get("category", "")
    if category not in categories:
        category = ""
    rows = library_rows(request.user, query, category)
    page = Paginator(rows, 20).get_page(request.GET.get("page", "1"))
    return render(request, "core/documents.html", {"documents": page.object_list, "page": page,
        "query": query, "category": category, "categories": categories, "result_count": len(rows)})
