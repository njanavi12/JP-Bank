from .models import CardApplication, ContactMessage, Loan, RewardRedemption, DepositApplication
from .rbac import (ADMIN, CARD_MANAGER, CUSTOMER, LOAN_OFFICER, ROLE_LABELS, SUPPORT, STAFF_ROLES, has_role,
                   primary_role, role_names)


def bank(request):
    u = request.user
    ctx = {'theme': request.COOKIES.get('theme', 'light'), 'is_admin_user': False, 'is_customer_user': False,
           'is_support_user': False, 'is_loan_officer': False, 'is_card_manager': False, 'is_staff_user': False,
           'pending_loans': 0, 'open_messages': 0, 'pending_cards': 0, 'pending_requests': 0, 'role_label': ''}
    if u.is_authenticated:
        names = role_names(u)
        admin = ADMIN in names
        ctx.update(is_admin_user=admin, is_customer_user=CUSTOMER in names,
                   is_support_user=SUPPORT in names, is_loan_officer=LOAN_OFFICER in names,
                   is_card_manager=CARD_MANAGER in names,
                   is_staff_user=admin or bool(names & set(STAFF_ROLES)),
                   role_label=ROLE_LABELS.get(primary_role(u), ''))
        if admin or LOAN_OFFICER in names:
            ctx['pending_loans'] = Loan.objects.filter(status='PENDING').count()
        if admin or SUPPORT in names:
            ctx['open_messages'] = ContactMessage.objects.exclude(status='RESOLVED').count()
        if admin or CARD_MANAGER in names:
            ctx['pending_cards'] = CardApplication.objects.filter(status__in=['PENDING', 'REVIEW']).count()
        if admin:
            ctx['pending_requests'] = (RewardRedemption.objects.filter(status='PENDING').count()
                                       + DepositApplication.objects.filter(status='PENDING').count())
    return ctx
