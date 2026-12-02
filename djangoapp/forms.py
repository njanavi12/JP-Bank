from datetime import date
from decimal import Decimal
from pathlib import Path

from django import forms
from django.core.files.uploadedfile import UploadedFile
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User

from django.contrib.auth.password_validation import validate_password

from . import calculators
from .models import (BankAccount, Beneficiary, BlogPost, CardApplication, CardProduct, ContactMessage,
                     DepositApplication, DepositScheme, Loan, LOAN_RATES, Offer, RewardItem, RewardRule)
from .rbac import STAFF_ROLE_CHOICES

MAX_UPLOAD = 5 * 1024 * 1024


def validate_upload(f, extensions, label='file'):
    if Path(f.name).suffix.lower() not in extensions:
        raise forms.ValidationError(f'Allowed {label} formats: ' + ', '.join(e.strip('.').upper() for e in extensions))
    if f.size > MAX_UPLOAD:
        raise forms.ValidationError('File size must not exceed 5 MB.')
    return f


# ---------------- Authentication ----------------
class SignupForm(UserCreationForm):
    email = forms.EmailField(required=True)
    photo = forms.ImageField(required=True, label='Profile photo')

    class Meta:
        model = User
        fields = ['username', 'email', 'password1', 'password2']

    def clean_username(self):
        u = self.cleaned_data['username']
        if User.objects.filter(username__iexact=u).exists():
            raise forms.ValidationError('This username already exists.')
        return u

    def clean_email(self):
        e = self.cleaned_data['email']
        if User.objects.filter(email__iexact=e).exists():
            raise forms.ValidationError('This email is already registered.')
        return e

    def clean_photo(self):
        return validate_upload(self.cleaned_data['photo'], ['.jpg', '.jpeg', '.png'], 'image')


class ProfilePhotoForm(forms.Form):
    photo = forms.ImageField(label='New profile photo')

    def clean_photo(self):
        return validate_upload(self.cleaned_data['photo'], ['.jpg', '.jpeg', '.png'], 'image')


# ---------------- Accounts ----------------
class AccountOpenForm(forms.ModelForm):
    opening_deposit = forms.DecimalField(min_value=Decimal('500'), max_digits=12, decimal_places=2,
                                         help_text='Minimum ₹500')
    aadhaar_document = forms.FileField(required=True, label='Aadhaar document')

    class Meta:
        model = BankAccount
        fields = ['customer_name', 'date_of_birth', 'email', 'phone', 'address', 'account_type']
        widgets = {'date_of_birth': forms.DateInput(attrs={'type': 'date'}),
                   'address': forms.Textarea(attrs={'rows': 3})}

    def clean_customer_name(self):
        n = self.cleaned_data['customer_name'].strip()
        if not all(p.isalpha() for p in n.split()) or len(n) < 3:
            raise forms.ValidationError('Name must contain letters and spaces only (min 3 characters).')
        return n

    def clean_date_of_birth(self):
        dob = self.cleaned_data['date_of_birth']
        if dob:
            age = (date.today() - dob).days // 365
            if age < 18:
                raise forms.ValidationError('You must be at least 18 years old to open an account.')
        return dob

    def clean_aadhaar_document(self):
        return validate_upload(self.cleaned_data['aadhaar_document'], ['.pdf', '.jpg', '.jpeg', '.png'], 'document')


class AccountEditForm(forms.ModelForm):
    """Customers may change contact details only. Balance is never editable."""
    class Meta:
        model = BankAccount
        fields = ['customer_name', 'email', 'phone', 'address']
        widgets = {'address': forms.Textarea(attrs={'rows': 3})}


class AdminAccountEditForm(AccountEditForm):
    class Meta(AccountEditForm.Meta):
        fields = AccountEditForm.Meta.fields + ['account_type', 'status']


class BeneficiaryForm(forms.ModelForm):
    class Meta:
        model = Beneficiary
        fields = ['beneficiary_name', 'account_number', 'bank_name', 'ifsc_code']

    def __init__(self, *a, account=None, **kw):
        super().__init__(*a, **kw)
        self.account = account

    def clean_account_number(self):
        n = self.cleaned_data['account_number'].strip().upper()
        if self.account and self.account.account_number == n:
            raise forms.ValidationError('You cannot add your own account as a beneficiary.')
        if self.account and self.account.beneficiaries.filter(account_number=n).exists():
            raise forms.ValidationError('This beneficiary already exists.')
        return n

    def clean_ifsc_code(self):
        return self.cleaned_data['ifsc_code'].strip().upper()


