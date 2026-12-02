from decimal import Decimal

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from . import services
from .models import BankAccount, Loan, Transaction, BlogPost
from .services import BankError


def make_user(name, group='User', **kw):
    u = User.objects.create_user(name, f'{name}@x.com', 'Pass@12345', **kw)
    u.groups.add(Group.objects.get_or_create(name=group)[0])
    return u


def make_account(user, balance, typ='Savings'):
    a = BankAccount.objects.create(owner=user, customer_name=user.username.title(), account_type=typ, balance=0)
    services.deposit(a.pk, Decimal(balance))
    a.refresh_from_db()
    return a


class ServiceTests(TestCase):
    def setUp(self):
        self.a = make_account(make_user('anu'), 10000)
        self.b = make_account(make_user('ben'), 1000)

    def test_deposit_and_withdraw(self):
        services.deposit(self.a.pk, Decimal('500'))
        services.withdraw(self.a.pk, Decimal('1500'))
        self.a.refresh_from_db()
        self.assertEqual(self.a.balance, Decimal('9000'))
        last = self.a.transactions.first()
        self.assertEqual(last.balance_after, Decimal('9000'))

    def test_minimum_balance_enforced(self):
        with self.assertRaises(BankError):
            services.withdraw(self.b.pk, Decimal('600'))   # would leave 400 < 500
        self.b.refresh_from_db()
        self.assertEqual(self.b.balance, Decimal('1000'))

    def test_daily_limit(self):
        big = make_account(make_user('rich'), 200000, 'Current')
        services.withdraw(big.pk, Decimal('40000'))
        with self.assertRaises(BankError):
            services.withdraw(big.pk, Decimal('20000'))

    def test_internal_transfer_moves_money_both_sides(self):
        services.transfer(self.a.pk, self.b.account_number, Decimal('2500'))
        self.a.refresh_from_db(); self.b.refresh_from_db()
        self.assertEqual(self.a.balance, Decimal('7500'))
        self.assertEqual(self.b.balance, Decimal('3500'))
        self.assertEqual(Transaction.objects.filter(txn_type__startswith='TRANSFER').count(), 2)

    def test_external_transfer_and_self_transfer(self):
        services.transfer(self.a.pk, 'HDFC0000123', Decimal('100'), 'Ravi', 'HDFC')
        self.a.refresh_from_db()
        self.assertEqual(self.a.balance, Decimal('9900'))
        with self.assertRaises(BankError):
            services.transfer(self.a.pk, self.a.account_number, Decimal('10'))

    def test_frozen_account_blocked(self):
        self.a.status = 'FROZEN'; self.a.save()
        with self.assertRaises(BankError):
            services.deposit(self.a.pk, Decimal('10'))

    def test_loan_lifecycle(self):
        admin = make_user('boss', 'Admin')
        emi = Loan.calculate_emi(Decimal('100000'), Decimal('12'), 12)
        self.assertEqual(emi, Decimal('8884.88'))                       # known textbook value
        loan = Loan.objects.create(account=self.a, loan_type='Personal', principal=Decimal('100000'),
                                   interest_rate=Decimal('12'), tenure_months=2, emi=Decimal('1000'), purpose='t')
        services.approve_loan(loan.pk, admin)
        self.a.refresh_from_db()
        self.assertEqual(self.a.balance, Decimal('110000'))
        services.pay_emi(loan.pk); services.pay_emi(loan.pk)
        loan.refresh_from_db()
        self.assertEqual(loan.status, 'CLOSED')
        self.assertEqual(loan.repayments.count(), 2)
        with self.assertRaises(BankError):
            services.pay_emi(loan.pk)


