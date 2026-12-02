"""Staff and admin screens for the banking modules, plus staff management and reports."""
import csv
from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.models import Group, User
from django.core.paginator import Paginator
from django.db.models import Count, Sum
from django.db.models.deletion import ProtectedError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import services
from .forms import (CardProductForm, DepositSchemeForm, OfferForm, RewardItemForm, RewardRuleForm, StaffCreateForm,
                    StaffEditForm)
from .models import (BankAccount, CardApplication, CardProduct, ContactMessage, DepositApplication, DepositScheme,
                     Loan, Offer, RewardItem, RewardLedger, RewardRedemption, RewardRule, Transaction)
from .rbac import (ADMIN, CARD_MANAGER, LOAN_OFFICER, ROLE_ABILITIES, ROLE_LABELS, STAFF_ROLES, SUPPORT,
                   primary_role, role_required)
from .services import BankError


def form_page(request, form, title, cancel, subtitle='', multipart=False, submit='Save'):
    return render(request, 'djangoapp/generic_form.html', {
        'form': form, 'title': title, 'cancel': cancel, 'subtitle': subtitle, 'multipart': multipart,
        'submit': submit})


# ======================= STAFF HOME (support / loan officer / card manager) =======================
@role_required(SUPPORT, LOAN_OFFICER, CARD_MANAGER)
def staff_dashboard(request):
    role = primary_role(request.user)
    ctx = {'role': role, 'role_label': ROLE_LABELS.get(role, ''), 'abilities': ROLE_ABILITIES.get(role, []),
           'today': timezone.localdate()}
    if role == SUPPORT:
        ctx['queue'] = ContactMessage.objects.exclude(status='RESOLVED')[:6]
        ctx['counts'] = [('Open', ContactMessage.objects.filter(status='OPEN').count()),
                         ('In progress', ContactMessage.objects.filter(status='IN_PROGRESS').count()),
                         ('Resolved', ContactMessage.objects.filter(status='RESOLVED').count())]
        ctx['action'] = ('Open the support inbox', 'admin_messages')
    elif role == LOAN_OFFICER:
        ctx['queue_loans'] = Loan.objects.filter(status='PENDING').select_related('account')[:6]
        ctx['counts'] = [('Awaiting decision', Loan.objects.filter(status='PENDING').count()),
                         ('Approved', Loan.objects.filter(status='APPROVED').count()),
                         ('Rejected', Loan.objects.filter(status='REJECTED').count())]
        ctx['action'] = ('Open the loan queue', 'admin_loans')
    else:
        ctx['queue_cards'] = CardApplication.objects.filter(status__in=['PENDING', 'REVIEW']).select_related(
            'product', 'account')[:6]
        ctx['counts'] = [('Awaiting decision', CardApplication.objects.filter(status__in=['PENDING', 'REVIEW']).count()),
                         ('Approved', CardApplication.objects.filter(status='APPROVED').count()),
                         ('Rejected', CardApplication.objects.filter(status='REJECTED').count())]
        ctx['action'] = ('Open card applications', 'manage_card_applications')
    return render(request, 'djangoapp/staff_dashboard.html', ctx)


# ======================= OFFERS =======================
@role_required(ADMIN)
def manage_offers(request):
    return render(request, 'djangoapp/manage_offers.html', {'offers': Offer.objects.all().order_by('-created_at')})


@role_required(ADMIN)
def offer_create(request):
    form = OfferForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        offer = form.save(commit=False)
        offer.created_by = request.user
        offer.save()
        messages.success(request, f'Offer "{offer.title}" created.')
        return redirect('manage_offers')
    return form_page(request, form, 'New offer', 'manage_offers', multipart=True, submit='Publish offer',
                     subtitle='Offers appear on the home page and the Offers page until the expiry date.')


@role_required(ADMIN)
def offer_edit(request, pk):
    offer = get_object_or_404(Offer, pk=pk)
    form = OfferForm(request.POST or None, request.FILES or None, instance=offer)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Offer updated.')
        return redirect('manage_offers')
    return form_page(request, form, f'Edit offer: {offer.title}', 'manage_offers', multipart=True)


@role_required(ADMIN)
@require_POST
def offer_toggle(request, pk):
    offer = get_object_or_404(Offer, pk=pk)
    offer.is_active = not offer.is_active
    offer.save(update_fields=['is_active'])
    messages.success(request, f'Offer "{offer.title}" is now {"visible" if offer.is_active else "paused"}.')
    return redirect('manage_offers')


