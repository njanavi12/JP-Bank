from django.contrib import admin

from .models import (BankAccount, Beneficiary, BlogPost, CardApplication, CardProduct, ContactMessage,
                     DepositApplication, DepositScheme, Loan, LoanRepayment, Offer, RewardItem, RewardLedger,
                     RewardRedemption, RewardRule, Transaction, UserProfile)

admin.site.site_header = 'JP Bank Administration'
admin.site.site_title = 'JP Bank Admin'
admin.site.index_title = 'Database management'


class BeneficiaryInline(admin.TabularInline):
    model = Beneficiary
    extra = 0


@admin.register(BankAccount)
class BankAccountAdmin(admin.ModelAdmin):
    list_display = ('account_number', 'customer_name', 'account_type', 'balance', 'status', 'owner', 'created_at')
    list_filter = ('account_type', 'status')
    search_fields = ('account_number', 'customer_name', 'email', 'phone')
    readonly_fields = ('account_number', 'balance')       # balance changes only via transactions
    inlines = [BeneficiaryInline]
    actions = ['freeze', 'activate']

    @admin.action(description='Freeze selected accounts')
    def freeze(self, request, qs):
        qs.update(status='FROZEN')

    @admin.action(description='Activate selected accounts')
    def activate(self, request, qs):
        qs.update(status='ACTIVE')


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ('reference', 'account', 'txn_type', 'amount', 'balance_after', 'created_at')
    list_filter = ('txn_type', 'created_at')
    search_fields = ('reference', 'account__account_number', 'account__customer_name', 'description')
    date_hierarchy = 'created_at'

    def has_change_permission(self, request, obj=None):    # ledger is append-only
        return False

    def has_add_permission(self, request):
        return False


class RepaymentInline(admin.TabularInline):
    model = LoanRepayment
    extra = 0
    readonly_fields = ('installment_no', 'amount', 'paid_on', 'transaction')
    can_delete = False


@admin.register(Loan)
class LoanAdmin(admin.ModelAdmin):
    list_display = ('id', 'account', 'loan_type', 'principal', 'interest_rate', 'tenure_months', 'emi', 'status')
    list_filter = ('status', 'loan_type')
    search_fields = ('account__customer_name', 'account__account_number')
    inlines = [RepaymentInline]


@admin.register(ContactMessage)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = ('name', 'subject', 'email', 'created_at', 'status')
    list_filter = ('subject', 'status')
    search_fields = ('name', 'email', 'message')
    actions = ['mark_resolved']

    @admin.action(description='Mark selected as resolved')
    def mark_resolved(self, request, qs):
        qs.update(status='RESOLVED', is_resolved=True)


@admin.register(BlogPost)
class BlogPostAdmin(admin.ModelAdmin):
    list_display = ('title', 'author', 'created_at')
    search_fields = ('title', 'content')


admin.site.register(UserProfile)
admin.site.register(Beneficiary)


@admin.register(Offer)
class OfferAdmin(admin.ModelAdmin):
    list_display = ('title', 'category', 'start_date', 'expiry_date', 'is_active')
    list_filter = ('category', 'is_active')
    search_fields = ('title', 'tagline')


@admin.register(CardProduct)
class CardProductAdmin(admin.ModelAdmin):
    list_display = ('name', 'card_type', 'annual_fee', 'min_income', 'is_active')
    list_filter = ('card_type', 'is_active')


@admin.register(CardApplication)
class CardApplicationAdmin(admin.ModelAdmin):
    list_display = ('id', 'product', 'applicant', 'account', 'status', 'applied_at')
    list_filter = ('status', 'product')


@admin.register(RewardRule)
class RewardRuleAdmin(admin.ModelAdmin):
    list_display = ('name', 'txn_type', 'points_per_100', 'max_points', 'is_active')


@admin.register(RewardItem)
class RewardItemAdmin(admin.ModelAdmin):
    list_display = ('name', 'kind', 'points_cost', 'stock', 'is_active')


@admin.register(RewardLedger)
class RewardLedgerAdmin(admin.ModelAdmin):
    list_display = ('user', 'points', 'kind', 'description', 'created_at')
    list_filter = ('kind',)

    def has_change_permission(self, request, obj=None):     # points ledger is append-only
        return False


@admin.register(RewardRedemption)
class RewardRedemptionAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'item', 'points_spent', 'status', 'requested_at')
    list_filter = ('status',)


@admin.register(DepositScheme)
class DepositSchemeAdmin(admin.ModelAdmin):
    list_display = ('name', 'kind', 'interest_rate', 'min_amount', 'is_active')
    list_filter = ('kind', 'is_active')


@admin.register(DepositApplication)
class DepositApplicationAdmin(admin.ModelAdmin):
    list_display = ('id', 'scheme', 'applicant', 'amount', 'tenure_months', 'status', 'maturity_date')
    list_filter = ('status', 'scheme__kind')
