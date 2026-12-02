"""Role based access control (RBAC) for JP Bank.

Every role is a Django auth Group. A user can hold one role. Super users are always treated as Bank Admin.

  Admin        full access: customers, staff, accounts, offers, cards, deposits, rewards, reports
  Support      enquiries / complaints only (cannot approve loans or cards)
  LoanOfficer  loan applications: verify documents, approve / reject with remarks
  CardManager  card applications: check eligibility, approve / reject with remarks
  User         customer: only their own information
"""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.shortcuts import render

ADMIN, SUPPORT, LOAN_OFFICER, CARD_MANAGER, CUSTOMER = 'Admin', 'Support', 'LoanOfficer', 'CardManager', 'User'
STAFF_ROLES = (SUPPORT, LOAN_OFFICER, CARD_MANAGER)
ALL_ROLES = (ADMIN,) + STAFF_ROLES + (CUSTOMER,)

ROLE_LABELS = {ADMIN: 'Bank admin', SUPPORT: 'Support staff', LOAN_OFFICER: 'Loan officer',
               CARD_MANAGER: 'Card manager', CUSTOMER: 'Customer'}
STAFF_ROLE_CHOICES = [(r, ROLE_LABELS[r]) for r in (ADMIN,) + STAFF_ROLES]

ROLE_ABILITIES = {
    ADMIN: ['Manage all customers and staff', 'Manage accounts and transactions',
            'Manage offers, cards, deposit schemes and reward rules', 'Assign staff roles',
            'View reports and analytics', 'Oversee every banking operation'],
    SUPPORT: ['View customer complaints and enquiries', 'Reply to enquiries by email', 'Update complaint status',
              'Resolve support tickets', 'Cannot approve loans or cards'],
    LOAN_OFFICER: ['View and monitor loan applications', 'Verify submitted documents',
                   'Approve or reject loans', 'Add remarks to every decision'],
    CARD_MANAGER: ['View debit and credit card applications', 'Verify customer eligibility',
                   'Approve or reject applications', 'Update status and add remarks'],
    CUSTOMER: ['Deposit, withdraw and transfer money', 'Apply for loans, cards and deposits',
               'Earn and redeem reward points', 'Track every application', 'See only their own information'],
}


def role_names(user):
    """Set of role names (group names) of a user; cached on the user object for the request."""
    if not user.is_authenticated:
        return set()
    cached = getattr(user, '_role_cache', None)
    if cached is None:
        cached = set(user.groups.values_list('name', flat=True))
        if user.is_superuser:
            cached.add(ADMIN)
        user._role_cache = cached
    return cached


def has_role(user, *roles):
    return bool(role_names(user) & set(roles))


def is_admin(user):
    return has_role(user, ADMIN)


def is_customer(user):
    return has_role(user, CUSTOMER)


def is_staff_member(user):
    return has_role(user, ADMIN, *STAFF_ROLES)


def has_any_role(user):
    return bool(role_names(user) & set(ALL_ROLES))


def primary_role(user):
    names = role_names(user)
    for r in ALL_ROLES:
        if r in names:
            return r
    return None


def dashboard_for(user):
    """URL name of the landing page for a role."""
    return {ADMIN: 'admin_dashboard', SUPPORT: 'staff_dashboard', LOAN_OFFICER: 'staff_dashboard',
            CARD_MANAGER: 'staff_dashboard', CUSTOMER: 'user_dashboard'}.get(primary_role(user), 'access_denied')


def role_required(*roles):
    """Allow the listed roles. The Bank admin may open every staff page; customer-only pages stay customer-only."""
    allowed = set(roles)
    if allowed - {CUSTOMER}:
        allowed.add(ADMIN)

    def decorator(view):
        @wraps(view)
        @login_required(login_url='login')
        def wrapper(request, *a, **kw):
            if request.user.is_superuser or role_names(request.user) & allowed:
                return view(request, *a, **kw)
            return render(request, 'djangoapp/access_denied.html', status=403)
        return wrapper
    return decorator
