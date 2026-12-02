"""Banking operations. Every function runs inside ONE database transaction
(ACID): either all balance updates + ledger rows are saved, or none are."""
import random
from decimal import Decimal

from django.db import transaction as db_tx
from django.db.models import Sum
from django.utils import timezone

from . import calculators
from .models import (BankAccount, CardApplication, DepositApplication, Loan, LoanRepayment, RewardItem, RewardLedger,
                     RewardRedemption, RewardRule, Transaction, TIERS, DAILY_LIMIT, add_months)


class BankError(Exception):
    """Business-rule violation shown to the user as a message."""


def _lock(account_id):
    return BankAccount.objects.select_for_update().get(pk=account_id)


def _post(account, txn_type, amount, description='', counterparty=None):
    sign = 1 if txn_type in Transaction.CREDIT_TYPES else -1
    account.balance += sign * amount
    account.save(update_fields=['balance'])
    txn = Transaction.objects.create(account=account, txn_type=txn_type, amount=amount,
                                     balance_after=account.balance, description=description,
                                     counterparty=counterparty)
    award_points(account, txn)
    return txn


def _check_active(account):
    if not account.is_active:
        raise BankError(f'Account {account.account_number} is {account.get_status_display().lower()}.')


def spent_today(account):
    start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    return account.transactions.filter(
        txn_type__in=['WITHDRAW', 'TRANSFER_OUT'], created_at__gte=start
    ).aggregate(t=Sum('amount'))['t'] or Decimal('0')


def _check_debit(account, amount):
    _check_active(account)
    if account.balance - amount < account.min_balance:
        raise BankError(f'Insufficient funds. A minimum balance of ₹{account.min_balance} must be maintained.')
    if spent_today(account) + amount > DAILY_LIMIT:
        raise BankError(f'Daily debit limit of ₹{DAILY_LIMIT:,.0f} exceeded.')


@db_tx.atomic
def deposit(account_id, amount, description='Cash deposit'):
    account = _lock(account_id)
    _check_active(account)
    return _post(account, 'DEPOSIT', amount, description)


@db_tx.atomic
def withdraw(account_id, amount, description='Cash withdrawal'):
    account = _lock(account_id)
    _check_debit(account, amount)
    return _post(account, 'WITHDRAW', amount, description)


@db_tx.atomic
def transfer(from_id, to_number, amount, name='', bank='JP Bank', remark=''):
    """Internal (JP Bank) transfers credit the receiver too; other banks are debit-only."""
    sender = _lock(from_id)
    if sender.account_number == to_number:
        raise BankError('You cannot transfer to the same account.')
    _check_debit(sender, amount)
    receiver = BankAccount.objects.filter(account_number=to_number).first()
    if receiver:
        receiver = _lock(receiver.pk)
        _check_active(receiver)
        _post(sender, 'TRANSFER_OUT', amount, f'To {receiver.customer_name} {remark}'.strip(), receiver)
        _post(receiver, 'TRANSFER_IN', amount, f'From {sender.customer_name} {remark}'.strip(), sender)
    else:
        _post(sender, 'TRANSFER_OUT', amount, f'To {name or to_number} ({bank}) {remark}'.strip())
    return sender


@db_tx.atomic
def approve_loan(loan_id, admin_user, remarks=''):
    loan = Loan.objects.select_for_update().get(pk=loan_id)
    if loan.status != 'PENDING':
        raise BankError('Only pending loans can be approved.')
    if loan.document and not loan.docs_verified:
        raise BankError('Verify the submitted documents before approving this loan.')
    account = _lock(loan.account_id)
    _check_active(account)
    _post(account, 'LOAN_CREDIT', loan.principal, f'{loan.loan_type} loan #{loan.pk} disbursed')
    loan.status, loan.reviewed_by, loan.reviewed_at = 'APPROVED', admin_user, timezone.now()
    loan.remarks = (remarks or '').strip()[:200]
    loan.save()
    return loan


@db_tx.atomic
def verify_loan_documents(loan_id, user):
    loan = Loan.objects.select_for_update().get(pk=loan_id)
    if loan.status != 'PENDING':
        raise BankError('Only pending loans need document verification.')
    loan.docs_verified, loan.docs_verified_by, loan.docs_verified_at = True, user, timezone.now()
    loan.save(update_fields=['docs_verified', 'docs_verified_by', 'docs_verified_at'])
    return loan


@db_tx.atomic
def reject_loan(loan_id, admin_user, remarks=''):
    loan = Loan.objects.select_for_update().get(pk=loan_id)
    if loan.status != 'PENDING':
        raise BankError('Only pending loans can be rejected.')
    loan.status, loan.reviewed_by, loan.reviewed_at = 'REJECTED', admin_user, timezone.now()
    loan.remarks = remarks or 'Rejected by bank'
    loan.save()
    return loan


