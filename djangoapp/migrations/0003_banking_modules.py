"""Offers, card products/applications, rewards, FD/RD deposits, loan document verification and support-ticket status."""
import django.db.models.deletion
import django.utils.timezone
from decimal import Decimal
from django.conf import settings
from django.db import migrations, models

TXN_TYPES = [('OPENING', 'Opening deposit'), ('DEPOSIT', 'Deposit'), ('WITHDRAW', 'Withdrawal'),
             ('TRANSFER_OUT', 'Transfer sent'), ('TRANSFER_IN', 'Transfer received'),
             ('LOAN_CREDIT', 'Loan disbursed'), ('LOAN_EMI', 'Loan EMI paid'),
             ('DEPOSIT_OPEN', 'FD / RD instalment'), ('DEPOSIT_PAYOUT', 'FD / RD payout'),
             ('REWARD_CASHBACK', 'Reward cashback')]


def sync_ticket_status(apps, schema_editor):
    ContactMessage = apps.get_model('djangoapp', 'ContactMessage')
    ContactMessage.objects.filter(is_resolved=True).update(status='RESOLVED')


class Migration(migrations.Migration):

    dependencies = [
        ('djangoapp', '0002_contactmessage_reply'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # ---- existing tables ----
        migrations.AlterField(
            model_name='transaction', name='txn_type',
            field=models.CharField(choices=TXN_TYPES, max_length=15)),
        migrations.AddField(
            model_name='loan', name='document',
            field=models.FileField(blank=True, null=True, upload_to='loan_documents/')),
        migrations.AddField(
            model_name='loan', name='docs_verified',
            field=models.BooleanField(default=False)),
        migrations.AddField(
            model_name='loan', name='docs_verified_by',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                    related_name='+', to=settings.AUTH_USER_MODEL)),
        migrations.AddField(
            model_name='loan', name='docs_verified_at',
            field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(
            model_name='contactmessage', name='status',
            field=models.CharField(choices=[('OPEN', 'Open'), ('IN_PROGRESS', 'In progress'),
                                            ('RESOLVED', 'Resolved')], default='OPEN', max_length=12)),
        migrations.AddField(
            model_name='contactmessage', name='user',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                    related_name='enquiries', to=settings.AUTH_USER_MODEL)),
        migrations.RunPython(sync_ticket_status, migrations.RunPython.noop),

        # ---- offers ----
        migrations.CreateModel(
            name='Offer',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=120)),
                ('tagline', models.CharField(blank=True, max_length=160)),
                ('description', models.TextField(blank=True)),
                ('category', models.CharField(choices=[('GENERAL', 'General'), ('ACCOUNT', 'Accounts'), ('LOAN', 'Loans'), ('CARD', 'Cards'), ('DEPOSIT', 'Deposits'), ('REWARD', 'Rewards')], default='GENERAL', max_length=10)),
                ('theme', models.CharField(choices=[('blue', 'Ocean blue'), ('gold', 'Royal gold'), ('green', 'Emerald'), ('rose', 'Rose'), ('violet', 'Violet')], default='blue', max_length=8)),
                ('banner', models.ImageField(blank=True, null=True, upload_to='offer_banners/')),
                ('start_date', models.DateField(default=django.utils.timezone.localdate)),
                ('expiry_date', models.DateField()),
                ('is_active', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='offers', to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering': ['expiry_date', '-id']},
        ),

        # ---- cards ----
        migrations.CreateModel(
            name='CardProduct',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=80, unique=True)),
                ('card_type', models.CharField(choices=[('DEBIT', 'Debit card'), ('CREDIT', 'Credit card')], max_length=6)),
                ('tagline', models.CharField(blank=True, max_length=160)),
                ('theme', models.CharField(choices=[('navy', 'Midnight navy'), ('gold', 'Gold'), ('teal', 'Teal'), ('rose', 'Rose'), ('violet', 'Violet'), ('graphite', 'Graphite')], default='navy', max_length=10)),
                ('joining_fee', models.DecimalField(decimal_places=2, default=0, max_digits=8)),
                ('annual_fee', models.DecimalField(decimal_places=2, default=0, max_digits=8)),
                ('interest_rate', models.DecimalField(decimal_places=2, default=0, max_digits=5)),
                ('credit_limit', models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ('min_age', models.PositiveIntegerField(default=18)),
                ('min_income', models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ('min_balance', models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ('reward_rate', models.DecimalField(decimal_places=2, default=1, max_digits=4)),
                ('benefits', models.TextField(blank=True)),
                ('eligibility', models.TextField(blank=True)),
                ('is_active', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={'ordering': ['card_type', 'annual_fee', 'name']},
        ),
        migrations.CreateModel(
            name='CardApplication',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('annual_income', models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ('employment', models.CharField(choices=[('SALARIED', 'Salaried'), ('SELF', 'Self-employed'), ('STUDENT', 'Student'), ('OTHER', 'Other')], default='SALARIED', max_length=10)),
                ('status', models.CharField(choices=[('PENDING', 'Submitted'), ('REVIEW', 'Under review'), ('APPROVED', 'Approved'), ('REJECTED', 'Rejected')], default='PENDING', max_length=10)),
                ('card_last4', models.CharField(blank=True, max_length=4)),
                ('credit_limit_granted', models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ('remarks', models.CharField(blank=True, max_length=200)),
                ('applied_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('reviewed_at', models.DateTimeField(blank=True, null=True)),
                ('account', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='card_applications', to='djangoapp.bankaccount')),
                ('applicant', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='card_applications', to=settings.AUTH_USER_MODEL)),
                ('product', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='applications', to='djangoapp.cardproduct')),
                ('reviewed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='reviewed_cards', to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering': ['-applied_at']},
        ),

        # ---- rewards ----
        migrations.CreateModel(
            name='RewardRule',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=80)),
                ('txn_type', models.CharField(choices=TXN_TYPES, max_length=15, unique=True)),
                ('points_per_100', models.DecimalField(decimal_places=2, default=1, max_digits=5)),
                ('min_amount', models.DecimalField(decimal_places=2, default=0, max_digits=12)),
                ('max_points', models.PositiveIntegerField(default=500)),
                ('is_active', models.BooleanField(default=True)),
            ],
            options={'ordering': ['name']},
        ),
        migrations.CreateModel(
            name='RewardItem',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=100)),
                ('description', models.CharField(blank=True, max_length=200)),
                ('kind', models.CharField(choices=[('CASHBACK', 'Cashback to account'), ('VOUCHER', 'Gift voucher'), ('MERCH', 'Merchandise')], default='VOUCHER', max_length=10)),
                ('points_cost', models.PositiveIntegerField()),
                ('cash_value', models.DecimalField(decimal_places=2, default=0, max_digits=10)),
                ('stock', models.PositiveIntegerField(default=100)),
                ('is_active', models.BooleanField(default=True)),
            ],
            options={'ordering': ['points_cost', 'name']},
        ),
        migrations.CreateModel(
            name='RewardLedger',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('points', models.IntegerField()),
                ('kind', models.CharField(choices=[('EARN', 'Earned'), ('REDEEM', 'Redeemed'), ('REFUND', 'Refunded'), ('BONUS', 'Bonus')], max_length=8)),
                ('description', models.CharField(blank=True, max_length=200)),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('transaction', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='reward_entry', to='djangoapp.transaction')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='reward_entries', to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering': ['-created_at', '-id']},
        ),
        migrations.CreateModel(
            name='RewardRedemption',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('points_spent', models.PositiveIntegerField()),
                ('status', models.CharField(choices=[('PENDING', 'Pending'), ('APPROVED', 'Fulfilled'), ('REJECTED', 'Rejected')], default='PENDING', max_length=10)),
                ('remarks', models.CharField(blank=True, max_length=200)),
                ('requested_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('reviewed_at', models.DateTimeField(blank=True, null=True)),
                ('account', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to='djangoapp.bankaccount')),
                ('item', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='redemptions', to='djangoapp.rewarditem')),
                ('reviewed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='redemptions', to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering': ['-requested_at']},
        ),

        # ---- deposits ----
        migrations.CreateModel(
            name='DepositScheme',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=80, unique=True)),
                ('kind', models.CharField(choices=[('FD', 'Fixed Deposit'), ('RD', 'Recurring Deposit')], max_length=2)),
                ('interest_rate', models.DecimalField(decimal_places=2, max_digits=5)),
                ('senior_bonus', models.DecimalField(decimal_places=2, default=Decimal('0.50'), max_digits=4)),
                ('min_amount', models.DecimalField(decimal_places=2, max_digits=12)),
                ('max_amount', models.DecimalField(decimal_places=2, default=Decimal('10000000'), max_digits=12)),
                ('min_tenure_months', models.PositiveIntegerField(default=6)),
                ('max_tenure_months', models.PositiveIntegerField(default=120)),
                ('description', models.CharField(blank=True, max_length=200)),
                ('is_active', models.BooleanField(default=True)),
            ],
            options={'ordering': ['kind', '-interest_rate']},
        ),
        migrations.CreateModel(
            name='DepositApplication',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('amount', models.DecimalField(decimal_places=2, max_digits=12)),
                ('tenure_months', models.PositiveIntegerField()),
                ('interest_rate', models.DecimalField(decimal_places=2, max_digits=5)),
                ('maturity_amount', models.DecimalField(decimal_places=2, max_digits=14)),
                ('nominee', models.CharField(blank=True, max_length=100)),
                ('status', models.CharField(choices=[('PENDING', 'Submitted'), ('ACTIVE', 'Active'), ('REJECTED', 'Rejected'), ('MATURED', 'Matured & paid'), ('CLOSED', 'Closed early')], default='PENDING', max_length=10)),
                ('installments_paid', models.PositiveIntegerField(default=0)),
                ('start_date', models.DateField(blank=True, null=True)),
                ('maturity_date', models.DateField(blank=True, null=True)),
                ('remarks', models.CharField(blank=True, max_length=200)),
                ('applied_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('reviewed_at', models.DateTimeField(blank=True, null=True)),
                ('closed_at', models.DateTimeField(blank=True, null=True)),
                ('payout', models.DecimalField(blank=True, decimal_places=2, max_digits=14, null=True)),
                ('account', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='deposits', to='djangoapp.bankaccount')),
                ('applicant', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='deposit_applications', to=settings.AUTH_USER_MODEL)),
                ('reviewed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('scheme', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='applications', to='djangoapp.depositscheme')),
            ],
            options={'ordering': ['-applied_at']},
        ),
    ]