class ViewTests(TestCase):
    def setUp(self):
        self.u1, self.u2 = make_user('anu'), make_user('ben')
        self.admin = make_user('boss', 'Admin', is_staff=True)
        self.a1, self.a2 = make_account(self.u1, 5000), make_account(self.u2, 5000)

    def test_user_cannot_see_other_account(self):
        self.client.login(username='anu', password='Pass@12345')
        self.assertEqual(self.client.get(reverse('account_detail', args=[self.a2.pk])).status_code, 404)

    def test_user_cannot_open_admin_pages(self):
        self.client.login(username='anu', password='Pass@12345')
        for name in ['admin_dashboard', 'admin_loans', 'admin_messages']:
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)

    def test_customer_cannot_deposit_or_withdraw_online(self):
        self.client.login(username='anu', password='Pass@12345')
        for name in ('deposit', 'withdraw'):
            self.assertEqual(self.client.get(reverse(name, args=[self.a1.pk])).status_code, 403, name)
            self.assertEqual(self.client.post(reverse(name, args=[self.a1.pk]), {'amount': '250'}).status_code, 403, name)
        page = self.client.get(reverse('account_detail', args=[self.a1.pk])).content.decode()
        self.assertNotIn(reverse('deposit', args=[self.a1.pk]), page)
        self.assertIn(reverse('transfer', args=[self.a1.pk]), page)
        self.a1.refresh_from_db()
        self.assertEqual(self.a1.balance, Decimal('5000'))

    def test_edit_account_cannot_change_balance(self):
        self.client.login(username='anu', password='Pass@12345')
        self.client.post(reverse('edit_account', args=[self.a1.pk]),
                         {'customer_name': 'Anu', 'email': 'a@b.com', 'phone': '9876543210', 'address': 'x',
                          'balance': '999999'})
        self.a1.refresh_from_db()
        self.assertEqual(self.a1.balance, Decimal('5000'))

    def test_admin_branch_cash_counter(self):
        self.client.login(username='boss', password='Pass@12345')
        page = self.client.get(reverse('account_detail', args=[self.a1.pk])).content.decode()
        self.assertIn(reverse('deposit', args=[self.a1.pk]), page)
        self.client.post(reverse('deposit', args=[self.a1.pk]), {'amount': '250'})
        self.client.post(reverse('withdraw', args=[self.a1.pk]), {'amount': '100'})
        self.a1.refresh_from_db()
        self.assertEqual(self.a1.balance, Decimal('5150'))
        self.assertTrue(Transaction.objects.filter(account=self.a1, txn_type='DEPOSIT',
                                                   description='Cash deposit at branch').exists())

    def test_admin_dashboard_and_loan_decision(self):
        loan = Loan.objects.create(account=self.a1, loan_type='Home', principal=Decimal('50000'),
                                   interest_rate=Decimal('8.75'), tenure_months=12, emi=Decimal('4000'), purpose='x')
        self.client.login(username='boss', password='Pass@12345')
        self.assertEqual(self.client.get(reverse('admin_dashboard')).status_code, 200)
        self.client.post(reverse('loan_decision', args=[loan.pk, 'approve']))
        loan.refresh_from_db()
        self.assertEqual(loan.status, 'APPROVED')

    def test_pages_render(self):
        self.client.login(username='anu', password='Pass@12345')
        for name in ['user_dashboard', 'manage_accounts', 'loan_list', 'loan_apply', 'create_account', 'profile',
                     'blog', 'blog_new', 'contacts', 'accounts', 'home', 'rates', 'loan_products', 'offers', 'cards',
                     'deposits', 'rewards', 'my_applications', 'my_enquiries']:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        for name in ['account_detail', 'edit_account', 'transfer', 'statement']:
            kw = {'account_id': self.a1.pk} if name == 'edit_account' else {'pk': self.a1.pk}
            self.assertEqual(self.client.get(reverse(name, kwargs=kw)).status_code, 200, name)
        self.assertEqual(self.client.get(reverse('statement', args=[self.a1.pk]) + '?export=csv').status_code, 200)

    def test_contact_form_validation_and_save(self):
        r = self.client.post(reverse('contacts'), {'name': 'A1', 'email': 'x', 'phone': '123', 'subject': 'loan',
                                                    'message': 'short'})
        self.assertEqual(r.status_code, 200)
        r = self.client.post(reverse('contacts'), {'name': 'Ravi Kumar', 'email': 'r@x.com', 'phone': '9876543210',
                                                    'subject': 'loan', 'message': 'Need loan information please',
                                                    'terms': 'on'})
        self.assertEqual(r.status_code, 302)

    def test_blog_permissions_and_pagination(self):
        for i in range(7):
            BlogPost.objects.create(author=self.u1, title=f'P{i}', content='c')
        self.assertEqual(len(self.client.get(reverse('blog')).context['posts']), 5)
        post = BlogPost.objects.first()
        self.client.login(username='ben', password='Pass@12345')
        self.assertEqual(self.client.get(reverse('blog_edit', args=[post.pk])).status_code, 403)

    def test_ajax_endpoints_and_cookie(self):
        self.client.login(username='anu', password='Pass@12345')
        self.assertTrue(self.client.get(reverse('check_username'), {'username': 'anu'}).json()['available'] is False)
        self.assertTrue(self.client.get(reverse('lookup_account'), {'number': self.a2.account_number}).json()['found'])
        d = self.client.get(reverse('emi_api'), {'type': 'Personal', 'amount': '100000', 'months': '12'}).json()
        self.assertAlmostEqual(d['emi'], 8908.29, places=2)
        self.client.get(reverse('set_theme', args=['dark']))
        self.assertEqual(self.client.cookies['theme'].value, 'dark')

    def test_aadhaar_not_public_and_login_redirects(self):
        r = self.client.get('/media/aadhaar_documents/x.png')
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.get(reverse('user_dashboard')).status_code, 302)