@role_required(ADMIN)
def offer_delete(request, pk):
    offer = get_object_or_404(Offer, pk=pk)
    if request.method == 'POST':
        offer.delete()
        messages.success(request, 'Offer deleted.')
        return redirect('manage_offers')
    return render(request, 'djangoapp/confirm_delete.html', {
        'title': 'Delete offer', 'object': offer.title, 'warning': '', 'cancel': 'manage_offers'})


# ======================= CARD PRODUCTS (catalogue) =======================
@role_required(ADMIN)
def manage_card_products(request):
    return render(request, 'djangoapp/manage_card_products.html', {
        'products': CardProduct.objects.annotate(n_apps=Count('applications'))})


@role_required(ADMIN)
def card_product_create(request):
    form = CardProductForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Card added to the catalogue.')
        return redirect('manage_card_products')
    return form_page(request, form, 'New card', 'manage_card_products', submit='Add card')


@role_required(ADMIN)
def card_product_edit(request, pk):
    product = get_object_or_404(CardProduct, pk=pk)
    form = CardProductForm(request.POST or None, instance=product)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Card updated.')
        return redirect('manage_card_products')
    return form_page(request, form, f'Edit card: {product.name}', 'manage_card_products')


@role_required(ADMIN)
def card_product_delete(request, pk):
    product = get_object_or_404(CardProduct, pk=pk)
    if request.method == 'POST':
        try:
            product.delete()
            messages.success(request, 'Card deleted.')
        except ProtectedError:
            messages.error(request, 'This card has applications, so it cannot be deleted. Untick "Is active" to hide it instead.')
        return redirect('manage_card_products')
    return render(request, 'djangoapp/confirm_delete.html', {
        'title': 'Delete card', 'object': product.name, 'warning': '', 'cancel': 'manage_card_products'})


# ======================= CARD APPLICATIONS (card manager) =======================
@role_required(CARD_MANAGER)
def manage_card_applications(request):
    status = request.GET.get('status', 'open')
    qs = CardApplication.objects.select_related('product', 'account', 'applicant', 'reviewed_by')
    if status == 'open':
        qs = qs.filter(status__in=['PENDING', 'REVIEW'])
    elif status in ('APPROVED', 'REJECTED'):
        qs = qs.filter(status=status)
    else:
        status = 'all'
    page = Paginator(qs, 8).get_page(request.GET.get('page'))
    for app in page:
        app.checks = app.eligibility_checks()
        app.is_eligible = all(c['ok'] for c in app.checks)
    return render(request, 'djangoapp/manage_card_applications.html', {
        'page': page, 'status': status, 'qs': f'status={status}',
        'statuses': [('open', 'Needs action'), ('APPROVED', 'Approved'), ('REJECTED', 'Rejected'), ('all', 'All')]})


@role_required(CARD_MANAGER)
@require_POST
def card_decision(request, pk, action):
    try:
        app = services.decide_card(pk, request.user, action, request.POST.get('remarks', ''))
        label = {'review': 'moved to under review', 'approve': 'approved', 'reject': 'rejected'}[action]
        messages.success(request, f'{app.product.name} application #{app.pk} {label}.')
    except BankError as e:
        messages.error(request, str(e))
    status = request.POST.get('status', 'open')
    if status not in ('open', 'APPROVED', 'REJECTED', 'all'):
        status = 'open'
    return redirect(f"{reverse('manage_card_applications')}?status={status}")


# ======================= REWARDS (admin) =======================
@role_required(ADMIN)
def manage_rewards(request, tab='requests'):
    page = Paginator(RewardRedemption.objects.select_related('item', 'user', 'account'), 10).get_page(
        request.GET.get('page'))
    return render(request, 'djangoapp/manage_rewards.html', {
        'tab': tab, 'page': page, 'qs': '', 'rules': RewardRule.objects.all(),
        'items': RewardItem.objects.all(),
        'pending': RewardRedemption.objects.filter(status='PENDING').count(),
        'points_issued': RewardLedger.objects.filter(points__gt=0).aggregate(t=Sum('points'))['t'] or 0,
        'points_redeemed': -(RewardLedger.objects.filter(kind='REDEEM').aggregate(t=Sum('points'))['t'] or 0)})


def _crud(request, form_class, model, pk, title, redirect_to, submit='Save'):
    instance = get_object_or_404(model, pk=pk) if pk else None
    form = form_class(request.POST or None, instance=instance)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Saved.')
        return redirect(redirect_to)
    return form_page(request, form, title, redirect_to, submit=submit)


@role_required(ADMIN)
def reward_rule_edit(request, pk=None):
    return _crud(request, RewardRuleForm, RewardRule, pk, 'Edit reward rule' if pk else 'New reward rule',
                 'manage_rewards_rules')