# ---------------- Money ----------------
class AmountForm(forms.Form):
    amount = forms.DecimalField(min_value=Decimal('1'), max_value=Decimal('1000000'),
                                max_digits=12, decimal_places=2)
    description = forms.CharField(max_length=100, required=False)


class TransferForm(AmountForm):
    to_account = forms.CharField(max_length=30, label='Receiver account number')
    receiver_name = forms.CharField(max_length=100, required=False, label='Receiver name (other banks)')
    receiver_bank = forms.CharField(max_length=100, required=False, initial='JP Bank')

    def clean_to_account(self):
        return self.cleaned_data['to_account'].strip().upper()


class LoanForm(forms.ModelForm):
    document = forms.FileField(required=False, label='Income / ID proof (optional)',
                               help_text='PDF, JPG or PNG up to 5 MB. A loan officer verifies it before approval.')

    class Meta:
        model = Loan
        fields = ['account', 'loan_type', 'principal', 'tenure_months', 'purpose', 'document']

    def __init__(self, *a, user=None, **kw):
        super().__init__(*a, **kw)
        self.fields['account'].queryset = BankAccount.objects.filter(owner=user, status='ACTIVE')
        self.fields['loan_type'].choices = Loan.LOAN_TYPES
        self.fields['loan_type'].initial = 'Personal'
        self.fields['tenure_months'].widget = forms.NumberInput(attrs={'min': 6, 'max': 360})
        self.fields['principal'].widget = forms.NumberInput(attrs={'min': 10000, 'step': 1000})

    def clean_principal(self):
        p = self.cleaned_data['principal']
        if p < 10000 or p > 5000000:
            raise forms.ValidationError('Loan amount must be between ₹10,000 and ₹50,00,000.')
        return p

    def clean_document(self):
        f = self.cleaned_data.get('document')
        return validate_upload(f, ['.pdf', '.jpg', '.jpeg', '.png'], 'document') if f else f

    def clean_tenure_months(self):
        t = self.cleaned_data['tenure_months']
        if not 6 <= t <= 360:
            raise forms.ValidationError('Tenure must be between 6 and 360 months.')
        return t

    def clean(self):
        data = super().clean()
        acc = data.get('account')
        if acc and acc.loans.filter(status__in=['PENDING', 'APPROVED']).count() >= 3:
            raise forms.ValidationError('You already have 3 pending/active loans on this account.')
        return data

    def save(self, commit=True):
        loan = super().save(commit=False)
        loan.interest_rate = LOAN_RATES[loan.loan_type]
        loan.emi = Loan.calculate_emi(loan.principal, loan.interest_rate, loan.tenure_months)
        if commit:
            loan.save()
        return loan


# ---------------- Contact & blog ----------------
class ContactForm(forms.ModelForm):
    terms = forms.BooleanField(label='I agree to the terms and conditions')

    class Meta:
        model = ContactMessage
        fields = ['name', 'email', 'phone', 'subject', 'message']
        widgets = {'message': forms.Textarea(attrs={'rows': 5})}

    def clean_name(self):
        n = self.cleaned_data['name'].strip()
        if not all(p.isalpha() for p in n.split()):
            raise forms.ValidationError('Name must contain letters only.')
        return n

    def clean_message(self):
        m = self.cleaned_data['message'].strip()
        if len(m) < 10:
            raise forms.ValidationError('Please write at least 10 characters.')
        return m


class BlogPostForm(forms.ModelForm):
    class Meta:
        model = BlogPost
        fields = ['title', 'content']
        widgets = {'content': forms.Textarea(attrs={'rows': 10})}


