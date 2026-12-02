import csv
import json
import urllib.request
from datetime import timedelta
from decimal import Decimal
from functools import wraps

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.core.mail import send_mail
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView
from pathlib import Path

from . import services
from .forms import (AccountOpenForm, AccountEditForm, AdminAccountEditForm, AmountForm, BeneficiaryForm,
                    BlogPostForm, ContactForm, LoanForm, ProfilePhotoForm, SignupForm, TransferForm)
from .models import (BankAccount, Beneficiary, BlogPost, CardProduct, ContactMessage, DepositScheme, Loan,
                     LoanRepayment, LOAN_RATES, Offer, RewardLedger, Transaction, UserProfile, DAILY_LIMIT)
from .rbac import (ADMIN, CARD_MANAGER, CUSTOMER, LOAN_OFFICER, SUPPORT, dashboard_for, has_any_role, is_admin,
                   is_customer, role_required)
from .services import BankError


# ======================= ROLE HELPERS (RBAC lives in rbac.py) =======================
is_normal_user = is_customer


def get_account(request, pk, owner_only=False):
    """Admins may VIEW any account; online transfers are owner-only."""
    if is_admin(request.user) and not owner_only:
        return get_object_or_404(BankAccount, pk=pk)
    return get_object_or_404(BankAccount, pk=pk, owner=request.user)


# ======================= PUBLIC PAGES =======================
def home(request):
    stats = {'accounts': BankAccount.objects.count(), 'transactions': Transaction.objects.count(),
             'loans': Loan.objects.filter(status__in=['APPROVED', 'CLOSED']).aggregate(t=Sum('principal'))['t'] or 0}
    schemes = list(DepositScheme.objects.filter(is_active=True))
    fds = [x for x in schemes if x.kind == 'FD']
    rds = [x for x in schemes if x.kind == 'RD']
    return render(request, 'djangoapp/index.html', {
        'dashboard_url': dashboard_for(request.user) if request.user.is_authenticated else None,
        'stats': stats, 'loan_types': list(LOAN_RATES), 'min_loan_rate': min(LOAN_RATES.values()),
        'offers': Offer.live()[:6], 'cards': CardProduct.objects.filter(is_active=True)[:3],
        'fd_schemes': fds, 'rd_schemes': rds,
        'best_fd': max((x.interest_rate for x in fds), default=None),
        'best_rd': max((x.interest_rate for x in rds), default=None)})


LOAN_BLURBS = {'Home': 'Buy or build your home', 'Education': 'Fund your studies',
               'Vehicle': 'Bring a new car or bike home', 'Personal': 'For any personal need'}


def _loan_products():
    return [{'name': n, 'rate': r, 'blurb': LOAN_BLURBS[n],
             'sample_emi': Loan.calculate_emi(Decimal('100000'), r, 12)}
            for n, r in sorted(LOAN_RATES.items(), key=lambda kv: kv[1])]


def accounts(request):
    return render(request, 'djangoapp/accounts.html', {'offers': Offer.live().filter(category='ACCOUNT')[:3]})


def loan_products(request):
    """Public loans page: products, documents, and the interactive EMI calculator."""
    return render(request, 'djangoapp/loan_products.html', {
        'products': _loan_products(), 'loan_types': list(LOAN_RATES),
        'offers': Offer.live().filter(category='LOAN')[:3]})


