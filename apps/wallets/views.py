"""
Wallet views for managing user wallet, deposits, and transaction history.
"""
from django.shortcuts import redirect, get_object_or_404
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.http import JsonResponse
from django.urls import reverse

from apps.core.views.base import (
    BaseView, BaseTemplateView, BaseListView
)
from apps.wallets.models import Wallet, WalletTransaction
from apps.payments.models import PaymentMethod, Payment
from apps.payments.services import PaymentService
from apps.wallets.services.wallet_service import WalletService


class WalletDashboardView(LoginRequiredMixin, BaseTemplateView):
    """Main wallet dashboard showing balance and recent activity."""
    template_name = 'wallets/wallet.html'
    page_title = 'My iFin Wallet'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        
        wallet_service = self.get_service(WalletService)
        # Get or create wallet
        wallet = wallet_service.get_or_create_wallet()
        context['wallet'] = wallet
        
        # Recent transactions
        context['recent_transactions'] = wallet_service.get_transaction_history(wallet, limit=10)
        
        # Payment methods for deposit
        payment_service = self.get_service(PaymentService)
        context['payment_methods'] = payment_service.get_available_methods(purpose='wallet_deposit')
        
        # Pending deposits
        context['pending_deposits'] = payment_service.get_user_payments(
            status='pending', # Or include others if needed
            limit=5
        ).filter(purpose='wallet_deposit')
        
        # Stats
        context.update(wallet_service.get_wallet_statistics(wallet))
        context['total_deposits'] = wallet.transactions.filter(
            transaction_type__in=['deposit', 'credit']
        ).count()
        context['total_payments'] = wallet.transactions.filter(
            transaction_type__in=['payment', 'debit', 'premium_payment']
        ).count()
        
        return context


class WalletTransactionsView(LoginRequiredMixin, BaseListView):
    """Full transaction history."""
    template_name = 'wallets/transactions.html'
    context_object_name = 'transactions'
    paginate_by = 20
    page_title = 'Transaction History'
    
    def get_queryset(self):
        wallet_service = self.get_service(WalletService)
        wallet = wallet_service.get_or_create_wallet()
        
        tx_type = self.request.GET.get('type')
        return wallet_service.get_transaction_history(wallet, transaction_type=tx_type)
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        wallet_service = self.get_service(WalletService)
        context['wallet'] = wallet_service.get_or_create_wallet()
        context['transaction_types'] = WalletTransaction.TRANSACTION_TYPES
        context['selected_type'] = self.request.GET.get('type', '')
        return context


class WalletDepositView(LoginRequiredMixin, BaseTemplateView):
    """Deposit funds into wallet."""
    template_name = 'wallets/deposit.html'
    page_title = 'Deposit Funds'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        wallet_service = self.get_service(WalletService)
        context['wallet'] = wallet_service.get_or_create_wallet()
        payment_service = self.get_service(PaymentService)
        context['payment_methods'] = payment_service.get_available_methods(purpose='wallet_deposit')
        return context
    
    def post(self, request, *args, **kwargs):
        messages.error(request, "Wallet funding is unavailable pending payment-engine certification. No payment has been initiated.")
        return redirect("wallets:wallet")


class MpesaSTKView(LoginRequiredMixin, BaseTemplateView):
    """M-Pesa STK Push payment page."""
    template_name = 'wallets/mpesa_stk.html'
    page_title = 'M-Pesa Payment'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        payment_ref = self.kwargs.get('payment_ref')
        context['payment'] = get_object_or_404(
            Payment, 
            reference=payment_ref, 
            user=self.request.user
        )
        wallet_service = self.get_service(WalletService)
        context['wallet'] = wallet_service.get_or_create_wallet()
        return context
    
    def post(self, request, *args, **kwargs):
        messages.error(request, "This legacy payment flow has been disabled. No M-Pesa prompt was sent.")
        return redirect("wallets:wallet")


class MpesaStatusView(LoginRequiredMixin, BaseTemplateView):
    """Check M-Pesa payment status."""
    template_name = 'wallets/mpesa_status.html'
    page_title = 'Payment Status'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        payment_ref = self.kwargs.get('payment_ref')
        context['payment'] = get_object_or_404(
            Payment, 
            reference=payment_ref, 
            user=self.request.user
        )
        wallet_service = self.get_service(WalletService)
        context['wallet'] = wallet_service.get_or_create_wallet()
        return context


class DepositProofView(LoginRequiredMixin, BaseTemplateView):
    """Upload proof of payment for P2P deposits (Bank Transfer)."""
    template_name = 'wallets/deposit_proof.html'
    page_title = 'Upload Payment Proof'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        payment_ref = self.kwargs.get('payment_ref')
        context['payment'] = get_object_or_404(
            Payment, 
            reference=payment_ref, 
            user=self.request.user
        )
        wallet_service = self.get_service(WalletService)
        context['wallet'] = wallet_service.get_or_create_wallet()
        
        # Get payment accounts for P2P
        if context['payment'].payment_method:
            context['payment_accounts'] = context['payment'].payment_method.accounts.filter(is_active=True)
        
        return context
    
    def post(self, request, *args, **kwargs):
        messages.error(request, "Legacy wallet proof submission is temporarily unavailable.")
        return redirect("wallets:wallet")


class DepositProcessView(LoginRequiredMixin, BaseTemplateView):
    """Process non-proof payments."""
    template_name = 'wallets/deposit_process.html'
    page_title = 'Processing Deposit'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        payment_ref = self.kwargs.get('payment_ref')
        context['payment'] = get_object_or_404(
            Payment, 
            reference=payment_ref, 
            user=self.request.user
        )
        return context
