"""python manage.py seed_demo   -> roles, staff logins, catalogue (offers, cards, rewards, FD/RD), demo customers, data"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand
from django.utils import timezone

from djangoapp import calculators, services
from djangoapp.models import (BankAccount, Beneficiary, BlogPost, CardApplication, CardProduct, ContactMessage,
                              DepositApplication, DepositScheme, Loan, LoanRepayment, Offer, RewardItem,
                              RewardLedger, RewardRule, Transaction, UserProfile)
from djangoapp.rbac import ADMIN, CARD_MANAGER, CUSTOMER, LOAN_OFFICER, SUPPORT

STAFF = [('support1', 'Sneha Iyer', SUPPORT), ('loan1', 'Rohan Nair', LOAN_OFFICER),
         ('card1', 'Meera Kapoor', CARD_MANAGER)]

OFFERS = [
    ('Home loan at 8.75% p.a.', 'Zero processing fee until the end of the month', 'LOAN', 'blue', 45,
     'Lowest rate of the year on home loans. Apply online, see your EMI instantly and get a decision in 2 working days.'),
    ('Earn 2x reward points on transfers', 'Every Rs 100 sent earns double points this season', 'REWARD', 'violet', 30,
     'Send money to any bank and watch your points grow. Redeem them for cashback and vouchers.'),
    ('Fixed Deposit 7.25% for 5 years', 'Extra 0.50% for senior citizens', 'DEPOSIT', 'green', 60,
     'Lock in a high rate with the JP Tax Saver FD. Pay from your savings account in two clicks.'),
    ('Platinum Debit, annual fee waived', 'Free for the first year on new applications', 'CARD', 'gold', 21,
     'Airport lounge access, higher daily limits and 1.5 points per Rs 100.'),
    ('Open a Salary account, get Rs 500 cashback', 'Bring your payroll to JP Bank', 'ACCOUNT', 'rose', 14,
     'Zero balance salary account with free statements and instant transfers.'),
    ('Personal loan EMI holiday', 'First EMI after 60 days on loans above Rs 1 lakh', 'LOAN', 'blue', 9,
     'Plan your cash flow better with a breathing period before your first instalment.')]

CARDS = [
    dict(name='JP Classic Debit', card_type='DEBIT', theme='navy', tagline='Everyday spending, zero annual fee',
         annual_fee=0, joining_fee=0, min_balance=1000, reward_rate=0,
         benefits='Free ATM withdrawals at JP Bank ATMs\nContactless tap and pay\nDaily ATM limit of Rs 25,000\nInstant card block from the app',
         eligibility='Savings, Salary or Current account holder'),
    dict(name='JP Platinum Debit', card_type='DEBIT', theme='graphite', tagline='Premium debit with lounge access',
         annual_fee=499, joining_fee=0, min_balance=25000, reward_rate=1.5,
         benefits='2 complimentary airport lounge visits every quarter\nDaily ATM limit of Rs 1,00,000\n1.5 reward points per Rs 100\nPurchase protection up to Rs 50,000',
         eligibility='Minimum account balance of Rs 25,000'),
    dict(name='JP Smart Credit', card_type='CREDIT', theme='teal', tagline='Your first credit card, built to be simple',
         annual_fee=499, joining_fee=0, interest_rate=3.49, credit_limit=100000, min_income=240000, reward_rate=1.5,
         benefits='Annual fee waived on spends of Rs 1,00,000\n1.5 reward points per Rs 100\nUp to 50 days interest-free credit\nConvert big purchases into EMI',
         eligibility='Age 21 to 60\nSalaried or self-employed'),
    dict(name='JP Rewards Plus', card_type='CREDIT', theme='violet', tagline='3x points on dining, travel and fuel',
         annual_fee=1499, joining_fee=999, interest_rate=3.25, credit_limit=300000, min_income=600000, reward_rate=3,
         benefits='3 reward points per Rs 100 on dining, travel and fuel\n4 lounge visits every year\n1% fuel surcharge waiver\nBirthday bonus of 1,000 points',
         eligibility='Age 21 to 60\nGood repayment history'),
    dict(name='JP Signature', card_type='CREDIT', theme='gold', tagline='For those who expect more',
         annual_fee=4999, joining_fee=4999, interest_rate=2.99, credit_limit=1000000, min_income=1800000, reward_rate=5,
         benefits='5 reward points per Rs 100 on all spends\nUnlimited domestic lounge access\nComplimentary concierge service\nTravel insurance of Rs 50 lakh',
         eligibility='Age 25 to 65\nAnnual income Rs 18 lakh or more')]

REWARD_RULES = [('Transfer rewards', 'TRANSFER_OUT', '2', 0, 300), ('EMI on time', 'LOAN_EMI', '1', 0, 500),
                ('Deposit rewards', 'DEPOSIT', '0.5', 1000, 200)]
REWARD_ITEMS = [('Rs 50 cashback', 'Credited to your account', 'CASHBACK', 250, 50),
                ('Rs 150 cashback', 'Credited to your account', 'CASHBACK', 700, 150),
                ('Rs 250 shopping voucher', 'E-voucher sent by email', 'VOUCHER', 1000, 0),
                ('JP travel pouch', 'Delivered to your address', 'MERCH', 1500, 0),
                ('Rs 500 fuel voucher', 'E-voucher sent by email', 'VOUCHER', 2000, 0)]

SCHEMES = [('JP Regular FD', 'FD', '6.75', 10000, 6, 120, 'Flexible tenure, interest compounded quarterly'),
           ('JP Tax Saver FD', 'FD', '7.25', 25000, 60, 60, 'Five year lock-in with the best FD rate'),
           ('JP Flexi FD', 'FD', '6.25', 5000, 3, 36, 'Short term parking for surplus money'),
           ('JP Monthly RD', 'RD', '6.50', 500, 6, 120, 'Save a fixed amount every month'),
           ('JP Goal RD', 'RD', '7.00', 1000, 12, 60, 'Higher rate for 1 to 5 year goals')]


class Command(BaseCommand):
    help = 'Create demo data for JP Bank'

    def seed_catalogue(self, admin):
        today = timezone.localdate()
        if not Offer.objects.exists():
            for title, tag, cat, theme, days, desc in OFFERS:
                Offer.objects.create(title=title, tagline=tag, category=cat, theme=theme, description=desc,
                                     start_date=today - timedelta(days=3), expiry_date=today + timedelta(days=days),
                                     created_by=admin)
        for c in CARDS:
            CardProduct.objects.get_or_create(name=c['name'], defaults=c)
        for name, txn, pts, min_amt, cap in REWARD_RULES:
            RewardRule.objects.get_or_create(txn_type=txn, defaults=dict(
                name=name, points_per_100=Decimal(pts), min_amount=min_amt, max_points=cap))
        for name, desc, kind, cost, cash in REWARD_ITEMS:
            RewardItem.objects.get_or_create(name=name, defaults=dict(
                description=desc, kind=kind, points_cost=cost, cash_value=cash))
        for name, kind, rate, min_amt, lo, hi, desc in SCHEMES:
            DepositScheme.objects.get_or_create(name=name, defaults=dict(
                kind=kind, interest_rate=Decimal(rate), min_amount=min_amt, min_tenure_months=lo,
                max_tenure_months=hi, description=desc))

    def handle(self, *args, **opts):
        admin_g, _ = Group.objects.get_or_create(name=ADMIN)
        user_g, _ = Group.objects.get_or_create(name=CUSTOMER)
        for role in (SUPPORT, LOAN_OFFICER, CARD_MANAGER):
            Group.objects.get_or_create(name=role)

        admin, made = User.objects.get_or_create(username='admin', defaults={
            'email': 'admin@jpbank.test', 'is_staff': True, 'is_superuser': True})
        if made:
            admin.set_password('Admin@123'); admin.save()
        admin.groups.add(admin_g)
        for uname, full, role in STAFF:
            su, made = User.objects.get_or_create(username=uname, defaults={
                'email': f'{uname}@jpbank.test', 'first_name': full})
            if made:
                su.set_password('Staff@123'); su.save()
            su.groups.add(Group.objects.get(name=role))
        self.seed_catalogue(admin)
        if BankAccount.objects.exists():
            self.stdout.write('Data already present - skipping demo accounts.')
            return

        people = [('janavi', 'Janavi Rao', 'Savings', 25000), ('pragi', 'Pragathi S', 'Salary', 42000),
                  ('arjun', 'Arjun Mehta', 'Current', 90000)]
        accounts = []
        for i, (uname, full, typ, amt) in enumerate(people):
            u, made = User.objects.get_or_create(username=uname, defaults={'email': f'{uname}@mail.test'})
            if made:
                u.set_password('Customer@123'); u.save()
            u.groups.add(user_g)
            UserProfile.objects.get_or_create(user=u)
            acc = BankAccount.objects.create(owner=u, customer_name=full, email=u.email, phone=f'98765432{10+i}',
                                             address='Bengaluru, Karnataka', account_type=typ, balance=0,
                                             date_of_birth='2000-05-1' + str(i + 1))
            services.deposit(acc.pk, Decimal(amt), 'Opening deposit')
            Transaction.objects.filter(account=acc).update(txn_type='OPENING')
            accounts.append(acc)

        a, b, c = accounts
        Beneficiary.objects.create(bank_account=a, beneficiary_name=b.customer_name,
                                   account_number=b.account_number, bank_name='JP Bank')
        services.deposit(a.pk, Decimal('5000'), 'Pocket money')
        services.withdraw(a.pk, Decimal('1500'), 'ATM withdrawal')
        services.transfer(a.pk, b.account_number, Decimal('2000'), remark='Dinner share')
        services.withdraw(b.pk, Decimal('3200'), 'Rent')
        services.deposit(c.pk, Decimal('12000'), 'Client payment')
        # spread the demo transactions over the last week so dashboard chart looks alive
        for n, t in enumerate(Transaction.objects.order_by('id')):
            Transaction.objects.filter(pk=t.pk).update(created_at=timezone.now() - timedelta(days=(n * 3) % 7, hours=n))

        loan = Loan(account=a, loan_type='Personal', principal=Decimal('50000'), tenure_months=12,
                    purpose='Laptop and study material', interest_rate=Decimal('12.50'))
        loan.emi = Loan.calculate_emi(loan.principal, loan.interest_rate, loan.tenure_months)
        loan.save()
        loan2 = Loan(account=c, loan_type='Vehicle', principal=Decimal('200000'), tenure_months=24,
                     purpose='Delivery van', interest_rate=Decimal('10.00'))
        loan2.emi = Loan.calculate_emi(loan2.principal, loan2.interest_rate, loan2.tenure_months)
        loan2.save()
        services.approve_loan(loan2.pk, admin)
        for _ in range(3):
            services.pay_emi(loan2.pk)
        # Give Arjun's account a realistic 5-month history: loan approved ~4 months ago, 3 EMIs paid,
        # so the 4th EMI is now overdue (a useful example for the admin repayment screens).
        now = timezone.now()
        BankAccount.objects.filter(pk=c.pk).update(created_at=now - timedelta(days=141))
        for t, d in zip(Transaction.objects.filter(account=c).order_by('id'), [140, 135, 130, 100, 70, 40]):
            Transaction.objects.filter(pk=t.pk).update(created_at=now - timedelta(days=d))
        Loan.objects.filter(pk=loan2.pk).update(applied_at=now - timedelta(days=131), reviewed_at=now - timedelta(days=130))
        for r, d in zip(LoanRepayment.objects.filter(loan=loan2).order_by('installment_no'), [100, 70, 40]):
            LoanRepayment.objects.filter(pk=r.pk).update(paid_on=now - timedelta(days=d))

        for i, (t, body) in enumerate([
            ('5 simple ways to build an emergency fund', 'Start small: automate a fixed amount every month, keep it in a separate savings account and aim for three to six months of expenses.'),
            ('How does EMI really work?', 'An EMI has two parts, interest and principal. In the early months most of the EMI is interest; over time more goes towards principal.'),
            ('Staying safe from online fraud', 'Never share your OTP, PIN or password. JP Bank will never ask for them on call or SMS. Check the sender before clicking links.'),
            ('Savings vs Current account', 'Savings accounts earn interest and suit individuals. Current accounts suit businesses with many daily transactions.'),
            ('Why a good credit history matters', 'Pay EMIs and card bills on time, keep utilisation low and avoid applying for many loans at once.'),
            ('Budgeting with the 50/30/20 rule', 'Spend 50% on needs, 30% on wants and save or invest 20%. Adjust the split to your situation.')]):
            BlogPost.objects.create(author=[admin, a.owner, b.owner][i % 3], title=t, content=body)
        ContactMessage.objects.create(name='Ravi Kumar', email='ravi@mail.test', phone='9123456780',
                                      subject='loan', message='What documents are needed for a home loan?')
        ContactMessage.objects.create(name='Janavi Rao', email=a.owner.email, phone='9876543210', subject='card',
                                      message='My debit card is not working at the ATM. Please help.',
                                      user=a.owner, status='IN_PROGRESS')

        # loyalty points, cards and deposits for the demo customers
        for acc, bonus in ((a, 1200), (b, 450), (c, 2100)):
            RewardLedger.objects.create(user=acc.owner, points=bonus, kind='BONUS', description='Welcome bonus')
        CardApplication.objects.create(product=CardProduct.objects.get(name='JP Smart Credit'), account=b,
                                       applicant=b.owner, annual_income=Decimal('480000'), employment='SALARIED')
        CardApplication.objects.create(product=CardProduct.objects.get(name='JP Rewards Plus'), account=a,
                                       applicant=a.owner, annual_income=Decimal('300000'), employment='STUDENT')
        done = CardApplication.objects.create(product=CardProduct.objects.get(name='JP Classic Debit'), account=c,
                                              applicant=c.owner, annual_income=Decimal('900000'), employment='SELF')
        services.decide_card(done.pk, admin, 'approve', 'Verified')

        def book(scheme_name, acc, amount, months, approve):
            sch = DepositScheme.objects.get(name=scheme_name)
            dep = DepositApplication.objects.create(
                scheme=sch, account=acc, applicant=acc.owner, amount=Decimal(amount), tenure_months=months,
                interest_rate=sch.interest_rate, nominee='Family',
                maturity_amount=calculators.maturity(sch.kind, Decimal(amount), sch.interest_rate, months))
            if approve:
                services.decide_deposit(dep.pk, admin, True)
        book('JP Regular FD', c, 40000, 12, True)
        book('JP Monthly RD', b, 2000, 12, True)
        book('JP Tax Saver FD', a, 10000, 60, False)
        self.stdout.write(self.style.SUCCESS(
            'Demo data ready.\n  Admin:    admin / Admin@123\n  Customer: janavi / Customer@123 (also pragi, arjun)\n'
            '  Staff:    support1, loan1, card1 / Staff@123'))