@role_required(ADMIN)
def reward_item_edit(request, pk=None):
    return _crud(request, RewardItemForm, RewardItem, pk, 'Edit reward' if pk else 'New reward',
                 'manage_rewards_items')


@role_required(ADMIN)
@require_POST
def reward_rule_delete(request, pk):
    get_object_or_404(RewardRule, pk=pk).delete()
    messages.success(request, 'Reward rule deleted.')
    return redirect('manage_rewards_rules')


@role_required(ADMIN)
@require_POST
def reward_item_delete(request, pk):
    try:
        get_object_or_404(RewardItem, pk=pk).delete()
        messages.success(request, 'Reward deleted.')
    except ProtectedError:
        messages.error(request, 'This reward has redemption requests, so it cannot be deleted. Untick "Is active" to hide it.')
    return redirect('manage_rewards_items')


@role_required(ADMIN)
@require_POST
def redemption_decision(request, pk, action):
    try:
        services.decide_redemption(pk, request.user, action == 'approve', request.POST.get('remarks', ''))
        messages.success(request, f'Request #{pk} {"fulfilled" if action == "approve" else "rejected and points refunded"}.')
    except BankError as e:
        messages.error(request, str(e))
    return redirect('manage_rewards')


# ======================= DEPOSITS (admin) =======================
@role_required(ADMIN)
def manage_deposits(request, tab='applications'):
    status = request.GET.get('status', 'PENDING')
    qs = DepositApplication.objects.select_related('scheme', 'account', 'applicant')
    if status in ('PENDING', 'ACTIVE', 'REJECTED', 'MATURED', 'CLOSED'):
        qs = qs.filter(status=status)
    else:
        status = 'ALL'
    page = Paginator(qs, 10).get_page(request.GET.get('page'))
    return render(request, 'djangoapp/manage_deposits.html', {
        'tab': tab, 'page': page, 'status': status, 'qs': f'status={status}',
        'statuses': ['PENDING', 'ACTIVE', 'MATURED', 'CLOSED', 'REJECTED', 'ALL'],
        'schemes': DepositScheme.objects.annotate(n_apps=Count('applications')),
        'pending': DepositApplication.objects.filter(status='PENDING').count()})


@role_required(ADMIN)
def scheme_edit(request, pk=None):
    return _crud(request, DepositSchemeForm, DepositScheme, pk, 'Edit deposit scheme' if pk else 'New deposit scheme',
                 'manage_deposit_schemes')


@role_required(ADMIN)
@require_POST
def scheme_delete(request, pk):
    try:
        get_object_or_404(DepositScheme, pk=pk).delete()
        messages.success(request, 'Scheme deleted.')
    except ProtectedError:
        messages.error(request, 'This scheme has applications, so it cannot be deleted. Untick "Is active" to hide it.')
    return redirect('manage_deposit_schemes')


@role_required(ADMIN)
@require_POST
def deposit_decision(request, pk, action):
    try:
        services.decide_deposit(pk, request.user, action == 'approve', request.POST.get('remarks', ''))
        messages.success(request, f'Deposit #{pk} {"approved and booked" if action == "approve" else "rejected"}.')
    except BankError as e:
        messages.error(request, str(e))
    return redirect('manage_deposits')


# ======================= STAFF & ROLES =======================
@role_required(ADMIN)
def manage_staff(request):
    staff = (User.objects.filter(groups__name__in=(ADMIN,) + STAFF_ROLES).distinct().order_by('username'))
    rows = [{'user': u, 'role': ROLE_LABELS.get(primary_role(u), '-')} for u in staff]
    matrix = [{'label': ROLE_LABELS[r], 'abilities': ROLE_ABILITIES[r]} for r in (ADMIN,) + STAFF_ROLES]
    return render(request, 'djangoapp/manage_staff.html', {'rows': rows, 'matrix': matrix})


def _set_role(user, role):
    user.groups.remove(*Group.objects.filter(name__in=(ADMIN,) + STAFF_ROLES))
    user.groups.add(Group.objects.get_or_create(name=role)[0])


@role_required(ADMIN)
def staff_create(request):
    form = StaffCreateForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        user = User.objects.create_user(d['username'], d['email'], d['password'], first_name=d['first_name'])
        _set_role(user, d['role'])
        messages.success(request, f'{user.username} added as {ROLE_LABELS[d["role"]]}.')
        return redirect('manage_staff')
    return form_page(request, form, 'Add a staff member', 'manage_staff', submit='Create staff login',
                     subtitle='Pick the role carefully: it decides which screens this person can open.')


