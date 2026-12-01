from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from apps.core.services.base import BaseService, service_action
from apps.wallets.models import Wallet, WalletTransaction


class WalletService(BaseService):
    """Business logic for wallet operations."""
    
    model = Wallet
    
    @service_action(audit=True)
    def get_or_create_wallet(self, user=None) -> Wallet:
        """
        Get or create wallet for a user.
        """
        target_user = user or self._current_user
        wallet, created = self.model.objects.get_or_create(
            user=target_user,
            defaults={'balance': Decimal('0.00')}
        )
        
        if created:
            self._log_action('create', instance=wallet, details={'event': 'Wallet created'})
        
        return wallet
    
    @service_action(audit=True)
    def deposit(
        self,
        wallet: Wallet,
        amount: Decimal,
        description: str = '',
        reference: str = '',
        payment_method: str = '',
        transaction_id: str = ''
    ) -> WalletTransaction:
        """Disabled pending authoritative engine wallet integration."""
        raise ValueError("Legacy settlement is disabled pending verified ifinpay integration.")

    @service_action(audit=True)
    def withdraw(
        self,
        wallet: Wallet,
        amount: Decimal,
        description: str = '',
        reference: str = ''
    ) -> WalletTransaction:
        """Disabled pending authoritative engine wallet integration."""
        raise ValueError("Legacy settlement is disabled pending verified ifinpay integration.")

    @service_action(audit=True)
    def transfer(
        self,
        from_wallet: Wallet,
        to_wallet: Wallet,
        amount: Decimal,
        description: str = ''
    ):
        """Disabled pending authoritative engine wallet integration."""
        raise ValueError("Legacy settlement is disabled pending verified ifinpay integration.")

    @service_action(audit=True)
    def pay_invoice(
        self,
        wallet: Wallet,
        invoice,
        amount: Decimal
    ) -> WalletTransaction:
        """Disabled pending authoritative engine wallet integration."""
        raise ValueError("Legacy settlement is disabled pending verified ifinpay integration.")

    @service_action(audit=True)
    def refund_to_wallet(
        self,
        wallet: Wallet,
        amount: Decimal,
        reason: str = '',
        reference: str = ''
    ) -> WalletTransaction:
        """Disabled pending authoritative engine wallet integration."""
        raise ValueError("Legacy settlement is disabled pending verified ifinpay integration.")

    def get_transaction_history(
        self,
        wallet: Wallet,
        transaction_type: str = None,
        limit: int = None
    ):
        """
        Get transaction history for a wallet.
        """
        qs = WalletTransaction.objects.filter(
            wallet=wallet
        ).order_by('-created_at')
        
        if transaction_type:
            qs = qs.filter(transaction_type=transaction_type)
        
        if limit:
            qs = qs[:limit]
        
        return qs
    
    def get_wallet_statistics(self, wallet: Wallet) -> dict:
        """Get wallet statistics."""
        from django.db.models import Sum, Count
        
        txns = WalletTransaction.objects.filter(wallet=wallet, status='completed')
        
        deposits = txns.filter(
            transaction_type__in=['deposit', 'transfer_in', 'refund']
        ).aggregate(
            total=Sum('amount'),
            count=Count('id')
        )
        
        withdrawals = txns.filter(
            transaction_type__in=['withdrawal', 'payment', 'transfer_out']
        ).aggregate(
            total=Sum('amount'),
            count=Count('id')
        )
        
        return {
            'current_balance': wallet.balance,
            'total_deposited': deposits['total'] or Decimal('0'),
            'deposit_count': deposits['count'],
            'total_spent': withdrawals['total'] or Decimal('0'),
            'withdrawal_count': withdrawals['count'],
        }
