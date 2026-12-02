"""
JP Bank - database design (DBMS part)

Tables (all in 3NF):
  auth_user (Django)  1 --- 1  UserProfile
  auth_user           1 --- *  BankAccount
  BankAccount         1 --- *  Beneficiary
  BankAccount         1 --- *  Transaction
  BankAccount         1 --- *  Loan
  Loan                1 --- *  LoanRepayment   (each repayment also has one Transaction)
  auth_user           1 --- *  BlogPost
  ContactMessage      support ticket / enquiry (optionally linked to the customer)
  Offer               bank offers with banner + expiry date
  CardProduct         1 --- *  CardApplication  (application belongs to a customer + account)
  RewardRule / RewardItem ; RewardLedger (points) ; RewardRedemption
  DepositScheme       1 --- *  DepositApplication  (FD / RD)
"""
import calendar
import random
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.utils import timezone

phone_validator = RegexValidator(r'^[6-9]\d{9}$', 'Enter a valid 10 digit Indian mobile number.')
ifsc_validator = RegexValidator(r'^[A-Z]{4}0[A-Z0-9]{6}$', 'Enter a valid IFSC code (e.g. SBIN0001234).')

MIN_BALANCE = {'Savings': Decimal('500'), 'Salary': Decimal('0'), 'Current': Decimal('0')}
DAILY_LIMIT = Decimal('50000')


# 1. USER PROFILE ---------------------------------------------------------
class UserProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='userprofile')
    photo = models.ImageField(upload_to='profile_photos/', blank=True, null=True)

    def __str__(self):
        return self.user.username