@db_tx.atomic
def pay_emi(loan_id):
    loan = Loan.objects.select_for_update().get(pk=loan_id)
    if loan.status != 'APPROVED':
        raise BankError('This loan is not active.')
    account = _lock(loan.account_id)
    _check_active(account)
    if account.balance - loan.emi < account.min_balance:
        raise BankError('Insufficient balance to pay this EMI.')
    n = loan.emis_paid + 1
    txn = _post(account, 'LOAN_EMI', loan.emi, f'EMI {n}/{loan.tenure_months} for loan #{loan.pk}')
    LoanRepayment.objects.create(loan=loan, installment_no=n, amount=loan.emi, transaction=txn)
    loan.emis_paid = n
    if n >= loan.tenure_months:
        loan.status = 'CLOSED'
    loan.save()
    return loan


# ======================= CARDS =======================
@db_tx.atomic
def decide_card(app_id, reviewer, action, remarks=''):
    """action: review | approve | reject. Approving a customer who fails an eligibility check needs a remark."""
    app = CardApplication.objects.select_for_update().get(pk=app_id)
    remarks = (remarks or '').strip()[:200]
    if not app.is_open:
        raise BankError('This application has already been decided.')
    if action == 'review':
        app.status = 'REVIEW'
    elif action == 'approve':
        if not app.eligible and len(remarks) < 5:
            raise BankError('The customer fails an eligibility check. Add a remark to approve anyway.')
        app.status = 'APPROVED'
        app.card_last4 = ''.join(random.choices('0123456789', k=4))
        app.credit_limit_granted = app.product.credit_limit if app.product.is_credit else Decimal('0')
    elif action == 'reject':
        if len(remarks) < 5:
            raise BankError('Add a remark (at least 5 characters) explaining the rejection.')
        app.status = 'REJECTED'
    else:
        raise BankError('Unknown action.')
    app.remarks = remarks or app.remarks
    app.reviewed_by, app.reviewed_at = reviewer, timezone.now()
    app.save()
    return app


# ======================= REWARDS =======================
def award_points(account, txn):
    """Called for every ledger posting: gives points when an active reward rule matches the transaction type."""
    if not account.owner_id:
        return None
    rule = RewardRule.objects.filter(txn_type=txn.txn_type, is_active=True).first()
    if not rule or txn.amount < rule.min_amount:
        return None
    points = min(int(txn.amount / Decimal(100) * rule.points_per_100), rule.max_points)
    if points <= 0:
        return None
    return RewardLedger.objects.create(user_id=account.owner_id, points=points, kind='EARN', transaction=txn,
                                       description=f'{rule.name} - {txn.get_txn_type_display()} of Rs {txn.amount:,.2f}')


def reward_balance(user):
    return RewardLedger.objects.filter(user=user).aggregate(t=Sum('points'))['t'] or 0


def reward_summary(user):
    entries = RewardLedger.objects.filter(user=user)
    balance = entries.aggregate(t=Sum('points'))['t'] or 0
    lifetime = entries.filter(points__gt=0).exclude(kind='REFUND').aggregate(t=Sum('points'))['t'] or 0
    tier, nxt = 'Silver', None
    for need, name in TIERS:
        if lifetime >= need:
            tier = name
            break
    higher = [(need, name) for need, name in TIERS if need > lifetime]
    if higher:
        nxt = min(higher)
    base = max([need for need, name in TIERS if need <= lifetime] + [0])
    progress = 100 if not nxt else int((lifetime - base) * 100 / (nxt[0] - base))
    return {'balance': balance, 'lifetime': lifetime, 'tier': tier, 'next_tier': nxt[1] if nxt else None,
            'to_next': (nxt[0] - lifetime) if nxt else 0, 'progress': progress}


@db_tx.atomic
def redeem_reward(user, item_id, account_id=None):
    """Points are deducted immediately and held until the admin approves (or refunded on rejection)."""
    item = RewardItem.objects.select_for_update().get(pk=item_id)
    if not item.is_active or item.stock < 1:
        raise BankError('This reward is not available right now.')
    if reward_balance(user) < item.points_cost:
        raise BankError(f'You need {item.points_cost} points for this reward.')
    account = None
    if item.kind == 'CASHBACK':
        account = BankAccount.objects.filter(pk=account_id, owner=user, status='ACTIVE').first()
        if not account:
            raise BankError('Choose an active account to receive the cashback.')
    RewardLedger.objects.create(user=user, points=-item.points_cost, kind='REDEEM',
                                description=f'Redeemed: {item.name}')
    item.stock -= 1
    item.save(update_fields=['stock'])
    return RewardRedemption.objects.create(user=user, item=item, account=account, points_spent=item.points_cost)