class AdminPagesTests(TestCase):
    def setUp(self):
        self.admin = make_user('boss', 'Admin', is_staff=True)
        self.u = make_user('anu')
        self.a = make_account(self.u, 5000)
        for i in range(20):
            services.deposit(self.a.pk, Decimal('10'), f'dep {i}')

    def test_transactions_page_paginates_and_filters(self):
        self.client.login(username='boss', password='Pass@12345')
        r = self.client.get(reverse('admin_transactions'))
        self.assertEqual(len(r.context['page']), 10)
        self.assertEqual(r.context['page'].paginator.num_pages, 3)
        r = self.client.get(reverse('admin_transactions'), {'q': 'dep 7'})
        self.assertEqual(r.context['totals']['n'], 1)
        r = self.client.get(reverse('admin_transactions'), {'type': 'DEPOSIT', 'page': 1})
        self.assertEqual(r.context['totals']['n'], 21)
        r = self.client.get(reverse('admin_transactions'), {'type': 'WITHDRAW'})
        self.assertEqual(r.context['totals']['n'], 0)

    def test_dashboard_shows_three_and_links(self):
        self.client.login(username='boss', password='Pass@12345')
        r = self.client.get(reverse('admin_dashboard'))
        self.assertEqual(len(r.context['recent_txns']), 3)
        self.assertContains(r, reverse('admin_transactions'))
        self.assertContains(r, reverse('admin_customers'))

    def test_customers_page_and_permissions(self):
        self.client.login(username='boss', password='Pass@12345')
        r = self.client.get(reverse('admin_customers'), {'status': 'active'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['page'].paginator.count, 1)
        self.client.logout(); self.client.login(username='anu', password='Pass@12345')
        self.assertEqual(self.client.get(reverse('admin_customers')).status_code, 403)
        self.assertEqual(self.client.get(reverse('admin_transactions')).status_code, 403)

    def test_rates_page_sends_dict_not_string(self):
        from unittest import mock
        with mock.patch('djangoapp.views.fetch_rates', return_value=({'USD': 0.0108, 'EUR': 0.0099}, None)):
            r = self.client.get(reverse('rates'))
        self.assertIsInstance(r.context['rates_json'], dict)
        self.assertContains(r, '<script id="rates-data" type="application/json">{"USD": 0.0108')


class InboxTests(TestCase):
    def setUp(self):
        from .models import ContactMessage
        make_user('boss', 'Admin', is_staff=True)
        self.m = ContactMessage.objects.create(name='Ravi', email='r@x.com', phone='9876543210', subject='loan',
                                               message='Need loan information')
        self.client.login(username='boss', password='Pass@12345')

    def test_resolve_moves_between_tabs(self):
        self.assertEqual(len(self.client.get(reverse('admin_messages')).context['page']), 1)
        r = self.client.post(reverse('resolve_message', args=[self.m.pk]), {'status': 'open'}, follow=True)
        self.assertContains(r, 'marked as resolved')
        self.assertEqual(len(r.context['page']), 0)
        r = self.client.get(reverse('admin_messages'), {'status': 'resolved'})
        self.assertEqual(len(r.context['page']), 1)
        self.client.post(reverse('resolve_message', args=[self.m.pk]), {'status': 'resolved'})
        self.m.refresh_from_db()
        self.assertFalse(self.m.is_resolved)


class ReplyTests(TestCase):
    def setUp(self):
        from .models import ContactMessage
        self.boss = make_user('boss', 'Admin', is_staff=True)
        self.m = ContactMessage.objects.create(name='Ravi', email='ravi@x.com', phone='9876543210',
                                               subject='loan', message='What documents are needed?')
        self.client.login(username='boss', password='Pass@12345')

    def test_reply_sends_email_saves_and_resolves(self):
        from django.core import mail
        r = self.client.post(reverse('reply_message', args=[self.m.pk]),
                             {'reply': 'Please bring Aadhaar and PAN.', 'status': 'open'}, follow=True)
        self.assertContains(r, 'Reply sent to ravi@x.com')
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        self.assertEqual(msg.to, ['ravi@x.com'])
        self.assertIn('Please bring Aadhaar and PAN.', msg.body)
        self.assertIn('What documents are needed?', msg.body)
        self.m.refresh_from_db()
        self.assertTrue(self.m.is_resolved)
        self.assertEqual(self.m.replied_by, self.boss)
        self.assertIsNotNone(self.m.replied_at)

    def test_short_reply_rejected_and_nothing_sent(self):
        from django.core import mail
        self.client.post(reverse('reply_message', args=[self.m.pk]), {'reply': 'ok'})
        self.assertEqual(len(mail.outbox), 0)
        self.m.refresh_from_db()
        self.assertFalse(self.m.is_resolved)

    def test_email_failure_does_not_save(self):
        from unittest import mock
        with mock.patch('djangoapp.views.send_mail', side_effect=OSError('smtp down')):
            r = self.client.post(reverse('reply_message', args=[self.m.pk]),
                                 {'reply': 'A proper long reply here'}, follow=True)
        self.assertContains(r, 'could not be sent')
        self.m.refresh_from_db()
        self.assertFalse(self.m.is_resolved)
        self.assertIsNone(self.m.admin_reply)

    def test_customer_cannot_reply(self):
        make_user('anu')
        self.client.logout(); self.client.login(username='anu', password='Pass@12345')
        self.assertEqual(self.client.post(reverse('reply_message', args=[self.m.pk]), {'reply': 'hacking attempt'}).status_code, 403)


class ReplyTests(TestCase):
    def setUp(self):
        from .models import ContactMessage
        self.admin = make_user('boss', 'Admin', is_staff=True)
        self.m = ContactMessage.objects.create(name='Ravi', email='ravi@x.com', phone='9876543210', subject='loan',
                                               message='What documents are needed for a home loan?')
        self.client.login(username='boss', password='Pass@12345')

    def test_reply_sends_email_saves_and_resolves(self):
        from django.core import mail
        r = self.client.post(reverse('reply_message', args=[self.m.pk]),
                             {'reply': 'You need Aadhaar, PAN and salary slips.', 'status': 'open'}, follow=True)
        self.assertContains(r, 'Reply sent to ravi@x.com')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['ravi@x.com'])
        self.assertIn('Aadhaar, PAN and salary slips', mail.outbox[0].body)
        self.assertIn('Dear Ravi', mail.outbox[0].body)
        self.m.refresh_from_db()
        self.assertTrue(self.m.is_resolved)
        self.assertEqual(self.m.replied_by, self.admin)
        self.assertIsNotNone(self.m.replied_at)

    def test_short_reply_rejected_and_nothing_sent(self):
        from django.core import mail
        r = self.client.post(reverse('reply_message', args=[self.m.pk]), {'reply': 'ok', 'status': 'open'}, follow=True)
        self.assertContains(r, 'at least 10 characters')
        self.assertEqual(len(mail.outbox), 0)
        self.m.refresh_from_db()
        self.assertFalse(self.m.is_resolved)

    def test_email_failure_does_not_mark_resolved(self):
        from unittest import mock
        with mock.patch('djangoapp.views.send_mail', side_effect=OSError('smtp down')):
            r = self.client.post(reverse('reply_message', args=[self.m.pk]),
                                 {'reply': 'A proper long reply text.', 'status': 'open'}, follow=True)
        self.assertContains(r, 'could not be sent')
        self.m.refresh_from_db()
        self.assertFalse(self.m.is_resolved)
        self.assertFalse(self.m.admin_reply)

    def test_customer_cannot_reply(self):
        make_user('anu')
        self.client.logout(); self.client.login(username='anu', password='Pass@12345')
        r = self.client.post(reverse('reply_message', args=[self.m.pk]), {'reply': 'hack hack hack hack'})
        self.assertEqual(r.status_code, 403)