# 2. BANK ACCOUNT ---------------------------------------------------------
class BankAccount(models.Model):
    ACCOUNT_TYPES = [('Savings', 'Savings'), ('Salary', 'Salary'), ('Current', 'Current')]
    STATUS = [('ACTIVE', 'Active'), ('FROZEN', 'Frozen'), ('CLOSED', 'Closed')]

    account_number = models.CharField(max_length=12, unique=True, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='bank_accounts')
    customer_name = models.CharField(max_length=100)
    date_of_birth = models.DateField(null=True, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=10, blank=True, validators=[phone_validator])
    address = models.TextField(blank=True)
    account_type = models.CharField(max_length=50, choices=ACCOUNT_TYPES)
    balance = models.DecimalField(max_digits=14, decimal_places=2, default=0,
                                  validators=[MinValueValidator(Decimal('0'))])
    status = models.CharField(max_length=10, choices=STATUS, default='ACTIVE')
    aadhaar_document = models.FileField(upload_to='aadhaar_documents/', blank=True, null=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-id']

    def save(self, *args, **kwargs):
        if not self.account_number:
            while True:
                number = 'JP' + ''.join(random.choices('0123456789', k=10))
                if not BankAccount.objects.filter(account_number=number).exists():
                    self.account_number = number
                    break
        super().save(*args, **kwargs)

    @property
    def min_balance(self):
        return MIN_BALANCE.get(self.account_type, Decimal('0'))

    @property
    def is_active(self):
        return self.status == 'ACTIVE'

    def __str__(self):
        return f'{self.account_number} - {self.customer_name}'


# 3. BENEFICIARY ----------------------------------------------------------
class Beneficiary(models.Model):
    bank_account = models.ForeignKey(BankAccount, on_delete=models.CASCADE, related_name='beneficiaries')
    beneficiary_name = models.CharField(max_length=100)
    account_number = models.CharField(max_length=30)
    bank_name = models.CharField(max_length=100, blank=True, default='JP Bank')
    ifsc_code = models.CharField(max_length=20, blank=True, validators=[ifsc_validator])

    class Meta:
        unique_together = ('bank_account', 'account_number')

    def __str__(self):
        return f'{self.beneficiary_name} ({self.account_number})'


# 4. TRANSACTION ----------------------------------------------------------
class Transaction(models.Model):
    TYPES = [
        ('OPENING', 'Opening deposit'), ('DEPOSIT', 'Deposit'), ('WITHDRAW', 'Withdrawal'),
        ('TRANSFER_OUT', 'Transfer sent'), ('TRANSFER_IN', 'Transfer received'),
        ('LOAN_CREDIT', 'Loan disbursed'), ('LOAN_EMI', 'Loan EMI paid'),
        ('DEPOSIT_OPEN', 'FD / RD instalment'), ('DEPOSIT_PAYOUT', 'FD / RD payout'),
        ('REWARD_CASHBACK', 'Reward cashback'),
    ]
    CREDIT_TYPES = ('OPENING', 'DEPOSIT', 'TRANSFER_IN', 'LOAN_CREDIT', 'DEPOSIT_PAYOUT', 'REWARD_CASHBACK')

    account = models.ForeignKey(BankAccount, on_delete=models.CASCADE, related_name='transactions')
    txn_type = models.CharField(max_length=15, choices=TYPES)
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    balance_after = models.DecimalField(max_digits=14, decimal_places=2)
    description = models.CharField(max_length=200, blank=True)
    counterparty = models.ForeignKey(BankAccount, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    reference = models.CharField(max_length=14, unique=True, editable=False)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['-created_at', '-id']

    @property
    def is_credit(self):
        return self.txn_type in self.CREDIT_TYPES

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = 'TX' + ''.join(random.choices('0123456789ABCDEF', k=12))
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.reference} {self.txn_type} {self.amount}'


# 5. LOAN -----------------------------------------------------------------
def add_months(d, months):
    """Same day next month(s); clamps to month end (31 Jan + 1 month = 28 Feb)."""
    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    return date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


LOAN_RATES = {'Personal': Decimal('12.50'), 'Home': Decimal('8.75'),
              'Education': Decimal('9.50'), 'Vehicle': Decimal('10.00')}


class Loan(models.Model):
    LOAN_TYPES = [(k, f'{k} Loan') for k in LOAN_RATES]
    STATUS = [('PENDING', 'Pending'), ('APPROVED', 'Approved'), ('REJECTED', 'Rejected'), ('CLOSED', 'Closed')]

    account = models.ForeignKey(BankAccount, on_delete=models.CASCADE, related_name='loans')
    loan_type = models.CharField(max_length=20, choices=LOAN_TYPES)
    principal = models.DecimalField(max_digits=12, decimal_places=2,
                                    validators=[MinValueValidator(Decimal('10000'))])
    interest_rate = models.DecimalField(max_digits=5, decimal_places=2)   # % per annum
    tenure_months = models.PositiveIntegerField()
    emi = models.DecimalField(max_digits=12, decimal_places=2)
    purpose = models.CharField(max_length=200)
    status = models.CharField(max_length=10, choices=STATUS, default='PENDING')
    emis_paid = models.PositiveIntegerField(default=0)
    applied_at = models.DateTimeField(default=timezone.now)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='reviewed_loans')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    remarks = models.CharField(max_length=200, blank=True)
    document = models.FileField(upload_to='loan_documents/', blank=True, null=True)
    docs_verified = models.BooleanField(default=False)
    docs_verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                         related_name='+')
    docs_verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-applied_at']

    @staticmethod
    def calculate_emi(principal, annual_rate, months):
        """Reducing-balance EMI:  P*r*(1+r)^n / ((1+r)^n - 1)"""
        principal, annual_rate = Decimal(principal), Decimal(annual_rate)
        r = annual_rate / Decimal(1200)
        if r == 0:
            return (principal / months).quantize(Decimal('0.01'))
        f = (1 + r) ** months
        return (principal * r * f / (f - 1)).quantize(Decimal('0.01'))

    @property
    def total_payable(self):
        return self.emi * self.tenure_months

    @property
    def total_interest(self):
        return self.total_payable - self.principal

    @property
    def emis_remaining(self):
        return self.tenure_months - self.emis_paid

    @property
    def progress(self):
        return int(self.emis_paid * 100 / self.tenure_months) if self.tenure_months else 0

    # ---- repayment tracking (used by the admin and customer screens) ----
    @property
    def is_running(self):
        return self.status in ('APPROVED', 'CLOSED')

    @property
    def amount_paid(self):
        return self.emi * self.emis_paid

    @property
    def amount_outstanding(self):
        """Total still to be paid (principal + interest). Zero unless the loan is active."""
        return self.emi * self.emis_remaining if self.status == 'APPROVED' else Decimal('0')

    @property
    def start_date(self):
        if self.is_running and self.reviewed_at:
            from django.utils import timezone
            return timezone.localtime(self.reviewed_at).date()
        return None

    @property
    def next_due_date(self):
        if self.status == 'APPROVED' and self.start_date:
            return add_months(self.start_date, self.emis_paid + 1)
        return None

    @property
    def is_overdue(self):
        from django.utils import timezone
        due = self.next_due_date
        return bool(due and due < timezone.localdate())

    def schedule(self):
        """Amortisation table: one row per instalment with interest / principal split."""
        r = self.interest_rate / Decimal(1200)
        balance, rows = self.principal, []
        for i in range(1, self.tenure_months + 1):
            interest = (balance * r).quantize(Decimal('0.01'))
            principal_part = balance if i == self.tenure_months else self.emi - interest
            balance = max(balance - principal_part, Decimal('0'))
            rows.append({'no': i, 'due': add_months(self.start_date, i) if self.start_date else None,
                         'emi': self.emi, 'interest': interest, 'principal': principal_part,
                         'balance': balance, 'paid': i <= self.emis_paid})
        return rows

    def __str__(self):
        return f'{self.loan_type} loan #{self.pk} - {self.account.customer_name}'