@db_tx.atomic
def decide_redemption(red_id, reviewer, approve, remarks=''):
    red = RewardRedemption.objects.select_for_update().get(pk=red_id)
    if red.status != 'PENDING':
        raise BankError('This request has already been handled.')
    remarks = (remarks or '').strip()[:200]
    if approve:
        if red.item.kind == 'CASHBACK' and red.item.cash_value > 0:
            if not red.account_id:
                raise BankError('No account was chosen for the cashback.')
            account = _lock(red.account_id)
            _check_active(account)
            _post(account, 'REWARD_CASHBACK', red.item.cash_value, f'Reward cashback - {red.item.name}')
        red.status = 'APPROVED'
    else:
        if len(remarks) < 5:
            raise BankError('Add a remark (at least 5 characters) explaining the rejection.')
        RewardLedger.objects.create(user=red.user, points=red.points_spent, kind='REFUND',
                                    description=f'Refund: {red.item.name} request rejected')
        item = RewardItem.objects.select_for_update().get(pk=red.item_id)
        item.stock += 1
        item.save(update_fields=['stock'])
        red.status = 'REJECTED'
    red.remarks, red.reviewed_by, red.reviewed_at = remarks, reviewer, timezone.now()
    red.save()
    return red


# ======================= FIXED / RECURRING DEPOSITS =======================
def _check_can_invest(account, amount):
    """Deposits are investments, so the daily withdrawal limit does not apply; the minimum balance does."""
    _check_active(account)
    if account.balance - amount < account.min_balance:
        raise BankError(f'Insufficient funds. A minimum balance of Rs {account.min_balance} must be maintained.')


@db_tx.atomic
def decide_deposit(app_id, reviewer, approve, remarks=''):
    """Approval books the deposit: FD debits the principal, RD debits the first monthly instalment."""
    dep = DepositApplication.objects.select_for_update().get(pk=app_id)
    if dep.status != 'PENDING':
        raise BankError('This application has already been decided.')
    remarks = (remarks or '').strip()[:200]
    if approve:
        account = _lock(dep.account_id)
        _check_can_invest(account, dep.amount)
        label = 'FD' if dep.kind == 'FD' else 'RD instalment 1'
        _post(account, 'DEPOSIT_OPEN', dep.amount, f'{label} - {dep.scheme.name} #{dep.pk}')
        today = timezone.localdate()
        dep.status, dep.start_date = 'ACTIVE', today
        dep.maturity_date = add_months(today, dep.tenure_months)
        dep.installments_paid = 1 if dep.kind == 'RD' else 0
    else:
        if len(remarks) < 5:
            raise BankError('Add a remark (at least 5 characters) explaining the rejection.')
        dep.status = 'REJECTED'
    dep.remarks, dep.reviewed_by, dep.reviewed_at = remarks, reviewer, timezone.now()
    dep.save()
    return dep


@db_tx.atomic
def pay_rd_instalment(dep_id, user):
    dep = DepositApplication.objects.select_for_update().get(pk=dep_id, applicant=user)
    if dep.kind != 'RD' or dep.status != 'ACTIVE':
        raise BankError('Instalments can only be paid on an active Recurring Deposit.')
    if dep.installments_paid >= dep.tenure_months:
        raise BankError('All instalments are already paid.')
    account = _lock(dep.account_id)
    _check_can_invest(account, dep.amount)
    n = dep.installments_paid + 1
    _post(account, 'DEPOSIT_OPEN', dep.amount, f'RD instalment {n}/{dep.tenure_months} - {dep.scheme.name} #{dep.pk}')
    dep.installments_paid = n
    dep.save(update_fields=['installments_paid'])
    return dep


@db_tx.atomic
def close_deposit(dep_id, user):
    """Pays the maturity amount (or the reduced premature amount) into the account."""
    dep = DepositApplication.objects.select_for_update().get(pk=dep_id, applicant=user)
    if dep.status != 'ACTIVE':
        raise BankError('Only an active deposit can be closed.')
    matured = dep.is_mature
    payout = dep.payout_if_closed_now()
    account = _lock(dep.account_id)
    _check_active(account)
    _post(account, 'DEPOSIT_PAYOUT', payout,
          f'{"Maturity" if matured else "Premature closure"} - {dep.scheme.name} #{dep.pk}')
    dep.status, dep.closed_at, dep.payout = ('MATURED' if matured else 'CLOSED'), timezone.now(), payout
    dep.save()
    return dep