def contact(request):
    initial = {}
    if request.user.is_authenticated:
        initial = {'name': request.user.get_full_name() or '', 'email': request.user.email}
    form = ContactForm(request.POST or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        ticket = form.save(commit=False)
        if request.user.is_authenticated:
            ticket.user = request.user
        ticket.save()
        messages.success(request, 'Thank you! Your enquiry has been received. We will contact you soon.')
        return redirect('my_enquiries' if request.user.is_authenticated and is_customer(request.user) else 'contacts')
    return render(request, 'djangoapp/contacts.html', {'form': form})


def set_theme(request, mode):
    """Cookie demo: remember light/dark preference for 1 year."""
    response = JsonResponse({'theme': mode})
    if mode in ('light', 'dark'):
        response.set_cookie('theme', mode, max_age=365 * 24 * 3600, samesite='Lax')
    return response


def check_username(request):
    """AJAX: is this username free?"""
    u = request.GET.get('username', '').strip()
    return JsonResponse({'available': bool(u) and not User.objects.filter(username__iexact=u).exists()})


# ---- External API (Frankfurter exchange rates) ----
CURRENCIES = ['USD', 'EUR', 'GBP', 'AED', 'JPY', 'SGD']


def fetch_rates():
    rates = cache.get('inr_rates')
    if rates:
        return rates, None
    rates, error = {}, None
    try:
        for cur in CURRENCIES:
            req = urllib.request.Request(f'https://api.frankfurter.dev/v2/rate/INR/{cur}',
                                         headers={'User-Agent': 'jp-bank-demo'})
            with urllib.request.urlopen(req, timeout=5) as r:
                rates[cur] = float(json.load(r)['rate'])
        cache.set('inr_rates', rates, 3600)
    except Exception as exc:  # network down, API changed, timeout...
        rates, error = {}, f'Live rates are unavailable right now ({exc.__class__.__name__}).'
    return rates, error


def rates(request):
    data, error = fetch_rates()
    return render(request, 'djangoapp/rates.html', {
        'rates': {k: round(v, 4) for k, v in data.items()}, 'rates_json': data, 'error': error})


# ======================= AUTH =======================
def _redirect_by_role(user):
    return redirect(dashboard_for(user))


def signup(request):
    if request.user.is_authenticated:
        return _redirect_by_role(request.user)
    form = SignupForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        UserProfile.objects.create(user=user, photo=form.cleaned_data['photo'])
        group, _ = Group.objects.get_or_create(name='User')
        user.groups.add(group)
        RewardLedger.objects.create(user=user, points=100, kind='BONUS', description='Welcome bonus')
        messages.success(request, 'Account created. Please sign in.')
        return redirect('login')
    return render(request, 'djangoapp/signup.html', {'form': form})


def login_view(request):
    if request.user.is_authenticated:
        return _redirect_by_role(request.user)
    next_url = request.POST.get('next') or request.GET.get('next', '')
    form = AuthenticationForm(request, data=request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.get_user()
        if not has_any_role(user):
            return render(request, 'djangoapp/access_denied.html', status=403)
        login(request, user)
        if next_url and url_has_allowed_host_and_scheme(next_url, {request.get_host()}, request.is_secure()):
            return redirect(next_url)
        return _redirect_by_role(user)
    return render(request, 'djangoapp/login.html', {'form': form, 'next': next_url})


@login_required(login_url='login')
def logout_view(request):
    if request.method == 'POST':
        logout(request)
        return redirect('login')
    return redirect('home')


def access_denied(request):
    return render(request, 'djangoapp/access_denied.html', status=403)


@login_required(login_url='login')
def profile(request):
    prof, _ = UserProfile.objects.get_or_create(user=request.user)
    form = ProfilePhotoForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        prof.photo = form.cleaned_data['photo']
        prof.save()
        messages.success(request, 'Profile photo updated.')
        return redirect('profile')
    return render(request, 'djangoapp/profile.html', {'form': form, 'profile': prof})


# ======================= DASHBOARDS =======================
@role_required('User')
def user_dashboard(request):
    accts = BankAccount.objects.filter(owner=request.user)
    ids = list(accts.values_list('id', flat=True))
    recent = Transaction.objects.filter(account_id__in=ids).select_related('account')[:6]
    since = timezone.now() - timedelta(days=6)
    daily = {}
    for row in (Transaction.objects.filter(account_id__in=ids, created_at__gte=since.replace(hour=0, minute=0))
                .annotate(d=TruncDate('created_at')).values('d', 'txn_type').annotate(t=Sum('amount'))):
        slot = daily.setdefault(row['d'], {'in': Decimal(0), 'out': Decimal(0)})
        slot['in' if row['txn_type'] in Transaction.CREDIT_TYPES else 'out'] += row['t']
    days = [(timezone.localdate() - timedelta(days=i)) for i in range(6, -1, -1)]
    peak = max([max(v['in'], v['out']) for v in daily.values()] + [Decimal(1)])
    chart = [{'label': d.strftime('%a'), 'in': int(daily.get(d, {}).get('in', 0) * 100 / peak),
              'out': int(daily.get(d, {}).get('out', 0) * 100 / peak)} for d in days]
    last = accts.filter(pk=request.session.get('last_account')).first()   # SESSION demo
    return render(request, 'djangoapp/user_dashboard.html', {
        'accounts': accts, 'total_balance': accts.aggregate(t=Sum('balance'))['t'] or 0,
        'recent': recent, 'chart': chart, 'last_account': last,
        'loans': Loan.objects.filter(account__owner=request.user, status__in=['PENDING', 'APPROVED'])[:4],
        'profile': UserProfile.objects.filter(user=request.user).first(),
        'points': services.reward_balance(request.user), 'offers': Offer.live()[:3]})


def customer_queryset():
    return (User.objects.filter(groups__name=CUSTOMER).exclude(is_superuser=True).exclude(is_staff=True)
            .distinct().order_by('-date_joined'))


def _operations_counts():
    """Open work items per module, shown on the Bank admin dashboard."""
    from .models import CardApplication, DepositApplication, RewardRedemption
    return {'cards': CardApplication.objects.filter(status__in=['PENDING', 'REVIEW']).count(),
            'deposits': DepositApplication.objects.filter(status='PENDING').count(),
            'redemptions': RewardRedemption.objects.filter(status='PENDING').count(),
            'tickets': ContactMessage.objects.exclude(status='RESOLVED').count(),
            'offers': Offer.live().count(),
            'staff': User.objects.filter(groups__name__in=[SUPPORT, LOAN_OFFICER, CARD_MANAGER]).distinct().count()}


@role_required('Admin')
def admin_dashboard(request):
    customers = customer_queryset()
    total_accounts = BankAccount.objects.count()
    types = list(BankAccount.objects.values('account_type').annotate(count=Count('id'), total=Sum('balance'))
                 .order_by('-count'))
    for t in types:
        t['percentage'] = round(t['count'] * 100 / total_accounts) if total_accounts else 0
    today = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    today_txn = Transaction.objects.filter(created_at__gte=today).aggregate(n=Count('id'), v=Sum('amount'))
    loan_stats = Loan.objects.filter(status__in=['APPROVED', 'CLOSED']).aggregate(t=Sum('principal'))
    active = list(Loan.objects.filter(status='APPROVED').select_related('account'))
    collected = LoanRepayment.objects.aggregate(t=Sum('amount'))['t'] or Decimal('0')
    outstanding = sum((l.amount_outstanding for l in active), Decimal('0'))
    overdue = [l for l in active if l.is_overdue]
    # last 7 days of transaction volume for the bar chart
    week_start = today - timedelta(days=6)
    by_day = {r['d']: r for r in Transaction.objects.filter(created_at__gte=week_start)
              .annotate(d=TruncDate('created_at')).values('d').annotate(n=Count('id'), v=Sum('amount'))}
    week = []
    for i in range(7):
        day = (week_start + timedelta(days=i)).date()
        row = by_day.get(day, {})
        week.append({'label': day.strftime('%a'), 'date': day, 'count': row.get('n', 0), 'volume': row.get('v') or 0})
    peak = max(d['volume'] for d in week)
    for d in week:
        d['pct'] = int(d['volume'] * 100 / peak) if peak else 0
    return render(request, 'djangoapp/admin_dashboard.html', {
        'week': week, 'week_total': sum(d['volume'] for d in week), 'week_count': sum(d['count'] for d in week),
        'collected': collected, 'outstanding': outstanding, 'active_loans': len(active), 'overdue_loans': overdue,
        'collected_pct': int(collected * 100 / (collected + outstanding)) if (collected + outstanding) else 0,
        'customers': customers[:5], 'registered_customers': customers.count(),
        'active_customers': customers.filter(is_active=True).count(),
        'total_accounts': total_accounts,
        'total_balance': BankAccount.objects.aggregate(t=Sum('balance'))['t'] or 0,
        'account_type_data': types, 'accounts': BankAccount.objects.select_related('owner')[:5],
        'today_count': today_txn['n'], 'today_volume': today_txn['v'] or 0,
        'loans_disbursed': loan_stats['t'] or 0,
        'pending_loan_list': Loan.objects.filter(status='PENDING').select_related('account')[:5],
        'recent_txns': Transaction.objects.select_related('account')[:3], 'today': timezone.localdate(),
        'ops': _operations_counts()})


@role_required('Admin')
def admin_customers(request):
    status, q = request.GET.get('status', 'all'), request.GET.get('q', '').strip()
    qs = customer_queryset().annotate(n_accounts=Count('bank_accounts', distinct=True),
                                      total=Sum('bank_accounts__balance'))
    if status == 'active':
        qs = qs.filter(is_active=True)
    elif status == 'inactive':
        qs = qs.filter(is_active=False)
    if q:
        qs = qs.filter(Q(username__icontains=q) | Q(email__icontains=q))
    params = request.GET.copy()
    params.pop('page', None)
    page = Paginator(qs, 10).get_page(request.GET.get('page'))
    return render(request, 'djangoapp/admin_customers.html', {
        'page': page, 'status': status, 'q': q, 'qs': params.urlencode()})


@role_required('Admin')
def admin_transactions(request):
    qs = Transaction.objects.select_related('account')
    q, ttype = request.GET.get('q', '').strip(), request.GET.get('type', '')
    start, end = request.GET.get('from', ''), request.GET.get('to', '')
    if q:
        qs = qs.filter(Q(reference__icontains=q) | Q(account__account_number__icontains=q)
                       | Q(account__customer_name__icontains=q) | Q(description__icontains=q))
    if ttype:
        qs = qs.filter(txn_type=ttype)
    if start:
        qs = qs.filter(created_at__date__gte=start)
    if end:
        qs = qs.filter(created_at__date__lte=end)
    totals = qs.aggregate(n=Count('id'), v=Sum('amount'))
    params = request.GET.copy()
    params.pop('page', None)
    page = Paginator(qs, 10).get_page(request.GET.get('page'))
    return render(request, 'djangoapp/admin_transactions.html', {
        'page': page, 'types': Transaction.TYPES, 'qs': params.urlencode(), 'totals': totals,
        'f': {'q': q, 'type': ttype, 'from': start, 'to': end}})


@role_required('Admin')
@require_POST
def toggle_user_active(request, user_id):
    user = get_object_or_404(customer_queryset(), id=user_id)
    user.is_active = not user.is_active
    user.save(update_fields=['is_active'])
    messages.success(request, f'{user.username} is now {"active" if user.is_active else "deactivated"}.')
    return redirect(request.POST.get('next') or 'admin_customers')


@role_required('Admin')
@require_POST
def delete_user(request, user_id):
    user = get_object_or_404(User, id=user_id)
    if user.id == request.user.id:
        messages.error(request, 'You cannot delete your own account.')
    elif user.is_superuser or user.is_staff or is_admin(user):
        messages.error(request, 'Administrator accounts cannot be deleted.')
    else:
        name = user.username
        user.delete()
        messages.success(request, f'User {name} has been deleted.')
    return redirect('admin_dashboard')


# ======================= ACCOUNTS (CRUD) =======================
@login_required(login_url='login')
def create_account(request):
    if not (is_customer(request.user) or is_admin(request.user)):
        return render(request, 'djangoapp/access_denied.html', status=403)
    form = AccountOpenForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        acc = form.save(commit=False)
        acc.owner, acc.balance = request.user, 0
        acc.aadhaar_document = form.cleaned_data['aadhaar_document']
        acc.save()
        services.deposit(acc.pk, form.cleaned_data['opening_deposit'], 'Opening deposit')
        Transaction.objects.filter(account=acc, txn_type='DEPOSIT').update(txn_type='OPENING')
        messages.success(request, f'Account {acc.account_number} opened successfully!')
        return redirect('account_detail', pk=acc.pk)
    return render(request, 'djangoapp/create_account.html', {'form': form})


@login_required(login_url='login')
def manage_accounts(request):
    if not (is_customer(request.user) or is_admin(request.user)):
        return render(request, 'djangoapp/access_denied.html', status=403)
    qs = BankAccount.objects.select_related('owner')
    if not is_admin(request.user):
        qs = qs.filter(owner=request.user)
    q = request.GET.get('q', '').strip()
    if q:
        qs = qs.filter(Q(customer_name__icontains=q) | Q(account_number__icontains=q) | Q(email__icontains=q))
    page = Paginator(qs, 8).get_page(request.GET.get('page'))
    return render(request, 'djangoapp/manage_accounts.html', {'page': page, 'q': q, 'qs': f'q={q}' if q else ''})


@login_required(login_url='login')
def account_detail(request, pk):
    account = get_account(request, pk)
    request.session['last_account'] = account.pk           # SESSION demo
    request.session['viewed_count'] = request.session.get('viewed_count', 0) + 1
    is_owner = account.owner_id == request.user.id
    return render(request, 'djangoapp/account_detail.html', {
        'account': account, 'is_owner': is_owner, 'is_admin': is_admin(request.user), 'recent': account.transactions.all()[:5],
        'beneficiaries': account.beneficiaries.all(), 'bene_form': BeneficiaryForm(account=account),
        'loans': account.loans.all()[:3], 'spent_today': services.spent_today(account), 'limit': DAILY_LIMIT})


@login_required(login_url='login')
def edit_account(request, account_id):
    account = get_account(request, account_id)
    FormClass = AdminAccountEditForm if is_admin(request.user) else AccountEditForm
    form = FormClass(request.POST or None, instance=account)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Account details updated.')
        return redirect('account_detail', pk=account.pk)
    return render(request, 'djangoapp/edit_account.html', {'form': form, 'account': account})


@role_required('Admin')
def delete_account(request, account_id):
    account = get_object_or_404(BankAccount, id=account_id)
    if request.method == 'POST':
        account.delete()
        messages.success(request, 'Account deleted.')
        return redirect('manage_accounts')
    return render(request, 'djangoapp/confirm_delete.html', {
        'title': 'Delete bank account', 'object': f'{account.account_number} - {account.customer_name}',
        'warning': 'All transactions, loans and beneficiaries of this account will also be deleted.',
        'cancel': 'manage_accounts'})


@role_required('Admin')
@require_POST
def toggle_freeze(request, account_id):
    account = get_object_or_404(BankAccount, id=account_id)
    account.status = 'ACTIVE' if account.status == 'FROZEN' else 'FROZEN'
    account.save(update_fields=['status'])
    messages.success(request, f'Account {account.account_number} is now {account.get_status_display()}.')
    return redirect('account_detail', pk=account.pk)


@login_required(login_url='login')
def download_aadhaar(request, account_id):
    account = get_account(request, account_id)
    if not account.aadhaar_document:
        raise Http404('Document not found')
    return FileResponse(account.aadhaar_document.open('rb'), as_attachment=True,
                        filename=Path(account.aadhaar_document.name).name)


# ---- Beneficiaries ----
@login_required(login_url='login')
@require_POST
def add_beneficiary(request, pk):
    account = get_account(request, pk, owner_only=True)
    form = BeneficiaryForm(request.POST, account=account)
    if form.is_valid():
        b = form.save(commit=False)
        b.bank_account = account
        b.save()
        messages.success(request, 'Beneficiary added.')
    else:
        messages.error(request, ' '.join(e for errs in form.errors.values() for e in errs))
    return redirect('account_detail', pk=pk)


@login_required(login_url='login')
@require_POST
def delete_beneficiary(request, pk, bene_id):
    account = get_account(request, pk, owner_only=True)
    get_object_or_404(Beneficiary, pk=bene_id, bank_account=account).delete()
    messages.success(request, 'Beneficiary removed.')
    return redirect('account_detail', pk=pk)


# ======================= MONEY =======================
@role_required('Admin')
def money_view(request, pk, kind):
    """Branch cash counter. Cash is handed over at a branch, so only bank staff record it.
    Customers cannot deposit or withdraw online; they move money by transfer."""
    account = get_object_or_404(BankAccount, pk=pk)
    is_deposit = kind == 'deposit'
    label = 'Cash deposit' if is_deposit else 'Cash withdrawal'
    form = AmountForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        amount, desc = form.cleaned_data['amount'], form.cleaned_data['description']
        try:
            fn = services.deposit if is_deposit else services.withdraw
            txn = fn(account.pk, amount, desc or f'{label} at branch')
            messages.success(request, f'{label} of ₹{amount:,.2f} recorded. Ref: {txn.reference}')
            return redirect('account_detail', pk=account.pk)
        except BankError as e:
            form.add_error(None, str(e))
    return render(request, 'djangoapp/money_form.html', {
        'form': form, 'account': account, 'kind': kind, 'label': label})


@login_required(login_url='login')
def transfer(request, pk):
    account = get_account(request, pk, owner_only=True)
    form = TransferForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        try:
            services.transfer(account.pk, d['to_account'], d['amount'], d['receiver_name'],
                              d['receiver_bank'] or 'JP Bank', d['description'])
            messages.success(request, f'₹{d["amount"]:,.2f} transferred successfully.')
            return redirect('account_detail', pk=account.pk)
        except BankError as e:
            form.add_error(None, str(e))
    return render(request, 'djangoapp/transfer.html', {
        'form': form, 'account': account, 'beneficiaries': account.beneficiaries.all()})


@login_required(login_url='login')
def lookup_account(request):
    """AJAX: who owns this JP Bank account number?"""
    acc = BankAccount.objects.filter(account_number=request.GET.get('number', '').strip().upper(),
                                     status='ACTIVE').first()
    return JsonResponse({'found': bool(acc), 'name': acc.customer_name if acc else ''})


@login_required(login_url='login')
def statement(request, pk):
    account = get_account(request, pk)
    qs = account.transactions.all()
    ttype, start, end = request.GET.get('type', ''), request.GET.get('from', ''), request.GET.get('to', '')
    if ttype:
        qs = qs.filter(txn_type=ttype)
    if start:
        qs = qs.filter(created_at__date__gte=start)
    if end:
        qs = qs.filter(created_at__date__lte=end)
    if request.GET.get('export') == 'csv':
        resp = HttpResponse(content_type='text/csv')
        resp['Content-Disposition'] = f'attachment; filename="statement_{account.account_number}.csv"'
        w = csv.writer(resp)
        w.writerow(['Date', 'Reference', 'Type', 'Description', 'Credit', 'Debit', 'Balance'])
        for t in qs:
            w.writerow([t.created_at.strftime('%Y-%m-%d %H:%M'), t.reference, t.get_txn_type_display(),
                        t.description, t.amount if t.is_credit else '', '' if t.is_credit else t.amount,
                        t.balance_after])
        return resp
    page = Paginator(qs, 10).get_page(request.GET.get('page'))
    params = request.GET.copy()
    params.pop('page', None)
    return render(request, 'djangoapp/statement.html', {
        'account': account, 'page': page, 'types': Transaction.TYPES, 'qs': params.urlencode(),
        'f': {'type': ttype, 'from': start, 'to': end}})


# ======================= LOANS =======================
@role_required('User')
def loan_apply(request):
    form = LoanForm(request.POST or None, request.FILES or None, user=request.user)
    if request.method == 'POST' and form.is_valid():
        loan = form.save()
        messages.success(request, f'Loan application #{loan.pk} submitted. EMI would be ₹{loan.emi:,.2f}.')
        return redirect('loan_list')
    if not form.fields['account'].queryset.exists():
        messages.info(request, 'You need an active bank account before applying for a loan.')
        return redirect('create_account')
    return render(request, 'djangoapp/loan_apply.html', {'form': form, 'rates_json': json.dumps(
        {k: float(v) for k, v in LOAN_RATES.items()})})


def emi_api(request):
    """AJAX: server-side EMI calculator."""
    try:
        rate = LOAN_RATES[request.GET['type']]
        amount, months = Decimal(request.GET['amount']), int(request.GET['months'])
        if amount <= 0 or months <= 0:
            raise ValueError
    except (KeyError, ValueError, ArithmeticError):
        return JsonResponse({'error': 'Invalid input'}, status=400)
    emi = Loan.calculate_emi(amount, rate, months)
    return JsonResponse({'rate': float(rate), 'emi': float(emi), 'total': float(emi * months),
                         'interest': float(emi * months - amount)})


@role_required('User')
def loan_list(request):
    loans = Loan.objects.filter(account__owner=request.user).select_related('account')
    return render(request, 'djangoapp/loan_list.html', {'loans': loans})


@login_required(login_url='login')
def loan_detail(request, pk):
    loan = get_object_or_404(Loan.objects.select_related('account'), pk=pk)
    if not _can_review_loans(request.user) and loan.account.owner_id != request.user.id:
        return render(request, 'djangoapp/access_denied.html', status=403)
    rows = loan.schedule()
    paid_rows = [r for r in rows if r['paid']]
    return render(request, 'djangoapp/loan_detail.html', {
        'loan': loan, 'repayments': loan.repayments.select_related('transaction'), 'schedule': rows,
        'principal_repaid': sum((r['principal'] for r in paid_rows), Decimal('0')),
        'interest_paid': sum((r['interest'] for r in paid_rows), Decimal('0')),
        'principal_left': loan.principal - sum((r['principal'] for r in paid_rows), Decimal('0'))})


@role_required('User')
@require_POST
def loan_pay_emi(request, pk):
    loan = get_object_or_404(Loan, pk=pk, account__owner=request.user)
    try:
        services.pay_emi(loan.pk)
        messages.success(request, 'EMI paid successfully.')
    except BankError as e:
        messages.error(request, str(e))
    return redirect('loan_detail', pk=pk)


def _can_review_loans(user):
    from .rbac import has_role
    return has_role(user, ADMIN, LOAN_OFFICER)


@login_required(login_url='login')
def download_loan_document(request, pk):
    loan = get_object_or_404(Loan.objects.select_related('account'), pk=pk)
    if not _can_review_loans(request.user) and loan.account.owner_id != request.user.id:
        return render(request, 'djangoapp/access_denied.html', status=403)
    if not loan.document:
        raise Http404('Document not found')
    return FileResponse(loan.document.open('rb'), as_attachment=True, filename=Path(loan.document.name).name)


@role_required(LOAN_OFFICER)
@require_POST
def loan_verify_docs(request, pk):
    try:
        services.verify_loan_documents(pk, request.user)
        messages.success(request, f'Documents for loan #{pk} marked as verified.')
    except BankError as e:
        messages.error(request, str(e))
    return redirect(request.POST.get('next') or 'admin_loans')


@role_required(LOAN_OFFICER)
def admin_loans(request):
    status = request.GET.get('status', 'PENDING')
    qs = Loan.objects.select_related('account', 'reviewed_by')
    if status != 'ALL':
        qs = qs.filter(status=status)
    page = Paginator(qs, 10).get_page(request.GET.get('page'))
    return render(request, 'djangoapp/admin_loans.html', {
        'page': page, 'status': status, 'statuses': ['PENDING', 'APPROVED', 'REJECTED', 'CLOSED', 'ALL']})


@role_required(LOAN_OFFICER)
@require_POST
def loan_decision(request, pk, action):
    try:
        if action == 'approve':
            services.approve_loan(pk, request.user, request.POST.get('remarks', ''))
            messages.success(request, f'Loan #{pk} approved and amount credited.')
        elif action == 'reject':
            services.reject_loan(pk, request.user, request.POST.get('remarks', ''))
            messages.success(request, f'Loan #{pk} rejected.')
        else:
            raise Http404('Unknown action')
    except BankError as e:
        messages.error(request, str(e))
    return redirect(request.POST.get('next') or 'admin_loans')


# ======================= ADMIN: CONTACT INBOX =======================
REPLY_TEMPLATES = {
    'loan': [
        ('Documents for a loan', "Thank you for your interest in a JP Bank loan.\n\nDocuments required:\n- Identity proof (Aadhaar / PAN)\n- Address proof\n- Last 3 months' salary slips or 6 months' bank statement\n- Passport size photograph\n- Property or vehicle papers (for home / vehicle loans)\n\nYou can apply online: log in > Loans > Apply for a loan. The EMI is shown instantly, and our team reviews your application within 2 working days."),
        ('Interest rates', "Our current loan interest rates (per annum, reducing balance):\n- Home loan: 8.75%\n- Education loan: 9.50%\n- Vehicle loan: 10.00%\n- Personal loan: 12.50%\n\nLoan amount: Rs 10,000 to Rs 50,00,000. Tenure: 6 to 360 months. Use the EMI calculator on the Apply for a loan page to see your monthly instalment."),
    ],
    'account': [
        ('Open an account', "Opening a JP Bank account takes a few minutes.\n\n1. Sign up on our website and log in.\n2. Go to Accounts > Open account.\n3. Choose Savings, Salary or Current, fill your details and upload your Aadhaar document.\n4. Make the opening deposit (minimum Rs 500).\n\nYour account number is generated immediately."),
        ('Minimum balance and limits', "Minimum balance: Savings Rs 500, Salary and Current Rs 0. The daily debit limit (withdrawals plus transfers) is Rs 50,000 per account. You can view or download your statement anytime from your account page."),
    ],
    'card': [
        ('Lost or blocked card', "We are sorry to hear that. Please call our toll-free helpline 1800-123-4567 immediately so your card can be blocked. Never share your PIN, OTP or CVV with anyone, including bank staff."),
    ],
    'other': [
        ('General reply', "Thank you for contacting JP Bank. Our team has reviewed your query. Please call 1800-123-4567 (Mon-Sat, 9:30 am - 5 pm) or visit your nearest branch if you need further help."),
    ],
}


@role_required(SUPPORT)
def admin_messages(request):
    status = request.GET.get('status', 'open')
    if status not in ('open', 'resolved', 'all'):
        status = 'open'
    qs = ContactMessage.objects.select_related('replied_by', 'user')
    if status == 'open':
        qs = qs.exclude(status='RESOLVED')
    elif status == 'resolved':
        qs = qs.filter(status='RESOLVED')
    page = Paginator(qs, 10).get_page(request.GET.get('page'))
    return render(request, 'djangoapp/admin_messages.html', {
        'page': page, 'status': status, 'qs': f'status={status}', 'reply_templates': REPLY_TEMPLATES,
        'n_open': ContactMessage.objects.exclude(status='RESOLVED').count(),
        'n_resolved': ContactMessage.objects.filter(status='RESOLVED').count()})


def _inbox_redirect(status):
    return redirect(f"{reverse('admin_messages')}?status={status if status in ('open', 'resolved', 'all') else 'open'}")


@role_required(SUPPORT)
@require_POST
def reply_message(request, pk):
    """Email the solution to the customer, store it, and mark the enquiry resolved."""
    m = get_object_or_404(ContactMessage, pk=pk)
    reply = request.POST.get('reply', '').strip()
    status = request.POST.get('status', 'open')
    if len(reply) < 10:
        messages.error(request, 'Please write a reply of at least 10 characters.')
        return _inbox_redirect(status)
    body = (f'Dear {m.name},\n\nThank you for contacting JP Bank.\n\n{reply}\n\n'
            f'Regards,\nJP Bank Customer Care\n1800-123-4567\n\n'
            f'-----\nYour enquiry ({m.created_at:%d %b %Y}):\n{m.message}')
    try:
        send_mail(f'Re: your {m.get_subject_display().lower()} - JP Bank', body, None, [m.email], fail_silently=False)
    except Exception as exc:
        messages.error(request, f'The email could not be sent ({exc.__class__.__name__}). The reply was not saved; please try again.')
        return _inbox_redirect(status)
    m.admin_reply, m.replied_at, m.replied_by, m.status = reply, timezone.now(), request.user, 'RESOLVED'
    m.save()
    messages.success(request, f'Reply sent to {m.email} and the enquiry is marked resolved.')
    return _inbox_redirect(status)


@role_required(SUPPORT)
@require_POST
def resolve_message(request, pk):
    m = get_object_or_404(ContactMessage, pk=pk)
    m.status = 'OPEN' if m.status == 'RESOLVED' else 'RESOLVED'
    m.save(update_fields=['status'])
    messages.success(request, f'Enquiry from {m.name} marked as {"resolved" if m.is_resolved else "open again"}.')
    return _inbox_redirect(request.POST.get('status', 'open'))


@role_required(SUPPORT)
@require_POST
def ticket_in_progress(request, pk):
    """Support staff mark a complaint as being worked on."""
    m = get_object_or_404(ContactMessage, pk=pk)
    m.status = 'IN_PROGRESS'
    m.save(update_fields=['status'])
    messages.success(request, f'Enquiry from {m.name} is now in progress.')
    return _inbox_redirect(request.POST.get('status', 'open'))


# ======================= BLOG (class-based views) =======================
class PostListView(ListView):
    model = BlogPost
    paginate_by = 5
    template_name = 'djangoapp/blog_list.html'
    context_object_name = 'posts'

    def get_queryset(self):
        qs = BlogPost.objects.select_related('author')
        q = self.request.GET.get('q')
        return qs.filter(Q(title__icontains=q) | Q(content__icontains=q)) if q else qs


class PostDetailView(DetailView):
    model = BlogPost
    template_name = 'djangoapp/blog_detail.html'


class PostCreateView(LoginRequiredMixin, CreateView):
    model = BlogPost
    form_class = BlogPostForm
    template_name = 'djangoapp/blog_form.html'
    login_url = 'login'

    def form_valid(self, form):
        form.instance.author = self.request.user
        messages.success(self.request, 'Post published.')
        return super().form_valid(form)

    success_url = reverse_lazy('blog')


class AuthorRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    login_url = 'login'

    def test_func(self):
        post = self.get_object()
        return post.author_id == self.request.user.id or is_admin(self.request.user)


class PostUpdateView(AuthorRequiredMixin, UpdateView):
    model = BlogPost
    form_class = BlogPostForm
    template_name = 'djangoapp/blog_form.html'
    success_url = reverse_lazy('blog')


class PostDeleteView(AuthorRequiredMixin, DeleteView):
    model = BlogPost
    template_name = 'djangoapp/confirm_delete.html'
    success_url = reverse_lazy('blog')

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx.update(title='Delete blog post', object=self.object.title, warning='', cancel='blog')
        return ctx