class LoanRepayment(models.Model):
    loan = models.ForeignKey(Loan, on_delete=models.CASCADE, related_name='repayments')
    installment_no = models.PositiveIntegerField()
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    paid_on = models.DateTimeField(default=timezone.now)
    transaction = models.OneToOneField(Transaction, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='repayment')

    class Meta:
        ordering = ['installment_no']
        unique_together = ('loan', 'installment_no')


# 6. CONTACT MESSAGE ------------------------------------------------------
class ContactMessage(models.Model):
    STATUS = [('OPEN', 'Open'), ('IN_PROGRESS', 'In progress'), ('RESOLVED', 'Resolved')]

    status = models.CharField(max_length=12, choices=STATUS, default='OPEN')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='enquiries')
    name = models.CharField(max_length=100)
    email = models.EmailField()
    phone = models.CharField(max_length=10, validators=[phone_validator])
    subject = models.CharField(max_length=20, choices=[
        ('account', 'Account enquiry'), ('loan', 'Loan enquiry'), ('card', 'Cards'), ('other', 'Other')])
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    is_resolved = models.BooleanField(default=False)
    admin_reply = models.TextField(null=True, blank=True)
    replied_at = models.DateTimeField(null=True, blank=True)
    replied_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        self.is_resolved = self.status == 'RESOLVED'          # keep the old flag in step with the status
        if kwargs.get('update_fields') is not None:
            kwargs['update_fields'] = set(kwargs['update_fields']) | {'is_resolved'}
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.name} - {self.get_subject_display()}'


# 7. BLOG -----------------------------------------------------------------
class BlogPost(models.Model):
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='posts')
    title = models.CharField(max_length=150)
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.title


