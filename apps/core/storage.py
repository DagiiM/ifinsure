"""Authorization gateway for existing local media, inspired by iFinsta storage.

File names are not authorization tokens. Every request resolves a registered
domain object before accessing storage. Unknown uploads are denied by default.
"""
from pathlib import PurePosixPath, Path
from urllib.parse import quote
import mimetypes

from django.apps import apps
from django.conf import settings
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse
from django.utils.http import content_disposition_header
from django.urls import reverse

# Model, file field, parent scope, public catalogue flag, document-library flag.
REGISTRY = (
    ("claims.ClaimDocument", "file", ("claim__claimant", "claim__assigned_adjuster"), False, True),
    ("policies.PolicyDocument", "file", ("policy__customer", "policy__agent"), False, True),
    ("crm.CustomerDocument", "file", ("customer__user", "customer__assigned_agent"), False, True),
    ("payments.PaymentProof", "proof_image", ("payment__user",), False, True),
    ("crm.Communication", "attachment", ("performed_by",), False, False),
    ("crm.InsuranceProvider", "contract_document", (), False, True),
    ("accounts.Profile", "avatar", ("user",), False, False),
    ("crm.InsuranceProvider", "logo", (), True, False),
    ("crm.InsuranceProduct", "brochure", (), True, False),
    ("crm.InsuranceProduct", "policy_wording", (), True, False),
    ("integrations.IntegrationProvider", "logo", (), True, False),
)

def authorized_records(entry, user):
    label, field, scopes, public, _ = entry
    model = apps.get_model(label)
    qs = model.objects.filter(is_active=True).exclude(**{field: ""}).exclude(**{field + "__isnull": True})
    # Exclude attachments of archived parent records.
    for parent in {scope.split("__")[0] for scope in scopes if "__" in scope}:
        qs = qs.filter(**{parent + "__is_active": True, parent + "__trashed_at__isnull": True})
    if public:
        return qs
    if not user.is_authenticated or not user.is_active:
        return qs.none()
    if user.is_superuser or (getattr(user, "is_staff_member", False) and user.has_perm(f"{model._meta.app_label}.view_{model._meta.model_name}")):
        return qs
    if not scopes:
        return qs.none()
    condition = Q()
    for scope in scopes:
        condition |= Q(**{scope: user})
    return qs.filter(condition)

def resolve_file(user, name):
    if not name or "\\" in name or any(part in ("", ".", "..") for part in name.split("/")):
        raise Http404
    for entry in REGISTRY:
        field = entry[1]
        obj = authorized_records(entry, user).filter(**{field: name}).first()
        if obj is not None:
            return obj, getattr(obj, field), entry[3], field
    raise Http404

def file_response(request, obj, file, public, field):
    # Confirm the path is inside MEDIA_ROOT even for a symlink or legacy record.
    root = Path(settings.MEDIA_ROOT).resolve()
    path = (root / file.name).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise Http404
    filename = PurePosixPath(file.name).name
    mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    inline = field in ("avatar", "logo") and mime in ("image/png", "image/jpeg", "image/gif", "image/webp")
    if not inline:
        mime = "application/octet-stream"
    if not public:
        from apps.core.models import AuditLog
        AuditLog.log_action(request.user, "VIEW", obj, changes={"operation": "document_download"}, request=request)
    if getattr(settings, "STORAGE_ACCEL_REDIRECT", False):
        response = HttpResponse(content_type=mime)
        response["X-Accel-Redirect"] = "/media-internal/" + quote(path.relative_to(root).as_posix(), safe="/")
        response["Content-Disposition"] = content_disposition_header(not inline, filename)
    else:
        response = FileResponse(path.open("rb"), as_attachment=not inline, filename=filename, content_type=mime)
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response

def library_rows(user, query='', category=''):
    rows = []
    for entry in REGISTRY:
        if not entry[4]:
            continue
        label = apps.get_model(entry[0])._meta.verbose_name.title()
        if category and category != label:
            continue
        qs = authorized_records(entry, user)
        if query:
            condition = Q(**{entry[1] + "__icontains": query})
            field_names = {field.name for field in qs.model._meta.get_fields()}
            for name in ("title", "description"):
                if name in field_names:
                    condition |= Q(**{name + "__icontains": query})
            qs = qs.filter(condition)
        for obj in qs.order_by("-created_at", "pk")[:100]:
            file = getattr(obj, entry[1])
            rows.append({"name": PurePosixPath(file.name).name, "title": getattr(obj, "title", "") or PurePosixPath(file.name).name, "category": label,
                         "description": getattr(obj, "description", ""), "created": obj.created_at,
                         "url": reverse("protected_media", kwargs={"name": file.name})})
    return sorted(rows, key=lambda row: row["created"], reverse=True)
