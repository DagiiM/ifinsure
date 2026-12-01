from django.shortcuts import redirect, get_object_or_404
from django.contrib import messages
from apps.payments.models.checkout import InvoiceCheckout
from apps.payments.services.ifinpay_service import enabled, start_checkout, reconcile_invoice
from django.db.models import Q, Sum, Count

from apps.core.views.base import (
    BaseView, BaseTemplateView, BaseListView, BaseDetailView, BaseCreateView
)
from apps.core.mixins import CustomerRequiredMixin, StaffRequiredMixin
from .models import Invoice, Payment
from .forms import InvoiceCreateForm, PaymentRecordForm, InvoiceFilterForm
from .services import BillingService


# Customer Views
class InvoiceListView(CustomerRequiredMixin, BaseListView):
    """List invoices for the current customer."""
    model = Invoice
    template_name = 'billing/invoices.html'
    context_object_name = 'invoices'
    page_title = 'My Invoices'
    
    def get_queryset(self):
        qs = super().get_queryset().filter(
            customer=self.request.user,
            is_active=True
        ).select_related('policy', 'policy__product')
        
        status = self.request.GET.get('status')
        if status:
            qs = qs.filter(status=status)
        
        return qs
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['filter_form'] = InvoiceFilterForm(self.request.GET)
        
        # Summary stats
        qs = Invoice.objects.filter(customer=self.request.user, is_active=True)
        due = Q(status__in=['pending', 'partial', 'overdue'])
        context.update(qs.aggregate(
            total_due=Sum('amount', filter=due) - Sum('paid_amount', filter=due),
            overdue_count=Count('pk', filter=Q(status='overdue')),
        ))
        context['total_due'] = context['total_due'] or 0
        return context


class InvoiceDetailView(CustomerRequiredMixin, BaseDetailView):
    """View invoice details."""
    model = Invoice
    template_name = 'billing/invoice_detail.html'
    context_object_name = 'invoice'
    
    def get_queryset(self):
        return Invoice.objects.filter(
            customer=self.request.user, is_active=True
        ).select_related('policy', 'policy__product')
    
    def get_page_title(self):
        return f"Invoice: {self.object.invoice_number}"
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['payments'] = self.object.payments.all()
        context['payment_form'] = PaymentRecordForm(invoice=self.object)
        return context


class CustomerPaymentView(CustomerRequiredMixin, BaseTemplateView):
    """Hosted checkout; an authenticated engine read establishes settlement."""
    template_name = 'billing/checkout.html'
    page_title = 'Invoice payment'

    def get_invoice(self):
        return get_object_or_404(Invoice, pk=self.kwargs['invoice_pk'], customer=self.request.user, is_active=True)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        invoice = self.get_invoice()
        context.update(invoice=invoice, checkout_enabled=enabled(),
                       intent=InvoiceCheckout.objects.filter(invoice=invoice).first())
        return context

    def post(self, request, *args, **kwargs):
        invoice = self.get_invoice()
        try:
            if request.POST.get("action") == "refresh":
                intent = reconcile_invoice(invoice.pk, request.user)
                if intent.allocation_id:
                    messages.success(request, "Sandbox payment verified.")
                else:
                    messages.info(request, "Payment has not been confirmed.")
            elif request.POST.get("action") == "start":
                url = start_checkout(invoice.pk, request.user)
                if url:
                    return redirect(url)
                messages.success(request, "Sandbox payment verified.")
            else:
                messages.error(request, "Invalid payment action.")
        except Exception:
            messages.error(request, "Payment is unavailable or its outcome is uncertain. Check status before retrying.")
        return redirect("billing:pay", invoice_pk=invoice.pk)


# Staff Views
class StaffInvoiceListView(StaffRequiredMixin, BaseListView):
    """List all invoices for staff."""
    model = Invoice
    template_name = 'billing/staff/invoices.html'
    context_object_name = 'invoices'
    page_title = 'Invoice Management'
    search_fields = ['invoice_number', 'customer__email', 'customer__first_name']
    
    def get_queryset(self):
        qs = super().get_queryset().filter(is_active=True)
        
        # Additional filters
        status = self.request.GET.get('status')
        if status:
            qs = qs.filter(status=status)
        
        overdue = self.request.GET.get('overdue_only')
        if overdue:
            qs = qs.filter(status='overdue')
        
        return qs.select_related('customer', 'policy')
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['filter_form'] = InvoiceFilterForm(self.request.GET)
        billing_service = self.get_service(BillingService)
        context['statistics'] = billing_service.get_billing_statistics()
        return context


class StaffInvoiceDetailView(StaffRequiredMixin, BaseDetailView):
    """Staff invoice detail view with payment recording."""
    model = Invoice
    template_name = 'billing/staff/invoice_detail.html'
    context_object_name = 'invoice'
    
    def get_queryset(self):
        return Invoice.objects.filter(is_active=True).select_related('customer', 'policy')
    
    def get_page_title(self):
        return f"Invoice Detail: {self.object.invoice_number}"
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['payments'] = self.object.payments.all()
        context['payment_form'] = PaymentRecordForm(invoice=self.object)
        return context
    
    def post(self, request, *args, **kwargs):
        """Handle payment recording and cancellation."""
        invoice = self.get_object()
        billing_service = self.get_service(BillingService)
        
        if 'record_payment' in request.POST:
            form = PaymentRecordForm(invoice=invoice, data=request.POST)
            if form.is_valid():
                try:
                    billing_service.record_payment(
                        invoice=invoice,
                        amount=form.cleaned_data['amount'],
                        payment_method=form.cleaned_data['payment_method'],
                        transaction_id=form.cleaned_data.get('transaction_id', ''),
                        notes=form.cleaned_data.get('notes', '')
                    )
                    messages.success(request, 'Payment recorded successfully!')
                except ValueError as e:
                    messages.error(request, str(e))
            else:
                messages.error(request, 'Invalid payment data.')
        
        elif 'cancel' in request.POST:
            reason = request.POST.get('cancel_reason', '')
            try:
                billing_service.cancel_invoice(invoice, reason)
                messages.success(request, 'Invoice cancelled.')
            except ValueError as e:
                messages.error(request, str(e))
        
        return redirect('billing:staff_invoice_detail', pk=invoice.pk)


class StaffInvoiceCreateView(StaffRequiredMixin, BaseCreateView):
    """
    Create invoice (staff only).
    Uses BillingService for invoice creation with audit logging.
    """
    model = Invoice
    form_class = InvoiceCreateForm
    template_name = 'billing/staff/invoice_create.html'
    success_message = 'Invoice created successfully.'
    page_title = 'Create Invoice'
    
    def form_valid(self, form):
        billing_service = self.get_service(BillingService)
        try:
            # Use BillingService for invoice creation
            self.object = billing_service.create_invoice(
                customer=form.cleaned_data['customer'],
                amount=form.cleaned_data['amount'],
                due_date=form.cleaned_data['due_date'],
                policy=form.cleaned_data.get('policy'),
                description=form.cleaned_data.get('description', '')
            )
            messages.success(self.request, self.success_message)
            return redirect(self.get_success_url())
        except ValueError as e:
            messages.error(self.request, str(e))
            return self.form_invalid(form)
    
    def get_success_url(self):
        return f"/billing/staff/{self.object.pk}/"