# 8. OFFERS ---------------------------------------------------------------
class Offer(models.Model):
    CATEGORIES = [('GENERAL', 'General'), ('ACCOUNT', 'Accounts'), ('LOAN', 'Loans'), ('CARD', 'Cards'),
                  ('DEPOSIT', 'Deposits'), ('REWARD', 'Rewards')]
    THEMES = [('blue', 'Ocean blue'), ('gold', 'Royal gold'), ('green', 'Emerald'), ('rose', 'Rose'),
              ('violet', 'Violet')]
    LINKS = {'GENERAL': 'offers', 'ACCOUNT': 'accounts', 'LOAN': 'loan_products', 'CARD': 'cards',
             'DEPOSIT': 'deposits', 'REWARD': 'rewards'}

    title = models.CharField(max_length=120)
    tagline = models.CharField(max_length=160, blank=True)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=10, choices=CATEGORIES, default='GENERAL')
    theme = models.CharField(max_length=8, choices=THEMES, default='blue')
    banner = models.ImageField(upload_to='offer_banners/', blank=True, null=True)
    start_date = models.DateField(default=timezone.localdate)
    expiry_date = models.DateField()
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='offers')
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['expiry_date', '-id']

    @classmethod
    def live(cls):
        today = timezone.localdate()
        return cls.objects.filter(is_active=True, start_date__lte=today, expiry_date__gte=today)

    @property
    def state(self):
        today = timezone.localdate()
        if not self.is_active:
            return 'paused'
        if self.expiry_date < today:
            return 'expired'
        if self.start_date > today:
            return 'scheduled'
        return 'live'

    @property
    def days_left(self):
        return (self.expiry_date - timezone.localdate()).days

    @property
    def target_url_name(self):
        return self.LINKS.get(self.category, 'offers')

    def __str__(self):
        return self.title


# 9. CARDS ----------------------------------------------------------------
class CardProduct(models.Model):
    CARD_TYPES = [('DEBIT', 'Debit card'), ('CREDIT', 'Credit card')]
    THEMES = [('navy', 'Midnight navy'), ('gold', 'Gold'), ('teal', 'Teal'), ('rose', 'Rose'),
              ('violet', 'Violet'), ('graphite', 'Graphite')]

    name = models.CharField(max_length=80, unique=True)
    card_type = models.CharField(max_length=6, choices=CARD_TYPES)
    tagline = models.CharField(max_length=160, blank=True)
    theme = models.CharField(max_length=10, choices=THEMES, default='navy')
    joining_fee = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    annual_fee = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    interest_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)    # % per month, credit cards
    credit_limit = models.DecimalField(max_digits=12, decimal_places=2, default=0)    # maximum limit, credit cards
    min_age = models.PositiveIntegerField(default=18)
    min_income = models.DecimalField(max_digits=12, decimal_places=2, default=0)      # annual income
    min_balance = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    reward_rate = models.DecimalField(max_digits=4, decimal_places=2, default=1)      # points per Rs 100 spent
    benefits = models.TextField(blank=True)                                           # one per line
    eligibility = models.TextField(blank=True)                                        # one per line
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['card_type', 'annual_fee', 'name']

    @property
    def benefit_list(self):
        return [b.strip() for b in self.benefits.splitlines() if b.strip()]

    @property
    def eligibility_list(self):
        return [b.strip() for b in self.eligibility.splitlines() if b.strip()]

    @property
    def is_credit(self):
        return self.card_type == 'CREDIT'

    def __str__(self):
        return self.name