class RepaymentTrackingTests(TestCase):
    def setUp(self):
        from datetime import timedelta
        from django.utils import timezone
        self.admin = make_user('boss', 'Admin', is_staff=True)
        self.user = make_user('anu')
        self.acc = make_account(self.user, 100000, 'Current')
        self.loan = Loan.objects.create(account=self.acc, loan_type='Personal', principal=Decimal('60000'),
                                        interest_rate=Decimal('12'), tenure_months=12,
                                        emi=Loan.calculate_emi(Decimal('60000'), Decimal('12'), 12), purpose='t')
        services.approve_loan(self.loan.pk, self.admin)
        for _ in range(3):
            services.pay_emi(self.loan.pk)
        self.loan.refresh_from_db()

    def test_paid_and_outstanding(self):
        l = self.loan
        self.assertEqual(l.amount_paid, l.emi * 3)
        self.assertEqual(l.amount_outstanding, l.emi * 9)
        self.assertEqual(l.amount_paid + l.amount_outstanding, l.total_payable)

    def test_schedule_adds_up(self):
        rows = self.loan.schedule()
        self.assertEqual(len(rows), 12)
        self.assertEqual(sum(r['principal'] for r in rows), Decimal('60000'))
        self.assertEqual(rows[-1]['balance'], Decimal('0'))
        self.assertEqual([r['paid'] for r in rows].count(True), 3)
        self.assertGreater(rows[0]['interest'], rows[-1]['interest'])      # interest falls over time

    def test_overdue_detection(self):
        from datetime import timedelta
        from django.utils import timezone
        self.assertFalse(self.loan.is_overdue)
        Loan.objects.filter(pk=self.loan.pk).update(reviewed_at=timezone.now() - timedelta(days=200))
        self.loan.refresh_from_db()
        self.assertTrue(self.loan.is_overdue)

    def test_add_months_clamps_month_end(self):
        from datetime import date
        from .models import add_months
        self.assertEqual(add_months(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(add_months(date(2026, 11, 30), 3), date(2027, 2, 28))
        self.assertEqual(add_months(date(2026, 12, 15), 1), date(2027, 1, 15))

    def test_admin_sees_paid_and_left(self):
        self.client.login(username='boss', password='Pass@12345')
        r = self.client.get(reverse('admin_loans'), {'status': 'APPROVED'})
        self.assertContains(r, '3/12 EMIs')
        self.assertContains(r, f'₹{round(self.loan.amount_paid):,}')
        self.assertContains(r, f'₹{round(self.loan.amount_outstanding):,}')
        d = self.client.get(reverse('loan_detail', args=[self.loan.pk]))
        self.assertContains(d, 'EMI schedule')
        self.assertEqual(len(d.context['schedule']), 12)
        dash = self.client.get(reverse('admin_dashboard'))
        self.assertEqual(dash.context['collected'], self.loan.emi * 3)
        self.assertEqual(dash.context['outstanding'], self.loan.emi * 9)

    def test_customer_sees_it_too_and_landing_pages(self):
        self.client.login(username='anu', password='Pass@12345')
        self.assertContains(self.client.get(reverse('loan_list')), '3/12 EMIs')
        self.client.logout()
        for name in ['home', 'accounts', 'loan_products', 'offers', 'cards', 'deposits', 'rewards']:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        r = self.client.get(reverse('loan_products'))
        self.assertEqual(len(r.context['products']), 4)
        self.assertEqual(r.context['products'][0]['name'], 'Home')          # lowest rate first


# ======================= NEW MODULES =======================
from datetime import date, timedelta
from django.utils import timezone
from . import calculators
from .models import add_months
from .models import (CardApplication, CardProduct, ContactMessage, DepositApplication, DepositScheme, Offer,
                     RewardItem, RewardLedger, RewardRedemption, RewardRule)


def login(client, name):
    assert client.login(username=name, password='Pass@12345')


class CalculatorTests(TestCase):
    def test_fd_and_rd_maturity(self):
        self.assertEqual(calculators.fd_maturity(100000, 7, 12), Decimal('107185.90'))     # quarterly compounding
        self.assertGreater(calculators.rd_maturity(5000, 6.5, 12), Decimal('60000'))
        self.assertLess(calculators.rd_maturity(5000, 6.5, 12), Decimal('64000'))

    def test_premature_closure_pays_less(self):
        full = calculators.close_payout('FD', 100000, 7, 12, 0, 12, True)
        early = calculators.close_payout('FD', 100000, 7, 12, 0, 6, False)
        self.assertGreater(full, early)
        self.assertEqual(calculators.close_payout('FD', 100000, 7, 12, 0, 2, False), Decimal('100000.00'))

    def test_months_and_age(self):
        self.assertEqual(calculators.months_between(date(2026, 1, 31), date(2026, 3, 30)), 1)
        self.assertTrue(calculators.is_senior(date(1960, 1, 1), date(2026, 11, 28)))
        self.assertFalse(calculators.is_senior(date(2000, 1, 1), date(2026, 11, 28)))


class RoleTests(TestCase):
    def setUp(self):
        self.admin = make_user('boss', 'Admin', is_staff=True)
        self.support = make_user('sue', 'Support')
        self.officer = make_user('olly', 'LoanOfficer')
        self.cardmgr = make_user('carl', 'CardManager')
        self.cust = make_user('anu')
        self.acc = make_account(self.cust, 50000)
        self.loan = Loan.objects.create(account=self.acc, loan_type='Home', principal=Decimal('50000'),
                                        interest_rate=Decimal('8.75'), tenure_months=12, emi=Decimal('4000'),
                                        purpose='x')

    def status(self, user, name, *args, method='get'):
        self.client.logout(); login(self.client, user)
        return getattr(self.client, method)(reverse(name, args=args)).status_code

    def test_support_cannot_approve_loans_or_cards(self):
        self.assertEqual(self.status('sue', 'admin_loans'), 403)
        self.assertEqual(self.status('sue', 'loan_decision', self.loan.pk, 'approve', method='post'), 403)
        self.assertEqual(self.status('sue', 'manage_card_applications'), 403)
        self.loan.refresh_from_db()
        self.assertEqual(self.loan.status, 'PENDING')

    def test_support_can_use_inbox(self):
        self.assertEqual(self.status('sue', 'admin_messages'), 200)
        self.assertEqual(self.status('sue', 'staff_dashboard'), 200)

    def test_loan_officer_scope(self):
        self.assertEqual(self.status('olly', 'admin_loans'), 200)
        self.assertEqual(self.status('olly', 'staff_dashboard'), 200)
        self.assertEqual(self.status('olly', 'admin_messages'), 403)
        self.assertEqual(self.status('olly', 'manage_card_applications'), 403)
        self.assertEqual(self.status('olly', 'manage_staff'), 403)
        self.assertEqual(self.status('olly', 'loan_detail', self.loan.pk), 200)

    def test_card_manager_scope(self):
        self.assertEqual(self.status('carl', 'manage_card_applications'), 200)
        self.assertEqual(self.status('carl', 'admin_loans'), 403)
        self.assertEqual(self.status('carl', 'manage_offers'), 403)

    def test_customer_blocked_from_every_staff_page(self):
        for name in ['admin_dashboard', 'staff_dashboard', 'admin_loans', 'manage_card_applications', 'manage_offers',
                     'manage_rewards', 'manage_deposits', 'manage_staff', 'reports', 'admin_messages',
                     'manage_card_products']:
            self.assertEqual(self.status('anu', name), 403, name)

    def test_admin_opens_everything_and_staff_cannot_use_customer_pages(self):
        for name in ['admin_dashboard', 'admin_loans', 'manage_card_applications', 'manage_offers', 'manage_rewards',
                     'manage_deposits', 'manage_staff', 'reports', 'admin_messages', 'manage_card_products',
                     'manage_rewards_rules', 'manage_rewards_items', 'manage_deposit_schemes']:
            self.assertEqual(self.status('boss', name), 200, name)
        self.assertEqual(self.status('sue', 'loan_apply'), 403)
        self.assertEqual(self.status('sue', 'my_applications'), 403)

    def test_login_redirects_by_role(self):
        for user, target in [('boss', 'admin_dashboard'), ('sue', 'staff_dashboard'), ('olly', 'staff_dashboard'),
                             ('carl', 'staff_dashboard'), ('anu', 'user_dashboard')]:
            self.client.logout()
            r = self.client.post(reverse('login'), {'username': user, 'password': 'Pass@12345'})
            self.assertRedirects(r, reverse(target), fetch_redirect_response=False)

    def test_admin_creates_staff_and_changes_role(self):
        login(self.client, 'boss')
        r = self.client.post(reverse('staff_create'), {'username': 'newbie', 'first_name': 'New Bie',
                                                       'email': 'n@x.com', 'role': 'LoanOfficer',
                                                       'password': 'Str0ng!Pass99'})
        self.assertEqual(r.status_code, 302)
        u = User.objects.get(username='newbie')
        self.assertTrue(u.groups.filter(name='LoanOfficer').exists())
        self.client.post(reverse('staff_edit', args=[u.pk]), {'role': 'Support', 'is_active': 'on'})
        self.assertEqual(list(u.groups.values_list('name', flat=True)), ['Support'])
        self.assertNotIn(u, list(User.objects.filter(groups__name='User')))

    def test_admin_cannot_demote_self(self):
        login(self.client, 'boss')
        self.client.post(reverse('staff_edit', args=[self.admin.pk]), {'role': 'Support', 'is_active': 'on'})
        self.assertTrue(self.admin.groups.filter(name='Admin').exists())


class LoanDocumentTests(TestCase):
    def setUp(self):
        self.officer = make_user('olly', 'LoanOfficer')
        self.cust = make_user('anu')
        self.acc = make_account(self.cust, 50000)
        self.loan = Loan.objects.create(account=self.acc, loan_type='Personal', principal=Decimal('20000'),
                                        interest_rate=Decimal('12.5'), tenure_months=12, emi=Decimal('1800'),
                                        purpose='x', document='loan_documents/proof.pdf')

    def test_cannot_approve_until_documents_verified(self):
        login(self.client, 'olly')
        self.client.post(reverse('loan_decision', args=[self.loan.pk, 'approve']))
        self.loan.refresh_from_db()
        self.assertEqual(self.loan.status, 'PENDING')
        self.client.post(reverse('loan_verify_docs', args=[self.loan.pk]))
        self.client.post(reverse('loan_decision', args=[self.loan.pk, 'approve']), {'remarks': 'Salary slips ok'})
        self.loan.refresh_from_db()
        self.assertEqual(self.loan.status, 'APPROVED')
        self.assertEqual(self.loan.remarks, 'Salary slips ok')
        self.assertTrue(self.loan.docs_verified)

    def test_rejection_stores_remarks(self):
        login(self.client, 'olly')
        self.client.post(reverse('loan_decision', args=[self.loan.pk, 'reject']), {'remarks': 'Income too low'})
        self.loan.refresh_from_db()
        self.assertEqual((self.loan.status, self.loan.remarks), ('REJECTED', 'Income too low'))


class OfferTests(TestCase):
    def setUp(self):
        self.admin = make_user('boss', 'Admin', is_staff=True)
        today = timezone.localdate()
        self.live = Offer.objects.create(title='Live deal', category='LOAN', expiry_date=today + timedelta(days=5))
        self.gone = Offer.objects.create(title='Old deal', category='LOAN', expiry_date=today - timedelta(days=1))
        self.paused = Offer.objects.create(title='Paused deal', expiry_date=today + timedelta(days=5), is_active=False)
        self.future = Offer.objects.create(title='Future deal', start_date=today + timedelta(days=3),
                                           expiry_date=today + timedelta(days=9))

    def test_only_live_offers_are_public(self):
        r = self.client.get(reverse('offers'))
        self.assertContains(r, 'Live deal')
        for hidden in ('Old deal', 'Paused deal', 'Future deal'):
            self.assertNotContains(r, hidden)
        self.assertContains(self.client.get(reverse('home')), 'Live deal')
        self.assertEqual([o.state for o in (self.live, self.gone, self.paused, self.future)],
                         ['live', 'expired', 'paused', 'scheduled'])

    def test_category_filter(self):
        r = self.client.get(reverse('offers'), {'category': 'CARD'})
        self.assertNotContains(r, 'Live deal')

    def test_admin_creates_and_pauses_offer(self):
        login(self.client, 'boss')
        today = timezone.localdate()
        r = self.client.post(reverse('offer_create'), {
            'title': 'Festive FD', 'tagline': 'More interest', 'description': '', 'category': 'DEPOSIT',
            'theme': 'green', 'start_date': today.isoformat(), 'expiry_date': (today + timedelta(days=10)).isoformat(),
            'is_active': 'on'})
        self.assertEqual(r.status_code, 302)
        o = Offer.objects.get(title='Festive FD')
        self.assertEqual(o.created_by, self.admin)
        self.client.post(reverse('offer_toggle', args=[o.pk]))
        o.refresh_from_db()
        self.assertFalse(o.is_active)

    def test_expiry_before_start_rejected(self):
        login(self.client, 'boss')
        today = timezone.localdate()
        r = self.client.post(reverse('offer_create'), {
            'title': 'Bad', 'category': 'GENERAL', 'theme': 'blue', 'start_date': today.isoformat(),
            'expiry_date': (today - timedelta(days=2)).isoformat(), 'is_active': 'on'})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Offer.objects.filter(title='Bad').exists())


class CardTests(TestCase):
    def setUp(self):
        self.mgr = make_user('carl', 'CardManager')
        self.cust = make_user('anu')
        self.acc = make_account(self.cust, 60000)
        BankAccount.objects.filter(pk=self.acc.pk).update(date_of_birth=date(1995, 1, 1))
        self.acc.refresh_from_db()
        self.credit = CardProduct.objects.create(name='Test Credit', card_type='CREDIT', annual_fee=499,
                                                 credit_limit=100000, min_income=300000, benefits='A\nB')
        self.debit = CardProduct.objects.create(name='Test Debit', card_type='DEBIT')

    def apply(self, product, income):
        login(self.client, 'anu')
        return self.client.post(reverse('card_apply', args=[product.pk]),
                                {'account': self.acc.pk, 'annual_income': income, 'employment': 'SALARIED'})

    def test_customer_applies_and_cannot_duplicate(self):
        self.assertEqual(self.apply(self.debit, 0).status_code, 302)
        self.assertEqual(CardApplication.objects.count(), 1)
        self.assertEqual(self.apply(self.debit, 0).status_code, 200)       # duplicate rejected by the form
        self.assertEqual(CardApplication.objects.count(), 1)

    def test_eligibility_checks_and_approval(self):
        self.apply(self.credit, 400000)
        app = CardApplication.objects.get()
        self.assertTrue(app.eligible)
        services.decide_card(app.pk, self.mgr, 'approve')
        app.refresh_from_db()
        self.assertEqual((app.status, len(app.card_last4), app.credit_limit_granted), ('APPROVED', 4, Decimal('100000')))
        with self.assertRaises(BankError):
            services.decide_card(app.pk, self.mgr, 'reject', 'too late now')       # already decided

    def test_ineligible_needs_remark_and_rejection_needs_remark(self):
        self.apply(self.credit, 100000)                                             # income below 3 lakh
        app = CardApplication.objects.get()
        self.assertFalse(app.eligible)
        with self.assertRaises(BankError):
            services.decide_card(app.pk, self.mgr, 'approve')
        with self.assertRaises(BankError):
            services.decide_card(app.pk, self.mgr, 'reject', '')
        services.decide_card(app.pk, self.mgr, 'review')
        services.decide_card(app.pk, self.mgr, 'reject', 'Income below the minimum')
        app.refresh_from_db()
        self.assertEqual((app.status, app.remarks), ('REJECTED', 'Income below the minimum'))

    def test_manager_pages_and_customer_tracking(self):
        self.apply(self.debit, 0)
        login(self.client, 'carl')
        self.assertContains(self.client.get(reverse('manage_card_applications')), 'Test Debit')
        app = CardApplication.objects.get()
        self.client.post(reverse('card_decision', args=[app.pk, 'approve']), {'remarks': 'ok'})
        app.refresh_from_db()
        self.assertEqual(app.status, 'APPROVED')
        login(self.client, 'anu')
        self.assertContains(self.client.get(reverse('my_applications')), 'Test Debit')
        self.assertEqual(self.client.get(reverse('card_detail', args=[self.credit.pk])).status_code, 200)

    def test_hidden_card_not_public(self):
        self.debit.is_active = False
        self.debit.save()
        self.assertEqual(self.client.get(reverse('card_detail', args=[self.debit.pk])).status_code, 404)


class RewardTests(TestCase):
    def setUp(self):
        self.admin = make_user('boss', 'Admin', is_staff=True)
        self.u = make_user('anu')
        self.acc = make_account(self.u, 50000)
        self.other = make_account(make_user('ben'), 5000)
        RewardRule.objects.create(name='Transfers', txn_type='TRANSFER_OUT', points_per_100=Decimal('2'),
                                  max_points=300)
        RewardRule.objects.create(name='Deposits', txn_type='DEPOSIT', points_per_100=Decimal('0.5'),
                                  min_amount=Decimal('1000'), max_points=200)
        self.cash = RewardItem.objects.create(name='Rs 50 cashback', kind='CASHBACK', points_cost=100,
                                              cash_value=Decimal('50'))
        self.voucher = RewardItem.objects.create(name='Voucher', kind='VOUCHER', points_cost=100, stock=1)

    def test_points_earned_on_eligible_transactions_only(self):
        services.transfer(self.acc.pk, self.other.account_number, Decimal('1000'))     # 20 points
        services.deposit(self.acc.pk, Decimal('500'))                                  # below minimum
        services.deposit(self.acc.pk, Decimal('2000'))                                 # 10 points
        self.assertEqual(services.reward_balance(self.u), 30)
        self.assertEqual(services.reward_balance(self.other.owner), 0)                 # receiving earns nothing

    def test_cap_per_transaction(self):
        services.transfer(self.acc.pk, self.other.account_number, Decimal('40000'))
        self.assertEqual(services.reward_balance(self.u), 300)

    def test_redeem_approve_credits_cashback(self):
        RewardLedger.objects.create(user=self.u, points=250, kind='BONUS')
        red = services.redeem_reward(self.u, self.cash.pk, self.acc.pk)
        self.assertEqual(services.reward_balance(self.u), 150)
        before = BankAccount.objects.get(pk=self.acc.pk).balance
        services.decide_redemption(red.pk, self.admin, True)
        self.assertEqual(BankAccount.objects.get(pk=self.acc.pk).balance, before + 50)

    def test_reject_refunds_points_and_stock(self):
        RewardLedger.objects.create(user=self.u, points=250, kind='BONUS')
        red = services.redeem_reward(self.u, self.voucher.pk)
        self.voucher.refresh_from_db()
        self.assertEqual(self.voucher.stock, 0)
        with self.assertRaises(BankError):
            services.redeem_reward(self.u, self.voucher.pk)                            # out of stock
        with self.assertRaises(BankError):
            services.decide_redemption(red.pk, self.admin, False, '')
        services.decide_redemption(red.pk, self.admin, False, 'Out of vouchers')
        self.voucher.refresh_from_db()
        self.assertEqual((services.reward_balance(self.u), self.voucher.stock), (250, 1))

    def test_not_enough_points(self):
        with self.assertRaises(BankError):
            services.redeem_reward(self.u, self.voucher.pk)

    def test_summary_tiers(self):
        RewardLedger.objects.create(user=self.u, points=1600, kind='BONUS')
        s = services.reward_summary(self.u)
        self.assertEqual((s['tier'], s['next_tier']), ('Gold', 'Platinum'))

    def test_views(self):
        RewardLedger.objects.create(user=self.u, points=500, kind='BONUS')
        login(self.client, 'anu')
        r = self.client.post(reverse('redeem', args=[self.cash.pk]), {'account': self.acc.pk}, follow=True)
        self.assertContains(r, 'Request placed')
        self.assertEqual(RewardRedemption.objects.count(), 1)
        login(self.client, 'boss')
        red = RewardRedemption.objects.get()
        self.client.post(reverse('redemption_decision', args=[red.pk, 'approve']))
        red.refresh_from_db()
        self.assertEqual(red.status, 'APPROVED')
        self.assertContains(self.client.get(reverse('manage_rewards')), 'Rs 50 cashback')


class DepositTests(TestCase):
    def setUp(self):
        self.admin = make_user('boss', 'Admin', is_staff=True)
        self.u = make_user('anu')
        self.acc = make_account(self.u, 100000, 'Current')
        self.fd = DepositScheme.objects.create(name='Test FD', kind='FD', interest_rate=Decimal('7'),
                                               min_amount=Decimal('10000'), min_tenure_months=6, max_tenure_months=60)
        self.rd = DepositScheme.objects.create(name='Test RD', kind='RD', interest_rate=Decimal('6.5'),
                                               min_amount=Decimal('500'), min_tenure_months=6, max_tenure_months=60)

    def apply(self, scheme, amount, months):
        login(self.client, 'anu')
        return self.client.post(reverse('deposit_apply', args=[scheme.pk]),
                                {'account': self.acc.pk, 'amount': amount, 'tenure_months': months, 'nominee': 'Mum'})

    def test_apply_locks_rate_and_computes_maturity(self):
        self.assertEqual(self.apply(self.fd, 50000, 12).status_code, 302)
        dep = DepositApplication.objects.get()
        self.assertEqual((dep.status, dep.interest_rate), ('PENDING', Decimal('7.00')))
        self.assertEqual(dep.maturity_amount, calculators.fd_maturity(50000, 7, 12))

    def test_validation_limits(self):
        self.assertEqual(self.apply(self.fd, 500, 12).status_code, 200)               # below minimum
        self.assertEqual(self.apply(self.fd, 20000, 2).status_code, 200)              # tenure too short
        self.assertEqual(DepositApplication.objects.count(), 0)

    def test_senior_gets_bonus_rate(self):
        BankAccount.objects.filter(pk=self.acc.pk).update(date_of_birth=date(1950, 1, 1))
        self.apply(self.fd, 20000, 12)
        self.assertEqual(DepositApplication.objects.get().interest_rate, Decimal('7.50'))

    def test_fd_lifecycle_approve_and_premature_close(self):
        self.apply(self.fd, 50000, 12)
        dep = DepositApplication.objects.get()
        services.decide_deposit(dep.pk, self.admin, True)
        self.acc.refresh_from_db()
        self.assertEqual(self.acc.balance, Decimal('50000'))
        dep.refresh_from_db()
        self.assertEqual(dep.status, 'ACTIVE')
        self.assertEqual(dep.maturity_date, add_months(timezone.localdate(), 12))
        services.close_deposit(dep.pk, self.u)                                         # closed on day 0: principal only
        dep.refresh_from_db()
        self.acc.refresh_from_db()
        self.assertEqual((dep.status, self.acc.balance), ('CLOSED', Decimal('100000.00')))
        with self.assertRaises(BankError):
            services.close_deposit(dep.pk, self.u)

    def test_fd_matured_pays_full_amount(self):
        self.apply(self.fd, 50000, 12)
        dep = DepositApplication.objects.get()
        services.decide_deposit(dep.pk, self.admin, True)
        DepositApplication.objects.filter(pk=dep.pk).update(
            start_date=timezone.localdate() - timedelta(days=370), maturity_date=timezone.localdate() - timedelta(days=5))
        services.close_deposit(dep.pk, self.u)
        dep.refresh_from_db()
        self.assertEqual((dep.status, dep.payout), ('MATURED', calculators.fd_maturity(50000, 7, 12)))

    def test_rd_instalments(self):
        self.apply(self.rd, 2000, 6)
        dep = DepositApplication.objects.get()
        services.decide_deposit(dep.pk, self.admin, True)
        dep.refresh_from_db()
        self.assertEqual(dep.installments_paid, 1)
        services.pay_rd_instalment(dep.pk, self.u)
        dep.refresh_from_db()
        self.acc.refresh_from_db()
        self.assertEqual((dep.installments_paid, self.acc.balance), (2, Decimal('96000')))
        with self.assertRaises(DepositApplication.DoesNotExist):
            services.pay_rd_instalment(dep.pk, make_user('eve'))                       # only the owner can pay

    def test_reject_needs_remark_and_insufficient_funds(self):
        self.apply(self.fd, 50000, 12)
        dep = DepositApplication.objects.get()
        with self.assertRaises(BankError):
            services.decide_deposit(dep.pk, self.admin, False, '')
        services.decide_deposit(dep.pk, self.admin, False, 'KYC pending')
        dep.refresh_from_db()
        self.assertEqual(dep.status, 'REJECTED')

    def test_other_customer_cannot_open_detail(self):
        self.apply(self.fd, 50000, 12)
        dep = DepositApplication.objects.get()
        make_user('ben')
        login(self.client, 'ben')
        self.assertEqual(self.client.get(reverse('deposit_detail', args=[dep.pk])).status_code, 403)

    def test_calculator_api(self):
        d = self.client.get(reverse('deposit_calc_api'), {'scheme': self.fd.pk, 'amount': '100000', 'months': '12'}).json()
        self.assertAlmostEqual(d['maturity'], 107185.90, places=2)
        d = self.client.get(reverse('deposit_calc_api'), {'scheme': self.fd.pk, 'amount': '100000', 'months': '12',
                                                          'senior': '1'}).json()
        self.assertEqual(d['rate'], 7.5)
        self.assertEqual(self.client.get(reverse('deposit_calc_api'), {'scheme': 999, 'amount': '1', 'months': '1'}).status_code, 400)

    def test_admin_pages(self):
        self.apply(self.fd, 50000, 12)
        login(self.client, 'boss')
        dep = DepositApplication.objects.get()
        self.assertContains(self.client.get(reverse('manage_deposits')), 'Test FD')
        self.client.post(reverse('deposit_decision', args=[dep.pk, 'approve']))
        dep.refresh_from_db()
        self.assertEqual(dep.status, 'ACTIVE')


class SupportTicketTests(TestCase):
    def setUp(self):
        self.support = make_user('sue', 'Support')
        self.cust = make_user('anu')

    def test_customer_ticket_is_linked_and_tracked(self):
        login(self.client, 'anu')
        r = self.client.post(reverse('contacts'), {'name': 'Anu Rao', 'email': 'a@x.com', 'phone': '9876543210',
                                                   'subject': 'card', 'message': 'My card was blocked today',
                                                   'terms': 'on'})
        self.assertEqual(r.status_code, 302)
        t = ContactMessage.objects.get()
        self.assertEqual((t.user, t.status), (self.cust, 'OPEN'))
        self.assertContains(self.client.get(reverse('my_enquiries')), 'My card was blocked today')

    def test_support_updates_status(self):
        t = ContactMessage.objects.create(name='Ravi', email='r@x.com', phone='9876543210', subject='loan',
                                          message='Need loan information')
        login(self.client, 'sue')
        self.client.post(reverse('ticket_in_progress', args=[t.pk]))
        t.refresh_from_db()
        self.assertEqual((t.status, t.is_resolved), ('IN_PROGRESS', False))
        self.client.post(reverse('resolve_message', args=[t.pk]), {'status': 'open'})
        t.refresh_from_db()
        self.assertEqual((t.status, t.is_resolved), ('RESOLVED', True))


class ReportAndHomeTests(TestCase):
    def test_reports_and_csv(self):
        make_user('boss', 'Admin', is_staff=True)
        u = make_user('anu'); make_account(u, 1000)
        login(self.client, 'boss')
        self.assertEqual(self.client.get(reverse('reports')).status_code, 200)
        r = self.client.get(reverse('reports'), {'export': 'csv'})
        self.assertEqual(r['Content-Type'], 'text/csv')
        self.assertIn(b'Customers', r.content)

    def test_home_with_catalogue(self):
        CardProduct.objects.create(name='C1', card_type='DEBIT')
        DepositScheme.objects.create(name='F1', kind='FD', interest_rate=Decimal('7'), min_amount=Decimal('1000'))
        r = self.client.get(reverse('home'))
        self.assertContains(r, 'C1')
        self.assertContains(r, 'deposit-calc')

    def test_signup_gives_welcome_points(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        import io
        from PIL import Image
        buf = io.BytesIO(); Image.new('RGB', (4, 4)).save(buf, 'PNG')
        r = self.client.post(reverse('signup'), {
            'username': 'newuser', 'email': 'n@x.com', 'password1': 'Str0ng!Pass99', 'password2': 'Str0ng!Pass99',
            'photo': SimpleUploadedFile('p.png', buf.getvalue(), content_type='image/png')})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(services.reward_balance(User.objects.get(username='newuser')), 100)