@role_required(ADMIN)
def staff_edit(request, user_id):
    user = get_object_or_404(User.objects.filter(groups__name__in=(ADMIN,) + STAFF_ROLES).distinct(), pk=user_id)
    form = StaffEditForm(request.POST or None, initial={'role': primary_role(user), 'is_active': user.is_active})
    if request.method == 'POST' and form.is_valid():
        if user.pk == request.user.pk and (form.cleaned_data['role'] != ADMIN or not form.cleaned_data['is_active']):
            messages.error(request, 'You cannot remove your own admin access or deactivate yourself.')
        elif user.is_superuser and form.cleaned_data['role'] != ADMIN:
            messages.error(request, 'A super user always stays Bank admin.')
        else:
            _set_role(user, form.cleaned_data['role'])
            user.is_active = form.cleaned_data['is_active']
            user.save(update_fields=['is_active'])
            messages.success(request, f'{user.username} updated.')
            return redirect('manage_staff')
    return form_page(request, form, f'Edit staff: {user.username}', 'manage_staff')


# ======================= REPORTS & ANALYTICS =======================
@role_required(ADMIN)
def reports(request):
    today = timezone.localdate()
    days = [today - timedelta(days=i) for i in range(13, -1, -1)]
    vol = {}
    for t in Transaction.objects.filter(created_at__date__gte=days[0]).values('created_at__date').annotate(
            v=Sum('amount'), n=Count('id')):
        vol[t['created_at__date']] = t
    peak = max([float(v['v']) for v in vol.values()] + [1])
    chart = [{'label': d.strftime('%d %b'), 'value': float(vol.get(d, {}).get('v', 0)),
              'n': vol.get(d, {}).get('n', 0), 'pct': int(float(vol.get(d, {}).get('v', 0)) * 100 / peak)}
             for d in days]
    type_labels = dict(Transaction.TYPES)
    by_type = [{'label': type_labels.get(r['txn_type'], r['txn_type']), 'n': r['n'], 'total': r['t']}
               for r in Transaction.objects.values('txn_type').annotate(n=Count('id'), t=Sum('amount')).order_by('-t')]
    loans = list(Loan.objects.values('status').annotate(n=Count('id'), t=Sum('principal')).order_by('status'))
    cards = list(CardApplication.objects.values('status').annotate(n=Count('id')).order_by('status'))
    cards_by_product = list(CardProduct.objects.annotate(n=Count('applications')).order_by('-n')[:5])
    deposits = list(DepositApplication.objects.values('scheme__kind', 'status').annotate(
        n=Count('id'), t=Sum('amount')).order_by('scheme__kind', 'status'))
    ctx = {
        'customers': User.objects.filter(groups__name='User').count(),
        'accounts': BankAccount.objects.count(),
        'deposits_held': BankAccount.objects.aggregate(t=Sum('balance'))['t'] or 0,
        'chart': chart, 'by_type': by_type, 'loans': loans, 'cards': cards, 'cards_by_product': cards_by_product,
        'deposit_rows': deposits,
        'fd_live': DepositApplication.objects.filter(status='ACTIVE', scheme__kind='FD').aggregate(t=Sum('amount'))['t'] or 0,
        'rd_live': DepositApplication.objects.filter(status='ACTIVE', scheme__kind='RD').count(),
        'points_issued': RewardLedger.objects.filter(points__gt=0).aggregate(t=Sum('points'))['t'] or 0,
        'points_redeemed': -(RewardLedger.objects.filter(kind='REDEEM').aggregate(t=Sum('points'))['t'] or 0),
        'offers_live': Offer.live().count(), 'offers_total': Offer.objects.count(),
        'tickets': list(ContactMessage.objects.values('status').annotate(n=Count('id')).order_by('status')),
        'top_accounts': BankAccount.objects.order_by('-balance')[:5]}
    if request.GET.get('export') == 'csv':
        resp = HttpResponse(content_type='text/csv')
        resp['Content-Disposition'] = 'attachment; filename="jp_bank_report.csv"'
        w = csv.writer(resp)
        w.writerow(['Metric', 'Value'])
        for k in ('customers', 'accounts', 'deposits_held', 'fd_live', 'rd_live', 'points_issued',
                  'points_redeemed', 'offers_live'):
            w.writerow([k.replace('_', ' ').title(), ctx[k]])
        w.writerow([])
        w.writerow(['Transaction type', 'Count', 'Total (Rs)'])
        for r in by_type:
            w.writerow([r['label'], r['n'], r['total']])
        w.writerow([])
        w.writerow(['Loan status', 'Count', 'Principal (Rs)'])
        for r in loans:
            w.writerow([r['status'], r['n'], r['t']])
        return resp
    return render(request, 'djangoapp/reports.html', ctx)