class CardApplication(models.Model):
    STATUS = [('PENDING', 'Submitted'), ('REVIEW', 'Under review'), ('APPROVED', 'Approved'),
              ('REJECTED', 'Rejected')]
    EMPLOYMENT = [('SALARIED', 'Salaried'), ('SELF', 'Self-employed'), ('STUDENT', 'Student'),
                  ('OTHER', 'Other')]

    product = models.ForeignKey(CardProduct, on_delete=models.PROTECT, related_name='applications')
    account = models.ForeignKey(BankAccount, on_delete=models.CASCADE, related_name='card_applications')
    applicant = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                  related_name='card_applications')
    annual_income = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    employment = models.CharField(max_length=10, choices=EMPLOYMENT, default='SALARIED')
    status = models.CharField(max_length=10, choices=STATUS, default='PENDING')
    card_last4 = models.CharField(max_length=4, blank=True)
    credit_limit_granted = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    remarks = models.CharField(max_length=200, blank=True)
    applied_at = models.DateTimeField(default=timezone.now)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='reviewed_cards')
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-applied_at']

    @property
    def is_open(self):
        return self.status in ('PENDING', 'REVIEW')

    def eligibility_checks(self):
        """List of {'label','ok','detail'} used by the card manager to verify the customer."""
        p, acc = self.product, self.account
        checks = [{'label': 'Account is active', 'ok': acc.is_active, 'detail': acc.get_status_display()}]
        if acc.date_of_birth:
            from .calculators import age_on
            age = age_on(acc.date_of_birth)
            checks.append({'label': f'Age {p.min_age} or above', 'ok': age >= p.min_age, 'detail': f'{age} years'})
        else:
            checks.append({'label': f'Age {p.min_age} or above', 'ok': False, 'detail': 'Date of birth not on file'})
        if p.min_income:
            checks.append({'label': f'Annual income Rs {p.min_income:,.0f} or more',
                           'ok': self.annual_income >= p.min_income, 'detail': f'Rs {self.annual_income:,.0f}'})
        if p.min_balance:
            checks.append({'label': f'Account balance Rs {p.min_balance:,.0f} or more',
                           'ok': acc.balance >= p.min_balance, 'detail': f'Rs {acc.balance:,.2f}'})
        return checks

    @property
    def eligible(self):
        return all(c['ok'] for c in self.eligibility_checks())

    def __str__(self):
        return f'{self.product.name} - {self.applicant.username} ({self.status})'


# 10. REWARDS -------------------------------------------------------------
TIERS = [(5000, 'Platinum'), (1500, 'Gold'), (0, 'Silver')]     # lifetime points needed


class RewardRule(models.Model):
    """Which transaction type earns points, and how many per Rs 100."""
    name = models.CharField(max_length=80)
    txn_type = models.CharField(max_length=15, choices=Transaction.TYPES, unique=True)
    points_per_100 = models.DecimalField(max_digits=5, decimal_places=2, default=1)
    min_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    max_points = models.PositiveIntegerField(default=500)            # cap per transaction
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class RewardItem(models.Model):
    KINDS = [('CASHBACK', 'Cashback to account'), ('VOUCHER', 'Gift voucher'), ('MERCH', 'Merchandise')]

    name = models.CharField(max_length=100)
    description = models.CharField(max_length=200, blank=True)
    kind = models.CharField(max_length=10, choices=KINDS, default='VOUCHER')
    points_cost = models.PositiveIntegerField()
    cash_value = models.DecimalField(max_digits=10, decimal_places=2, default=0)   # credited for CASHBACK
    stock = models.PositiveIntegerField(default=100)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['points_cost', 'name']

    def __str__(self):
        return self.name


class RewardLedger(models.Model):
    """Append-only points ledger. Balance = sum of points."""
    KINDS = [('EARN', 'Earned'), ('REDEEM', 'Redeemed'), ('REFUND', 'Refunded'), ('BONUS', 'Bonus')]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='reward_entries')
    points = models.IntegerField()
    kind = models.CharField(max_length=8, choices=KINDS)
    description = models.CharField(max_length=200, blank=True)
    transaction = models.OneToOneField(Transaction, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='reward_entry')
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-created_at', '-id']


class RewardRedemption(models.Model):
    STATUS = [('PENDING', 'Pending'), ('APPROVED', 'Fulfilled'), ('REJECTED', 'Rejected')]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='redemptions')
    item = models.ForeignKey(RewardItem, on_delete=models.PROTECT, related_name='redemptions')
    account = models.ForeignKey(BankAccount, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    points_spent = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=STATUS, default='PENDING')
    remarks = models.CharField(max_length=200, blank=True)
    requested_at = models.DateTimeField(default=timezone.now)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-requested_at']


