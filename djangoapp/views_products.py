"""Customer-facing banking products: offers, cards, rewards, FD / RD, application tracking."""
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import calculators, services
from .forms import CardApplicationForm, DepositApplicationForm
from .models import (BankAccount, CardApplication, CardProduct, ContactMessage, DepositApplication, DepositScheme,
                     Loan, Offer, RewardItem, RewardLedger, RewardRedemption, RewardRule)
from .rbac import CUSTOMER, is_admin, is_customer, role_required
from .services import BankError


# ======================= OFFERS =======================
def offers(request):
    category = request.GET.get('category', '')
    qs = Offer.live()
    if category in dict(Offer.CATEGORIES):
        qs = qs.filter(category=category)
    return render(request, 'djangoapp/offers.html', {'offers': qs, 'category': category,
                                                     'categories': Offer.CATEGORIES})


# ======================= CARDS =======================
def cards(request):
    kind = request.GET.get('type', '')
    qs = CardProduct.objects.filter(is_active=True)
    if kind in ('DEBIT', 'CREDIT'):
        qs = qs.filter(card_type=kind)
    return render(request, 'djangoapp/cards.html', {'cards': qs, 'kind': kind,
                                                    'offers': Offer.live().filter(category='CARD')[:3]})


def card_detail(request, pk):
    product = get_object_or_404(CardProduct, pk=pk, is_active=True)
    return render(request, 'djangoapp/card_detail.html', {'card': product})


@role_required(CUSTOMER)
def card_apply(request, pk):
    product = get_object_or_404(CardProduct, pk=pk, is_active=True)
    form = CardApplicationForm(request.POST or None, user=request.user, product=product)
    if not form.fields['account'].queryset.exists():
        messages.info(request, 'You need an active bank account before applying for a card.')
        return redirect('create_account')
    if request.method == 'POST' and form.is_valid():
        app = form.save(commit=False)
        app.product, app.applicant = product, request.user
        app.save()
        messages.success(request, f'{product.name} application submitted. Track it under My applications.')
        return redirect('my_applications')
    return render(request, 'djangoapp/card_apply.html', {'form': form, 'card': product})


# ======================= FIXED / RECURRING DEPOSITS =======================
def deposits(request):
    schemes = list(DepositScheme.objects.filter(is_active=True))
    return render(request, 'djangoapp/deposits.html', {
        'fd_schemes': [x for x in schemes if x.kind == 'FD'], 'rd_schemes': [x for x in schemes if x.kind == 'RD'],
        'offers': Offer.live().filter(category='DEPOSIT')[:3]})


@role_required(CUSTOMER)
def deposit_apply(request, pk):
    scheme = get_object_or_404(DepositScheme, pk=pk, is_active=True)
    form = DepositApplicationForm(request.POST or None, user=request.user, scheme=scheme)
    if not form.fields['account'].queryset.exists():
        messages.info(request, 'You need an active bank account before opening a deposit.')
        return redirect('create_account')
    if request.method == 'POST' and form.is_valid():
        dep = form.save()
        messages.success(request, f'{scheme.get_kind_display()} application #{dep.pk} submitted for approval.')
        return redirect('deposit_detail', pk=dep.pk)
    return render(request, 'djangoapp/deposit_apply.html', {'form': form, 'scheme': scheme})


@login_required(login_url='login')
def deposit_detail(request, pk):
    dep = get_object_or_404(DepositApplication.objects.select_related('scheme', 'account'), pk=pk)
    if not is_admin(request.user) and dep.applicant_id != request.user.id:
        return render(request, 'djangoapp/access_denied.html', status=403)
    is_owner = dep.applicant_id == request.user.id
    return render(request, 'djangoapp/deposit_detail.html', {
        'dep': dep, 'is_owner': is_owner,
        'payout_now': dep.payout_if_closed_now() if dep.status == 'ACTIVE' else None})


@role_required(CUSTOMER)
@require_POST
def deposit_pay(request, pk):
    try:
        services.pay_rd_instalment(pk, request.user)
        messages.success(request, 'Instalment paid.')
    except DepositApplication.DoesNotExist:
        return render(request, 'djangoapp/access_denied.html', status=403)
    except BankError as e:
        messages.error(request, str(e))
    return redirect('deposit_detail', pk=pk)


@role_required(CUSTOMER)
@require_POST
def deposit_close(request, pk):
    try:
        dep = services.close_deposit(pk, request.user)
        messages.success(request, f'Deposit closed. Rs {dep.payout:,.2f} has been credited to your account.')
    except DepositApplication.DoesNotExist:
        return render(request, 'djangoapp/access_denied.html', status=403)
    except BankError as e:
        messages.error(request, str(e))
    return redirect('deposit_detail', pk=pk)


def deposit_calc_api(request):
    """AJAX: maturity amount for a scheme (rate comes from the scheme, never from the browser)."""
    try:
        scheme = DepositScheme.objects.get(pk=request.GET['scheme'], is_active=True)
        amount, months = Decimal(request.GET['amount']), int(request.GET['months'])
        if amount <= 0 or not 1 <= months <= 240:
            raise ValueError
    except (KeyError, ValueError, ArithmeticError, InvalidOperation, DepositScheme.DoesNotExist):
        return JsonResponse({'error': 'Invalid input'}, status=400)
    rate = scheme.interest_rate + (scheme.senior_bonus if request.GET.get('senior') == '1' else 0)
    total = calculators.maturity(scheme.kind, amount, rate, months)
    put_in = calculators.invested(scheme.kind, amount, months)
    return JsonResponse({'rate': float(rate), 'maturity': float(total), 'invested': float(put_in),
                         'interest': float(total - put_in), 'kind': scheme.kind})


# ======================= REWARDS =======================
def rewards(request):
    ctx = {'rules': RewardRule.objects.filter(is_active=True), 'items': RewardItem.objects.filter(is_active=True),
           'offers': Offer.live().filter(category='REWARD')[:3], 'is_member': False}
    if request.user.is_authenticated and is_customer(request.user):
        ctx.update(is_member=True, summary=services.reward_summary(request.user),
                   ledger=RewardLedger.objects.filter(user=request.user)[:8],
                   redemptions=RewardRedemption.objects.filter(user=request.user).select_related('item')[:6],
                   accounts=BankAccount.objects.filter(owner=request.user, status='ACTIVE'))
    return render(request, 'djangoapp/rewards.html', ctx)


@role_required(CUSTOMER)
@require_POST
def redeem(request, pk):
    try:
        red = services.redeem_reward(request.user, pk, request.POST.get('account'))
        messages.success(request, f'Request placed for {red.item.name}. {red.points_spent} points are on hold until it is processed.')
    except RewardItem.DoesNotExist:
        messages.error(request, 'That reward does not exist.')
    except BankError as e:
        messages.error(request, str(e))
    return redirect('rewards')


# ======================= CUSTOMER: TRACK EVERYTHING =======================
@role_required(CUSTOMER)
def my_applications(request):
    u = request.user
    return render(request, 'djangoapp/my_applications.html', {
        'loans': Loan.objects.filter(account__owner=u).select_related('account'),
        'card_apps': CardApplication.objects.filter(applicant=u).select_related('product', 'account'),
        'deposit_apps': DepositApplication.objects.filter(applicant=u).select_related('scheme', 'account'),
        'redemptions': RewardRedemption.objects.filter(user=u).select_related('item')})


@role_required(CUSTOMER)
def my_enquiries(request):
    return render(request, 'djangoapp/my_enquiries.html', {
        'tickets': ContactMessage.objects.filter(user=request.user)})
