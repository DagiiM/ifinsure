from django.db import transaction
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from decimal import Decimal
from apps.core.services.base import BaseService, service_action
from apps.claims.models import Claim, ClaimStatusHistory


class ClaimService(BaseService):
    """Business logic for claim operations."""
    
    model = Claim
    
    def _log_status_change(self, claim, old_status, new_status, notes=''):
        """Log claim status change."""
        ClaimStatusHistory.objects.create(
            claim=claim,
            old_status=old_status,
            new_status=new_status,
            created_by=self._current_user,
            notes=notes
        )
    
    def _validate_incident(self, policy, claimant, incident_date, amount):
        if policy.customer_id != claimant.pk or not policy.is_active or policy.status != "active":
            raise ValueError("An active policy belonging to the claimant is required.")
        if not incident_date or not policy.start_date <= incident_date <= min(policy.end_date, timezone.localdate()):
            raise ValueError("Incident date must be within the policy term and not in the future.")
        if amount is None or not Decimal(str(amount)).is_finite() or not 0 < Decimal(str(amount)) <= policy.coverage_amount:
            raise ValueError("Claim amount must be positive and within policy coverage.")

    def _review_lock(self, claim):
        user = self._current_user
        if not user or not user.is_authenticated or not user.is_active or not (user.is_superuser or user.is_staff_member or user.is_agent):
            raise PermissionDenied
        claim = Claim.objects.select_for_update().get(pk=claim.pk, is_active=True)
        if claim.claimant_id == user.pk or (not user.is_superuser and claim.assigned_adjuster_id not in (None, user.pk)):
            raise PermissionDenied
        return claim

    @service_action(audit=True)
    def create_claim(
        self,
        claimant,
        policy,
        incident_date,
        incident_description: str,
        claimed_amount,
        incident_location: str = '',
        **extra_fields
    ):
        """
        Create a new draft claim.
        """
        if not self._current_user or self._current_user.pk != claimant.pk:
            raise PermissionDenied
        # Validation
        if not policy:
            raise ValueError('Policy is required')
        
        if policy.status != 'active':
            raise ValueError('Cannot create claim - policy is not active')
        
        if policy.customer != claimant:
            raise ValueError('You can only claim against your own policies')
        
        try:
            claimed = Decimal(str(claimed_amount)) if claimed_amount is not None else None
        except ArithmeticError:
            claimed = None
        if claimed is None or not claimed.is_finite() or claimed <= 0:
            raise ValueError('Claimed amount must be positive')
        
        self._validate_incident(policy, claimant, incident_date, claimed_amount)
        claim = self.create(
            claimant=claimant,
            policy=policy,
            incident_date=incident_date,
            incident_description=incident_description,
            claimed_amount=Decimal(str(claimed_amount)),
            incident_location=incident_location,
            status='draft',
            **extra_fields
        )
        
        return claim

    @service_action(audit=True)
    def submit_claim(self, claim: Claim) -> Claim:
        """
        Submit a draft claim for review.
        """
        claim = Claim.objects.select_for_update().get(pk=claim.pk, is_active=True)
        if not self._current_user or self._current_user.pk != claim.claimant_id:
            raise PermissionDenied
        self._validate_incident(claim.policy, claim.claimant, claim.incident_date, claim.claimed_amount)
        if claim.status != 'draft':
            raise ValueError('Only draft claims can be submitted')
        
        # Validate policy is active
        if claim.policy.status != 'active':
            raise ValueError('Cannot submit claim - policy is not active')
        
        old_status = claim.status
        updated_claim = self.update(claim, status='submitted', submitted_at=timezone.now())
        
        # Log status change
        self._log_status_change(updated_claim, old_status, 'submitted')
        
        return updated_claim
    
    @service_action(audit=True)
    def assign_adjuster(self, claim: Claim, adjuster) -> Claim:
        """
        Assign an adjuster to a claim.
        """
        claim = self._review_lock(claim)
        if claim.status not in ("submitted", "under_review", "investigating"):
            raise ValueError("Claim is not available for assignment.")
        if not adjuster.is_active or not (adjuster.is_agent or adjuster.is_staff_member or adjuster.is_superuser) or adjuster.pk == claim.claimant_id:
            raise ValueError("Invalid adjuster.")
        if not self._current_user.is_superuser and adjuster.pk != self._current_user.pk:
            raise PermissionDenied
        old_status = claim.status
        update_data = {'assigned_adjuster': adjuster}
        
        if claim.status == 'submitted':
            update_data['status'] = 'under_review'
            self._log_status_change(claim, old_status, 'under_review')
        
        updated_claim = self.update(claim, **update_data)
        
        self._log_action('update', instance=updated_claim, details={'assigned_adjuster': adjuster.email})
        
        return updated_claim
    
    @service_action(audit=True)
    def approve_claim(
        self,
        claim: Claim,
        approved_amount: Decimal,
        notes: str = ''
    ) -> Claim:
        """
        Approve a claim.
        """
        claim = self._review_lock(claim)
        if claim.status not in ['submitted', 'under_review', 'investigating']:
            raise ValueError('Claim cannot be approved in current status')
        
        try:
            approved_amount = Decimal(str(approved_amount))
        except ArithmeticError:
            raise ValueError('Approved amount must be a number')
        if not approved_amount.is_finite() or approved_amount <= 0:
            raise ValueError('Approved amount must be positive')
        
        if approved_amount > claim.claimed_amount:
            raise ValueError('Approved amount cannot exceed claimed amount')
        
        old_status = claim.status
        
        # Determine status based on approved vs claimed amount
        new_status = 'approved' if approved_amount == claim.claimed_amount else 'partially_approved'
        
        updated_claim = self.update(
            claim,
            status=new_status,
            approved_amount=approved_amount,
            reviewed_at=timezone.now(),
            assigned_adjuster=claim.assigned_adjuster or self._current_user,
            reviewed_by=self._current_user,
            adjuster_notes=notes if notes else claim.adjuster_notes
        )
        
        self._log_status_change(
            updated_claim, old_status, new_status,
            f'Approved amount: {approved_amount}'
        )
        
        return updated_claim
    
    @service_action(audit=True)
    def reject_claim(self, claim: Claim, reason: str) -> Claim:
        """
        Reject a claim.
        """
        claim = self._review_lock(claim)
        if claim.status not in ['submitted', 'under_review', 'investigating']:
            raise ValueError('Claim cannot be rejected in current status')
        
        if not (reason or '').strip():
            raise ValueError('Rejection reason is required')
        
        old_status = claim.status
        updated_claim = self.update(
            claim,
            status='rejected',
            reviewed_at=timezone.now(),
            reviewed_by=self._current_user,
            rejection_reason=reason
        )
        
        self._log_status_change(updated_claim, old_status, 'rejected', reason)
        
        return updated_claim
    
    @service_action(audit=True)
    def mark_paid(self, claim: Claim, paid_amount: Decimal) -> Claim:
        """
        Mark claim as paid.
        """
        raise ValueError("Claim payouts require verified disbursement; manual settlement is disabled.")

    @service_action(audit=True)
    def close_claim(self, claim: Claim, notes: str = '') -> Claim:
        """
        Close a claim.
        """
        claim = self._review_lock(claim)
        if claim.status not in ['paid', 'rejected']:
            raise ValueError('Only paid or rejected claims can be closed')
        
        old_status = claim.status
        adjuster_notes = claim.adjuster_notes
        if notes:
            adjuster_notes = f"{adjuster_notes}\n\nClosed: {notes}".strip()
            
        updated_claim = self.update(claim, status='closed', adjuster_notes=adjuster_notes)
        
        self._log_status_change(updated_claim, old_status, 'closed', notes)
        
        return updated_claim
    
    def get_customer_claims(self, customer, status=None):
        """Get claims for a customer."""
        qs = self.get_queryset().filter(
            claimant=customer,
            is_active=True
        ).select_related('policy', 'policy__product')
        
        if status:
            qs = qs.filter(status=status)
        
        return qs
    
    def get_adjuster_claims(self, adjuster, status=None):
        """Get claims assigned to an adjuster."""
        qs = self.get_queryset().filter(
            assigned_adjuster=adjuster,
            is_active=True
        ).select_related('policy', 'claimant', 'policy__product')
        
        if status:
            qs = qs.filter(status=status)
        
        return qs
    
    def get_pending_claims(self):
        """Get all pending claims that need attention."""
        return self.get_queryset().filter(
            status__in=['submitted', 'under_review', 'investigating'],
            is_active=True
        ).select_related('policy', 'claimant', 'assigned_adjuster')
    
    def get_claim_statistics(self):
        """Get claim statistics for dashboard."""
        from django.db.models import Count, Sum, Avg
        
        qs = self.get_queryset().filter(is_active=True)
        
        return {
            'total': qs.count(),
            'pending': qs.filter(status__in=['submitted', 'under_review', 'investigating']).count(),
            'approved': qs.filter(status__in=['approved', 'partially_approved']).count(),
            'paid': qs.filter(status='paid').count(),
            'rejected': qs.filter(status='rejected').count(),
            'total_claimed': qs.aggregate(total=Sum('claimed_amount'))['total'] or 0,
            'total_approved': qs.aggregate(total=Sum('approved_amount'))['total'] or 0,
            'total_paid': qs.aggregate(total=Sum('paid_amount'))['total'] or 0,
        }