# 11. FIXED / RECURRING DEPOSITS -----------------------------------------
class DepositScheme(models.Model):
    KINDS = [('FD', 'Fixed Deposit'), ('RD', 'Recurring Deposit')]

    name = models.CharField(max_length=80, unique=True)
    kind = models.CharField(max_length=2, choices=KINDS)
    interest_rate = models.DecimalField(max_digits=5, decimal_places=2)
    senior_bonus = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal('0.50'))
    min_amount = models.DecimalField(max_digits=12, decimal_places=2)       # FD: principal, RD: monthly instalment
    max_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('10000000'))
    min_tenure_months = models.PositiveIntegerField(default=6)
    max_tenure_months = models.PositiveIntegerField(default=120)
    description = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['kind', '-interest_rate']

    @property
    def senior_rate(self):
        return self.interest_rate + self.senior_bonus

    @property
    def amount_label(self):
        return 'Monthly instalment' if self.kind == 'RD' else 'Deposit amount'

    def __str__(self):
        return f'{self.name} ({self.kind})'


class DepositApplication(models.Model):
    STATUS = [('PENDING', 'Submitted'), ('ACTIVE', 'Active'), ('REJECTED', 'Rejected'),
              ('MATURED', 'Matured & paid'), ('CLOSED', 'Closed early')]

    scheme = models.ForeignKey(DepositScheme, on_delete=models.PROTECT, related_name='applications')
    account = models.ForeignKey(BankAccount, on_delete=models.CASCADE, related_name='deposits')
    applicant = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                  related_name='deposit_applications')
    amount = models.DecimalField(max_digits=12, decimal_places=2)            # FD principal / RD monthly instalment
    tenure_months = models.PositiveIntegerField()
    interest_rate = models.DecimalField(max_digits=5, decimal_places=2)      # locked when applying
    maturity_amount = models.DecimalField(max_digits=14, decimal_places=2)
    nominee = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default='PENDING')
    installments_paid = models.PositiveIntegerField(default=0)
    start_date = models.DateField(null=True, blank=True)
    maturity_date = models.DateField(null=True, blank=True)
    remarks = models.CharField(max_length=200, blank=True)
    applied_at = models.DateTimeField(default=timezone.now)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    payout = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ['-applied_at']

    @property
    def kind(self):
        return self.scheme.kind

    @property
    def total_invested(self):
        from .calculators import invested
        return invested(self.kind, self.amount, self.tenure_months)

    @property
    def interest_earned(self):
        return self.maturity_amount - self.total_invested

    @property
    def is_live(self):
        return self.status == 'ACTIVE'

    @property
    def is_mature(self):
        return bool(self.maturity_date and timezone.localdate() >= self.maturity_date)

    @property
    def next_due_date(self):
        if self.kind == 'RD' and self.status == 'ACTIVE' and self.start_date and \
                self.installments_paid < self.tenure_months:
            return add_months(self.start_date, self.installments_paid)
        return None

    @property
    def progress(self):
        if self.kind == 'RD':
            return int(self.installments_paid * 100 / self.tenure_months) if self.tenure_months else 0
        if not self.start_date:
            return 0
        from .calculators import months_between
        return min(100, int(months_between(self.start_date, timezone.localdate()) * 100 / self.tenure_months))

    def payout_if_closed_now(self):
        from .calculators import close_payout, months_between
        elapsed = months_between(self.start_date, timezone.localdate()) if self.start_date else 0
        return close_payout(self.kind, self.amount, self.interest_rate, self.tenure_months,
                            self.installments_paid, elapsed, self.is_mature)

    def __str__(self):
        return f'{self.scheme.name} #{self.pk} - {self.applicant.username}'