# ---------------- Offers ----------------
class OfferForm(forms.ModelForm):
    class Meta:
        model = Offer
        fields = ['title', 'tagline', 'description', 'category', 'theme', 'banner', 'start_date', 'expiry_date',
                  'is_active']
        widgets = {'start_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
                   'expiry_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
                   'description': forms.Textarea(attrs={'rows': 3})}
        help_texts = {'banner': 'Optional. JPG or PNG, wide image (about 1200 x 500). Without one, a coloured banner is used.',
                      'expiry_date': 'The offer disappears from the website after this date.'}

    def clean_banner(self):
        f = self.cleaned_data.get('banner')
        if isinstance(f, UploadedFile):              # only freshly uploaded files; an unchanged banner is skipped
            validate_upload(f, ['.jpg', '.jpeg', '.png'], 'image')
        return f

    def clean(self):
        data = super().clean()
        start, end = data.get('start_date'), data.get('expiry_date')
        if start and end and end < start:
            self.add_error('expiry_date', 'The expiry date cannot be before the start date.')
        return data


# ---------------- Cards ----------------
class CardProductForm(forms.ModelForm):
    class Meta:
        model = CardProduct
        fields = ['name', 'card_type', 'tagline', 'theme', 'joining_fee', 'annual_fee', 'interest_rate',
                  'credit_limit', 'min_age', 'min_income', 'min_balance', 'reward_rate', 'benefits',
                  'eligibility', 'is_active']
        widgets = {'benefits': forms.Textarea(attrs={'rows': 5}), 'eligibility': forms.Textarea(attrs={'rows': 3})}
        help_texts = {'benefits': 'One benefit per line.', 'eligibility': 'One extra eligibility point per line.',
                      'interest_rate': 'Monthly interest on unpaid dues (credit cards only).',
                      'credit_limit': 'Maximum credit limit (credit cards only).',
                      'min_income': 'Minimum annual income in Rs. Use 0 for no condition.',
                      'reward_rate': 'Reward points per Rs 100 spent.'}


class CardApplicationForm(forms.ModelForm):
    class Meta:
        model = CardApplication
        fields = ['account', 'annual_income', 'employment']

    def __init__(self, *a, user=None, product=None, **kw):
        super().__init__(*a, **kw)
        self.product = product
        self.fields['account'].queryset = BankAccount.objects.filter(owner=user, status='ACTIVE')
        self.fields['account'].label = 'Link to account'
        self.fields['annual_income'].widget = forms.NumberInput(attrs={'min': 0, 'step': 1000})
        self.fields['annual_income'].label = 'Annual income (Rs)'

    def clean_annual_income(self):
        v = self.cleaned_data['annual_income']
        if v < 0 or v > Decimal('100000000'):
            raise forms.ValidationError('Enter a valid annual income.')
        return v

    def clean(self):
        data = super().clean()
        acc = data.get('account')
        if acc and self.product and CardApplication.objects.filter(
                account=acc, product=self.product, status__in=['PENDING', 'REVIEW', 'APPROVED']).exists():
            raise forms.ValidationError('You already have an application or an approved card of this type on this account.')
        return data


# ---------------- Rewards ----------------
class RewardRuleForm(forms.ModelForm):
    class Meta:
        model = RewardRule
        fields = ['name', 'txn_type', 'points_per_100', 'min_amount', 'max_points', 'is_active']
        help_texts = {'points_per_100': 'Points earned per Rs 100.', 'max_points': 'Cap per transaction.'}


class RewardItemForm(forms.ModelForm):
    class Meta:
        model = RewardItem
        fields = ['name', 'description', 'kind', 'points_cost', 'cash_value', 'stock', 'is_active']
        help_texts = {'cash_value': 'Rs credited to the account (cashback rewards only).'}

    def clean(self):
        data = super().clean()
        if data.get('kind') == 'CASHBACK' and not data.get('cash_value'):
            self.add_error('cash_value', 'Enter the cashback amount.')
        return data


# ---------------- Deposits ----------------
class DepositSchemeForm(forms.ModelForm):
    class Meta:
        model = DepositScheme
        fields = ['name', 'kind', 'interest_rate', 'senior_bonus', 'min_amount', 'max_amount',
                  'min_tenure_months', 'max_tenure_months', 'description', 'is_active']
        help_texts = {'min_amount': 'FD: minimum deposit. RD: minimum monthly instalment.',
                      'senior_bonus': 'Extra rate for customers aged 60 or more.'}

    def clean(self):
        d = super().clean()
        if d.get('min_amount') and d.get('max_amount') and d['min_amount'] > d['max_amount']:
            self.add_error('max_amount', 'Maximum must be more than the minimum.')
        if d.get('min_tenure_months') and d.get('max_tenure_months') and d['min_tenure_months'] > d['max_tenure_months']:
            self.add_error('max_tenure_months', 'Maximum tenure must be more than the minimum.')
        if d.get('interest_rate') is not None and not 0 < d['interest_rate'] <= 15:
            self.add_error('interest_rate', 'Enter a rate between 0 and 15.')
        return d


class DepositApplicationForm(forms.ModelForm):
    class Meta:
        model = DepositApplication
        fields = ['account', 'amount', 'tenure_months', 'nominee']

    def __init__(self, *a, user=None, scheme=None, **kw):
        super().__init__(*a, **kw)
        self.user, self.scheme = user, scheme
        self.fields['account'].queryset = BankAccount.objects.filter(owner=user, status='ACTIVE')
        self.fields['account'].label = 'Pay from account'
        self.fields['amount'].label = scheme.amount_label + ' (Rs)'
        self.fields['amount'].help_text = f'Rs {scheme.min_amount:,.0f} to Rs {scheme.max_amount:,.0f}'
        self.fields['tenure_months'].label = 'Tenure (months)'
        self.fields['tenure_months'].widget = forms.NumberInput(
            attrs={'min': scheme.min_tenure_months, 'max': scheme.max_tenure_months})
        self.fields['tenure_months'].help_text = f'{scheme.min_tenure_months} to {scheme.max_tenure_months} months'
        self.fields['nominee'].required = False

    def clean_amount(self):
        a = self.cleaned_data['amount']
        if not self.scheme.min_amount <= a <= self.scheme.max_amount:
            raise forms.ValidationError(
                f'Amount must be between Rs {self.scheme.min_amount:,.0f} and Rs {self.scheme.max_amount:,.0f}.')
        return a

    def clean_tenure_months(self):
        t = self.cleaned_data['tenure_months']
        if not self.scheme.min_tenure_months <= t <= self.scheme.max_tenure_months:
            raise forms.ValidationError(
                f'Tenure must be between {self.scheme.min_tenure_months} and {self.scheme.max_tenure_months} months.')
        return t

    def clean(self):
        data = super().clean()
        acc, amount = data.get('account'), data.get('amount')
        if acc and amount and acc.balance - amount < acc.min_balance:
            raise forms.ValidationError('Your account balance is too low for this deposit. Receive a transfer or deposit cash at a branch first.')
        return data

    def save(self, commit=True):
        dep = super().save(commit=False)
        dep.scheme, dep.applicant = self.scheme, self.user
        rate = self.scheme.interest_rate
        if calculators.is_senior(dep.account.date_of_birth):
            rate += self.scheme.senior_bonus
        dep.interest_rate = rate
        dep.maturity_amount = calculators.maturity(self.scheme.kind, dep.amount, rate, dep.tenure_months)
        if commit:
            dep.save()
        return dep


# ---------------- Staff management ----------------
class StaffCreateForm(forms.Form):
    username = forms.CharField(max_length=150)
    first_name = forms.CharField(max_length=60, label='Full name')
    email = forms.EmailField()
    role = forms.ChoiceField(choices=STAFF_ROLE_CHOICES)
    password = forms.CharField(widget=forms.PasswordInput, help_text='At least 8 characters.')

    def clean_username(self):
        u = self.cleaned_data['username'].strip()
        if User.objects.filter(username__iexact=u).exists():
            raise forms.ValidationError('This username already exists.')
        return u

    def clean_email(self):
        e = self.cleaned_data['email']
        if User.objects.filter(email__iexact=e).exists():
            raise forms.ValidationError('This email is already registered.')
        return e

    def clean_password(self):
        pw = self.cleaned_data['password']
        validate_password(pw)
        return pw


class StaffEditForm(forms.Form):
    role = forms.ChoiceField(choices=STAFF_ROLE_CHOICES)
    is_active = forms.BooleanField(required=False, label='Account is active')
